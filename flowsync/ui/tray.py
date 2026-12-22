"""系统托盘：关闭窗口后保持后台监听，右键菜单支持开启/关闭所有项目与退出。"""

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
        self.act_enable_all = QAction(icon("play", "#0E9F6E", 16), "开启所有项目", self.menu)
        self.act_disable_all = QAction(icon("stop", "#7C889D", 16), "关闭所有项目", self.menu)
        self.act_quit = QAction(icon("power", "#D9575C", 16), "退出程序", self.menu)
        self.act_show.triggered.connect(self._show_window)
        self.act_enable_all.triggered.connect(self._enable_all)
        self.act_disable_all.triggered.connect(self._disable_all)
        self.act_quit.triggered.connect(self._quit)
        self.menu.addAction(self.act_show)
        self.menu.addSeparator()
        self.menu.addAction(self.act_enable_all)
        self.menu.addAction(self.act_disable_all)
        self.menu.addSeparator()
        self.menu.addAction(self.act_quit)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)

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

    def _enable_all(self) -> None:
        _ok, message = self.controller.enable_all_projects()
        self._announce(message)

    def _disable_all(self) -> None:
        _ok, message = self.controller.disable_all_projects()
        self._announce(message)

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
