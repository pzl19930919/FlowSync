"""同步记录页：本次运行期间的上传、删除与系统事件明细。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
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


def _time_short(ts: str) -> str:
    return ts[11:19] if len(ts) >= 19 else ts


class HistoryPage(QWidget):
    def __init__(self, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._level = "all"
        self._query = ""
        self._build_ui()
        controller.activity_received.connect(self._on_activity)
        controller.activities_cleared.connect(self._render_all)
        self._render_all()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 16, 26, 20)
        root.setSpacing(14)
        self.header = PageHeader(
            "同步记录",
            "展示本次运行期间的上传、删除与系统事件；完整运行日志同时写入配置目录下的 logs/flowsync.log。",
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
            "启动监听后，文件上传、远端删除、失败重试与系统事件都会记录在这里。",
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
        hl.addStretch(1)
        hl.addWidget(self.filter_hint)
        self.table_card.body.addWidget(header)
        self.table_card.body.addWidget(Divider())

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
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
        self.table.setColumnWidth(0, 96)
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
        stack_layout.addWidget(self.table_card, 1)
        root.addWidget(self.stack, 1)

    # ------------------------------------------------------------------ filtering
    def _on_search(self, text: str) -> None:
        self._query = text.strip().casefold()
        self._render_all()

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
        acts = [a for a in reversed(self.controller.activities) if self._matches(a)]
        self.table.setRowCount(0)
        for idx, act in enumerate(acts):
            self._insert_row(idx, act)
        self._update_visibility(len(acts), len(self.controller.activities))

    def _on_activity(self, act: dict) -> None:
        if not self._matches(act):
            self._update_count_only()
            return
        if self.table.rowCount() == 0:
            self.table.setRowCount(0)
        self._insert_row(0, act)
        self._update_visibility(self.table.rowCount(), len(self.controller.activities))
        self.table.scrollToTop()

    def _update_count_only(self) -> None:
        total = len(self.controller.activities)
        if self._level == "all" and not self._query:
            self.count_badge.update_state(f"共 {total} 条", "neutral")
        else:
            self.count_badge.update_state(f"显示 {self.table.rowCount()} / {total} 条", "neutral")

    def _update_visibility(self, shown: int, total: int) -> None:
        has_any = total > 0
        self.empty_card.setVisible(not has_any)
        self.table_card.setVisible(has_any)
        self.table.setVisible(shown > 0)
        self.no_match.setVisible(has_any and shown == 0)
        self.clear_btn.setEnabled(has_any)
        if self._level == "all" and not self._query:
            self.count_badge.update_state(f"共 {total} 条", "neutral")
            self.filter_hint.setText("")
        else:
            self.count_badge.update_state(f"显示 {shown} / {total} 条", "neutral")
            self.filter_hint.setText("已按筛选条件过滤")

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

    def _clear(self) -> None:
        if not self.controller.activities:
            return
        ok = ConfirmDialog.ask(
            self.window(),
            "清空同步记录",
            "确定要清空当前界面中的同步记录吗？",
            "只会清空本次运行在界面中展示的记录，不会删除日志文件，也不会影响已同步的文件。",
            "清空",
        )
        if not ok:
            return
        self.controller.clear_activities()
        if self.controller.main_window is not None:
            self.controller.main_window.show_toast("同步记录已清空")
