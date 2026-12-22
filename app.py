"""FlowSync 程序入口。

用法：
    python app.py               正常启动（显示主界面）
    python app.py --autostart   开机自启动模式：隐藏到托盘并自动开启同步
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
from pathlib import Path

if __package__ in (None, ""):
    # 允许直接 `python app.py` 运行
    sys.path.insert(0, str(Path(__file__).resolve().parent))


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FlowSync.Desktop.1")
    except Exception:
        pass


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="FlowSync", add_help=True)
    parser.add_argument("--autostart", action="store_true", help="开机自启动：后台启动并开启同步")
    parser.add_argument("--minimized", action="store_true", help="启动后最小化到系统托盘")
    parser.add_argument("--smoke-exit-ms", type=int, default=0, help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))

    _set_windows_app_id()
    # 让日志/配置目录在导入更多模块前就绪
    from flowsync.core.logging_setup import setup_logging
    from flowsync.paths import data_dir, is_frozen, resource_path

    log_file = setup_logging()
    log = logging.getLogger("flowsync.app")

    from PySide6.QtCore import QByteArray, QTimer, Qt, QUrl
    from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon, QPalette
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    from flowsync import __version__
    from flowsync.core.autostart import (
        build_autostart_command,
        current_autostart_command,
        enable_autostart,
        is_autostart_enabled,
    )
    from flowsync.core.config_store import ConfigStore
    from flowsync.ui import theme
    from flowsync.ui.controller import AppController
    from flowsync.ui.icons import brand_icon
    from flowsync.ui.main_window import MainWindow
    from flowsync.ui.text_select import install_text_selection

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("FlowSync")
    app.setApplicationDisplayName("FlowSync · SFTP 数据同步")
    app.setOrganizationName("FlowSync")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")

    ico_path = resource_path("icon.ico")
    app_icon = QIcon(str(ico_path)) if ico_path.exists() else brand_icon()
    app.setWindowIcon(app_icon)

    palette = app.palette()
    palette.setColor(QPalette.PlaceholderText, QColor("#A2ADBE"))
    palette.setColor(QPalette.Highlight, QColor(theme.PRIMARY))
    palette.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    app.setPalette(palette)
    app.setStyleSheet(theme.APP_QSS)
    install_text_selection(app)

    # ------------------------------------------------------------------ 单实例
    ipc_name = "FlowSync-IPC-" + hashlib.sha1(str(data_dir()).encode("utf-8")).hexdigest()[:12]
    probe = QLocalSocket()
    probe.connectToServer(ipc_name)
    if probe.waitForConnected(250):
        # 已有实例在运行：手动启动则唤起主界面；开机自启模式直接退出
        probe.write(b"show\n" if not args.autostart else b"ping\n")
        probe.flush()
        probe.waitForBytesWritten(300)
        probe.disconnectFromServer()
        return 0
    QLocalServer.removeServer(ipc_name)
    ipc_server = QLocalServer()
    ipc_server.setSocketOptions(QLocalServer.UserAccessOption)
    ipc_server.listen(ipc_name)

    # ------------------------------------------------------------------ 配置与状态同步
    store = ConfigStore()
    if sys.platform == "win32":
        actual_auto = is_autostart_enabled()
        if store.settings.autostart != actual_auto:
            try:
                store.update_settings(autostart=actual_auto)
            except Exception:
                store.settings.autostart = actual_auto
        if actual_auto and is_frozen() and current_autostart_command() != build_autostart_command():
            # 程序目录被移动后，自动刷新开机启动项中的可执行文件路径
            try:
                enable_autostart()
            except Exception:
                pass

    controller = AppController(store)
    tray_available = QSystemTrayIcon.isSystemTrayAvailable()
    start_hidden = bool((args.autostart or args.minimized) and tray_available)

    window = MainWindow(controller, start_hidden=start_hidden)
    app.aboutToQuit.connect(window.cleanup)

    def _on_ipc_connection() -> None:
        while ipc_server.hasPendingConnections():
            sock = ipc_server.nextPendingConnection()
            if sock is None:
                continue
            if sock.waitForReadyRead(120):
                data = bytes(sock.readAll()).strip()
                if data == b"show":
                    window.show_window()
            sock.disconnectFromServer()

    ipc_server.newConnection.connect(_on_ipc_connection)

    # ------------------------------------------------------------------ 启动行为
    if not start_hidden:
        window.show_window()
        if store.settings.engine_running or args.autostart:
            controller.start_engine()
        if store.load_error:
            window.show_toast("配置文件读取失败，已备份并恢复默认配置")
    else:
        # 开机自启动：后台驻留托盘并直接开启同步（已禁用项目不参与）
        controller.start_engine()
        snap = controller.engine.snapshot()
        active = int(snap.get("totals", {}).get("active_runtimes", 0))
        enabled = int(snap.get("totals", {}).get("enabled_projects", 0))
        msg = (
            f"FlowSync 已在后台启动，{active} 个已启用项目正在同步。"
            if enabled
            else "FlowSync 已在后台启动；当前没有启用的项目，可右键托盘图标停止监听，或打开主界面启用项目。"
        )
        QTimer.singleShot(650, lambda: window.tray.notify("FlowSync 已启动", msg, 3600))

    if args.smoke_exit_ms > 0:
        QTimer.singleShot(int(args.smoke_exit_ms), window.quit_app)

    log.info("FlowSync %s 启动完成（autostart=%s, hidden=%s, log=%s）", __version__, args.autostart, start_hidden, log_file)
    code = app.exec()
    try:
        ipc_server.close()
    except Exception:
        pass
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
