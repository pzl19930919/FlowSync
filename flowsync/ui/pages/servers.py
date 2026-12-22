"""服务器管理页：卡片列表、连接测试、新增/编辑/删除。"""

from __future__ import annotations

import copy

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.config_store import ConfigError, ConfigStore
from ...core.models import ServerConfig, TestResult
from ...core.sftp import test_connection
from .. import theme
from ..controller import AppController
from ..async_task import run_async
from ..dialogs import ConfirmDialog, ServerDialog
from ..widgets import (
    Badge,
    Button,
    Card,
    ElidedLabel,
    EmptyState,
    IconBubble,
    IconButton,
    PageHeader,
)


def _test_worker(server_id: str, server: ServerConfig):
    try:
        return server_id, test_connection(server, 8.0)
    except Exception as exc:  # noqa: BLE001
        return server_id, TestResult(ok=False, message=str(exc) or exc.__class__.__name__)


class ServerCard(QFrame):
    test_requested = Signal(str)
    edit_requested = Signal(str)
    delete_requested = Signal(str)

    def __init__(self, server: ServerConfig, project_count: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.server_id = server.id
        self.setObjectName("Card")
        self.setFixedHeight(196)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(11)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(11)
        bubble = IconBubble("server", size=42, bg=theme.PRIMARY_SOFT, fg=theme.PRIMARY, icon_size=20)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        name = ElidedLabel(server.name, Qt.ElideRight)
        name.setStyleSheet("font-size: 15px; font-weight: 700; color: #14203A;")
        endpoint = f"{server.host}:{server.port}"
        host = ElidedLabel(endpoint, Qt.ElideMiddle)
        host.setStyleSheet("font-family: 'Consolas', 'Microsoft YaHei UI', monospace; font-size: 12px; color: #7C889D;")
        texts.addWidget(name)
        texts.addWidget(host)
        self.badge = Badge("未测试", "neutral")
        top.addWidget(bubble, 0, Qt.AlignVCenter)
        top.addLayout(texts, 1)
        top.addWidget(self.badge, 0, Qt.AlignTop)
        root.addLayout(top)

        strip = QFrame()
        strip.setObjectName("InsetCard")
        strip.setFixedHeight(52)
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(14, 8, 14, 8)
        sl.setSpacing(12)
        self._add_stat(sl, "用户名", server.username)
        self._add_sep(sl)
        self._add_stat(sl, "密码", "•" * max(6, min(12, len(server.password or ""))))
        self._add_sep(sl)
        self._add_stat(sl, "引用项目", f"{project_count} 个", value_color=theme.PRIMARY if project_count else "#33415C")
        root.addWidget(strip)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(6)
        self.test_btn = Button("测试连接", "secondary", "wifi", height=32, min_width=108)
        self.test_btn.clicked.connect(lambda: self.test_requested.emit(self.server_id))
        self.result_label = ElidedLabel("尚未测试连接", Qt.ElideRight)
        self.result_label.setStyleSheet("font-size: 12px; color: #8A96AA;")
        edit_btn = IconButton("edit", "编辑服务器", size=32, icon_size=15)
        delete_btn = IconButton("trash", "删除服务器", tone="danger", size=32, icon_size=15)
        edit_btn.clicked.connect(lambda: self.edit_requested.emit(self.server_id))
        delete_btn.clicked.connect(lambda: self.delete_requested.emit(self.server_id))
        bottom.addWidget(self.test_btn)
        bottom.addWidget(self.result_label, 1)
        bottom.addWidget(edit_btn)
        bottom.addWidget(delete_btn)
        root.addLayout(bottom)

    @staticmethod
    def _add_stat(layout: QHBoxLayout, label: str, value: str, value_color: str = "#33415C") -> None:
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        cap = QLabel(label)
        cap.setStyleSheet("font-size: 11px; color: #93A0B4;")
        val = ElidedLabel(value, Qt.ElideRight)
        val.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {value_color};")
        col.addWidget(cap)
        col.addWidget(val)
        layout.addLayout(col, 1)

    @staticmethod
    def _add_sep(layout: QHBoxLayout) -> None:
        sep = QFrame()
        sep.setFixedWidth(1)
        sep.setStyleSheet("background-color: #E4EAF3; border: none;")
        layout.addWidget(sep)

    def set_test_state(self, state: str, result: TestResult | None = None) -> None:
        """state: idle | testing | ok | fail"""
        if state == "testing":
            self.badge.update_state("测试中", "info")
            self.result_label.setText("正在连接服务器…")
            self.result_label.setToolTip("正在连接服务器…")
            self.result_label.setStyleSheet("font-size: 12px; color: #2F6FED;")
            self.test_btn.setEnabled(False)
            self.test_btn.setText("测试中…")
        elif state == "ok" and result is not None:
            self.badge.update_state("连接成功", "success")
            home = f" · 主目录 {result.home}" if result.home else ""
            text = f"连接成功 · {result.latency_ms} ms{home}"
            self.result_label.setText(text)
            self.result_label.setToolTip(text)
            self.result_label.setStyleSheet("font-size: 12px; color: #0B8A62;")
            self.test_btn.setEnabled(True)
            self.test_btn.setText("测试连接")
        elif state == "fail" and result is not None:
            self.badge.update_state("连接失败", "danger")
            text = f"失败：{result.message}"
            self.result_label.setText(text)
            self.result_label.setToolTip(text)
            self.result_label.setStyleSheet("font-size: 12px; color: #C9373D;")
            self.test_btn.setEnabled(True)
            self.test_btn.setText("测试连接")
        else:
            self.badge.update_state("未测试", "neutral")
            self.result_label.setText("尚未测试连接")
            self.result_label.setToolTip("尚未测试连接")
            self.result_label.setStyleSheet("font-size: 12px; color: #8A96AA;")
            self.test_btn.setEnabled(True)
            self.test_btn.setText("测试连接")


class ServersPage(QWidget):
    def __init__(self, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._cards: dict[str, ServerCard] = {}
        self._test_states: dict[str, tuple[str, TestResult | None]] = {}
        self._cols = 2
        self._build_ui()
        controller.config_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 16, 26, 20)
        root.setSpacing(14)
        self.header = PageHeader(
            "服务器",
            "管理 SFTP 连接信息。密码使用 Windows DPAPI 加密保存，仅当前系统用户可解密。",
        )
        add_btn = Button("新增服务器", "primary", "plus")
        add_btn.clicked.connect(self._open_add)
        self.header.add_action(add_btn)
        root.addWidget(self.header)

        self.stack = QStackedWidget()
        self.stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")

        empty_card = Card(padding=(20, 20, 20, 20))
        self.empty_state = EmptyState(
            "server",
            "还没有添加服务器",
            "添加支持 SFTP 的服务器并测试连接，之后即可在项目中选用，并浏览服务器目录。",
            "新增服务器",
            "plus",
        )
        if self.empty_state.button is not None:
            self.empty_state.button.clicked.connect(self._open_add)
        empty_card.body.addWidget(self.empty_state, 1)
        self.stack.addWidget(empty_card)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.grid_container = QWidget()
        outer = QVBoxLayout(self.grid_container)
        outer.setContentsMargins(0, 0, 4, 0)
        outer.setSpacing(0)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(14)
        outer.addLayout(self.grid)
        outer.addStretch(1)
        self.scroll.setWidget(self.grid_container)
        self.stack.addWidget(self.scroll)
        root.addWidget(self.stack, 1)

    # ------------------------------------------------------------------ refresh / layout
    def on_show(self) -> None:
        QTimer.singleShot(0, self._relayout)

    def refresh(self) -> None:
        servers = list(self.controller.store.servers)
        counts = {s.id: len(self.controller.store.projects_using_server(s.id)) for s in servers}
        existing_ids = {s.id for s in servers}
        self._test_states = {k: v for k, v in self._test_states.items() if k in existing_ids}
        self._cards.clear()
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for server in servers:
            card = ServerCard(server, counts[server.id])
            if server.id in self._test_states:
                state, result = self._test_states[server.id]
                card.set_test_state(state, result)
            card.test_requested.connect(self._on_test_requested)
            card.edit_requested.connect(self._on_edit)
            card.delete_requested.connect(self._on_delete)
            self._cards[server.id] = card
        self.stack.setCurrentIndex(1 if servers else 0)
        self._cols = 0
        QTimer.singleShot(0, self._relayout)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(0, self._relayout)

    def _target_cols(self) -> int:
        width = self.scroll.viewport().width() if self.scroll.isVisible() else max(0, self.width() - 60)
        return 2 if width >= 760 else 1

    def _relayout(self) -> None:
        cols = self._target_cols()
        if cols == self._cols and self.grid.count() == len(self._cards):
            return
        self._cols = cols
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(self.grid_container)
        for idx, card in enumerate(self._cards.values()):
            self.grid.addWidget(card, idx // cols, idx % cols)
        for c in range(2):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)
        if not self._cards:
            self.grid.setColumnStretch(0, 1)

    # ------------------------------------------------------------------ actions
    def _toast(self, text: str) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.show_toast(text)

    def _open_add(self) -> None:
        dlg = ServerDialog(self.window(), self.controller.store)
        if dlg.exec() and dlg.saved_server is not None:
            self._test_states.pop(dlg.saved_server.id, None)
            self.controller.notify_config_changed()
            self._toast(f"已添加服务器「{dlg.saved_server.name}」")

    def _on_edit(self, server_id: str) -> None:
        server = self.controller.store.server_by_id(server_id)
        if server is None:
            return
        dlg = ServerDialog(self.window(), self.controller.store, server)
        if dlg.exec() and dlg.saved_server is not None:
            self._test_states.pop(server_id, None)
            self.controller.notify_config_changed()
            self._toast(f"服务器「{dlg.saved_server.name}」已更新")

    def _on_delete(self, server_id: str) -> None:
        server = self.controller.store.server_by_id(server_id)
        if server is None:
            return
        used = self.controller.store.projects_using_server(server_id)
        if used:
            names = "、".join(p.name for p in used[:4])
            more = f" 等 {len(used)} 个项目" if len(used) > 4 else f"（{names}）"
            ConfirmDialog.inform(
                self.window(),
                "无法删除服务器",
                f"「{server.name}」正被 {more}使用。",
                "请先到「项目」页面修改这些项目的目标服务器，或删除对应项目后再试。",
            )
            return
        ok = ConfirmDialog.ask(
            self.window(),
            "删除服务器",
            f"确定要删除服务器「{server.name}」吗？",
            f"{server.username}@{server.host}:{server.port} · 删除后不可恢复，需要重新添加才能使用。",
            "删除",
        )
        if not ok:
            return
        try:
            self.controller.store.delete_server(server_id)
        except ConfigError as exc:
            ConfirmDialog.inform(self.window(), "无法删除服务器", str(exc))
            return
        self._test_states.pop(server_id, None)
        self.controller.notify_config_changed()
        self._toast(f"服务器「{server.name}」已删除")

    def _on_test_requested(self, server_id: str) -> None:
        server = self.controller.store.server_by_id(server_id)
        if server is None:
            return
        current = self._test_states.get(server_id)
        if current is not None and current[0] == "testing":
            return
        self._test_states[server_id] = ("testing", None)
        card = self._cards.get(server_id)
        if card is not None:
            card.set_test_state("testing")
        run_async(_test_worker, self._on_test_result, None, None, server_id, copy.deepcopy(server))

    def _on_test_result(self, payload) -> None:
        server_id, result = payload
        if self.controller.store.server_by_id(server_id) is None:
            self._test_states.pop(server_id, None)
            return
        state = "ok" if result.ok else "fail"
        self._test_states[server_id] = (state, result)
        card = self._cards.get(server_id)
        if card is not None:
            card.set_test_state(state, result)
