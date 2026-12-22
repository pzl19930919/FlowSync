"""界面预览与截图脚本（开发/验收用）：使用独立数据目录与本地真实 SFTP 服务，不触碰正式配置。"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PREVIEW_ROOT = ROOT / ".preview"
if PREVIEW_ROOT.exists():
    # 逐项清理（部分环境的回收站接口不可用，rmtree 可能静默失败留下旧配置）
    for cur, dirs, files in os.walk(PREVIEW_ROOT, topdown=False):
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
PREVIEW_ROOT.mkdir(parents=True, exist_ok=True)
os.environ["FLOWSYNC_DATA_DIR"] = str(PREVIEW_ROOT / "data")

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from flowsync.ui import theme
from flowsync.ui.controller import AppController
from flowsync.ui.icons import brand_icon
from flowsync.ui.main_window import MainWindow

SHOTS = PREVIEW_ROOT / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)


def pump(ms: int = 120) -> None:
    end = time.time() + ms / 1000.0
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.012)


def main() -> int:
    from tests.sftp_test_server import LocalSFTPServer
    from flowsync.core.models import ProjectConfig, ServerConfig
    from flowsync.core.config_store import ConfigStore

    remote_root = PREVIEW_ROOT / "remote"
    remote_root.mkdir()
    for name in ("www", "reports", "assets", "backup"):
        (remote_root / name).mkdir()
    (remote_root / "www" / "static").mkdir()
    (remote_root / "www" / "docs").mkdir()
    server = LocalSFTPServer(str(remote_root), "deploy", "flowsync-demo").start()

    local_root = PREVIEW_ROOT / "local"
    p1 = local_root / "website"; (p1 / "src").mkdir(parents=True); (p1 / "docs").mkdir()
    p2 = local_root / "reports"; p2.mkdir(parents=True)
    p3 = local_root / "assets"; p3.mkdir(parents=True)
    for f in (p1 / "README.md", p1 / "src" / "index.html", p2 / "daily.csv", p3 / "logo.svg"):
        f.write_text("demo", encoding="utf-8")

    store = ConfigStore()
    s_local = store.upsert_server(ServerConfig(name="本地测试服务器", host="127.0.0.1", port=server.port,
                                               username="deploy", password="flowsync-demo"))
    s_prod = store.upsert_server(ServerConfig(name="生产环境 · 上海", host="sftp.example.com", port=22,
                                              username="deploy", password="demo-password"))
    s_backup = store.upsert_server(ServerConfig(name="备份节点 · 北京", host="10.20.30.40", port=2222,
                                                username="backup", password="backup-password"))
    pr1 = store.upsert_project(ProjectConfig(name="官网前端", local_path=str(p1), server_id=s_local.id,
                                             remote_path="/www", ignore_rules="node_modules/\n*.log\n!important.log",
                                             enabled=True))
    pr2 = store.upsert_project(ProjectConfig(name="运营数据报表", local_path=str(p2), server_id=s_local.id,
                                             remote_path="/reports", ignore_rules="# 仅同步汇总文件\n*.tmp",
                                             enabled=True))
    pr3 = store.upsert_project(ProjectConfig(name="品牌素材库", local_path=str(p3), server_id=s_prod.id,
                                             remote_path="/assets", ignore_rules="", enabled=False))

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("FlowSync")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    ico = ROOT / "assets" / "icon.ico"
    app.setWindowIcon(QIcon(str(ico)) if ico.exists() else brand_icon())
    pal = app.palette()
    pal.setColor(QPalette.PlaceholderText, QColor("#A2ADBE"))
    app.setPalette(pal)
    app.setStyleSheet(theme.APP_QSS)
    from flowsync.ui.text_select import install_text_selection

    install_text_selection(app)

    controller = AppController(store)
    window = MainWindow(controller)
    window.show_window()
    pump(300)

    # 启动监听并制造一些同步动态
    controller.start_engine()
    pump(700)
    (p1 / "README.md").write_text("hello flowsync v2\n", encoding="utf-8")
    (p1 / "src" / "app.js").write_text("console.log('sync');\n", encoding="utf-8")
    (p1 / "src" / "index.html").write_text("<h1>FlowSync</h1>\n", encoding="utf-8")
    (p1 / "debug.log").write_text("ignored log\n", encoding="utf-8")
    (p2 / "daily.csv").write_text("date,orders\n2026-12-22,128\n", encoding="utf-8")
    pump(2600)
    (p1 / "README.md").write_text("hello flowsync v3 — updated\n", encoding="utf-8")
    pump(1800)

    # 对本地服务器执行一次连接测试，让服务器卡片显示成功状态
    window.pages["servers"]._on_test_requested(s_local.id)
    pump(900)

    shots: list[str] = []

    def take(name: str, widget=None) -> None:
        pump(160)
        w = widget or window.frame
        path = SHOTS / f"{name}.png"
        w.grab().save(str(path))
        shots.append(str(path))
        print("shot:", path)

    window.navigate_to("dashboard"); pump(250); take("01_dashboard")
    window.navigate_to("projects"); pump(250); take("02_projects")
    window.navigate_to("servers"); pump(300); take("03_servers")
    window.navigate_to("history"); pump(250); take("04_history")
    window.navigate_to("ignore")
    window.pages["ignore"].path_edit.setText("src/debug.log"); pump(250); take("05_ignore")
    window.navigate_to("settings"); pump(250); take("06_settings")

    # 对话框截图
    from flowsync.ui.dialogs import ServerDialog, ProjectDialog
    dlg = ServerDialog(window, store, s_prod)
    dlg.show(); pump(300); take("07_server_dialog", dlg); dlg.close(); pump(120)

    dlg2 = ProjectDialog(window, store, pr1)
    dlg2.show(); pump(1200); take("08_project_dialog", dlg2); dlg2.close(); pump(120)

    # 新建项目：本地路径在首位、自动以文件夹名作为项目名称、选择服务器后路径默认 /、默认勾选同步删除
    new_local = local_root / "品牌官网"
    new_local.mkdir(parents=True, exist_ok=True)
    dlg3 = ProjectDialog(window, store, None)
    dlg3.show(); pump(200)
    dlg3._apply_local_path(str(new_local))
    dlg3.server_combo.setCurrentIndex(dlg3.server_combo.findData(s_local.id))
    pump(1300)
    take("09_project_new", dlg3); dlg3.close(); pump(120)

    # 勾选项目后批量启动 / 批量停止按钮才可用
    window.navigate_to("projects"); pump(250)
    page = window.pages["projects"]
    rows = list(page._rows.values())
    rows[0].check.click(); rows[1].check.click(); pump(150)
    take("10_projects_selected")
    window.navigate_to("dashboard"); pump(250)
    dpage = window.pages["dashboard"]
    drows = list(dpage._rows.values())
    drows[0].check.click(); pump(150)
    take("11_dashboard_selected")

    if "--keep-open" in sys.argv:
        app.exec()
    controller.engine.stop()
    window.cleanup()
    server.stop()
    print("TOTAL SHOTS", len(shots))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
