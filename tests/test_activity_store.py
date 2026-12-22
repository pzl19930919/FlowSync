from __future__ import annotations

import pytest

from flowsync.core.activity_store import ActivityStore, ActivityStoreError


def make(i: int, **overrides) -> dict:
    activity = {
        "ts": f"2026-12-22 10:{i // 60 % 60:02d}:{i % 60:02d}",
        "level": "success",
        "project_id": "p1",
        "project_name": "官网",
        "action": "upload",
        "rel_path": f"src/file{i}.txt",
        "message": f"已上传 src/file{i}.txt",
        "size": 100 + i,
        "duration_ms": 12.5 + i,
    }
    activity.update(overrides)
    return activity


def test_add_recent_order_and_fields(tmp_path):
    store = ActivityStore(tmp_path / "a.db")
    for i in range(5):
        store.add(make(i))
    assert store.count() == 5
    recent = store.recent(3)
    # recent 返回最近 N 条，按时间从旧到新
    assert [r["rel_path"] for r in recent] == ["src/file2.txt", "src/file3.txt", "src/file4.txt"]
    last = recent[-1]
    assert last["size"] == 104
    assert last["duration_ms"] == 16.5
    assert last["project_name"] == "官网"
    assert last["id"] > recent[0]["id"]
    assert "search_text" not in last
    assert store.recent(0) == []
    store.close()
    assert store.closed
    with pytest.raises(ActivityStoreError):
        store.count()


def test_persists_across_reopen(tmp_path):
    path = tmp_path / "a.db"
    first = ActivityStore(path)
    first.add(make(1))
    first.add(make(2, level="error", message="上传失败，稍后重试"))
    first.close()

    second = ActivityStore(path)
    assert second.count() == 2
    rows = second.recent(10)
    assert [r["rel_path"] for r in rows] == ["src/file1.txt", "src/file2.txt"]
    assert rows[1]["level"] == "error"
    second.close()


def test_query_level_keyword_and_paging(tmp_path):
    store = ActivityStore(tmp_path / "a.db")
    for i in range(30):
        level = "error" if i % 3 == 0 else "success"
        store.add(make(i, level=level, message=f"记录 {i} 进度 50%_done"))

    rows, total = store.query(limit=10)
    assert total == 30
    assert len(rows) == 10
    assert rows[0]["rel_path"] == "src/file29.txt"
    assert rows[-1]["rel_path"] == "src/file20.txt"

    rows2, total2 = store.query(limit=10, offset=10)
    assert total2 == 30
    assert [r["rel_path"] for r in rows2][0] == "src/file19.txt"
    assert len(rows2) == 10

    errs, err_total = store.query(level="error", limit=50)
    assert err_total == 10
    assert all(r["level"] == "error" for r in errs)

    # LIKE 特殊字符（% 与 _）按字面量匹配
    matched, matched_total = store.query(keyword="50%_done", limit=100)
    assert matched_total == 30 and len(matched) == 30

    # 关键词忽略大小写，匹配文件名、项目名、消息等字段
    by_file, total_file = store.query(keyword="FILE2", limit=100)
    assert total_file == 11  # file2、file20 ~ file29
    assert {r["rel_path"] for r in by_file} >= {"src/file2.txt", "src/file20.txt", "src/file29.txt"}

    by_project, total_project = store.query(keyword="官网", limit=100)
    assert total_project == 30

    # 引号等字符不会破坏 SQL
    none_rows, none_total = store.query(keyword="' OR 1=1 --", limit=10)
    assert none_rows == [] and none_total == 0

    empty_rows, empty_total = store.query(level="success", keyword="不存在关键词", limit=10)
    assert empty_rows == [] and empty_total == 0
    store.close()


def test_clear_removes_all_records(tmp_path):
    store = ActivityStore(tmp_path / "a.db")
    for i in range(4):
        store.add(make(i))
    assert store.count() == 4
    assert store.clear() == 4
    assert store.count() == 0
    assert store.recent(10) == []
    assert store.query() == ([], 0)
    assert store.clear() == 0
    # 清空后可继续写入
    store.add(make(9))
    assert store.count() == 1
    store.close()


def test_trim_keeps_newest_records(tmp_path):
    store = ActivityStore(tmp_path / "small.db", max_rows=100)
    for i in range(400):
        store.add(make(i))
    # 每写入 200 条检查一次裁剪：400 条时正好裁剪到 100 条
    assert store.count() == 100
    rows, total = store.query(limit=5)
    assert total == 100
    assert rows[0]["rel_path"] == "src/file399.txt"
    assert rows[-1]["rel_path"] == "src/file395.txt"
    store.close()


def test_corrupt_database_is_backed_up_and_rebuilt(tmp_path):
    path = tmp_path / "bad.db"
    path.write_bytes(b"this is definitely not a sqlite database" * 40)
    store = ActivityStore(path)
    store.add(make(1))
    assert store.count() == 1
    store.close()
    backups = list(tmp_path.glob("bad.db.corrupt-*"))
    assert backups, "损坏的数据库文件应被备份保留"
