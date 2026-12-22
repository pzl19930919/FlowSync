"""应用控制器：连接配置存储、同步引擎与界面。"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..core.config_store import ConfigError, ConfigStore
from ..core.engine import (
    STATUS_DISABLED,
    STATUS_ERROR,
    STATUS_LISTENING,
    STATUS_MISSING,
    STATUS_STOPPED,
    STATUS_SYNCING,
    STATUS_WAITING,
    SyncEngine,
)
from ..core.models import ProjectConfig

STATUS_META: dict[str, tuple[str, str]] = {
    STATUS_LISTENING: ("监听中", "success"),
    STATUS_SYNCING: ("同步中", "info"),
    STATUS_WAITING: ("等待重试", "warning"),
    STATUS_MISSING: ("路径缺失", "danger"),
    STATUS_ERROR: ("监听异常", "danger"),
    STATUS_DISABLED: ("已禁用", "neutral"),
    STATUS_STOPPED: ("未启动", "neutral"),
}


def describe_project_state(project: ProjectConfig, running: bool, snapshot: dict) -> tuple[str, str, str, str]:
    """返回 (status, 中文标签, 徽标色调, 说明)。"""
    if not project.enabled:
        return STATUS_DISABLED, "已禁用", "neutral", "项目已关闭，不参与同步"
    if not running:
        return STATUS_STOPPED, "未启动", "neutral", "监听未启动"
    info = snapshot.get("projects", {}).get(project.id)
    if not info:
        return STATUS_STOPPED, "启动中", "neutral", "正在启动监听…"
    status = info.get("status", STATUS_STOPPED)
    label, tone = STATUS_META.get(status, ("未知", "neutral"))
    return status, label, tone, info.get("message", "")


class EngineBridge(QObject):
    activity = Signal(dict)


class AppController(QObject):
    activity_received = Signal(dict)
    activities_cleared = Signal()
    config_changed = Signal()
    engine_changed = Signal(bool)

    def __init__(self, store: ConfigStore, parent: QObject | None = None):
        super().__init__(parent)
        self.store = store
        self.bridge = EngineBridge(self)
        self.engine = SyncEngine(activity_cb=self.bridge.activity.emit)
        self.bridge.activity.connect(self._on_activity)
        self.activities: list[dict] = []
        self.main_window = None
        self._apply_engine_config()

    # ------------------------------------------------------------------ config sync
    def _apply_engine_config(self) -> None:
        self.engine.configure(*self.store.snapshot())

    def notify_config_changed(self) -> None:
        self._apply_engine_config()
        self.config_changed.emit()

    def clear_activities(self) -> None:
        self.activities.clear()
        self.activities_cleared.emit()

    def _on_activity(self, activity: dict) -> None:
        self.activities.append(activity)
        if len(self.activities) > 600:
            self.activities = self.activities[-500:]
        self.activity_received.emit(activity)

    # ------------------------------------------------------------------ engine lifecycle
    def start_engine(self) -> bool:
        self._apply_engine_config()
        started = self.engine.start()
        self.store.set_runtime_flag(True)
        self.engine_changed.emit(True)
        return started

    def stop_engine(self) -> bool:
        stopped = self.engine.stop()
        self.store.set_runtime_flag(False)
        self.engine_changed.emit(False)
        return stopped

    def restart_engine(self) -> None:
        self._apply_engine_config()
        self.engine.restart()
        self.store.set_runtime_flag(True)
        self.engine_changed.emit(True)

    # ------------------------------------------------------------------ project bulk actions
    def enable_all_projects(self) -> tuple[bool, str]:
        if not self.store.projects:
            return False, "还没有项目，请先新建项目"
        self.store.set_all_projects_enabled(True)
        was_running = self.engine.is_running
        self._apply_engine_config()
        if not was_running:
            self.engine.start()
            self.store.set_runtime_flag(True)
            self.engine_changed.emit(True)
            return True, "已开启所有项目，并启动监听"
        self.config_changed.emit()
        return True, "已开启所有项目"

    def disable_all_projects(self) -> tuple[bool, str]:
        if not self.store.projects:
            return False, "还没有项目"
        self.store.set_all_projects_enabled(False)
        self._apply_engine_config()
        self.config_changed.emit()
        return True, "已关闭所有项目，均不参与同步"

    def set_project_enabled(self, project_id: str, enabled: bool) -> None:
        self.store.set_project_enabled(project_id, enabled)
        self._apply_engine_config()
        self.config_changed.emit()

    # ------------------------------------------------------------------ settings
    def save_settings(self, **kwargs) -> None:
        self.store.update_settings(**kwargs)
        self._apply_engine_config()
        if "global_ignore" in kwargs or "debounce_ms" in kwargs:
            self.config_changed.emit()

    # ------------------------------------------------------------------ misc
    def show_window(self) -> None:
        if self.main_window is not None:
            self.main_window.show_window()

    def quit(self) -> None:
        try:
            self.engine.stop()
        finally:
            if self.main_window is not None:
                self.main_window.really_quit = True
            from PySide6.QtWidgets import QApplication

            QApplication.quit()


__all__ = [
    "AppController",
    "ConfigError",
    "STATUS_META",
    "describe_project_state",
]
