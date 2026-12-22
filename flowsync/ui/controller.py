"""应用控制器：连接配置存储、同步记录库、同步引擎与界面。"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal

from ..core.activity_store import ActivityStore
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

log = logging.getLogger(__name__)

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

    def __init__(
        self,
        store: ConfigStore,
        activity_store: ActivityStore | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.store = store
        self.bridge = EngineBridge(self)
        self.engine = SyncEngine(activity_cb=self.bridge.activity.emit)
        self.bridge.activity.connect(self._on_activity)
        # 全部同步记录保存在 SQLite；activities 仅保留最近若干条供首页动态即时渲染
        self.activity_store: ActivityStore | None = activity_store
        if self.activity_store is None:
            try:
                self.activity_store = ActivityStore()
            except Exception as exc:  # 数据库不可用时仍保证同步主流程正常
                log.warning("同步记录数据库初始化失败，本次运行仅在内存中保留最近记录：%s", exc)
                self.activity_store = None
        self.activities: list[dict] = []
        if self.activity_store is not None:
            try:
                self.activities = self.activity_store.recent(500)
            except Exception:
                log.warning("读取历史同步记录失败", exc_info=True)
        self.main_window = None
        self._apply_engine_config()

    # ------------------------------------------------------------------ config sync
    def _apply_engine_config(self) -> None:
        self.engine.configure(*self.store.snapshot())

    def notify_config_changed(self) -> None:
        self._apply_engine_config()
        self.config_changed.emit()

    def clear_activities(self) -> int:
        """清空 SQLite 中的全部同步记录与内存缓存，返回删除的条数。"""
        removed = 0
        if self.activity_store is not None:
            try:
                removed = self.activity_store.clear()
            except Exception:
                log.warning("清空同步记录数据库失败", exc_info=True)
        self.activities.clear()
        self.activities_cleared.emit()
        return removed

    def recent_activities(self, limit: int = 14) -> list[dict]:
        """最近 ``limit`` 条同步记录（旧 → 新）。"""
        if limit <= 0:
            return []
        return self.activities[-limit:]

    def _on_activity(self, activity: dict) -> None:
        if self.activity_store is not None:
            try:
                self.activity_store.add(activity)
            except Exception:
                log.warning("写入同步记录数据库失败", exc_info=True)
        self.activities.append(activity)
        if len(self.activities) > 600:
            self.activities = self.activities[-500:]
        self.activity_received.emit(activity)

    def close(self) -> None:
        """关闭同步记录数据库（退出程序时调用）。"""
        store, self.activity_store = self.activity_store, None
        if store is not None:
            try:
                store.close()
            except Exception:
                pass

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
    def _existing_ids(self, project_ids) -> list[str]:
        ids: list[str] = []
        for pid in project_ids or []:
            if pid not in ids and self.store.project_by_id(pid) is not None:
                ids.append(pid)
        return ids

    def start_projects(self, project_ids) -> tuple[bool, str]:
        """批量启动：仅启用勾选的项目；监听总开关未运行时同时开启监听。"""
        ids = self._existing_ids(project_ids)
        if not ids:
            return False, "请先勾选要启动的项目"
        changed = self.store.set_projects_enabled(ids, True)
        was_running = self.engine.is_running
        self._apply_engine_config()
        if not was_running:
            self.engine.start()
            self.store.set_runtime_flag(True)
            self.engine_changed.emit(True)
            self.config_changed.emit()
            return True, f"已启动 {len(ids)} 个项目，并开启监听"
        self.config_changed.emit()
        if changed:
            return True, f"已启动 {changed} 个项目"
        return True, f"所选 {len(ids)} 个项目均已处于启动状态"

    def stop_projects(self, project_ids) -> tuple[bool, str]:
        """批量停止：仅关闭勾选的项目，使其不再参与同步；不影响其他项目与监听总开关。"""
        ids = self._existing_ids(project_ids)
        if not ids:
            return False, "请先勾选要停止的项目"
        changed = self.store.set_projects_enabled(ids, False)
        self._apply_engine_config()
        self.config_changed.emit()
        if changed:
            return True, f"已停止 {changed} 个项目，不再参与同步"
        return True, f"所选 {len(ids)} 个项目均已处于停止状态"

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
            self.close()


__all__ = [
    "AppController",
    "ConfigError",
    "STATUS_META",
    "describe_project_state",
]
