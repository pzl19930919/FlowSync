"""配置持久化：服务器、项目与全局设置。"""

from __future__ import annotations

import copy
import json
import logging
import os
import time
from pathlib import Path

from ..paths import config_path
from .ignore_rules import validate_rules
from .models import AppSettings, ProjectConfig, ServerConfig
from .security import protect_password, unprotect_password

log = logging.getLogger(__name__)


class ConfigError(ValueError):
    """用户可读的配置校验错误。"""


def _valid_port(port: int) -> bool:
    return isinstance(port, int) and 1 <= port <= 65535


class ConfigStore:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else config_path()
        self.servers: list[ServerConfig] = []
        self.projects: list[ProjectConfig] = []
        self.settings = AppSettings()
        self.load_error = ""
        self.load()

    # ------------------------------------------------------------------ load/save
    def load(self) -> None:
        self.servers, self.projects, self.settings = [], [], AppSettings()
        self.load_error = ""
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("配置文件根节点不是对象")
            for item in raw.get("servers", []) or []:
                if not isinstance(item, dict):
                    continue
                data = dict(item)
                password = unprotect_password(str(data.pop("password_enc", data.pop("password", "")) or ""))
                server = ServerConfig.from_dict(data)
                server.password = password
                self.servers.append(server)
            for item in raw.get("projects", []) or []:
                if isinstance(item, dict):
                    self.projects.append(ProjectConfig.from_dict(item))
            settings_data = raw.get("settings", {}) or {}
            if isinstance(settings_data, dict):
                self.settings = AppSettings.from_dict(settings_data)
        except Exception as exc:
            self.load_error = str(exc)
            log.warning("配置文件读取失败，将使用默认配置：%s", exc)
            try:
                backup = self.path.with_name(
                    f"{self.path.name}.corrupt-{time.strftime('%Y%m%d%H%M%S')}"
                )
                self.path.replace(backup)
            except OSError:
                pass
            self.servers, self.projects, self.settings = [], [], AppSettings()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "servers": [
                {
                    "id": s.id,
                    "name": s.name,
                    "host": s.host,
                    "port": s.port,
                    "username": s.username,
                    "password_enc": protect_password(s.password),
                }
                for s in self.servers
            ],
            "projects": [p.to_dict() for p in self.projects],
            "settings": self.settings.to_dict(),
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(text, encoding="utf-8")
        last_exc: Exception | None = None
        for _ in range(5):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError as exc:  # 杀毒软件/索引器短暂占用
                last_exc = exc
                time.sleep(0.06)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise ConfigError(f"无法写入配置文件：{last_exc}")

    # ------------------------------------------------------------------ lookup
    def server_by_id(self, server_id: str) -> ServerConfig | None:
        return next((s for s in self.servers if s.id == server_id), None)

    def project_by_id(self, project_id: str) -> ProjectConfig | None:
        return next((p for p in self.projects if p.id == project_id), None)

    def projects_using_server(self, server_id: str) -> list[ProjectConfig]:
        return [p for p in self.projects if p.server_id == server_id]

    def snapshot(self) -> tuple[list[ProjectConfig], list[ServerConfig], AppSettings]:
        """返回可安全交给后台线程使用的深拷贝快照。"""
        return copy.deepcopy(self.projects), copy.deepcopy(self.servers), copy.deepcopy(self.settings)

    # ------------------------------------------------------------------ validation
    def _validate_server(self, server: ServerConfig, ignore_id: str | None = None) -> None:
        server.name = (server.name or "").strip()
        server.host = (server.host or "").strip()
        server.username = (server.username or "").strip()
        server.password = server.password or ""
        if not server.name:
            raise ConfigError("请填写服务器名称")
        if len(server.name) > 40:
            raise ConfigError("服务器名称不能超过 40 个字符")
        if any(s.id != ignore_id and s.name.casefold() == server.name.casefold() for s in self.servers):
            raise ConfigError("已存在同名服务器，请更换名称")
        if not server.host:
            raise ConfigError("请填写服务器地址")
        if " " in server.host or "/" in server.host:
            raise ConfigError("服务器地址格式不正确")
        if not _valid_port(server.port):
            raise ConfigError("端口必须在 1–65535 之间")
        if not server.username:
            raise ConfigError("请填写用户名")
        if not server.password:
            raise ConfigError("请填写密码")

    def validate_project(self, project: ProjectConfig, ignore_id: str | None = None) -> None:
        project.name = (project.name or "").strip()
        project.local_path = os.path.normpath((project.local_path or "").strip())
        project.remote_path = (project.remote_path or "").strip()
        if not project.name:
            raise ConfigError("请填写项目名称")
        if len(project.name) > 50:
            raise ConfigError("项目名称不能超过 50 个字符")
        if any(p.id != ignore_id and p.name.casefold() == project.name.casefold() for p in self.projects):
            raise ConfigError("已存在同名项目，请更换名称")
        if not project.local_path or project.local_path == ".":
            raise ConfigError("请选择本地路径")
        if not os.path.isdir(project.local_path):
            raise ConfigError("本地路径不存在或不是文件夹")
        if not self.server_by_id(project.server_id):
            raise ConfigError("请选择目标服务器")
        if not project.remote_path:
            raise ConfigError("请选择或填写服务器路径")
        if not project.remote_path.startswith("/"):
            raise ConfigError("服务器路径需以 / 开头（可在目录列表中选择）")
        err = validate_rules(project.ignore_rules or "")
        if err:
            raise ConfigError(f"项目忽略规则格式有误：{err}")

    def validate_global_rules(self, text: str) -> None:
        err = validate_rules(text or "")
        if err:
            raise ConfigError(f"全局忽略规则格式有误：{err}")

    # ------------------------------------------------------------------ servers
    def upsert_server(self, server: ServerConfig) -> ServerConfig:
        existing = self.server_by_id(server.id)
        candidate = copy.deepcopy(server)
        self._validate_server(candidate, ignore_id=candidate.id if existing else None)
        backup = copy.deepcopy(self.servers)
        if existing:
            idx = self.servers.index(existing)
            self.servers[idx] = candidate
        else:
            self.servers.append(candidate)
        try:
            self.save()
        except Exception:
            self.servers = backup
            raise
        return candidate

    def delete_server(self, server_id: str) -> None:
        used = self.projects_using_server(server_id)
        if used:
            names = "、".join(p.name for p in used[:3])
            raise ConfigError(f"该服务器正被 {len(used)} 个项目使用（{names}），请先调整这些项目")
        backup = copy.deepcopy(self.servers)
        self.servers = [s for s in self.servers if s.id != server_id]
        try:
            self.save()
        except Exception:
            self.servers = backup
            raise

    # ------------------------------------------------------------------ projects
    def upsert_project(self, project: ProjectConfig) -> ProjectConfig:
        existing = self.project_by_id(project.id)
        candidate = copy.deepcopy(project)
        self.validate_project(candidate, ignore_id=candidate.id if existing else None)
        backup = copy.deepcopy(self.projects)
        if existing:
            idx = self.projects.index(existing)
            self.projects[idx] = candidate
        else:
            self.projects.append(candidate)
        try:
            self.save()
        except Exception:
            self.projects = backup
            raise
        return candidate

    def delete_project(self, project_id: str) -> None:
        backup = copy.deepcopy(self.projects)
        self.projects = [p for p in self.projects if p.id != project_id]
        try:
            self.save()
        except Exception:
            self.projects = backup
            raise

    def set_project_enabled(self, project_id: str, enabled: bool) -> None:
        project = self.project_by_id(project_id)
        if not project or project.enabled == enabled:
            return
        backup = copy.deepcopy(self.projects)
        project.enabled = bool(enabled)
        try:
            self.save()
        except Exception:
            self.projects = backup
            raise

    def set_projects_enabled(self, project_ids, enabled: bool) -> int:
        """批量设置指定项目的启用状态，返回发生变更的项目数量（仅写入一次配置）。"""
        wanted = {pid for pid in project_ids}
        changed = 0
        backup = copy.deepcopy(self.projects)
        for project in self.projects:
            if project.id in wanted and project.enabled != enabled:
                project.enabled = bool(enabled)
                changed += 1
        if changed:
            try:
                self.save()
            except Exception:
                self.projects = backup
                raise
        return changed

    def set_all_projects_enabled(self, enabled: bool) -> int:
        """设置全部项目的启用状态，返回发生变更的项目数量。"""
        changed = 0
        backup = copy.deepcopy(self.projects)
        for project in self.projects:
            if project.enabled != enabled:
                project.enabled = enabled
                changed += 1
        if changed:
            try:
                self.save()
            except Exception:
                self.projects = backup
                raise
        return changed

    # ------------------------------------------------------------------ settings
    def update_settings(self, **kwargs) -> AppSettings:
        backup = copy.deepcopy(self.settings)
        for key, value in kwargs.items():
            if not hasattr(self.settings, key):
                raise ConfigError(f"未知设置项：{key}")
            if key == "global_ignore":
                self.validate_global_rules(str(value))
            if key == "debounce_ms":
                try:
                    value = max(200, min(5000, int(value)))
                except (TypeError, ValueError) as exc:
                    raise ConfigError("防抖延迟必须是数字") from exc
            setattr(self.settings, key, value)
        try:
            self.save()
        except Exception:
            self.settings = backup
            raise
        return self.settings

    def set_runtime_flag(self, running: bool) -> None:
        """记录期望的监听状态（不抛出错误，失败仅写日志）。"""
        if self.settings.engine_running == running:
            return
        self.settings.engine_running = running
        try:
            self.save()
        except Exception as exc:  # 运行时标记失败不影响同步本身
            log.warning("保存监听状态失败：%s", exc)
