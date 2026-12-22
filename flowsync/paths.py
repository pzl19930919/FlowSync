"""路径与运行环境辅助函数。"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """源码运行时的项目根目录；打包后为 PyInstaller 解包目录。"""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    return app_root().joinpath("assets", *parts)


def data_dir() -> Path:
    """配置与日志目录，默认 %APPDATA%\\FlowSync，可用环境变量覆盖（便于测试）。"""
    override = os.environ.get("FLOWSYNC_DATA_DIR")
    if override:
        base = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) / "FlowSync" if appdata else Path.home() / ".flowsync"
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_path() -> Path:
    return data_dir() / "config.json"


def activity_db_path() -> Path:
    """同步记录数据库（SQLite）。"""
    return data_dir() / "flowsync.db"


def log_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
