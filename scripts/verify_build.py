"""打包产物验收脚本：用真实本地 SFTP 服务 + 独立数据目录驱动 dist/FlowSync.exe 完成一次真实上传。

用法：py -3.12 scripts/verify_build.py
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EXE = ROOT / "dist" / "FlowSync.exe"
SANDBOX = ROOT / ".smoke_exe"


def _clean(path: Path) -> None:
    if not path.exists():
        return
    for cur, dirs, files in os.walk(path, topdown=False):
        for name in files:
            try:
                os.unlink(os.path.join(cur, name))
            except OSError:
                pass
        for name in dirs:
            try:
                os.rmdir(os.path.join(cur, name))
            except OSError:
                pass
    try:
        os.rmdir(path)
    except OSError:
        pass


def main() -> int:
    if not EXE.exists():
        print("未找到打包产物：", EXE)
        return 2
    _clean(SANDBOX)
    data_dir = SANDBOX / "data"
    data_dir.mkdir(parents=True)
    os.environ["FLOWSYNC_DATA_DIR"] = str(data_dir)

    from tests.sftp_test_server import LocalSFTPServer
    from flowsync.core.config_store import ConfigStore
    from flowsync.core.models import ProjectConfig, ServerConfig

    remote_root = SANDBOX / "remote"
    (remote_root / "drop").mkdir(parents=True)
    server = LocalSFTPServer(str(remote_root), "deploy", "flowsync-demo").start()

    local_root = SANDBOX / "local"
    local_root.mkdir()
    store = ConfigStore()
    srv = store.upsert_server(
        ServerConfig(name="本地验收", host="127.0.0.1", port=server.port, username="deploy", password="flowsync-demo")
    )
    store.upsert_project(
        ProjectConfig(
            name="验收项目",
            local_path=str(local_root),
            server_id=srv.id,
            remote_path="/drop",
            ignore_rules="*.tmp\n",
            enabled=True,
        )
    )
    store.update_settings(engine_running=True, autostart=False, debounce_ms=300)

    env = dict(os.environ)
    env["FLOWSYNC_DATA_DIR"] = str(data_dir)
    env.pop("PYTHONPATH", None)
    proc = subprocess.Popen([str(EXE), "--minimized", "--smoke-exit-ms", "12000"], env=env)
    ok = False
    log_file = data_dir / "logs" / "flowsync.log"
    # 单文件程序解包需要 1~3 秒，等日志出现“开始监听目录”后再制造文件变化
    ready_deadline = time.time() + 12
    while time.time() < ready_deadline:
        if log_file.exists() and "开始监听目录" in log_file.read_text(encoding="utf-8", errors="replace"):
            break
        if proc.poll() is not None:
            break
        time.sleep(0.15)
    time.sleep(0.3)
    (local_root / "temp.tmp").write_text("ignored", encoding="utf-8")
    (local_root / "hello.txt").write_text("hello flowsync", encoding="utf-8")
    target = remote_root / "drop" / "hello.txt"
    deadline = time.time() + 12
    try:
        while time.time() < deadline:
            if target.exists() and target.read_text(encoding="utf-8").strip() == "hello flowsync":
                ok = True
                break
            if proc.poll() is not None and not ok:
                break
            time.sleep(0.2)
        time.sleep(0.6)
        ignored_leaked = (remote_root / "drop" / "temp.tmp").exists()
        proc.wait(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
        server.stop()

    # 同步记录应写入 SQLite，而不再写入文件日志
    db_file = data_dir / "flowsync.db"
    db_records = 0
    upload_records = 0
    if db_file.exists():
        conn = sqlite3.connect(str(db_file))
        try:
            db_records = int(conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0])
            upload_records = int(
                conn.execute(
                    "SELECT COUNT(*) FROM activities WHERE rel_path = ? AND action = 'upload' AND level = 'success'",
                    ("hello.txt",),
                ).fetchone()[0]
            )
        finally:
            conn.close()
    log_text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
    log_has_upload_record = "hello.txt" in log_text

    print("exe exit code:", proc.returncode)
    print("remote hello.txt synced:", ok)
    print("ignored *.tmp leaked:", ignored_leaked)
    print("sqlite db exists:", db_file.exists(), "| records:", db_records, "| hello.txt upload records:", upload_records)
    print("file log contains per-file sync record:", log_has_upload_record)
    if log_text:
        lines = log_text.splitlines()
        print("--- log tail ---")
        print("\n".join(lines[-8:]))
    success = ok and not ignored_leaked and proc.returncode == 0 and upload_records >= 1 and not log_has_upload_record
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
