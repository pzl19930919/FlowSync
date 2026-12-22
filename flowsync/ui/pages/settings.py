"""设置页：开机自启动、保存防抖、内置策略说明与数据目录。"""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ... import __version__
from ...core.autostart import (
    AutostartError,
    disable_autostart,
    enable_autostart,
    is_autostart_enabled,
)
from ...core.config_store import ConfigError
from ...paths import activity_db_path, data_dir, log_dir
from .. import theme
from ..controller import AppController
from ..widgets import (
    Badge,
    Button,
    Card,
    ElidedLabel,
    IconBubble,
    IconButton,
    PageHeader,
    ToggleSwitch,
)

STRATEGIES = [
    ("事件驱动监听", "基于系统文件变化事件，不做周期性全量扫描；多项目、大目录同样轻量。"),
    ("指纹去重", "以文件大小与修改时间作为指纹，内容未变化时跳过，避免重复上传。"),
    ("原子上传", "先写入同目录临时文件，再原子重命名，服务器不会读到半截文件。"),
    ("失败自动重试", "单文件失败指数退避重试；连接故障统一退避，网络恢复后自动继续。"),
]


class SettingsPage(QWidget):
    def __init__(self, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._setting_auto = False
        self._loading = False
        self._build_ui()
        controller.config_changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 16, 26, 20)
        root.setSpacing(14)
        self.header = PageHeader(
            "设置",
            "管理开机自启动、同步防抖策略与本地数据；所有修改即时保存到本机配置文件。",
        )
        root.addWidget(self.header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 2, 6, 4)
        col.setSpacing(14)

        # ---------------- 开机自启动
        auto_card = Card(padding=(20, 18, 20, 18), spacing=0)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        row.addWidget(IconBubble("power", size=44, bg=theme.PRIMARY_SOFT, fg=theme.PRIMARY, icon_size=21), 0, Qt.AlignTop)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(4)
        title = QLabel("开机自动启动")
        title.setObjectName("SectionTitle")
        desc = QLabel(
            "开启后，登录 Windows 会自动在系统托盘启动 FlowSync 并开启同步；已关闭或已禁用的项目不参与同步。"
            "启动时不弹出主窗口，可随时从托盘图标打开主界面。"
        )
        desc.setObjectName("Muted")
        desc.setWordWrap(True)
        self.autostart_status = QLabel("")
        self.autostart_status.setStyleSheet("font-size: 12px; color: #7C889D;")
        self.autostart_status.setWordWrap(True)
        texts.addWidget(title)
        texts.addWidget(desc)
        texts.addWidget(self.autostart_status)
        self.autostart_switch = ToggleSwitch()
        self.autostart_switch.setToolTip("开启或关闭开机自动启动")
        self.autostart_switch.toggled.connect(self._on_autostart_toggled)
        row.addLayout(texts, 1)
        row.addWidget(self.autostart_switch, 0, Qt.AlignTop)
        auto_card.body.addLayout(row)
        col.addWidget(auto_card)

        # ---------------- 保存防抖
        debounce_card = Card(padding=(20, 18, 20, 18), spacing=12)
        dhead = QHBoxLayout()
        dhead.setContentsMargins(0, 0, 0, 0)
        dhead.setSpacing(14)
        dhead.addWidget(IconBubble("clock", size=44, bg="#EEF6FF", fg="#2F6FED", icon_size=21), 0, Qt.AlignTop)
        dtexts = QVBoxLayout()
        dtexts.setContentsMargins(0, 0, 0, 0)
        dtexts.setSpacing(4)
        dtitle = QLabel("保存防抖延迟")
        dtitle.setObjectName("SectionTitle")
        ddesc = QLabel(
            "文件最后一次变化后等待多久再开始上传。窗口内的连续写入会合并为一次上传，"
            "既避免重复传输，也能减少服务器压力。"
        )
        ddesc.setObjectName("Muted")
        ddesc.setWordWrap(True)
        dtexts.addWidget(dtitle)
        dtexts.addWidget(ddesc)
        dhead.addLayout(dtexts, 1)
        debounce_card.body.addLayout(dhead)

        ctrl = QHBoxLayout()
        ctrl.setContentsMargins(58, 0, 0, 0)
        ctrl.setSpacing(8)
        self.minus_btn = IconButton("minus", "减少 100 ms", size=36, icon_size=16)
        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(200, 5000)
        self.debounce_spin.setSingleStep(100)
        self.debounce_spin.setSuffix(" ms")
        self.debounce_spin.setFixedWidth(112)
        self.debounce_spin.setAlignment(Qt.AlignCenter)
        self.debounce_spin.valueChanged.connect(self._on_debounce_changed)
        self.plus_btn = IconButton("plus", "增加 100 ms", size=36, icon_size=16)
        self.apply_btn = Button("应用", "primary", height=36, min_width=76)
        self.minus_btn.clicked.connect(lambda: self._step_debounce(-100))
        self.plus_btn.clicked.connect(lambda: self._step_debounce(100))
        self.apply_btn.clicked.connect(self._apply_debounce)
        ctrl.addWidget(self.minus_btn)
        ctrl.addWidget(self.debounce_spin)
        ctrl.addWidget(self.plus_btn)
        ctrl.addSpacing(4)
        ctrl.addWidget(self.apply_btn)
        ctrl.addStretch(1)
        debounce_card.body.addLayout(ctrl)
        dhint = QLabel("建议 500–1500 ms：延迟越大，高频写入合并越充分；延迟越小，上传响应越快。")
        dhint.setObjectName("TinyMuted")
        dhint.setWordWrap(True)
        dhint.setContentsMargins(58, 0, 0, 0)
        debounce_card.body.addWidget(dhint)
        col.addWidget(debounce_card)

        # ---------------- 内置策略
        strategy_card = Card(padding=(20, 18, 20, 16), spacing=10)
        shead = QHBoxLayout()
        shead.setContentsMargins(0, 0, 0, 0)
        stitle = QLabel("稳定性与性能策略")
        stitle.setObjectName("SectionTitle")
        shint = QLabel("内置机制 · 无需配置")
        shint.setObjectName("TinyMuted")
        shead.addWidget(stitle)
        shead.addStretch(1)
        shead.addWidget(shint)
        strategy_card.body.addLayout(shead)
        grid = QGridLayout()
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setHorizontalSpacing(26)
        grid.setVerticalSpacing(14)
        for idx, (name, desc) in enumerate(STRATEGIES):
            item = QHBoxLayout()
            item.setContentsMargins(0, 0, 0, 0)
            item.setSpacing(9)
            item.addWidget(IconBubble("check-circle", size=28, bg=theme.SUCCESS_SOFT, fg=theme.SUCCESS, icon_size=15), 0, Qt.AlignTop)
            tv = QVBoxLayout()
            tv.setContentsMargins(0, 0, 0, 0)
            tv.setSpacing(2)
            nl = QLabel(name)
            nl.setStyleSheet("font-size: 13px; font-weight: 600; color: #22304A;")
            dl = QLabel(desc)
            dl.setStyleSheet("font-size: 12px; color: #7C889D;")
            dl.setWordWrap(True)
            tv.addWidget(nl)
            tv.addWidget(dl)
            item.addLayout(tv, 1)
            wrap = QWidget()
            wrap.setLayout(item)
            grid.addWidget(wrap, idx // 2, idx % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        strategy_card.body.addLayout(grid)
        col.addWidget(strategy_card)

        # ---------------- 数据与维护
        data_card = Card(padding=(20, 18, 20, 14), spacing=8)
        dtitle2 = QLabel("数据与维护")
        dtitle2.setObjectName("SectionTitle")
        data_card.body.addWidget(dtitle2)
        cfg_dir = str(data_dir())
        db_file = str(activity_db_path())
        log_file = str(log_dir() / "flowsync.log")
        self._add_path_row(data_card, "配置目录", cfg_dir, "打开目录", "folder-open", self._open_data_dir)
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background-color: #F0F3F8; border: none;")
        data_card.body.addWidget(sep)
        self._add_path_row(data_card, "同步记录库", db_file, "打开目录", "folder-open", self._open_data_dir)
        sep_db = QFrame()
        sep_db.setFixedHeight(1)
        sep_db.setStyleSheet("background-color: #F0F3F8; border: none;")
        data_card.body.addWidget(sep_db)
        self._add_path_row(data_card, "日志文件", log_file, "打开日志", "file-text", self._open_log_file)
        sep2 = QFrame()
        sep2.setFixedHeight(1)
        sep2.setStyleSheet("background-color: #F0F3F8; border: none;")
        data_card.body.addWidget(sep2)
        ver_row = QHBoxLayout()
        ver_row.setContentsMargins(0, 4, 0, 0)
        ver_row.setSpacing(8)
        vl = QLabel("当前版本")
        vl.setStyleSheet("font-size: 12px; font-weight: 600; color: #43516A;")
        vl.setFixedWidth(76)
        vv = QLabel(f"FlowSync v{__version__} · 适用于 Windows 10 / 11")
        vv.setStyleSheet("font-size: 12px; color: #7C889D;")
        vtag = Badge("稳定版", "primary")
        ver_row.addWidget(vl)
        ver_row.addWidget(vv)
        ver_row.addWidget(vtag)
        ver_row.addStretch(1)
        data_card.body.addLayout(ver_row)
        col.addWidget(data_card)
        col.addStretch(1)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

    def _add_path_row(self, card: Card, label: str, path: str, button_text: str, button_icon: str, handler) -> None:
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(10)
        cap = QLabel(label)
        cap.setStyleSheet("font-size: 12px; font-weight: 600; color: #43516A;")
        cap.setFixedWidth(76)
        value = ElidedLabel(path, Qt.ElideMiddle)
        value.setStyleSheet("font-family: 'Consolas', 'Microsoft YaHei UI', monospace; font-size: 12px; color: #5C6A82;")
        value.setToolTip(path)
        btn = Button(button_text, "secondary", button_icon, height=32, icon_size=14)
        btn.clicked.connect(handler)
        row.addWidget(cap)
        row.addWidget(value, 1)
        row.addWidget(btn)
        card.body.addLayout(row)

    # ------------------------------------------------------------------ refresh
    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        self._loading = True
        try:
            actual = is_autostart_enabled() if sys.platform == "win32" else bool(self.controller.store.settings.autostart)
            self._setting_auto = actual
            self.autostart_switch.setChecked(actual)
            self._update_auto_status(actual)
            self.debounce_spin.setValue(int(self.controller.store.settings.debounce_ms))
            self._update_debounce_buttons()
        finally:
            self._loading = False

    def _update_auto_status(self, enabled: bool) -> None:
        if enabled:
            self.autostart_status.setText("当前状态：已开启 · 已写入当前用户的 Windows 启动项（--autostart）")
            self.autostart_status.setStyleSheet("font-size: 12px; color: #0B8A62; font-weight: 600;")
        else:
            self.autostart_status.setText("当前状态：未开启 · 不会随系统登录自动启动")
            self.autostart_status.setStyleSheet("font-size: 12px; color: #8A96AA;")

    def _toast(self, text: str) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.show_toast(text)

    # ------------------------------------------------------------------ autostart
    def _on_autostart_toggled(self, checked: bool) -> None:
        if self._loading:
            return
        try:
            if checked:
                enable_autostart()
            else:
                disable_autostart()
        except AutostartError as exc:
            self.autostart_switch.blockSignals(True)
            self.autostart_switch.setChecked(not checked)
            self.autostart_switch.blockSignals(False)
            self.autostart_status.setText(f"设置失败：{exc}")
            self.autostart_status.setStyleSheet("font-size: 12px; color: #C9373D;")
            self._toast("开机自启动设置失败")
            return
        try:
            self.controller.save_settings(autostart=checked)
        except ConfigError:
            pass
        self._setting_auto = checked
        self._update_auto_status(checked)
        self._toast("已开启开机自动启动" if checked else "已关闭开机自动启动")

    # ------------------------------------------------------------------ debounce
    def _step_debounce(self, delta: int) -> None:
        self.debounce_spin.setValue(self.debounce_spin.value() + delta)

    def _on_debounce_changed(self, _value: int) -> None:
        if not self._loading:
            self._update_debounce_buttons()

    def _update_debounce_buttons(self) -> None:
        saved = int(self.controller.store.settings.debounce_ms)
        current = int(self.debounce_spin.value())
        dirty = current != saved
        self.apply_btn.setEnabled(dirty)
        self.apply_btn.setText("应用修改" if dirty else "已应用")

    def _apply_debounce(self) -> None:
        value = int(self.debounce_spin.value())
        # 取整到 100ms，保持输入整洁
        value = max(200, min(5000, int(round(value / 100.0) * 100)))
        if value != self.debounce_spin.value():
            self.debounce_spin.setValue(value)
        try:
            self.controller.save_settings(debounce_ms=value)
        except ConfigError as exc:
            self._toast(f"保存失败：{exc}")
            return
        self._update_debounce_buttons()
        self._toast(f"保存防抖已设为 {value} ms，正在监听的项目已即时生效")

    # ------------------------------------------------------------------ paths
    def _open_data_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir())))

    def _open_log_file(self) -> None:
        path = log_dir() / "flowsync.log"
        if not path.exists():
            self._toast("日志文件尚未生成")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
