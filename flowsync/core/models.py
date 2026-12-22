"""核心数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from uuid import uuid4


def new_id() -> str:
    return uuid4().hex[:12]


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


DEFAULT_GLOBAL_IGNORE = """# 全局忽略规则（语法同 .gitignore）
# 以 # 开头为注释，! 开头表示取消忽略，/ 结尾只匹配文件夹

# 系统与临时文件
Thumbs.db
desktop.ini
.DS_Store
*.tmp
*.temp
*.swp
*~
~$*

# 常用依赖与版本控制目录（按需取消注释）
# .git/
# node_modules/
# __pycache__/
"""


@dataclass
class ServerConfig:
    id: str = field(default_factory=new_id)
    name: str = ""
    host: str = ""
    port: int = 22
    username: str = ""
    password: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ServerConfig":
        try:
            port = int(data.get("port", 22))
        except (TypeError, ValueError):
            port = 22
        return cls(
            id=str(data.get("id") or new_id()),
            name=str(data.get("name", "")),
            host=str(data.get("host", "")),
            port=port,
            username=str(data.get("username", "")),
            password=str(data.get("password", "")),
        )


@dataclass
class ProjectConfig:
    id: str = field(default_factory=new_id)
    name: str = ""
    local_path: str = ""
    server_id: str = ""
    remote_path: str = ""
    ignore_rules: str = ""
    enabled: bool = True
    sync_deletes: bool = False
    created_at: str = field(default_factory=now_text)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ProjectConfig":
        return cls(
            id=str(data.get("id") or new_id()),
            name=str(data.get("name", "")),
            local_path=str(data.get("local_path", "")),
            server_id=str(data.get("server_id", "")),
            remote_path=str(data.get("remote_path", "")),
            ignore_rules=str(data.get("ignore_rules", "")),
            enabled=bool(data.get("enabled", True)),
            sync_deletes=bool(data.get("sync_deletes", False)),
            created_at=str(data.get("created_at") or now_text()),
        )


@dataclass
class AppSettings:
    global_ignore: str = DEFAULT_GLOBAL_IGNORE
    autostart: bool = False
    engine_running: bool = False
    debounce_ms: int = 800

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AppSettings":
        try:
            debounce = int(data.get("debounce_ms", 800))
        except (TypeError, ValueError):
            debounce = 800
        debounce = max(200, min(5000, debounce))
        global_ignore = data.get("global_ignore", DEFAULT_GLOBAL_IGNORE)
        if not isinstance(global_ignore, str):
            global_ignore = DEFAULT_GLOBAL_IGNORE
        return cls(
            global_ignore=global_ignore,
            autostart=bool(data.get("autostart", False)),
            engine_running=bool(data.get("engine_running", False)),
            debounce_ms=debounce,
        )


@dataclass
class TestResult:
    ok: bool
    message: str
    latency_ms: int = 0
    home: str = ""
    banner: str = ""


@dataclass
class RemoteEntry:
    name: str
    path: str
    is_dir: bool
    size: int = 0


@dataclass
class RemoteListing:
    path: str
    parent: str
    home: str
    entries: list[RemoteEntry] = field(default_factory=list)
    truncated: bool = False
