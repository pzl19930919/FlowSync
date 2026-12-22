"""界面行为回归测试：新建项目默认值、忽略规则页布局、SQLite 同步记录页、批量启停与托盘总开关。"""

from __future__ import annotations

import os
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from flowsync.core.activity_store import ActivityStore  # noqa: E402
from flowsync.core.config_store import ConfigStore  # noqa: E402
from flowsync.core.models import ProjectConfig, ServerConfig  # noqa: E402


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication(["flowsync-tests"])
    app.setStyle("Fusion")
    from flowsync.ui import theme
    from flowsync.ui.text_select import install_text_selection

    app.setStyleSheet(theme.APP_QSS)
    install_text_selection(app)
    yield app


def pump(ms: int = 120) -> None:
    end = time.time() + ms / 1000.0
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def _wait_until(predicate, timeout: float = 5.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


def _make_store(tmp_path, projects: list[ProjectConfig] | None = None):
    store = ConfigStore(tmp_path / "config.json")
    server = store.upsert_server(
        ServerConfig(name="测试服务器", host="127.0.0.1", port=1, username="u", password="p")
    )
    for project in projects or []:
        project.server_id = server.id
        store.upsert_project(project)
    return store, server


def _local_dir(tmp_path, name: str):
    path = tmp_path / name
    path.mkdir(parents=True, exist_ok=True)
    return path


# --------------------------------------------------------------------------- 新建项目对话框
def test_new_project_dialog_defaults_and_field_order(qt_app, tmp_path, sftp_server):
    from flowsync.ui.dialogs import ProjectDialog

    store = ConfigStore(tmp_path / "config.json")
    server = store.upsert_server(
        ServerConfig(
            name="本地测试",
            host=sftp_server.host,
            port=sftp_server.port,
            username=sftp_server.username,
            password=sftp_server.password,
        )
    )
    local = _local_dir(tmp_path, "品牌官网")
    dlg = ProjectDialog(None, store, None)
    dlg.show()
    pump(100)
    try:
        # 本地路径字段位于项目名称之上（表单首位）
        y_local = dlg.local_edit.mapTo(dlg, QPoint(0, 0)).y()
        y_name = dlg.name_edit.mapTo(dlg, QPoint(0, 0)).y()
        assert y_local < y_name

        # 新建项目默认勾选“同步删除远端文件”
        assert dlg.sync_delete_cb.isChecked() is True

        # 选择本地路径后自动以文件夹名作为项目名称
        dlg._apply_local_path(str(local))
        assert dlg.local_edit.text() == os.path.normpath(str(local))
        assert dlg.name_edit.text() == "品牌官网"

        # 换成另一个目录时，自动名称跟随更新
        other = _local_dir(tmp_path, "运营报表")
        dlg._apply_local_path(str(other))
        assert dlg.name_edit.text() == "运营报表"

        # 手动修改名称后，再换路径不覆盖自定义名称
        dlg.name_edit.setText("我的自定义项目")
        third = _local_dir(tmp_path, "临时目录")
        dlg._apply_local_path(str(third))
        assert dlg.name_edit.text() == "我的自定义项目"

        # 选择服务器后，服务器路径默认填充为根目录 “/”，并读取根目录列表
        dlg.server_combo.setCurrentIndex(dlg.server_combo.findData(server.id))
        assert dlg.remote_edit.text() == "/"
        assert _wait_until(lambda: not dlg._browser_loading and dlg._listing is not None, 6.0)
        assert dlg._listing.path == "/"
        assert dlg.remote_edit.text() == "/"
        assert dlg.path_label.text() == "/"
    finally:
        dlg.close()
        pump(60)


def test_edit_project_dialog_keeps_stored_values(qt_app, tmp_path):
    from flowsync.ui.dialogs import ProjectDialog

    local = _local_dir(tmp_path, "旧项目目录")
    store, server = _make_store(tmp_path)
    project = store.upsert_project(
        ProjectConfig(
            name="旧项目",
            local_path=str(local),
            server_id=server.id,
            remote_path="/www/site",
            sync_deletes=False,
        )
    )
    dlg = ProjectDialog(None, store, project)
    dlg.show()
    pump(120)
    try:
        assert dlg.name_edit.text() == "旧项目"
        assert dlg.remote_edit.text() == "/www/site"
        assert dlg.sync_delete_cb.isChecked() is False
        # 编辑已有项目时修改本地路径，不会覆盖原有项目名称
        other = _local_dir(tmp_path, "另一个目录")
        dlg._apply_local_path(str(other))
        assert dlg.name_edit.text() == "旧项目"
    finally:
        dlg.close()
        pump(60)


# --------------------------------------------------------------------------- 忽略规则页
def test_ignore_page_actions_and_tip_are_above_editor(qt_app, tmp_path):
    from flowsync.ui.controller import AppController
    from flowsync.ui.pages.ignore import IgnorePage

    store, _server = _make_store(tmp_path)
    activity_store = ActivityStore(tmp_path / "activity.db")
    controller = AppController(store, activity_store)
    page = IgnorePage(controller)
    page.resize(1080, 720)
    page.show()
    pump(120)
    try:
        y_editor = page.editor.mapTo(page, QPoint(0, 0)).y()
        y_tip = page.tip_label.mapTo(page, QPoint(0, 0)).y()
        y_reset = page.reset_btn.mapTo(page, QPoint(0, 0)).y()
        y_save = page.save_btn.mapTo(page, QPoint(0, 0)).y()
        assert y_tip < y_editor
        assert y_reset < y_editor
        assert y_save < y_editor
        # 保存按钮位于输入框上方的操作行内，且输入框下方不再有这些按钮
        editor_bottom = page.editor.mapTo(page, QPoint(0, 0)).y() + page.editor.height()
        assert y_reset + page.reset_btn.height() < editor_bottom
        assert y_save + page.save_btn.height() < editor_bottom
        assert page.tip_label.isVisible() and page.reset_btn.isVisible() and page.save_btn.isVisible()
    finally:
        page.close()
        controller.close()
        pump(60)


# --------------------------------------------------------------------------- 同步记录页（SQLite）
def _seed_activity(i: int, level: str | None = None) -> dict:
    return {
        "ts": "2026-12-22 10:%02d:%02d" % (i // 60 % 60, i % 60),
        "level": level or ("error" if i % 5 == 0 else "success"),
        "project_id": "p1",
        "project_name": "官网",
        "action": "upload",
        "rel_path": f"src/file{i}.txt",
        "message": f"已上传 src/file{i}.txt（1 KB，5 ms）",
        "size": 1024 + i,
        "duration_ms": 5.0 + i,
    }


def test_history_page_reads_sqlite_with_paging_filter_and_clear(qt_app, tmp_path):
    from flowsync.ui.controller import AppController
    from flowsync.ui.pages.history import HistoryPage, PAGE_SIZE

    store, _server = _make_store(tmp_path)
    activity_store = ActivityStore(tmp_path / "activity.db")
    for i in range(260):
        activity_store.add(_seed_activity(i))
    controller = AppController(store, activity_store)
    page = HistoryPage(controller)
    page.resize(1040, 660)
    page.show()
    pump(150)
    try:
        # 首次只加载最近一页，避免一次渲染大量记录
        assert page.table.rowCount() == PAGE_SIZE
        assert (page._total, page._matched, page._loaded) == (260, 260, PAGE_SIZE)
        assert page.more_btn.isVisible()
        assert "还有 60 条" in page.more_hint.text()
        assert page.table.item(0, 3).text() == "src/file259.txt"

        # 加载更多后显示全部
        page.more_btn.click()
        pump(80)
        assert page.table.rowCount() == 260
        assert page._loaded == 260
        assert not page.more_btn.isVisible()
        assert "全部 260 条" in page.more_hint.text()
        assert page.table.item(259, 3).text() == "src/file0.txt"

        # 按状态筛选（SQLite 查询）
        error_count = sum(1 for i in range(260) if i % 5 == 0)
        page.level_combo.setCurrentIndex(page.level_combo.findData("error"))
        pump(80)
        assert page._matched == error_count
        assert page.table.rowCount() == error_count
        assert "匹配" in page.count_badge.text()

        # 恢复全部状态后按关键词搜索（带防抖）
        page.level_combo.setCurrentIndex(0)
        pump(60)
        page.search.setText("file25")
        assert _wait_until(lambda: page._matched == 11, 2.0)
        assert page.table.rowCount() == 11
        assert page.count_badge.text() == "匹配 11 · 共 260 条"

        # 搜索无结果时展示空提示，但记录总数仍保留
        page.search.setText("绝对不存在的关键词")
        assert _wait_until(lambda: page._matched == 0, 2.0)
        assert page.no_match.isVisible()
        assert page._total == 260

        # 清空全部记录（控制器写入 SQLite 与内存同步清理）
        page.search.clear()
        assert _wait_until(lambda: page._matched == 260, 2.0)
        removed = controller.clear_activities()
        pump(80)
        assert removed == 260
        assert activity_store.count() == 0
        assert page._total == 0
        assert page.table.rowCount() == 0
        assert page.empty_card.isVisible()
        assert not page.clear_btn.isEnabled()

        # 清空后新产生的同步记录会立即写入 SQLite 并显示在首行
        controller._on_activity(_seed_activity(999, level="success"))
        pump(80)
        assert activity_store.count() == 1
        assert page.table.rowCount() == 1
        assert page.table.item(0, 3).text() == "src/file999.txt"
        assert page._total == 1
    finally:
        page.close()
        controller.close()
        pump(60)


def test_dashboard_recent_feed_uses_persisted_records(qt_app, tmp_path):
    from flowsync.ui.controller import AppController
    from flowsync.ui.pages.dashboard import DashboardPage

    store, _server = _make_store(tmp_path)
    activity_store = ActivityStore(tmp_path / "activity.db")
    for i in range(5):
        activity_store.add(_seed_activity(i, level="success"))
    controller = AppController(store, activity_store)
    page = DashboardPage(controller)
    page.show()
    pump(120)
    try:
        # 启动时从 SQLite 预热最近记录，首页“最近同步”可直接看到历史
        assert len(page._feed_widgets) == 5
        assert controller.recent_activities(14)[-1]["rel_path"] == "src/file4.txt"
        controller.clear_activities()
        pump(80)
        assert page._feed_widgets == []
        assert activity_store.count() == 0
    finally:
        page.close()
        controller.close()
        pump(60)


# --------------------------------------------------------------------------- 批量启动 / 批量停止（作用于勾选的项目）
def test_batch_start_and_stop_act_on_selected_projects(qt_app, tmp_path):
    from flowsync.ui.controller import AppController
    from flowsync.ui.pages.dashboard import DashboardPage
    from flowsync.ui.pages.projects import ProjectsPage

    dirs = {name: _local_dir(tmp_path, name) for name in ("项目一", "项目二", "项目三")}
    store, server = _make_store(tmp_path)
    p1 = store.upsert_project(
        ProjectConfig(name="项目一", local_path=str(dirs["项目一"]), server_id=server.id, remote_path="/a", enabled=False)
    )
    p2 = store.upsert_project(
        ProjectConfig(name="项目二", local_path=str(dirs["项目二"]), server_id=server.id, remote_path="/b", enabled=False)
    )
    p3 = store.upsert_project(
        ProjectConfig(name="项目三", local_path=str(dirs["项目三"]), server_id=server.id, remote_path="/c", enabled=False)
    )
    activity_store = ActivityStore(tmp_path / "activity.db")
    controller = AppController(store, activity_store)
    dash = DashboardPage(controller)
    projects = ProjectsPage(controller)
    dash.show()
    projects.show()
    pump(150)
    try:
        # 未勾选任何项目时，批量按钮不可用，也不会改变项目状态
        assert controller.engine.is_running is False
        assert not dash.batch_start_btn.isEnabled() and not dash.batch_stop_btn.isEnabled()
        assert not projects.batch_start_btn.isEnabled() and not projects.batch_stop_btn.isEnabled()
        ok, msg = controller.start_projects([])
        assert ok is False and "勾选" in msg
        ok, msg = controller.stop_projects([])
        assert ok is False and "勾选" in msg

        # 首页：只勾选项目一、项目二
        dash._rows[p1.id].check.click()
        dash._rows[p2.id].check.click()
        pump(60)
        assert dash._selected == {p1.id, p2.id}
        assert dash.select_all.isPartial() and not dash.select_all.isChecked()
        assert dash.batch_start_btn.isEnabled() and not dash.batch_stop_btn.isEnabled()
        assert not projects.batch_start_btn.isEnabled()

        dash.batch_start_btn.click()
        pump(500)
        assert controller.engine.is_running is True
        assert store.settings.engine_running is True
        # 仅勾选的两个项目被启用，未勾选的项目三保持关闭
        assert store.project_by_id(p1.id).enabled and store.project_by_id(p2.id).enabled
        assert store.project_by_id(p3.id).enabled is False
        assert controller.engine.snapshot()["totals"]["active_runtimes"] == 2
        assert dash.batch_stop_btn.isEnabled()

        # 项目页：只勾选项目三并批量启动，不影响已启用/已关闭的其他项目
        projects._rows[p3.id].check.click()
        pump(60)
        assert projects._selected == {p3.id}
        assert projects.batch_start_btn.isEnabled() and not projects.batch_stop_btn.isEnabled()
        projects.batch_start_btn.click()
        pump(500)
        assert store.project_by_id(p3.id).enabled is True
        assert controller.engine.snapshot()["totals"]["active_runtimes"] == 3
        # 此时仅勾选项目三，且它已启用：批量启动不可用，批量停止可用
        assert not projects.batch_start_btn.isEnabled() and projects.batch_stop_btn.isEnabled()

        # 项目页：表头全选后批量停止，关闭全部项目但不改变监听总开关
        projects.select_all.click()
        pump(80)
        assert projects._selected == {p1.id, p2.id, p3.id}
        assert projects.select_all.isChecked() and not projects.select_all.isPartial()
        assert all(projects._rows[pid].is_selected() for pid in (p1.id, p2.id, p3.id))
        projects.batch_stop_btn.click()
        pump(700)
        assert not store.project_by_id(p1.id).enabled
        assert not store.project_by_id(p2.id).enabled
        assert not store.project_by_id(p3.id).enabled
        assert controller.engine.is_running is True
        assert controller.engine.snapshot()["totals"]["active_runtimes"] == 0
        # 勾选仍保留：已关闭的项目可以再次批量启动，但无需再“批量停止”
        assert projects.batch_start_btn.isEnabled() and not projects.batch_stop_btn.isEnabled()

        # 首页全选后批量启动：只启用并启动被勾选的全部项目
        dash.select_all.click()
        pump(80)
        assert dash.select_all.isChecked() and not dash.select_all.isPartial()
        assert dash._selected == {p1.id, p2.id, p3.id}
        dash.batch_start_btn.click()
        pump(500)
        assert all(store.project_by_id(pid).enabled for pid in (p1.id, p2.id, p3.id))
        assert controller.engine.snapshot()["totals"]["active_runtimes"] == 3
    finally:
        controller.engine.stop()
        dash.close()
        projects.close()
        controller.close()
        pump(60)


def test_batch_selection_survives_filter_and_refresh(qt_app, tmp_path):
    from flowsync.ui.controller import AppController
    from flowsync.ui.pages.projects import ProjectsPage

    d1 = _local_dir(tmp_path, "官网前端")
    d2 = _local_dir(tmp_path, "运营后台")
    store, server = _make_store(tmp_path)
    p1 = store.upsert_project(
        ProjectConfig(name="官网前端", local_path=str(d1), server_id=server.id, remote_path="/a", enabled=False)
    )
    p2 = store.upsert_project(
        ProjectConfig(name="运营后台", local_path=str(d2), server_id=server.id, remote_path="/b", enabled=False)
    )
    activity_store = ActivityStore(tmp_path / "activity.db")
    controller = AppController(store, activity_store)
    page = ProjectsPage(controller)
    page.resize(1080, 640)
    page.show()
    pump(150)
    try:
        page._rows[p1.id].check.click()
        page.search.setText("官网")
        pump(100)
        # 筛选后全选框只代表当前可见的项目
        assert page.select_all.isChecked() and not page.select_all.isPartial()
        assert page._rows[p1.id].isVisible() and not page._rows[p2.id].isVisible()
        assert "已选 1 个" in page.summary_label.text()

        # 点击全选取消只影响可见的项目，隐藏项目的勾选保留
        page._rows[p2.id].set_selected(True)
        page._selected.add(p2.id)
        page._on_toggle_all(False)
        assert page._selected == {p2.id}
        assert not page._rows[p1.id].is_selected()
        assert page._rows[p2.id].is_selected()

        # 配置刷新后仍保留仍存在的勾选项目
        controller.notify_config_changed()
        pump(100)
        assert page._selected == {p2.id}
        assert page._rows[p2.id].is_selected()
    finally:
        page.close()
        controller.close()
        pump(60)


def test_batch_buttons_disabled_without_projects(qt_app, tmp_path):
    from flowsync.ui.controller import AppController
    from flowsync.ui.pages.dashboard import DashboardPage
    from flowsync.ui.pages.projects import ProjectsPage

    store, _server = _make_store(tmp_path)
    activity_store = ActivityStore(tmp_path / "activity.db")
    controller = AppController(store, activity_store)
    dash = DashboardPage(controller)
    projects = ProjectsPage(controller)
    dash.show()
    projects.show()
    pump(120)
    try:
        assert not dash.batch_start_btn.isEnabled() and not dash.batch_stop_btn.isEnabled()
        assert not projects.batch_start_btn.isEnabled() and not projects.batch_stop_btn.isEnabled()
        assert not dash.select_all.isEnabled() and not projects.select_all.isEnabled()
    finally:
        dash.close()
        projects.close()
        controller.close()
        pump(60)


# --------------------------------------------------------------------------- 托盘总开关
class _DummyWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.toasts: list[str] = []

    def show_window(self) -> None:
        self.show()

    def show_toast(self, text: str) -> None:
        self.toasts.append(text)

    def quit_app(self) -> None:
        pass


def test_tray_menu_is_listening_master_switch(qt_app, tmp_path):
    from flowsync.ui.controller import AppController
    from flowsync.ui.tray import TrayIcon

    d1 = _local_dir(tmp_path, "启用项目")
    d2 = _local_dir(tmp_path, "关闭项目")
    store, server = _make_store(tmp_path)
    p_on = store.upsert_project(
        ProjectConfig(name="启用项目", local_path=str(d1), server_id=server.id, remote_path="/a", enabled=True)
    )
    p_off = store.upsert_project(
        ProjectConfig(name="关闭项目", local_path=str(d2), server_id=server.id, remote_path="/b", enabled=False)
    )
    activity_store = ActivityStore(tmp_path / "activity.db")
    controller = AppController(store, activity_store)
    window = _DummyWindow()
    window.show()
    tray = TrayIcon(controller, window)
    try:
        labels = [a.text() for a in tray.menu.actions() if not a.isSeparator()]
        assert labels == ["打开主界面", "开始监听", "停止监听", "退出程序"]

        # 停止状态：只能“开始监听”
        assert tray.act_start.isEnabled() and not tray.act_stop.isEnabled()
        tray.act_start.trigger()
        pump(500)
        assert controller.engine.is_running is True
        assert tray.act_stop.isEnabled() and not tray.act_start.isEnabled()
        # 只改变监听总开关，不改变各项目的启用状态
        assert store.project_by_id(p_on.id).enabled is True
        assert store.project_by_id(p_off.id).enabled is False
        assert controller.engine.snapshot()["totals"]["active_runtimes"] == 1

        # 运行状态：可以“停止监听”，同样不改变项目启用状态
        tray.act_stop.trigger()
        pump(500)
        assert controller.engine.is_running is False
        assert tray.act_start.isEnabled() and not tray.act_stop.isEnabled()
        assert store.project_by_id(p_on.id).enabled is True
        assert store.project_by_id(p_off.id).enabled is False
        assert any("停止" in t for t in window.toasts)
    finally:
        controller.engine.stop()
        tray.hide()
        window.close()
        controller.close()
        pump(60)


# --------------------------------------------------------------------------- 文本选中与复制
def test_page_labels_are_selectable_and_copyable(qt_app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from flowsync.ui.controller import AppController
    from flowsync.ui.pages.history import HistoryPage

    store, _server = _make_store(tmp_path)
    controller = AppController(store, ActivityStore(tmp_path / "activity.db"))
    page = HistoryPage(controller)
    page.resize(1040, 660)
    page.show()
    pump(150)
    try:
        label = page.header.subtitle_label
        # 显示后由应用级过滤器自动开启鼠标与键盘选中
        assert bool(label.textInteractionFlags() & Qt.TextSelectableByMouse)
        assert bool(label.textInteractionFlags() & Qt.TextSelectableByKeyboard)
        # 普通 QLabel 可通过选中 + Ctrl+C 复制
        label.setFocus()
        label.setSelection(0, 4)
        pump(30)
        selected = label.selectedText()
        assert len(selected) == 4
        QTest.keyClick(label, Qt.Key_C, Qt.ControlModifier)
        pump(30)
        assert QApplication.clipboard().text() == selected

        # 首页动态的 ElidedLabel 同样可选，完整内容可单独复制
        from flowsync.ui.widgets import ElidedLabel

        elided = ElidedLabel("C:/projects/very/long/path/to/deep/nested/file.php", Qt.ElideMiddle)
        elided.setFixedWidth(110)
        elided.show()
        pump(60)
        assert elided.text() == "C:/projects/very/long/path/to/deep/nested/file.php"
        assert bool(elided.textInteractionFlags() & Qt.TextSelectableByMouse)
        assert elided.toolTip() == elided.text()
        elided.close()
    finally:
        page.close()
        controller.close()
        pump(60)


def test_no_select_areas_and_badges_are_excluded(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

    from flowsync.ui.widgets import Badge

    outer = QWidget()
    layout = QVBoxLayout(outer)
    drag_area = QWidget()
    drag_area.setProperty("noSelectText", True)
    drag_layout = QVBoxLayout(drag_area)
    drag_label = QLabel("标题栏文字")
    drag_layout.addWidget(drag_label)
    layout.addWidget(drag_area)
    badge = Badge("成功", "success")
    layout.addWidget(badge)
    outer.show()
    pump(100)
    try:
        # 标记了 noSelectText 的区域（标题栏 / 侧边栏 / 对话框标题）不开启选中
        assert not bool(drag_label.textInteractionFlags() & Qt.TextSelectableByMouse)
        # 状态徽标不参与选中
        assert not bool(badge.textInteractionFlags() & Qt.TextSelectableByMouse)
    finally:
        outer.close()
        pump(30)


def test_history_table_copy_selected_rows_and_fields(qt_app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from flowsync.ui.controller import AppController
    from flowsync.ui.pages.history import HistoryPage

    store, _server = _make_store(tmp_path)
    activity_store = ActivityStore(tmp_path / "activity.db")
    activity_store.add(_seed_activity(0, level="success"))
    activity_store.add(
        {
            "ts": "2026-12-22 18:00:00",
            "level": "error",
            "project_id": "p1",
            "project_name": "官网前端",
            "action": "upload",
            "rel_path": "app/Controller/Basic/CommonClass/ShelfClass.php",
            "message": "连接超时：服务器在 15 秒内没有响应，请检查网络与防火墙设置",
            "size": 204800,
            "duration_ms": 1500.0,
        }
    )
    controller = AppController(store, activity_store)
    page = HistoryPage(controller)
    page.resize(1040, 660)
    page.show()
    pump(150)
    try:
        # 支持多选行；最新记录在第一行（error 记录）
        assert page.table.selectionMode() == page.table.SelectionMode.ExtendedSelection
        page.table.selectRow(0)
        pump(30)
        page._copy_selected()
        lines = QApplication.clipboard().text().splitlines()
        assert len(lines) == 1
        cols = lines[0].split("\t")
        assert len(cols) == 7
        assert cols[0] == "2026-12-22 18:00:00"
        assert cols[1] == "失败"
        assert cols[2] == "官网前端"
        assert cols[3] == "app/Controller/Basic/CommonClass/ShelfClass.php"
        assert cols[4] == "200.0 KB"
        assert cols[5] == "1.50 s"

        # 选中第二行后 Ctrl+C 复制（包含完整详情，不会被列宽截断）
        page.table.setFocus()
        page.table.selectRow(1)
        pump(30)
        QTest.keyClick(page.table, Qt.Key_C, Qt.ControlModifier)
        pump(30)
        copied = QApplication.clipboard().text()
        assert "src/file0.txt" in copied and "成功" in copied and "1.0 KB" in copied

        # 单独复制文件路径 / 详情消息（先清空旧选择，再选中第一行校验完整文本）
        page.table.clearSelection()
        page.table.selectRow(0)
        pump(30)
        page._copy_selected_field("rel_path")
        assert QApplication.clipboard().text() == "app/Controller/Basic/CommonClass/ShelfClass.php"
        page._copy_selected_field("message")
        assert "防火墙设置" in QApplication.clipboard().text()

        # 全选后复制多行（每行一条记录）
        page.table.selectAll()
        pump(30)
        page._copy_selected()
        assert len(QApplication.clipboard().text().splitlines()) == 2
    finally:
        page.close()
        controller.close()
        pump(60)
