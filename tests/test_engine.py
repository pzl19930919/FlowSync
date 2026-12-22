from __future__ import annotations

import os
import shutil
import time
from dataclasses import replace
from pathlib import Path

import pytest

from flowsync.core.engine import (
    STATUS_LISTENING,
    STATUS_MISSING,
    STATUS_SYNCING,
    SyncEngine,
    human_size,
)
from flowsync.core.models import AppSettings, ProjectConfig, ServerConfig
from tests.sftp_test_server import LocalSFTPServer


def wait_for(predicate, timeout: float = 8.0, interval: float = 0.04) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


class Env:
    def __init__(self, tmp_path: Path, sftp_server: LocalSFTPServer, debounce_ms: int = 250):
        self.tmp = tmp_path
        self.server_obj = sftp_server
        self.remote_root = Path(sftp_server.root)
        self.local = tmp_path / "local"
        self.local.mkdir(exist_ok=True)
        self.server = ServerConfig(
            name="local-test", host=sftp_server.host, port=sftp_server.port,
            username=sftp_server.username, password=sftp_server.password,
        )
        self.settings = AppSettings(debounce_ms=debounce_ms, global_ignore="", engine_running=False)
        self.activities: list[dict] = []
        self.engine = SyncEngine(activity_cb=self.activities.append)

    def project(self, name="demo", remote_path="/target", ignore_rules="", global_ignore="", sync_deletes=False) -> ProjectConfig:
        self.settings.global_ignore = global_ignore
        return ProjectConfig(
            name=name, local_path=str(self.local), server_id=self.server.id,
            remote_path=remote_path, ignore_rules=ignore_rules, enabled=True, sync_deletes=sync_deletes,
        )

    def configure(self, project: ProjectConfig) -> None:
        self.engine.configure([project], [self.server], self.settings)

    def start(self, project: ProjectConfig) -> ProjectConfig:
        self.configure(project)
        self.engine.start()
        wait_listening(self.engine, project.id)
        return project

    def write(self, rel: str, text: str) -> Path:
        path = self.local.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def remote(self, remote_base: str, rel: str) -> Path:
        return self.remote_root.joinpath(*remote_base.strip("/").split("/"), *rel.split("/"))

    def uploads(self, rel: str | None = None, level: str = "success") -> list[dict]:
        return [
            a for a in self.activities
            if a["action"] == "upload" and a["level"] == level and (rel is None or a["rel_path"] == rel)
        ]


def wait_listening(engine: SyncEngine, project_id: str, timeout: float = 5.0) -> None:
    assert wait_for(
        lambda: engine.snapshot()["projects"].get(project_id, {}).get("status") == STATUS_LISTENING,
        timeout,
    ), engine.snapshot()


@pytest.fixture()
def env(tmp_path, sftp_server):
    e = Env(tmp_path, sftp_server)
    yield e
    e.engine.stop()


def test_basic_create_modify_upload(env: Env):
    p = env.start(env.project())
    assert env.engine.start() is False  # 已运行时不重复启动
    files = [env.write("a.txt", "hello"), env.write("sub/deep/b.txt", "world")]
    for f, content in zip(files, ("hello", "world")):
        target = env.remote("/target", f.relative_to(env.local).as_posix())
        assert wait_for(lambda t=target, c=content: t.exists() and t.read_text(encoding="utf-8") == c), target
    # 修改后再同步
    files[0].write_text("hello v2", encoding="utf-8")
    target = env.remote("/target", "a.txt")
    assert wait_for(lambda: target.read_text(encoding="utf-8") == "hello v2")
    # 不留临时文件
    parts = [x for x in (env.remote_root / "target").rglob("*") if x.name.endswith(".flowsync.part")]
    assert parts == []
    snap = env.engine.snapshot()
    assert snap["running"] is True
    assert snap["totals"]["session_uploads"] == 3
    assert snap["totals"]["bytes"] == len("hello") + len("world") + len("hello v2")
    assert all(a["project_name"] == "demo" for a in env.uploads())


def test_ignore_global_and_project_rules_do_not_trigger_sync(env: Env):
    p = env.project(ignore_rules="cache/\n!keep.log\nprivate/\n", global_ignore="*.log\n*.tmp\n")
    env.start(p)
    env.write("normal.txt", "normal")
    env.write("sub/also.txt", "also")
    env.write("keep.log", "keep")
    env.write("drop.log", "ignored")
    env.write("sub/drop2.log", "ignored")
    env.write("x.tmp", "ignored")
    env.write("cache/c.txt", "ignored")
    env.write("sub/cache/s.txt", "ignored")
    env.write("private/secret.txt", "ignored")
    normal = env.remote("/target", "normal.txt")
    also = env.remote("/target", "sub/also.txt")
    keep = env.remote("/target", "keep.log")
    assert wait_for(lambda: normal.exists() and also.exists() and keep.exists())
    time.sleep(0.7)  # 给可能被错误上传的忽略文件留出时间
    uploaded_rels = {a["rel_path"] for a in env.uploads()}
    assert uploaded_rels == {"normal.txt", "sub/also.txt", "keep.log"}
    for rel in ("drop.log", "sub/drop2.log", "x.tmp", "cache/c.txt", "sub/cache/s.txt", "private/secret.txt"):
        assert not env.remote("/target", rel).exists(), rel
    snap = env.engine.snapshot()
    info = snap["projects"][p.id]
    assert info["ignored"] >= 6
    assert info["status"] == STATUS_LISTENING
    assert not snap["projects"][p.id]["failed"]


def test_rapid_writes_are_debounced_and_identical_events_deduplicated(env: Env):
    env.settings.debounce_ms = 350
    p = env.start(env.project())
    target = env.remote("/target", "burst.txt")
    # 200ms 内连续写入 12 次，应合并为一次上传
    for i in range(12):
        env.write("burst.txt", f"chunk-{i}")
        time.sleep(0.016)
    assert wait_for(lambda: target.exists() and target.read_text(encoding="utf-8") == "chunk-11"), target.read_text()
    time.sleep(0.9)
    assert len(env.uploads("burst.txt")) == 1
    assert len([a for a in env.uploads() if a["rel_path"] == "burst.txt"]) == 1

    # 写入等长内容后立刻恢复原 mtime：变化事件会触发，但 (size, mtime_ns) 指纹与上次上传一致，应被去重跳过
    path = env.local / "burst.txt"
    st = os.stat(path)
    path.write_bytes(b"CHUNK-11")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert wait_for(lambda: env.engine.snapshot()["projects"][p.id]["duplicates"] >= 1, timeout=3.0)
    time.sleep(0.5)
    assert len(env.uploads("burst.txt")) == 1
    assert target.read_text(encoding="utf-8") == "chunk-11"


def test_stop_restart_disable_enable(env: Env):
    p = env.start(env.project(global_ignore="*.log\n"))
    env.write("one.txt", "1")
    one = env.remote("/target", "one.txt")
    assert wait_for(one.exists)

    # 停止监听后不再捕获变化
    assert env.engine.stop() is True
    assert env.engine.snapshot()["running"] is False
    env.write("stopped.txt", "while stopped")
    time.sleep(0.7)
    assert not env.remote("/target", "stopped.txt").exists()

    # 重启后恢复捕获，但不会全量扫描停止期间的文件
    env.engine.restart()
    wait_listening(env.engine, p.id)
    assert env.engine.snapshot()["running"] is True
    env.write("after_restart.txt", "fresh")
    assert wait_for(env.remote("/target", "after_restart.txt").exists)
    time.sleep(0.4)
    assert not env.remote("/target", "stopped.txt").exists()

    # 禁用项目：运行时被停止，不再同步
    disabled = replace(p, enabled=False)
    env.configure(disabled)
    assert wait_for(lambda: env.engine.snapshot()["totals"]["active_runtimes"] == 0)
    env.write("disabled.txt", "no sync")
    time.sleep(0.7)
    assert not env.remote("/target", "disabled.txt").exists()
    assert "projects" not in env.engine.snapshot() or disabled.id not in env.engine.snapshot()["projects"]

    # 重新启用：只同步启用后的新变化
    env.configure(replace(disabled, enabled=True))
    wait_listening(env.engine, p.id)
    env.write("enabled_again.txt", "yes")
    assert wait_for(env.remote("/target", "enabled_again.txt").exists)
    time.sleep(0.4)
    assert not env.remote("/target", "disabled.txt").exists()


def test_sync_deletes_optional(env: Env):
    # 默认关闭：本地删除不影响远端
    p = env.start(env.project(sync_deletes=False))
    env.write("keep_remote.txt", "x")
    target = env.remote("/target", "keep_remote.txt")
    assert wait_for(target.exists)
    (env.local / "keep_remote.txt").unlink()
    time.sleep(0.8)
    assert target.exists()
    assert not [a for a in env.activities if a["action"] == "delete"]
    env.engine.stop()

    # 开启后：本地删除会同步删除远端文件
    p2 = env.start(env.project(name="mirror", remote_path="/mirror", sync_deletes=True))
    env.write("gone.txt", "bye")
    target2 = env.remote("/mirror", "gone.txt")
    assert wait_for(target2.exists)
    (env.local / "gone.txt").unlink()
    assert wait_for(lambda: not target2.exists())
    assert wait_for(lambda: any(a["action"] == "delete" and a["level"] == "success" for a in env.activities))
    info = env.engine.snapshot()["projects"][p2.id]
    assert info["deleted"] == 1


def test_directory_move_registers_new_subtree_and_removes_old_with_mirror(env: Env):
    p = env.start(env.project(sync_deletes=True))
    env.write("old/a.txt", "A")
    env.write("old/sub/b.txt", "B")
    env.write("old/ignored.log", "ignored")
    old_a = env.remote("/target", "old/a.txt")
    old_b = env.remote("/target", "old/sub/b.txt")
    assert wait_for(lambda: old_a.exists() and old_b.exists())
    # .log 未被忽略规则命中（未配置），先删除远端与本地日志避免干扰
    assert wait_for(env.remote("/target", "old/ignored.log").exists)

    new_dir = env.local / "new"
    os.rename(env.local / "old", new_dir)
    new_a = env.remote("/target", "new/a.txt")
    new_b = env.remote("/target", "new/sub/b.txt")
    old_log = env.remote("/target", "old/ignored.log")
    assert wait_for(lambda: new_a.exists() and new_b.exists(), timeout=6.0)
    assert new_a.read_text(encoding="utf-8") == "A"
    assert new_b.read_text(encoding="utf-8") == "B"
    assert wait_for(lambda: not old_a.exists() and not old_b.exists() and not old_log.exists(), timeout=6.0)
    assert env.remote("/target", "new/ignored.log").exists()


def test_hot_config_update_restarts_only_affected_runtime(env: Env):
    p = env.start(env.project(remote_path="/v1"))
    env.write("first.txt", "v1")
    assert wait_for(env.remote("/v1", "first.txt").exists)
    # 修改远端路径与忽略规则并热更新
    p2 = replace(p, remote_path="/v2", ignore_rules="*.log\n")
    env.configure(p2)
    wait_listening(env.engine, p.id)
    env.write("second.txt", "v2")
    env.write("skip.log", "ignored now")
    assert wait_for(env.remote("/v2", "second.txt").exists)
    time.sleep(0.6)
    assert not env.remote("/v2", "skip.log").exists()
    assert not env.remote("/v1", "second.txt").exists()
    snap = env.engine.snapshot()
    assert snap["totals"]["session_uploads"] == 2  # 会话统计跨热更新保留


def test_server_outage_auto_retry_and_recovery(tmp_path, sftp_server):
    port = sftp_server.port
    root = sftp_server.root
    env = Env(tmp_path, sftp_server)
    # 先停掉服务器，模拟断网 / 服务不可达
    sftp_server.stop()
    try:
        p = env.start(env.project())
        env.write("retry.txt", "will recover")
        assert wait_for(lambda: any(a["level"] in ("warning", "error") and a["action"] == "upload" for a in env.activities), timeout=6.0)
        snap = env.engine.snapshot()
        info = snap["projects"][p.id]
        assert info["failed"] >= 1
        assert info["status"] in ("waiting", "syncing")
        assert not env.remote("/target", "retry.txt").exists()

        # 在同一端口重启服务器，引擎应自动退避重试并补传成功
        revived = LocalSFTPServer(root, username=sftp_server.username, password=sftp_server.password, port=port).start()
        try:
            target = env.remote("/target", "retry.txt")
            assert wait_for(lambda: target.exists() and target.read_text(encoding="utf-8") == "will recover", timeout=12.0)
            assert wait_for(lambda: env.engine.snapshot()["projects"][p.id]["failed"] == 0, timeout=4.0)
            assert any("重试成功" in a["message"] for a in env.activities if a["action"] == "upload" and a["level"] == "success")
            wait_listening(env.engine, p.id)
        finally:
            env.engine.stop()
            revived.stop()
    finally:
        # fixture 稍后会再次 stop，保持幂等
        pass


def test_missing_local_path_recovers_automatically(tmp_path, sftp_server):
    env = Env(tmp_path, sftp_server)
    local = tmp_path / "vanish"
    shutil.copytree(env.local, local)
    p = replace(env.project(), local_path=str(local))
    shutil.rmtree(local)
    env.configure(p)
    env.engine.start()
    assert wait_for(lambda: env.engine.snapshot()["projects"].get(p.id, {}).get("status") == STATUS_MISSING, 4.0)
    assert any(a["level"] == "warning" and "不存在" in a["message"] for a in env.activities)
    # 路径恢复后自动重新开始监听
    local.mkdir()
    assert wait_for(lambda: env.engine.snapshot()["projects"].get(p.id, {}).get("status") == STATUS_LISTENING, 5.0)
    (local / "recovered.txt").write_text("back", encoding="utf-8")
    assert wait_for(env.remote("/target", "recovered.txt").exists, 5.0)


def test_no_initial_full_scan_and_large_batch_with_ignored_tree(env: Env):
    # 启动前已存在的文件不会触发全量扫描上传
    env.write("preexisting.txt", "old")
    p = env.start(env.project(ignore_rules="node_modules/\n"))
    # 启动后创建 35 个业务文件 + 120 个被忽略的依赖文件
    for i in range(35):
        env.write(f"batch/dir{i % 5}/file_{i}.txt", f"file-{i}")
    for i in range(120):
        env.write(f"node_modules/pkg{i % 4}/dep_{i}.js", "ignored-" + "x" * 50)
    remote_dir = env.remote_root / "target" / "batch"
    assert wait_for(
        lambda: sum(1 for _ in remote_dir.rglob("file_*.txt")) == 35 if remote_dir.exists() else False,
        timeout=20.0,
    )
    time.sleep(0.6)
    assert not env.remote("/target", "preexisting.txt").exists()
    remote_files = [x for x in (env.remote_root / "target").rglob("*") if x.is_file()]
    assert len(remote_files) == 35
    assert not (env.remote_root / "target" / "node_modules").exists()
    snap = env.engine.snapshot()
    info = snap["projects"][p.id]
    assert info["uploaded"] == 35
    assert info["ignored"] >= 120
    assert info["queued"] == 0
    assert human_size(1536) == "1.5 KB"


def test_sync_records_not_written_to_file_log(env: Env):
    """同步记录（上传、删除、失败重试）只进入 SQLite 活动流，不再写入文件日志；文件日志仅保留系统操作日志。"""
    import logging

    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("flowsync.core.engine")
    handler = _Capture()
    handler.setLevel(logging.INFO)
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        p = env.start(env.project(sync_deletes=True))
        env.write("logged.txt", "hello")
        target = env.remote("/target", "logged.txt")
        assert wait_for(target.exists)
        # 删除同步同样只记录为同步记录
        (env.local / "logged.txt").unlink()
        assert wait_for(lambda: not target.exists())
        time.sleep(0.2)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)

    actions = [(a["action"], a["rel_path"], a["level"]) for a in env.activities]
    assert ("upload", "logged.txt", "success") in actions
    assert ("delete", "logged.txt", "success") in actions
    # 系统操作日志保留（监听启动、目录监听开始）
    assert any("开始监听目录" in r for r in records)
    # 逐文件同步记录没有写入文件日志
    assert not any("logged.txt" in r for r in records)
    assert not any(" -> " in r or "已上传" in r or "已删除远端文件" in r for r in records)
    assert env.engine.snapshot()["projects"][p.id]["uploaded"] == 1


def test_delete_of_never_uploaded_temp_file_is_not_recorded(env: Env):
    """编辑器临时/备份文件（如 xxx.php~）创建后立即删除：远端本就不存在，不应产生“已跳过删除”记录。"""
    p = env.start(env.project(sync_deletes=True))
    tmp = env.local / "ShelfClass.php~"
    tmp.write_text("backup", encoding="utf-8")
    # 在防抖窗口内立刻删除，上传任务被删除事件替代，远端从未收到该文件
    tmp.unlink()
    real = env.local / "ShelfClass.php"
    real.write_text("<?php echo 1;", encoding="utf-8")
    target = env.remote("/target", "ShelfClass.php")
    assert wait_for(target.exists)
    assert wait_for(lambda: env.engine.snapshot()["projects"][p.id]["queued"] == 0)
    time.sleep(0.6)

    deletes = [a for a in env.activities if a["action"] == "delete"]
    assert deletes == []
    assert env.engine.snapshot()["projects"][p.id]["deleted"] == 0
    # 正常文件的上传记录仍然保留
    uploads = [a for a in env.activities if a["action"] == "upload" and a["level"] == "success"]
    assert any(a["rel_path"] == "ShelfClass.php" for a in uploads)
