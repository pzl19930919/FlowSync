"""项目管理页：列表、搜索、启用开关、编辑与删除。"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.models import ProjectConfig
from .. import theme
from ..controller import AppController, describe_project_state
from ..dialogs import ConfirmDialog, ProjectDialog
from ..widgets import (
    Badge,
    Button,
    Card,
    CheckBox,
    Divider,
    ElidedLabel,
    EmptyState,
    IconBubble,
    IconButton,
    PageHeader,
    SearchEdit,
    ToggleSwitch,
)

ROW_STATE_STYLE = {
    "listening": ("#E7F8F1", "#0E9F6E", "wifi"),
    "syncing": ("#EBF2FF", "#2F6FED", "upload-cloud"),
    "waiting": ("#FFF4E0", "#D97706", "clock"),
    "missing": ("#FDECEC", "#D63C42", "folder"),
    "error": ("#FDECEC", "#D63C42", "alert-triangle"),
    "stopped": ("#F0F3F8", "#7C889D", "power"),
    "disabled": ("#F0F3F8", "#98A3B6", "power"),
}


class ProjectRow(QFrame):
    toggled = Signal(str, bool)
    edit_requested = Signal(str)
    delete_requested = Signal(str)
    selected_changed = Signal(str, bool)

    def __init__(self, project: ProjectConfig, server_name: str, server_missing: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.project_id = project.id
        self.setObjectName("ProjectRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(74)
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 10, 16, 10)
        h.setSpacing(0)

        # ---- 选择框（用于批量启动 / 批量停止）
        check_wrap = QWidget()
        check_l = QHBoxLayout(check_wrap)
        check_l.setContentsMargins(0, 0, 0, 0)
        check_l.setAlignment(Qt.AlignCenter)
        self.check = CheckBox(False)
        self.check.setToolTip("勾选后可通过上方批量启动 / 批量停止操作")
        self.check.toggled.connect(self._on_check)
        check_l.addWidget(self.check)
        check_wrap.setFixedWidth(28)
        h.addWidget(check_wrap, 0)

        # ---- 项目
        col1 = QHBoxLayout()
        col1.setContentsMargins(0, 0, 14, 0)
        col1.setSpacing(10)
        self.bubble = IconBubble("folder", size=34, bg="#EEF1FF", fg="#4F5FF7", icon_size=17)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        self.name_label = ElidedLabel(project.name, Qt.ElideRight)
        self.name_label.setStyleSheet("font-size: 13.5px; font-weight: 600; color: #17233D;")
        self.local_label = ElidedLabel(project.local_path, Qt.ElideMiddle)
        self.local_label.setStyleSheet("font-size: 11.5px; color: #8A96AA;")
        texts.addWidget(self.name_label)
        texts.addWidget(self.local_label)
        col1.addWidget(self.bubble, 0, Qt.AlignVCenter)
        col1.addLayout(texts, 1)
        w1 = QWidget()
        w1.setLayout(col1)
        col1.setContentsMargins(0, 0, 14, 0)
        h.addWidget(w1, 5)

        # ---- 目标位置
        col2 = QVBoxLayout()
        col2.setContentsMargins(0, 0, 14, 0)
        col2.setSpacing(1)
        srv_row = QHBoxLayout()
        srv_row.setContentsMargins(0, 0, 0, 0)
        srv_row.setSpacing(5)
        self.server_label = ElidedLabel(server_name, Qt.ElideRight)
        self.server_label.setStyleSheet(
            f"font-size: 12.5px; font-weight: 600; color: {'#C9373D' if server_missing else '#3B4A64'};"
        )
        srv_row.addWidget(self.server_label, 1)
        self.remote_label = ElidedLabel(f"→  {project.remote_path}", Qt.ElideMiddle)
        self.remote_label.setStyleSheet(
            "font-family: 'Consolas', 'Microsoft YaHei UI', monospace; font-size: 12px; color: #7C889D;"
        )
        col2.addLayout(srv_row)
        col2.addWidget(self.remote_label)
        w2 = QWidget()
        w2.setLayout(col2)
        h.addWidget(w2, 5)

        # ---- 状态
        col3 = QVBoxLayout()
        col3.setContentsMargins(0, 0, 6, 0)
        col3.setSpacing(1)
        col3.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.badge = Badge("未启动", "neutral")
        self.queue_label = QLabel("")
        self.queue_label.setStyleSheet("font-size: 10.5px; color: #93A0B4;")
        col3.addWidget(self.badge, 0, Qt.AlignLeft)
        col3.addWidget(self.queue_label, 0, Qt.AlignLeft)
        w3 = QWidget()
        w3.setLayout(col3)
        w3.setFixedWidth(96)
        h.addWidget(w3, 0)

        # ---- 启用开关
        sw_wrap = QWidget()
        sw_l = QHBoxLayout(sw_wrap)
        sw_l.setContentsMargins(0, 0, 8, 0)
        sw_l.setAlignment(Qt.AlignCenter)
        self.switch = ToggleSwitch(checked=project.enabled)
        self.switch.setToolTip("启用或关闭该项目")
        self.switch.toggled.connect(self._on_toggled)
        sw_l.addWidget(self.switch)
        sw_wrap.setFixedWidth(64)
        h.addWidget(sw_wrap, 0)

        # ---- 操作
        act = QHBoxLayout()
        act.setContentsMargins(0, 0, 0, 0)
        act.setSpacing(2)
        self.edit_btn = IconButton("edit", "编辑项目", size=30, icon_size=15)
        self.delete_btn = IconButton("trash", "删除项目", tone="danger", size=30, icon_size=15)
        self.edit_btn.clicked.connect(lambda: self.edit_requested.emit(self.project_id))
        self.delete_btn.clicked.connect(lambda: self.delete_requested.emit(self.project_id))
        act.addWidget(self.edit_btn)
        act.addWidget(self.delete_btn)
        act_wrap = QWidget()
        act_wrap.setLayout(act)
        act_wrap.setFixedWidth(70)
        h.addWidget(act_wrap, 0)

    def _on_toggled(self, checked: bool) -> None:
        pid = self.project_id
        QTimer.singleShot(0, lambda: self.toggled.emit(pid, checked))

    def _on_check(self, checked: bool) -> None:
        self.selected_changed.emit(self.project_id, checked)

    def is_selected(self) -> bool:
        return self.check.isChecked()

    def set_selected(self, selected: bool) -> None:
        if self.check.isChecked() == bool(selected):
            return
        self.check.blockSignals(True)
        self.check.setChecked(bool(selected))
        self.check.blockSignals(False)

    def update_state(self, project: ProjectConfig, running: bool, snapshot: dict) -> None:
        status, label, tone, message = describe_project_state(project, running, snapshot)
        self.badge.update_state(label, tone)
        bg, fg, ic = ROW_STATE_STYLE.get(status, ROW_STATE_STYLE["stopped"])
        self.bubble.set_icon(ic if status not in ("disabled",) else "folder", fg, bg)
        info = snapshot.get("projects", {}).get(project.id, {})
        if not project.enabled:
            queue_label = ""
        elif not running:
            queue_label = "监听未启动"
        elif status == "syncing":
            queue_label = f"待传 {info.get('queued', 0)} 项"
        elif status == "waiting":
            queue_label = "自动重试中"
        elif status == "listening":
            queue_label = "实时监听"
        else:
            queue_label = message[:14] if message else ""
        self.queue_label.setText(queue_label)
        self.queue_label.setToolTip(message or "")
        self.switch.blockSignals(True)
        self.switch.setChecked(project.enabled)
        self.switch.blockSignals(False)


class ProjectsPage(QWidget):
    def __init__(self, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._rows: dict[str, ProjectRow] = {}
        self._selected: set[str] = set()
        self._query = ""
        self._build_ui()
        controller.config_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 16, 26, 20)
        root.setSpacing(14)
        self.header = PageHeader(
            "项目",
            "每个项目独立监听、独立配置忽略规则；启用或关闭单个项目不会影响其他项目。",
        )
        self.batch_start_btn = Button("批量启动", "secondary", "play")
        self.batch_stop_btn = Button("批量停止", "secondary", "stop")
        self.batch_start_btn.setToolTip("启用已勾选的项目；监听总开关未运行时同时开启监听")
        self.batch_stop_btn.setToolTip("关闭已勾选的项目，使其不再参与同步（不影响其他项目）")
        self.batch_start_btn.clicked.connect(self._on_batch_start)
        self.batch_stop_btn.clicked.connect(self._on_batch_stop)
        add_btn = Button("新建项目", "primary", "plus")
        add_btn.clicked.connect(self._open_add)
        self.header.add_action(self.batch_start_btn)
        self.header.add_action(self.batch_stop_btn)
        self.header.add_action(add_btn)
        root.addWidget(self.header)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(10)
        self.search = SearchEdit("搜索项目名称、本地路径、服务器或远端路径")
        self.search.setFixedWidth(330)
        self.search.textChanged.connect(self._on_search)
        self.summary_label = QLabel("")
        self.summary_label.setStyleSheet("font-size: 12px; color: #7C889D;")
        toolbar.addWidget(self.search)
        toolbar.addStretch(1)
        toolbar.addWidget(self.summary_label)
        root.addLayout(toolbar)

        self.stack = QStackedWidget()
        self.stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")

        empty_card = Card(padding=(20, 20, 20, 20))
        self.empty_state = EmptyState(
            "folder",
            "还没有同步项目",
            "新建一个项目，选择本地文件夹、目标服务器与服务器路径；启动监听后，文件变化会自动上传。",
            "新建项目",
            "plus",
        )
        if self.empty_state.button is not None:
            self.empty_state.button.clicked.connect(self._open_add)
        empty_card.body.addWidget(self.empty_state, 1)
        self.stack.addWidget(empty_card)

        table_card = Card(padding=(0, 0, 0, 0), spacing=0)
        header = QWidget()
        header.setObjectName("TableHeader")
        header.setAttribute(Qt.WA_StyledBackground, True)
        header.setFixedHeight(42)
        hh = QHBoxLayout(header)
        hh.setContentsMargins(16, 0, 16, 0)
        hh.setSpacing(0)
        lab_style = "font-size: 12px; font-weight: 600; color: #7B889D;"

        def cell(text: str, width: int | None = None, margins=(0, 0, 0, 0), align=Qt.AlignLeft) -> QWidget:
            wrap = QWidget()
            lay = QHBoxLayout(wrap)
            lay.setContentsMargins(*margins)
            lay.setSpacing(0)
            label = QLabel(text)
            label.setStyleSheet(lab_style)
            label.setAlignment(align | Qt.AlignVCenter)
            lay.addWidget(label, 1)
            if width is not None:
                wrap.setFixedWidth(width)
            return wrap

        sel_wrap = QWidget()
        sel_l = QHBoxLayout(sel_wrap)
        sel_l.setContentsMargins(0, 0, 0, 0)
        sel_l.setAlignment(Qt.AlignCenter)
        self.select_all = CheckBox(False)
        self.select_all.setToolTip("全选 / 取消全选当前列表中的项目")
        self.select_all.toggled.connect(self._on_toggle_all)
        sel_l.addWidget(self.select_all)
        sel_wrap.setFixedWidth(28)
        hh.addWidget(sel_wrap, 0)
        hh.addWidget(cell("项目", margins=(0, 0, 14, 0)), 5)
        hh.addWidget(cell("目标位置", margins=(0, 0, 14, 0)), 5)
        hh.addWidget(cell("监听状态", width=96, margins=(0, 0, 6, 0)), 0)
        hh.addWidget(cell("启用", width=64, margins=(0, 0, 8, 0), align=Qt.AlignCenter), 0)
        hh.addWidget(cell("操作", width=70, align=Qt.AlignCenter), 0)
        table_card.body.addWidget(header)
        table_card.body.addWidget(Divider())

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.list_container = QWidget()
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(0, 0, 4, 5)
        self.list_layout.setSpacing(0)
        self.no_match = QLabel("没有匹配的项目，试试其他关键词。")
        self.no_match.setAlignment(Qt.AlignCenter)
        self.no_match.setStyleSheet("color: #8A96AA; font-size: 13px; padding: 42px 0;")
        self.no_match.hide()
        self.list_layout.addWidget(self.no_match)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.list_container)
        table_card.body.addWidget(self.scroll, 1)
        self.stack.addWidget(table_card)
        root.addWidget(self.stack, 1)

    # ------------------------------------------------------------------ data
    def on_show(self) -> None:
        self._apply_filter()
        self.on_tick(self.controller.engine.snapshot())

    def refresh(self) -> None:
        projects = list(self.controller.store.projects)
        servers = {s.id: s for s in self.controller.store.servers}
        self._selected &= {p.id for p in projects}
        self._rows.clear()
        while self.list_layout.count() > 2:
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w is not None and w is not self.no_match:
                w.deleteLater()
        for idx, project in enumerate(projects):
            server = servers.get(project.server_id)
            row = ProjectRow(project, server.name if server else "服务器已删除", server is None)
            row.set_selected(project.id in self._selected)
            row.toggled.connect(self._on_toggle)
            row.selected_changed.connect(self._on_row_selected)
            row.edit_requested.connect(self._on_edit)
            row.delete_requested.connect(self._on_delete)
            self.list_layout.insertWidget(idx, row)
            self._rows[project.id] = row
        self.stack.setCurrentIndex(1 if projects else 0)
        self._apply_filter()
        self.on_tick(self.controller.engine.snapshot())

    def _visible_projects(self) -> list[ProjectConfig]:
        projects = self.controller.store.projects
        if not self._query:
            return list(projects)
        servers = {s.id: s for s in self.controller.store.servers}
        return [p for p in projects if self._query in self._haystack(p, servers)]

    def _selected_projects(self) -> list[ProjectConfig]:
        return [p for p in self.controller.store.projects if p.id in self._selected]

    def _haystack(self, project: ProjectConfig, servers: dict) -> str:
        srv = servers.get(project.server_id)
        parts = [project.name, project.local_path, project.remote_path, project.ignore_rules,
                 srv.name if srv else "", srv.host if srv else ""]
        return "\n".join(parts).casefold()

    def _on_search(self, text: str) -> None:
        self._query = text.strip().casefold()
        self._apply_filter()

    def _apply_filter(self) -> None:
        projects = self.controller.store.projects
        servers = {s.id: s for s in self.controller.store.servers}
        visible = 0
        for project in projects:
            row = self._rows.get(project.id)
            if row is None:
                continue
            match = not self._query or self._query in self._haystack(project, servers)
            row.setVisible(match)
            if match:
                visible += 1
        self.no_match.setVisible(bool(projects) and visible == 0)
        suffix = f" · 筛选出 {visible} 个" if self._query else ""
        self._summary_suffix = suffix
        self._update_selection_ui()

    def _update_selection_ui(self) -> None:
        visible_ids = [p.id for p in self._visible_projects()]
        chosen = [pid for pid in visible_ids if pid in self._selected]
        all_checked = bool(visible_ids) and len(chosen) == len(visible_ids)
        partial = bool(chosen) and not all_checked
        self.select_all.blockSignals(True)
        self.select_all.setChecked(all_checked)
        self.select_all.setPartial(partial)
        self.select_all.blockSignals(False)
        self.select_all.setEnabled(bool(visible_ids))

        projects = self.controller.store.projects
        enabled = sum(1 for p in projects if p.enabled)
        selected = self._selected_projects()
        sel_text = f" · 已选 {len(selected)} 个" if selected else ""
        suffix = getattr(self, "_summary_suffix", "")
        self.summary_label.setText(f"共 {len(projects)} 个项目 · {enabled} 个已启用{sel_text}{suffix}")
        self._refresh_batch_buttons()

    def _refresh_batch_buttons(self) -> None:
        running = self.controller.engine.is_running
        selected = self._selected_projects()
        has_sel = bool(selected)
        self.batch_start_btn.setEnabled(
            has_sel and (not running or any(not p.enabled for p in selected))
        )
        self.batch_stop_btn.setEnabled(has_sel and any(p.enabled for p in selected))

    def on_tick(self, snap: dict) -> None:
        running = bool(snap.get("running"))
        projects = {p.id: p for p in self.controller.store.projects}
        for pid, row in self._rows.items():
            project = projects.get(pid)
            if project is not None:
                row.update_state(project, running, snap)
        self._refresh_batch_buttons()
        enabled = sum(1 for p in projects.values() if p.enabled)
        running_count = int(snap.get("totals", {}).get("active_runtimes", 0)) if running else 0
        if running:
            self.header.set_subtitle(
                f"每个项目独立监听、独立配置忽略规则 · 当前 {running_count} 个项目正在监听，{enabled} 个已启用。"
            )
        else:
            self.header.set_subtitle(
                f"每个项目独立监听、独立配置忽略规则 · 监听未启动，{enabled} 个项目处于启用状态。"
            )

    # ------------------------------------------------------------------ selection
    def _on_row_selected(self, project_id: str, checked: bool) -> None:
        if checked:
            self._selected.add(project_id)
        else:
            self._selected.discard(project_id)
        self._update_selection_ui()

    def _on_toggle_all(self, checked: bool) -> None:
        for project in self._visible_projects():
            row = self._rows.get(project.id)
            if row is None:
                continue
            if checked:
                self._selected.add(project.id)
            else:
                self._selected.discard(project.id)
            row.set_selected(checked)
        self._update_selection_ui()

    # ------------------------------------------------------------------ actions
    def _toast(self, text: str) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.show_toast(text)

    def _open_add(self) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.open_new_project()

    def _on_batch_start(self) -> None:
        ids = [p.id for p in self._selected_projects()]
        if not ids:
            self._toast("请先勾选要启动的项目")
            return
        _ok, message = self.controller.start_projects(ids)
        self._toast(message)

    def _on_batch_stop(self) -> None:
        ids = [p.id for p in self._selected_projects()]
        if not ids:
            self._toast("请先勾选要停止的项目")
            return
        _ok, message = self.controller.stop_projects(ids)
        self._toast(message)

    def _on_toggle(self, project_id: str, enabled: bool) -> None:
        try:
            self.controller.set_project_enabled(project_id, enabled)
        except Exception as exc:  # noqa: BLE001
            self._toast(f"更新项目状态失败：{exc}")
            return
        project = self.controller.store.project_by_id(project_id)
        if project is not None:
            self._toast(f"已{'启用' if enabled else '关闭'}项目「{project.name}」")

    def _on_edit(self, project_id: str) -> None:
        project = self.controller.store.project_by_id(project_id)
        if project is None:
            return
        dlg = ProjectDialog(self.window(), self.controller.store, project)
        if dlg.exec() and dlg.saved_project is not None:
            self.controller.notify_config_changed()
            self._toast(f"项目「{dlg.saved_project.name}」已保存")

    def _on_delete(self, project_id: str) -> None:
        project = self.controller.store.project_by_id(project_id)
        if project is None:
            return
        ok = ConfirmDialog.ask(
            self.window(),
            "删除项目",
            f"确定要删除项目「{project.name}」吗？",
            "删除后将立即停止监听此项目；本地文件与服务器上的文件不会被删除，此操作不可恢复。",
            "删除",
        )
        if not ok:
            return
        try:
            self.controller.store.delete_project(project_id)
        except Exception as exc:  # noqa: BLE001
            ConfirmDialog.inform(self.window(), "删除失败", str(exc))
            return
        self.controller.notify_config_changed()
        self._toast(f"项目「{project.name}」已删除")
