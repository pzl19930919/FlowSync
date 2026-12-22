"""同步记录页：从本地 SQLite 数据库分页展示上传、删除与系统事件明细。"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.engine import human_size
from ..controller import AppController
from ..dialogs import ConfirmDialog
from ..widgets import (
    Badge,
    Button,
    Card,
    Divider,
    EmptyState,
    PageHeader,
    SearchEdit,
    SelectBox,
)

LEVEL_BADGE = {
    "success": ("成功", "success"),
    "warning": ("警告", "warning"),
    "error": ("失败", "danger"),
    "info": ("信息", "info"),
}

COLUMNS = ["时间", "状态", "项目", "文件", "大小", "耗时", "详情"]

# 单次从数据库加载的记录条数；记录较多时可通过“加载更多”继续向前翻页
PAGE_SIZE = 200


class _HistoryTable(QTableWidget):
    """支持 Ctrl+C / Ctrl+Insert 复制选中行的表格。"""

    copy_requested = Signal()

    def keyPressEvent(self, event):  # noqa: N802
        if event.matches(QKeySequence.Copy) or (
            event.key() == Qt.Key_Insert and bool(event.modifiers() & Qt.ControlModifier)
        ):
            self.copy_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


def _time_short(ts: str) -> str:
    if len(ts) >= 19:
        if ts[:10] == datetime.now().strftime("%Y-%m-%d"):
            return ts[11:19]
        return ts[5:16]
    return ts


class HistoryPage(QWidget):
    def __init__(self, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._level = "all"
        self._query = ""
        self._total = 0
        self._matched = 0
        self._loaded = 0
        self._build_ui()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(160)
        self._search_timer.timeout.connect(self._render_all)
        controller.activity_received.connect(self._on_activity)
        controller.activities_cleared.connect(self._render_all)
        self._render_all()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 16, 26, 20)
        root.setSpacing(14)
        self.header = PageHeader(
            "同步记录",
            "同步明细保存在本地 SQLite 数据库（flowsync.db）中，重启后仍可查看；logs/flowsync.log 仅记录系统操作日志。",
        )
        self.clear_btn = Button("清空记录", "secondary", "trash")
        self.clear_btn.clicked.connect(self._clear)
        self.header.add_action(self.clear_btn)
        root.addWidget(self.header)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(10)
        self.search = SearchEdit("搜索文件、项目或消息内容")
        self.search.setFixedWidth(300)
        self.search.textChanged.connect(self._on_search)
        self.level_combo = SelectBox()
        self.level_combo.setFixedWidth(132)
        for label, key in (("全部状态", "all"), ("成功", "success"), ("警告", "warning"), ("失败", "error"), ("信息", "info")):
            self.level_combo.addItem(label, key)
        self.level_combo.currentIndexChanged.connect(self._on_level)
        self.count_badge = Badge("共 0 条", "neutral")
        bar.addWidget(self.search)
        bar.addWidget(self.level_combo)
        bar.addWidget(self.count_badge)
        bar.addStretch(1)
        root.addLayout(bar)

        self.stack = QWidget()
        stack_layout = QVBoxLayout(self.stack)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        stack_layout.setSpacing(0)

        self.empty_card = Card(padding=(20, 20, 20, 20))
        self.empty_state = EmptyState(
            "activity",
            "暂无同步记录",
            "启动监听后，文件上传、远端删除、失败重试与系统事件都会保存到这里，重启软件后依然可以查看。",
        )
        self.empty_card.body.addWidget(self.empty_state, 1)
        stack_layout.addWidget(self.empty_card)

        self.table_card = Card(padding=(0, 0, 0, 0), spacing=0)
        header = QWidget()
        header.setObjectName("TableHeader")
        header.setAttribute(Qt.WA_StyledBackground, True)
        header.setFixedHeight(40)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 0, 16, 0)
        htext = QLabel("事件明细")
        htext.setStyleSheet("font-size: 12px; font-weight: 600; color: #7B889D;")
        hl.addWidget(htext)
        self.filter_hint = QLabel("")
        self.filter_hint.setStyleSheet("font-size: 11px; color: #93A0B4;")
        self.copy_hint = QLabel("选中记录后 Ctrl+C 或右键复制")
        self.copy_hint.setStyleSheet("font-size: 11px; color: #A2ADBE;")
        hl.addStretch(1)
        hl.addWidget(self.copy_hint)
        hl.addSpacing(10)
        hl.addWidget(self.filter_hint)
        self.table_card.body.addWidget(header)
        self.table_card.body.addWidget(Divider())

        self.table = _HistoryTable(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.ClickFocus)
        self.table.setToolTip("单击选中一行，按住 Ctrl / Shift 可多选；按 Ctrl+C 或右键复制选中记录")
        self.table.copy_requested.connect(self._copy_selected)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_table_menu)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideRight)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        hh = self.table.horizontalHeader()
        hh.setFixedHeight(40)
        hh.setHighlightSections(False)
        hh.setStretchLastSection(True)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.Interactive)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        hh.setSectionResizeMode(5, QHeaderView.Fixed)
        hh.setSectionResizeMode(6, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 108)
        self.table.setColumnWidth(1, 80)
        self.table.setColumnWidth(2, 122)
        self.table.setColumnWidth(3, 184)
        self.table.setColumnWidth(4, 82)
        self.table.setColumnWidth(5, 82)
        self.table_card.body.addWidget(self.table, 1)

        self.no_match = QLabel("没有符合筛选条件的记录，试试调整关键词或状态。")
        self.no_match.setAlignment(Qt.AlignCenter)
        self.no_match.setStyleSheet("color: #8A96AA; font-size: 13px; padding: 46px 0;")
        self.no_match.hide()
        self.table_card.body.addWidget(self.no_match)

        self.more_bar = QWidget()
        mb = QHBoxLayout(self.more_bar)
        mb.setContentsMargins(16, 10, 16, 10)
        mb.setSpacing(10)
        self.more_hint = QLabel("")
        self.more_hint.setStyleSheet("font-size: 12px; color: #8A96AA;")
        self.more_btn = Button("加载更多", "secondary", "chevron-down", height=30, icon_size=13)
        self.more_btn.clicked.connect(self._load_more)
        mb.addWidget(self.more_hint)
        mb.addStretch(1)
        mb.addWidget(self.more_btn)
        self.more_bar.hide()
        self.table_card.body.addWidget(self.more_bar)

        stack_layout.addWidget(self.table_card, 1)
        root.addWidget(self.stack, 1)

    # ------------------------------------------------------------------ data access
    def _fetch(self, limit: int, offset: int) -> tuple[list[dict], int]:
        store = self.controller.activity_store
        if store is None:
            # 数据库不可用时的兜底：使用内存中的最近记录
            rows = [a for a in reversed(self.controller.activities) if self._matches(a)]
            return rows[offset:offset + limit], len(rows)
        try:
            return store.query(level=self._level, keyword=self._query, limit=limit, offset=offset)
        except Exception:
            return [], 0

    def _total_count(self) -> int:
        store = self.controller.activity_store
        if store is None:
            return len(self.controller.activities)
        try:
            return store.count()
        except Exception:
            return 0

    # ------------------------------------------------------------------ filtering
    def _on_search(self, text: str) -> None:
        self._query = text.strip().casefold()
        self._search_timer.start()

    def _on_level(self, index: int) -> None:
        self._level = self.level_combo.itemData(index) or "all"
        self._render_all()

    def _matches(self, act: dict) -> bool:
        if self._level != "all" and act.get("level") != self._level:
            return False
        if not self._query:
            return True
        hay = "\n".join(
            str(act.get(k, "")) for k in ("message", "project_name", "rel_path", "action", "level")
        ).casefold()
        return self._query in hay

    # ------------------------------------------------------------------ rendering
    def _render_all(self) -> None:
        rows, matched = self._fetch(PAGE_SIZE, 0)
        self._total = self._total_count()
        self._matched = matched
        self.table.setRowCount(0)
        for idx, act in enumerate(rows):
            self._insert_row(idx, act)
        self._loaded = len(rows)
        self._update_visibility()

    def _load_more(self) -> None:
        if self._loaded >= self._matched:
            return
        rows, matched = self._fetch(PAGE_SIZE, self._loaded)
        self._matched = matched
        if not rows:
            self._loaded = self._matched
            self._update_visibility()
            return
        start = self.table.rowCount()
        for offset, act in enumerate(rows):
            self._insert_row(start + offset, act)
        self._loaded += len(rows)
        self._update_visibility()

    def _on_activity(self, act: dict) -> None:
        self._total += 1
        if not self._matches(act):
            self._update_visibility()
            return
        self._matched += 1
        self._insert_row(0, act)
        self._loaded += 1
        self._update_visibility()
        self.table.scrollToTop()

    def _update_visibility(self) -> None:
        has_any = self._total > 0
        self.empty_card.setVisible(not has_any)
        self.table_card.setVisible(has_any)
        self.table.setVisible(self._loaded > 0)
        self.no_match.setVisible(has_any and self._matched == 0)
        self.more_bar.setVisible(has_any and self._matched > 0)
        self.clear_btn.setEnabled(has_any)
        filtered = self._level != "all" or bool(self._query)
        if filtered:
            self.count_badge.update_state(f"匹配 {self._matched} · 共 {self._total} 条", "neutral")
            self.filter_hint.setText("已按筛选条件过滤")
        else:
            self.count_badge.update_state(f"共 {self._total} 条", "neutral")
            self.filter_hint.setText("")
        if has_any and self._matched > 0:
            remaining = max(0, self._matched - self._loaded)
            if remaining > 0:
                self.more_hint.setText(f"已显示 {self._loaded} 条，还有 {remaining} 条更早的记录")
                self.more_btn.setVisible(True)
            else:
                self.more_hint.setText(f"已显示全部 {self._loaded} 条记录")
                self.more_btn.setVisible(False)

    def _make_item(self, text: str, color: str = "#33415C", mono: bool = False, tooltip: str = "") -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setForeground(QColor(color))
        font = QFont("Consolas" if mono else "Microsoft YaHei UI")
        font.setPixelSize(12)
        item.setFont(font)
        item.setToolTip(tooltip or text)
        return item

    def _insert_row(self, row: int, act: dict) -> None:
        self.table.insertRow(row)
        ts = act.get("ts", "")
        item_time = self._make_item(_time_short(ts), "#7C889D", mono=True, tooltip=ts)
        item_time.setData(Qt.UserRole, act)
        self.table.setItem(row, 0, item_time)

        label, tone = LEVEL_BADGE.get(act.get("level", "info"), ("信息", "info"))
        badge = Badge(label, tone)
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(12, 0, 4, 0)
        wl.setSpacing(0)
        wl.addWidget(badge, 0, Qt.AlignVCenter)
        wl.addStretch(1)
        self.table.setCellWidget(row, 1, wrap)

        project = act.get("project_name") or "系统"
        self.table.setItem(row, 2, self._make_item(project, "#33415C"))
        action = act.get("action", "system")
        rel = act.get("rel_path") or ""
        if rel:
            file_item = self._make_item(rel, "#2A3854", mono=True)
        else:
            file_item = self._make_item("—", "#A6B1C3", mono=True, tooltip="")
        self.table.setItem(row, 3, file_item)

        size = int(act.get("size", 0) or 0)
        if action == "upload" and size > 0:
            size_item = self._make_item(human_size(size), "#53617A", mono=True)
        else:
            size_item = self._make_item("—", "#A6B1C3", mono=True, tooltip="")
        self.table.setItem(row, 4, size_item)

        dur = float(act.get("duration_ms", 0) or 0)
        if action == "upload" and dur > 0:
            dur_text = f"{dur / 1000:.2f} s" if dur >= 1000 else f"{dur:.0f} ms"
            dur_item = self._make_item(dur_text, "#53617A", mono=True)
        else:
            dur_item = self._make_item("—", "#A6B1C3", mono=True, tooltip="")
        self.table.setItem(row, 5, dur_item)

        message = act.get("message", "") or ""
        self.table.setItem(row, 6, self._make_item(message, "#53617A", tooltip=message))

    # ------------------------------------------------------------------ copy support
    @staticmethod
    def _row_size_text(act: dict) -> str:
        action = act.get("action", "system")
        size = int(act.get("size", 0) or 0)
        if action == "upload" and size > 0:
            return human_size(size)
        return ""

    @staticmethod
    def _row_duration_text(act: dict) -> str:
        action = act.get("action", "system")
        dur = float(act.get("duration_ms", 0) or 0)
        if action == "upload" and dur > 0:
            return f"{dur / 1000:.2f} s" if dur >= 1000 else f"{dur:.0f} ms"
        return ""

    @staticmethod
    def _row_texts(act: dict) -> list[str]:
        label, _tone = LEVEL_BADGE.get(act.get("level", "info"), ("信息", "info"))
        return [
            str(act.get("ts", "") or ""),
            label,
            str(act.get("project_name") or "系统"),
            str(act.get("rel_path") or ""),
            HistoryPage._row_size_text(act),
            HistoryPage._row_duration_text(act),
            str(act.get("message", "") or ""),
        ]

    def _act_at_row(self, row: int) -> dict | None:
        item = self.table.item(row, 0)
        if item is None:
            return None
        data = item.data(Qt.UserRole)
        return data if isinstance(data, dict) else None

    def _selected_rows(self) -> list[int]:
        model = self.table.selectionModel()
        if model is None:
            return []
        return sorted({index.row() for index in model.selectedRows()})

    def _selected_acts(self) -> list[dict]:
        acts = []
        for row in self._selected_rows():
            act = self._act_at_row(row)
            if act is not None:
                acts.append(act)
        return acts

    def _toast(self, text: str) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.show_toast(text)

    def _copy_selected(self) -> None:
        """把选中的记录按行、以制表符分隔复制到剪贴板（可直接粘贴到 Excel）。"""
        acts = self._selected_acts()
        if not acts:
            self._toast("请先在表格中选中要复制的记录")
            return
        text = "\n".join("\t".join(self._row_texts(act)) for act in acts)
        QApplication.clipboard().setText(text)
        self._toast(f"已复制 {len(acts)} 条记录")

    def _copy_selected_field(self, field: str) -> None:
        acts = self._selected_acts()
        values = [str(act.get(field, "") or "") for act in acts]
        values = [v for v in values if v]
        if not values:
            self._toast("选中的记录没有可复制的该项内容")
            return
        QApplication.clipboard().setText("\n".join(values))
        self._toast(f"已复制 {len(values)} 条" + ("文件路径" if field == "rel_path" else "详情消息"))

    def _open_table_menu(self, pos) -> None:
        index = self.table.indexAt(pos)
        row = index.row() if index.isValid() else -1
        if row >= 0 and row not in self._selected_rows():
            # 右键未选中的行时先选中它，符合常见表格操作习惯
            self.table.clearSelection()
            self.table.selectRow(row)
        rows = self._selected_rows()
        menu = QMenu(self)
        act_rows = menu.addAction(f"复制选中记录（{len(rows)} 行）" if rows else "复制选中记录")
        act_rows.setEnabled(bool(rows))
        act_path = menu.addAction("复制文件路径")
        act_path.setEnabled(any((self._act_at_row(r) or {}).get("rel_path") for r in rows))
        act_msg = menu.addAction("复制详情消息")
        act_msg.setEnabled(any((self._act_at_row(r) or {}).get("message") for r in rows))
        menu.addSeparator()
        act_all = menu.addAction(f"全选（当前已加载 {self.table.rowCount()} 行）")
        act_all.setEnabled(self.table.rowCount() > 0)
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is act_rows:
            self._copy_selected()
        elif chosen is act_path:
            self._copy_selected_field("rel_path")
        elif chosen is act_msg:
            self._copy_selected_field("message")
        elif chosen is act_all:
            self.table.selectAll()

    def _clear(self) -> None:
        if self._total <= 0:
            return
        ok = ConfirmDialog.ask(
            self.window(),
            "清空同步记录",
            f"确定要清空全部 {self._total} 条同步记录吗？",
            "将删除本地 SQLite 数据库（flowsync.db）中保存的全部同步记录，包括本次运行与历史记录；"
            "不会删除系统日志文件，也不会影响已同步的文件。此操作不可恢复。",
            "清空",
        )
        if not ok:
            return
        removed = self.controller.clear_activities()
        if self.controller.main_window is not None:
            self.controller.main_window.show_toast(f"同步记录已清空（共 {removed} 条）")
