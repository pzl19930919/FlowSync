"""同步记录的 SQLite 持久化存储。

- 每条上传/删除/重试/系统提示都是一条记录，写入 ``flowsync.db``（WAL 模式，写入轻量）。
- 支持按状态、关键词筛选与分页查询，供同步记录页按需加载，记录量很大时也不会拖慢界面。
- 记录数超过 ``max_rows`` 时自动裁剪最旧的记录，避免数据库无限增长；用户也可以随时清空全部记录。
- 文件日志（logs/flowsync.log）只保留系统操作日志，不再承载同步记录。
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path

from ..paths import activity_db_path

log = logging.getLogger(__name__)

# 默认最多保留的同步记录条数（约 1.5 MB 数据），超出后自动丢弃最旧的记录
MAX_ROWS = 20000
_TRIM_CHECK_EVERY = 200

_COLUMNS = ("id", "ts", "level", "project_id", "project_name", "action", "rel_path", "message", "size", "duration_ms")
_SELECT_COLUMNS = ", ".join(_COLUMNS)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT '',
    level TEXT NOT NULL DEFAULT 'info',
    project_id TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT 'system',
    rel_path TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    duration_ms REAL NOT NULL DEFAULT 0,
    search_text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_activities_level ON activities(level);
"""


class ActivityStoreError(RuntimeError):
    pass


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _search_text(activity: dict) -> str:
    return "\n".join(
        str(activity.get(key, "") or "") for key in ("message", "project_name", "rel_path", "action", "level")
    ).casefold()


def _to_row(activity: dict) -> tuple:
    try:
        size = int(activity.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    try:
        duration = float(activity.get("duration_ms") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    return (
        str(activity.get("ts") or ""),
        str(activity.get("level") or "info"),
        str(activity.get("project_id") or ""),
        str(activity.get("project_name") or ""),
        str(activity.get("action") or "system"),
        str(activity.get("rel_path") or ""),
        str(activity.get("message") or ""),
        size,
        duration,
        _search_text(activity),
    )


def _to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "ts": row["ts"],
        "level": row["level"],
        "project_id": row["project_id"],
        "project_name": row["project_name"],
        "action": row["action"],
        "rel_path": row["rel_path"],
        "message": row["message"],
        "size": int(row["size"] or 0),
        "duration_ms": float(row["duration_ms"] or 0.0),
    }


class ActivityStore:
    """线程安全的同步记录存储（同一连接 + 可重入锁，配合 WAL）。"""

    def __init__(self, path: Path | str | None = None, max_rows: int | None = MAX_ROWS):
        self.path = Path(path) if path else activity_db_path()
        self.max_rows = None if max_rows is None else max(100, int(max_rows))
        self._lock = threading.RLock()
        self._since_trim = 0
        self._conn: sqlite3.Connection | None = self._open()

    # ------------------------------------------------------------------ connection
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=5.0, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA temp_store=MEMORY")
            return conn
        except Exception:
            # 打开失败时立刻释放句柄，否则损坏文件在 Windows 上无法备份/替换
            try:
                conn.close()
            except Exception:
                pass
            raise

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn: sqlite3.Connection | None = None
        try:
            conn = self._connect()
            conn.executescript(_SCHEMA)
            return conn
        except sqlite3.DatabaseError as exc:
            # 数据库文件损坏：备份后重建，避免影响同步主流程
            log.warning("同步记录数据库无法打开，已备份并重建：%s", exc)
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            stamp = time.strftime("%Y%m%d%H%M%S")
            for suffix in ("", "-wal", "-shm"):
                src = self.path.with_name(self.path.name + suffix)
                if src.exists():
                    try:
                        src.replace(self.path.with_name(f"{self.path.name}{suffix}.corrupt-{stamp}"))
                    except OSError:
                        try:
                            src.unlink()
                        except OSError:
                            pass
            conn = self._connect()
            conn.executescript(_SCHEMA)
            return conn
        except OSError as exc:
            raise ActivityStoreError(f"无法创建同步记录数据库：{exc}") from exc

    def close(self) -> None:
        with self._lock:
            conn, self._conn = self._conn, None
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    @property
    def closed(self) -> bool:
        return self._conn is None

    def _require(self) -> sqlite3.Connection:
        if self._conn is None:
            raise ActivityStoreError("同步记录数据库已关闭")
        return self._conn

    # ------------------------------------------------------------------ write
    def add(self, activity: dict) -> int:
        row = _to_row(activity)
        with self._lock:
            conn = self._require()
            with conn:
                cur = conn.execute(
                    "INSERT INTO activities (ts, level, project_id, project_name, action, rel_path, message, "
                    "size, duration_ms, search_text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    row,
                )
                new_id = int(cur.lastrowid or 0)
            self._since_trim += 1
            if self._since_trim >= _TRIM_CHECK_EVERY:
                self._since_trim = 0
                self._trim_locked()
            return new_id

    def _trim_locked(self) -> None:
        if self.max_rows is None:
            return
        conn = self._require()
        try:
            boundary = conn.execute(
                "SELECT id FROM activities ORDER BY id DESC LIMIT 1 OFFSET ?", (self.max_rows,)
            ).fetchone()
            if boundary is not None:
                with conn:
                    conn.execute("DELETE FROM activities WHERE id <= ?", (int(boundary["id"]),))
        except sqlite3.Error:
            log.exception("裁剪历史同步记录失败")

    def clear(self) -> int:
        """清空全部同步记录，返回删除的条数。"""
        with self._lock:
            conn = self._require()
            with conn:
                cur = conn.execute("DELETE FROM activities")
                removed = int(cur.rowcount or 0)
                try:
                    conn.execute("DELETE FROM sqlite_sequence WHERE name = 'activities'")
                except sqlite3.Error:
                    pass
            self._since_trim = 0
            return removed

    # ------------------------------------------------------------------ read
    def count(self) -> int:
        with self._lock:
            conn = self._require()
            row = conn.execute("SELECT COUNT(*) AS n FROM activities").fetchone()
            return int(row["n"] if row is not None else 0)

    def recent(self, limit: int = 500) -> list[dict]:
        """返回最近 ``limit`` 条记录，按时间从旧到新排列（用于首页动态与启动时预热内存）。"""
        limit = max(0, int(limit))
        if limit == 0:
            return []
        with self._lock:
            conn = self._require()
            rows = conn.execute(
                f"SELECT {_SELECT_COLUMNS} FROM activities ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_to_dict(r) for r in reversed(rows)]

    def query(self, level: str = "all", keyword: str = "", limit: int = 200, offset: int = 0) -> tuple[list[dict], int]:
        """按状态与关键词分页查询，返回 (记录列表[新→旧], 符合条件的总条数)。"""
        where: list[str] = []
        params: list = []
        if level and level != "all":
            where.append("level = ?")
            params.append(str(level))
        kw = (keyword or "").strip().casefold()
        if kw:
            where.append("search_text LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(kw)}%")
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        limit = max(0, int(limit))
        offset = max(0, int(offset))
        with self._lock:
            conn = self._require()
            total_row = conn.execute(f"SELECT COUNT(*) AS n FROM activities{clause}", params).fetchone()
            total = int(total_row["n"] if total_row is not None else 0)
            if limit == 0 or total == 0:
                return [], total
            rows = conn.execute(
                f"SELECT {_SELECT_COLUMNS} FROM activities{clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return [_to_dict(r) for r in rows], total
