"""系统托盘：关闭窗口后保持后台监听，右键菜单控制开始/停止监听总开关与退出。"""

from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..paths import resource_path
from .icons import brand_icon, icon


class TrayIcon(QSystemTrayIcon):
    def __init__(self, controller, window):
        ico_path = resource_path("icon.ico")
        tray_icon = QIcon(str(ico_path)) if ico_path.exists() else brand_icon()
        if tray_icon.isNull():
            tray_icon = brand_icon()
        super().__init__(tray_icon, window)
        self.controller = controller
        self.window_ref = window
        self.setToolTip("FlowSync · SFTP 数据同步")

        self.menu = QMenu()
        self.act_show = QAction(icon("home", "#4F5FF7", 16), "打开主界面", self.menu)
        self.act_start = QAction(icon("play", "#0E9F6E", 16), "开始监听", self.menu)
        self.act_stop = QAction(icon("stop", "#7C889D", 16), "停止监听", self.menu)
        self.act_quit = QAction(icon("power", "#D9575C", 16), "退出程序", self.menu)
        self.act_show.triggered.connect(self._show_window)
        self.act_start.triggered.connect(self._start_listening)
        self.act_stop.triggered.connect(self._stop_listening)
        self.act_quit.triggered.connect(self._quit)
        self.menu.addAction(self.act_show)
        self.menu.addSeparator()
        self.menu.addAction(self.act_start)
        self.menu.addAction(self.act_stop)
        self.menu.addSeparator()
        self.menu.addAction(self.act_quit)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)
        # 开始/停止监听是总开关：只控制监听运行状态，不改变各项目的启用/关闭设置
        self.controller.engine_changed.connect(self._sync_actions)
        self.menu.aboutToShow.connect(lambda: self._sync_actions(self.controller.engine.is_running))
        self._sync_actions(self.controller.engine.is_running)

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._show_window()

    def _show_window(self) -> None:
        self.window_ref.show_window()

    def _announce(self, text: str) -> None:
        if self.window_ref.isVisible():
            self.window_ref.show_toast(text)
        else:
            self.showMessage("FlowSync", text, QSystemTrayIcon.Information, 2800)

    def _sync_actions(self, running: bool) -> None:
        running = bool(running)
        self.act_start.setEnabled(not running)
        self.act_stop.setEnabled(running)

    def _start_listening(self) -> None:
        started = self.controller.start_engine()
        if started:
            snap = self.controller.engine.snapshot()
            active = int(snap.get("totals", {}).get("active_runtimes", 0))
            enabled = int(snap.get("totals", {}).get("enabled_projects", 0))
            if active:
                message = f"已开始监听，{active} 个已启用项目正在同步"
            elif enabled:
                message = "已开始监听，项目正在启动中"
            else:
                message = "已开始监听，当前没有启用的项目"
        else:
            message = "监听已在运行中"
        self._sync_actions(self.controller.engine.is_running)
        self._announce(message)

    def _stop_listening(self) -> None:
        stopped = self.controller.stop_engine()
        self._sync_actions(self.controller.engine.is_running)
        self._announce("监听已停止，不再捕获新的文件变化" if stopped else "监听本就处于停止状态")

    def _quit(self) -> None:
        self.window_ref.quit_app()

    def notify(self, title: str, text: str, msecs: int = 3500) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable() and self.isVisible():
            self.showMessage(title, text, QSystemTrayIcon.Information, msecs)

    def update_tooltip(self, snap: dict) -> None:
        if snap.get("running"):
            active = int(snap.get("totals", {}).get("active_runtimes", 0))
            queued = int(snap.get("totals", {}).get("queued", 0))
            text = f"FlowSync · 监听运行中 · {active} 个项目在线"
            if queued:
                text += f" · {queued} 个待传"
        else:
            text = "FlowSync · 监听已停止"
        if self.toolTip() != text:
            self.setToolTip(text)
