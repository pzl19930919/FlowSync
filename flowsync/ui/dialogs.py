"""模态对话框：基础对话框、确认框、服务器编辑、项目编辑（含远端目录浏览器）。"""

from __future__ import annotations

import copy
import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.config_store import ConfigError, ConfigStore
from ..core.models import ProjectConfig, ServerConfig, TestResult, new_id
from ..core.sftp import list_remote_directories, normalize_remote_path_input, test_connection
from . import theme
from .async_task import run_async
from .icons import icon
from .widgets import (
    Banner,
    Button,
    ElidedLabel,
    IconButton,
    PasswordEdit,
    SelectBox,
    field_label,
    repolish,
)


# --------------------------------------------------------------------------- helpers
def _mark_invalid(widget: QWidget, invalid: bool) -> None:
    if widget.property("invalid") == invalid:
        return
    widget.setProperty("invalid", invalid)
    repolish(widget)


def _list_worker(seq: int, server: ServerConfig, path: str | None):
    """在线程池中读取远端目录；始终以 (seq, listing, error) 形式返回，便于丢弃过期结果。"""
    try:
        listing = list_remote_directories(server, path)
        return seq, listing, ""
    except Exception as exc:  # noqa: BLE001
        return seq, None, str(exc) or exc.__class__.__name__


# --------------------------------------------------------------------------- base dialog
class _DialogHeader(QWidget):
    """可拖动对话框的标题区域。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        # 标题区域用于拖动对话框，不参与文本选中
        self.setProperty("noSelectText", True)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)


class BaseDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        title: str = "",
        subtitle: str = "",
        width: int = 520,
    ):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowModality(Qt.WindowModal)
        self.setModal(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)
        outer.setSpacing(0)
        self.frame = QFrame(self)
        self.frame.setObjectName("DialogFrame")
        self.frame.setMinimumWidth(width)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(40)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(15, 23, 42, 90))
        self.frame.setGraphicsEffect(shadow)
        outer.addWidget(self.frame)

        root = QVBoxLayout(self.frame)
        root.setContentsMargins(24, 20, 24, 22)
        root.setSpacing(14)

        header = _DialogHeader(self.frame)
        h = QHBoxLayout(header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("DialogTitle")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("DialogSubtitle")
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setVisible(bool(subtitle))
        texts.addWidget(self.title_label)
        texts.addWidget(self.subtitle_label)
        self.close_btn = IconButton("x", "关闭", size=30, icon_size=15)
        self.close_btn.clicked.connect(self.reject)
        h.addLayout(texts, 1)
        h.addWidget(self.close_btn, 0, Qt.AlignTop)
        root.addWidget(header)

        self.content = QVBoxLayout()
        self.content.setContentsMargins(0, 0, 0, 0)
        self.content.setSpacing(12)
        root.addLayout(self.content)

        self.footer = QHBoxLayout()
        self.footer.setContentsMargins(0, 2, 0, 0)
        self.footer.setSpacing(8)
        root.addLayout(self.footer)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        parent = self.parentWidget()
        self.adjustSize()
        if parent is not None:
            center = parent.window().frameGeometry().center()
        else:
            screen = QApplication.primaryScreen()
            center = screen.availableGeometry().center() if screen else None
        if center is not None:
            geo = self.frameGeometry()
            geo.moveCenter(center)
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                x = min(max(geo.left(), avail.left()), max(avail.left(), avail.right() - geo.width()))
                y = min(max(geo.top(), avail.top()), max(avail.top(), avail.bottom() - geo.height()))
                geo.moveTo(x, y)
            self.move(geo.topLeft())


class ConfirmDialog(BaseDialog):
    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        message: str,
        detail: str = "",
        confirm_text: str = "确定",
        danger: bool = True,
        show_cancel: bool = True,
    ):
        super().__init__(parent, title, "", 440)
        msg = QLabel(message)
        msg.setWordWrap(True)
        msg.setStyleSheet("font-size: 13px; color: #33415C; line-height: 21px;")
        self.content.addWidget(msg)
        if detail:
            hint = QLabel(detail)
            hint.setObjectName("HintBox")
            hint.setWordWrap(True)
            self.content.addWidget(hint)
        self.cancel_btn = Button("取消", "ghost", min_width=82)
        self.confirm_btn = Button(confirm_text, "dangerSolid" if danger else "primary", min_width=96)
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn.clicked.connect(self.accept)
        self.confirm_btn.setDefault(True)
        self.footer.addStretch(1)
        if show_cancel:
            self.footer.addWidget(self.cancel_btn)
        self.footer.addWidget(self.confirm_btn)

    @staticmethod
    def ask(
        parent: QWidget | None,
        title: str,
        message: str,
        detail: str = "",
        confirm_text: str = "删除",
        danger: bool = True,
    ) -> bool:
        dlg = ConfirmDialog(parent, title, message, detail, confirm_text, danger)
        return dlg.exec() == QDialog.Accepted

    @staticmethod
    def inform(parent: QWidget | None, title: str, message: str, detail: str = "") -> None:
        dlg = ConfirmDialog(parent, title, message, detail, "知道了", danger=False, show_cancel=False)
        dlg.exec()


# --------------------------------------------------------------------------- server dialog
class ServerDialog(BaseDialog):
    def __init__(self, parent: QWidget | None, store: ConfigStore, server: ServerConfig | None = None):
        editing = server is not None
        super().__init__(
            parent,
            "编辑服务器" if editing else "新增服务器",
            "填写 SFTP 连接信息；密码使用 Windows DPAPI 加密后保存在本机。" if not editing
            else "修改后，使用该服务器的项目会自动按新配置重新连接。",
            540,
        )
        self.store = store
        self.existing = copy.deepcopy(server) if server else None
        self.saved_server: ServerConfig | None = None
        self._testing = False
        self._test_seq = 0

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("例如：生产环境 · 上海")
        self.name_edit.setMaxLength(40)

        self.host_edit = QLineEdit()
        self.host_edit.setPlaceholderText("域名或 IP，例如 sftp.example.com")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(22)
        self.port_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.port_spin.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.port_spin.setFixedWidth(104)

        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("登录 SFTP 的用户名")
        self.password_edit = PasswordEdit(placeholder="登录 SFTP 的密码")

        self.banner = Banner()

        self._build_form()
        self._fill()
        self._connect_signals()
        self._apply_mode()

    def _build_form(self) -> None:
        def field(label_text: str, widget: QWidget, required: bool = True) -> None:
            self.content.addWidget(field_label(label_text, required))
            self.content.addWidget(widget)

        self.content.setSpacing(5)
        field("服务器名称", self.name_edit)
        self.content.addSpacing(4)
        self.content.addWidget(field_label("服务器地址与端口", True))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.host_edit, 1)
        row.addWidget(self.port_spin, 0)
        self.content.addLayout(row)
        self.content.addSpacing(4)
        field("用户名", self.username_edit)
        self.content.addSpacing(4)
        field("密码", self.password_edit)
        self.content.addSpacing(6)
        self.content.addWidget(self.banner)

        self.test_btn = Button("测试连接", "secondary", "wifi", min_width=112)
        self.cancel_btn = Button("取消", "ghost", min_width=76)
        self.save_btn = Button("保存服务器", "primary", min_width=104)
        self.test_btn.clicked.connect(self._on_test)
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self._on_save)
        self.save_btn.setDefault(True)
        self.footer.addWidget(self.test_btn)
        self.footer.addStretch(1)
        self.footer.addWidget(self.cancel_btn)
        self.footer.addWidget(self.save_btn)

    def _fill(self) -> None:
        if not self.existing:
            return
        self.name_edit.setText(self.existing.name)
        self.host_edit.setText(self.existing.host)
        self.port_spin.setValue(int(self.existing.port))
        self.username_edit.setText(self.existing.username)
        self.password_edit.setText(self.existing.password)

    def _connect_signals(self) -> None:
        for widget in (self.name_edit, self.host_edit, self.username_edit, self.password_edit):
            widget.textChanged.connect(lambda _t, w=widget: self._on_edited(w))
        self.port_spin.valueChanged.connect(lambda _v: self._on_edited(self.port_spin))

    def _on_edited(self, widget: QWidget) -> None:
        _mark_invalid(widget, False)
        if not self._testing:
            self.banner.clear()

    def _apply_mode(self) -> None:
        if self.existing is not None:
            self.password_edit.setPlaceholderText("请输入密码")

    # ------------------------------------------------------------------ actions
    def _validate(self, require_name: bool) -> bool:
        ok = True
        checks = [
            (self.host_edit, bool(self.host_edit.text().strip()) and " " not in self.host_edit.text().strip()),
            (self.username_edit, bool(self.username_edit.text().strip())),
            (self.password_edit, bool(self.password_edit.text())),
        ]
        if require_name:
            checks.insert(0, (self.name_edit, bool(self.name_edit.text().strip())))
        first_bad: QWidget | None = None
        for widget, valid in checks:
            _mark_invalid(widget, not valid)
            if not valid:
                ok = False
                if first_bad is None:
                    first_bad = widget
        if first_bad is not None:
            first_bad.setFocus()
            if first_bad is self.name_edit:
                msg = "请填写服务器名称"
            elif first_bad is self.host_edit:
                msg = "请填写有效的服务器地址（不能包含空格）"
            elif first_bad is self.username_edit:
                msg = "请填写用户名"
            else:
                msg = "请填写密码"
            self.banner.set_message(msg, "error")
        return ok

    def _snapshot_form(self) -> ServerConfig:
        data = dict(
            name=self.name_edit.text().strip() or self.host_edit.text().strip(),
            host=self.host_edit.text().strip(),
            port=int(self.port_spin.value()),
            username=self.username_edit.text().strip(),
            password=self.password_edit.text(),
        )
        if self.existing is not None:
            return ServerConfig(id=self.existing.id, **data)
        return ServerConfig(**data)

    def _on_test(self) -> None:
        if self._testing:
            return
        self.banner.clear()
        if not self._validate(require_name=False):
            return
        server = self._snapshot_form()
        self._testing = True
        self._test_seq += 1
        seq = self._test_seq
        self.test_btn.setEnabled(False)
        self.test_btn.setText("正在测试…")
        self.banner.set_message(f"正在连接 {server.host}:{server.port} …", "info")
        run_async(test_connection, self._on_test_result, self._on_test_error, None, server, 8.0)

    def _reset_test_ui(self) -> None:
        self._testing = False
        self.test_btn.setEnabled(True)
        self.test_btn.setText("测试连接")

    def _on_test_result(self, result: TestResult) -> None:
        self._reset_test_ui()
        if result.ok:
            extra = f"主目录 {result.home}" if result.home else ""
            if result.banner:
                extra = f"{extra} · {result.banner}" if extra else result.banner
            text = f"连接成功 · {result.latency_ms} ms" + (f" · {extra}" if extra else "")
            self.banner.set_message(text, "success")
        else:
            self.banner.set_message(f"连接失败：{result.message}", "error")

    def _on_test_error(self, message: str) -> None:
        self._reset_test_ui()
        self.banner.set_message(f"连接失败：{message}", "error")

    def _on_save(self) -> None:
        self.banner.clear()
        if not self._validate(require_name=True):
            return
        server = self._snapshot_form()
        try:
            saved = self.store.upsert_server(server)
        except ConfigError as exc:
            msg = str(exc)
            self.banner.set_message(msg, "error")
            self._highlight(msg)
            return
        self.saved_server = saved
        self.accept()

    def _highlight(self, message: str) -> None:
        mapping = [
            ("服务器名称", self.name_edit),
            ("同名服务器", self.name_edit),
            ("名称不能超过", self.name_edit),
            ("地址", self.host_edit),
            ("端口", self.port_spin),
            ("用户名", self.username_edit),
            ("密码", self.password_edit),
        ]
        for key, widget in mapping:
            if key in message:
                _mark_invalid(widget, True)
                widget.setFocus()
                break


# --------------------------------------------------------------------------- project dialog
class ProjectDialog(BaseDialog):
    def __init__(self, parent: QWidget | None, store: ConfigStore, project: ProjectConfig | None = None):
        editing = project is not None
        super().__init__(
            parent,
            "编辑项目" if editing else "新建项目",
            "监听本地文件夹的变化并上传到服务器目录；保存后立即生效，无需重启监听。",
            920,
        )
        self.store = store
        self.existing = copy.deepcopy(project) if project else None
        self.saved_project: ProjectConfig | None = None
        self._listing_seq = 0
        self._listing = None
        self._current_remote = ""
        self._browser_server_id = ""
        self._browser_loading = False
        self._remote_typing = False
        self._auto_name = ""

        self._build_ui()
        self._populate()
        self._connect_signals()
        self._load_initial()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(20)
        self.content.addLayout(columns)

        # ---------------- 左列：项目设置
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(5)

        # 字段顺序：本地路径 → 项目名称 → 目标服务器 → 服务器路径 → 忽略规则
        self.local_edit = QLineEdit()
        self.local_edit.setPlaceholderText("选择或输入本地文件夹路径，例如 D:\\work\\site")
        self.browse_btn = Button("浏览…", "secondary", "folder-open", height=38, min_width=88)
        local_row = QHBoxLayout()
        local_row.setContentsMargins(0, 0, 0, 0)
        local_row.setSpacing(8)
        local_row.addWidget(self.local_edit, 1)
        local_row.addWidget(self.browse_btn, 0)
        left.addWidget(field_label("本地路径", True))
        left.addLayout(local_row)
        left.addSpacing(4)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("选择本地路径后自动填充文件夹名称，也可手动修改")
        self.name_edit.setMaxLength(50)
        left.addWidget(field_label("项目名称", True))
        left.addWidget(self.name_edit)
        left.addSpacing(4)

        self.server_combo = SelectBox(placeholder="请选择目标服务器")
        left.addWidget(field_label("目标服务器", True))
        left.addWidget(self.server_combo)
        left.addSpacing(4)

        self.remote_edit = QLineEdit()
        self.remote_edit.setPlaceholderText("选择服务器后默认填充根目录 /，也可手动输入或按回车浏览")
        self.remote_edit.setClearButtonEnabled(False)
        self._go_action = self.remote_edit.addAction(icon("arrow-right", "#7C889D", 17), QLineEdit.TrailingPosition)
        self._go_action.setToolTip("在右侧目录列表中浏览此路径")
        left.addWidget(field_label("服务器路径", True))
        left.addWidget(self.remote_edit)
        hint = QLabel("右侧单击文件夹可填入路径，双击进入目录。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        left.addWidget(hint)
        left.addSpacing(4)

        ignore_row = QHBoxLayout()
        ignore_row.setContentsMargins(0, 0, 0, 0)
        ignore_row.addWidget(field_label("项目独立忽略规则", False))
        ignore_row.addStretch(1)
        optional = QLabel("可选 · .gitignore 语法")
        optional.setObjectName("TinyMuted")
        ignore_row.addWidget(optional)
        left.addLayout(ignore_row)
        self.ignore_edit = QPlainTextEdit()
        self.ignore_edit.setPlaceholderText("# 仅对本项目生效，例如：\n*.log\nbuild/\n!important.log")
        self.ignore_edit.setFixedHeight(122)
        left.addWidget(self.ignore_edit)
        left.addSpacing(2)

        self.sync_delete_cb = QCheckBox("同步删除远端文件")
        self.sync_delete_cb.setToolTip("开启后，本地删除文件时会同步删除远端对应文件")
        left.addWidget(self.sync_delete_cb)
        del_hint = QLabel("开启后，本地删除文件时会同步删除远端对应文件；关闭后仅上传新增与修改，不删除远端文件。")
        del_hint.setObjectName("TinyMuted")
        del_hint.setWordWrap(True)
        left.addWidget(del_hint)
        left.addStretch(1)

        columns.addLayout(left, 11)

        # ---------------- 右列：服务器目录列表
        browser = QFrame()
        browser.setObjectName("InsetCard")
        b = QVBoxLayout(browser)
        b.setContentsMargins(14, 12, 14, 12)
        b.setSpacing(8)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        folder_icon = QLabel()
        folder_icon.setPixmap(icon("folder-open", "#E8A23A", 18).pixmap(18, 18))
        title = QLabel("服务器目录")
        title.setObjectName("CardTitle")
        self.home_btn = Button("主目录", "link", height=28)
        self.home_btn.setToolTip("读取服务器主目录")
        self.refresh_btn = IconButton("refresh", "刷新目录", size=30, icon_size=15)
        head.addWidget(folder_icon)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.home_btn)
        head.addWidget(self.refresh_btn)
        b.addLayout(head)

        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(6)
        self.up_btn = IconButton("arrow-up", "返回上级目录", size=32, icon_size=15)
        path_bar = QFrame()
        path_bar.setObjectName("RemotePathBar")
        path_bar.setFixedHeight(34)
        path_bar.setStyleSheet(
            "QFrame#RemotePathBar { background-color: #FFFFFF; border: 1px solid #DDE4EF; border-radius: 8px; }"
        )
        pb = QHBoxLayout(path_bar)
        pb.setContentsMargins(10, 0, 10, 0)
        self.path_label = ElidedLabel("/", Qt.ElideMiddle)
        self.path_label.setStyleSheet("font-family: 'Consolas', 'Microsoft YaHei UI', monospace; font-size: 12px; color: #35435E;")
        pb.addWidget(self.path_label)
        path_row.addWidget(self.up_btn)
        path_row.addWidget(path_bar, 1)
        b.addLayout(path_row)

        self.remote_list = QListWidget()
        self.remote_list.setIconSize(QSize(18, 18))
        self.remote_list.setMinimumHeight(205)
        self.remote_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.remote_list.setSpacing(1)
        self.remote_list.setUniformItemSizes(False)
        self.remote_list.setStyleSheet(
            "QListWidget { background:#FFFFFF; border:1px solid #E4EAF3; border-radius:9px; padding:5px; }"
            "QListWidget::item { padding:6px 7px; border-radius:6px; }"
            "QListWidget::item:hover { background:#F4F7FC; }"
            "QListWidget::item:selected { background:#EEF1FF; color:#3646E0; }"
        )
        self.browser_message = QLabel("请选择目标服务器，将自动读取目录列表")
        self.browser_message.setAlignment(Qt.AlignCenter)
        self.browser_message.setWordWrap(True)
        self.browser_message.setMinimumHeight(205)
        self.browser_message.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.browser_message.setStyleSheet("color:#7C889D; font-size:12px; padding:18px;")
        b.addWidget(self.remote_list, 1)
        b.addWidget(self.browser_message, 1)
        self.remote_list.hide()

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(6)
        tip = QLabel("单击选中 · 双击进入")
        tip.setObjectName("TinyMuted")
        self.use_dir_btn = Button("使用当前目录", "secondary", "check", height=32)
        bottom.addWidget(tip)
        bottom.addStretch(1)
        bottom.addWidget(self.use_dir_btn)
        b.addLayout(bottom)

        columns.addWidget(browser, 12)

        # ---------------- 底部操作栏
        self.banner = Banner()
        self.content.addWidget(self.banner)
        self.cancel_btn = Button("取消", "ghost", min_width=76)
        self.save_btn = Button("保存项目", "primary", min_width=104)
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self._on_save)
        self.save_btn.setDefault(True)
        self.footer.addStretch(1)
        self.footer.addWidget(self.cancel_btn)
        self.footer.addWidget(self.save_btn)

    # ------------------------------------------------------------------ data setup
    def _populate(self) -> None:
        self.server_combo.blockSignals(True)
        self.server_combo.clear()
        for s in self.store.servers:
            self.server_combo.addItem(f"{s.name}  ·  {s.host}:{s.port}", s.id)
        if self.existing is not None:
            idx = self.server_combo.findData(self.existing.server_id)
            self.server_combo.setCurrentIndex(idx)
        else:
            self.server_combo.setCurrentIndex(-1)
        self.server_combo.blockSignals(False)

        if self.existing is not None:
            self.name_edit.setText(self.existing.name)
            self.local_edit.setText(self.existing.local_path)
            self.remote_edit.setText(self.existing.remote_path)
            self.ignore_edit.setPlainText(self.existing.ignore_rules or "")
            self.sync_delete_cb.setChecked(bool(self.existing.sync_deletes))
        else:
            # 新建项目默认同步删除远端文件
            self.sync_delete_cb.setChecked(True)

    def _connect_signals(self) -> None:
        for widget in (self.name_edit, self.local_edit, self.remote_edit):
            widget.textChanged.connect(lambda _t, w=widget: self._on_field_edited(w))
        self.local_edit.editingFinished.connect(self._on_local_edit_finished)
        self.ignore_edit.textChanged.connect(lambda: self._on_field_edited(self.ignore_edit))
        self.server_combo.currentIndexChanged.connect(self._on_server_changed)
        self.browse_btn.clicked.connect(self._browse_local)
        self.remote_edit.returnPressed.connect(self._browse_typed)
        self._go_action.triggered.connect(self._browse_typed)
        self.up_btn.clicked.connect(self._go_up)
        self.home_btn.clicked.connect(self._go_home)
        self.refresh_btn.clicked.connect(self._refresh_remote)
        self.use_dir_btn.clicked.connect(self._use_current_dir)
        self.remote_list.itemClicked.connect(self._on_remote_item_clicked)
        self.remote_list.itemDoubleClicked.connect(self._on_remote_item_double_clicked)
        self.sync_delete_cb.toggled.connect(lambda _c: self.banner.clear())

    def _load_initial(self) -> None:
        if self.existing is not None:
            idx = self.server_combo.currentIndex()
            if idx >= 0:
                server_id = self.server_combo.itemData(idx)
                self._start_browser(server_id, self.existing.remote_path)
            else:
                self._set_browser_message("原来的目标服务器已不存在，请重新选择目标服务器", "error")
                self._update_controls()
        else:
            self._set_browser_message("请选择目标服务器，将自动读取目录列表", "muted")
            self._update_controls()

    def _on_field_edited(self, widget: QWidget) -> None:
        _mark_invalid(widget, False)
        self.banner.clear()
        if widget is self.remote_edit:
            self.use_dir_btn.setText("使用当前目录")

    # ------------------------------------------------------------------ local path
    def _apply_local_path(self, path: str) -> None:
        """写入本地路径；若项目名称尚未手动填写，则自动取本地文件夹名作为项目名称。"""
        path = os.path.normpath(path)
        self.local_edit.setText(path)
        current_name = self.name_edit.text().strip()
        if not current_name or current_name == self._auto_name:
            auto_name = os.path.basename(path.rstrip("\\/")) or "未命名项目"
            self._auto_name = auto_name
            self.name_edit.setText(auto_name)
        _mark_invalid(self.local_edit, False)
        self.banner.clear()

    def _browse_local(self) -> None:
        start = self.local_edit.text().strip()
        if not start or not os.path.isdir(start):
            start = os.path.expanduser("~")
        chosen = QFileDialog.getExistingDirectory(self, "选择要同步的本地文件夹", start)
        if chosen:
            self._apply_local_path(chosen)

    def _on_local_edit_finished(self) -> None:
        """手动输入本地路径并离开输入框时，规范路径并自动补全项目名称。"""
        text = self.local_edit.text().strip()
        if not text:
            return
        path = os.path.abspath(os.path.expandvars(os.path.expanduser(text)))
        if os.path.isdir(path):
            self._apply_local_path(path)

    # ------------------------------------------------------------------ remote browser
    def _set_browser_message(self, text: str, tone: str = "muted") -> None:
        colors = {"muted": "#7C889D", "error": "#C0393F", "loading": "#4F5FF7"}
        self.remote_list.hide()
        self.browser_message.setStyleSheet(
            f"color:{colors.get(tone, colors['muted'])}; font-size:12px; padding:18px;"
        )
        self.browser_message.setText(text)
        self.browser_message.show()

    def _update_controls(self) -> None:
        server_selected = bool(self._browser_server_id)
        loading = self._browser_loading
        self.refresh_btn.setEnabled(server_selected and not loading)
        self.home_btn.setEnabled(server_selected and not loading)
        can_up = bool(
            self._listing is not None
            and self._listing.parent
            and self._listing.parent != self._listing.path
            and not loading
        )
        self.up_btn.setEnabled(can_up)
        self.use_dir_btn.setEnabled(self._listing is not None and not loading)

    def _start_browser(self, server_id: str, initial_path: str | None) -> None:
        self._browser_server_id = server_id
        self._load_remote(initial_path or "")

    def _on_server_changed(self, index: int) -> None:
        server_id = self.server_combo.itemData(index) if index >= 0 else ""
        self._listing = None
        self._current_remote = ""
        self._listing_seq += 1  # 使旧服务器的在途请求失效
        self._browser_loading = False
        if not server_id:
            self._browser_server_id = ""
            self.remote_edit.clear()
            self.path_label.setText("/")
            self._set_browser_message("请选择目标服务器，将自动读取目录列表", "muted")
            self._update_controls()
            return
        # 选择服务器后，服务器路径默认填充为根目录 “/”，同时读取根目录列表供继续选择子目录
        self.remote_edit.setText("/")
        _mark_invalid(self.remote_edit, False)
        self._start_browser(server_id, "/")

    def _load_remote(self, path: str | None) -> None:
        server = self.store.server_by_id(self._browser_server_id)
        if server is None:
            self._listing = None
            self._set_browser_message("请选择目标服务器，将自动读取目录列表", "muted")
            self._update_controls()
            return
        self._listing_seq += 1
        seq = self._listing_seq
        self._browser_loading = True
        self.use_dir_btn.setText("使用当前目录")
        self._update_controls()
        self._set_browser_message("正在读取服务器目录…", "loading")
        server_copy = copy.deepcopy(server)
        run_async(_list_worker, self._on_listing_result, self._on_listing_unexpected, None, seq, server_copy, path)

    def _on_listing_result(self, result) -> None:
        seq, listing, error = result
        if seq != self._listing_seq:
            return
        self._browser_loading = False
        if error or listing is None:
            self._listing = None
            self._current_remote = ""
            self.path_label.setText("无法读取目录")
            self._set_browser_message(f"读取目录失败\n{error}", "error")
            self._update_controls()
            return
        self._listing = listing
        self._current_remote = listing.path
        self.path_label.setText(listing.path)
        self.remote_list.clear()
        if not listing.entries:
            self._set_browser_message("此目录下没有子文件夹，可直接点击「使用当前目录」", "muted")
        else:
            for entry in listing.entries:
                if entry.is_dir:
                    item = QListWidgetItem(icon("folder", "#E8A23A", 18), entry.name)
                    item.setToolTip("单击选中并填入路径，双击进入目录")
                else:
                    item = QListWidgetItem(icon("file", "#A9B4C5", 18), entry.name)
                    item.setFlags(Qt.NoItemFlags)
                    item.setForeground(QColor("#A9B4C5"))
                    item.setToolTip("文件（仅作展示，目标路径需为目录）")
                item.setData(Qt.UserRole, entry.path)
                item.setData(Qt.UserRole + 1, entry.is_dir)
                self.remote_list.addItem(item)
            self.browser_message.hide()
            self.remote_list.show()
            self.remote_list.scrollToTop()
        # 目录读取成功后自动填入当前目录；用户仍可单击子目录或手动修改
        self.remote_edit.setText(listing.path)
        _mark_invalid(self.remote_edit, False)
        if listing.truncated:
            self.browser_message.setToolTip("该目录项目过多，仅展示前 2000 项")
        self._update_controls()

    def _on_listing_unexpected(self, message: str) -> None:
        self._browser_loading = False
        self._listing = None
        self.path_label.setText("无法读取目录")
        self._set_browser_message(f"读取目录失败\n{message}", "error")
        self._update_controls()

    def _on_remote_item_clicked(self, item: QListWidgetItem) -> None:
        if not (item.flags() & Qt.ItemIsEnabled):
            return
        if item.data(Qt.UserRole + 1):
            self.remote_edit.setText(item.data(Qt.UserRole))
            _mark_invalid(self.remote_edit, False)
            self.banner.clear()

    def _on_remote_item_double_clicked(self, item: QListWidgetItem) -> None:
        if item.data(Qt.UserRole + 1):
            self._load_remote(item.data(Qt.UserRole))

    def _go_up(self) -> None:
        if self._listing is None:
            return
        parent = self._listing.parent or "/"
        if parent != self._listing.path:
            self._load_remote(parent)

    def _go_home(self) -> None:
        if self._browser_server_id:
            self._load_remote("")

    def _refresh_remote(self) -> None:
        if not self._browser_server_id:
            return
        path = self._listing.path if self._listing is not None else (self.remote_edit.text().strip() or "")
        self._load_remote(path)

    def _browse_typed(self) -> None:
        if not self._browser_server_id:
            self.banner.set_message("请先选择目标服务器，再浏览服务器目录", "warning")
            return
        path = self.remote_edit.text().strip()
        self._load_remote(path)

    def _use_current_dir(self) -> None:
        if self._listing is not None:
            self.remote_edit.setText(self._listing.path)
            _mark_invalid(self.remote_edit, False)
            self.banner.clear()
            self.use_dir_btn.setText("已选用 ✓")

    # ------------------------------------------------------------------ save
    def _on_save(self) -> None:
        self.banner.clear()
        local_text = self.local_edit.text().strip()
        if local_text:
            local_text = os.path.abspath(os.path.expandvars(os.path.expanduser(local_text)))
        server_id = self.server_combo.currentData() or ""
        common = dict(
            name=self.name_edit.text().strip(),
            local_path=local_text,
            server_id=server_id,
            remote_path=normalize_remote_path_input(self.remote_edit.text()),
            ignore_rules=self.ignore_edit.toPlainText().rstrip(),
            enabled=self.existing.enabled if self.existing is not None else True,
            sync_deletes=self.sync_delete_cb.isChecked(),
        )
        if self.existing is not None:
            project = ProjectConfig(id=self.existing.id, created_at=self.existing.created_at, **common)
        else:
            project = ProjectConfig(**common)
        try:
            saved = self.store.upsert_project(project)
        except ConfigError as exc:
            message = str(exc)
            self._highlight(message)
            self.banner.set_message(message, "error")
            return
        self.saved_project = saved
        self.accept()

    def _highlight(self, message: str) -> None:
        mapping = [
            ("项目名称", self.name_edit),
            ("同名项目", self.name_edit),
            ("名称不能超过", self.name_edit),
            ("本地路径", self.local_edit),
            ("目标服务器", self.server_combo),
            ("服务器路径", self.remote_edit),
            ("忽略规则", self.ignore_edit),
        ]
        for key, widget in mapping:
            if key in message:
                _mark_invalid(widget, True)
                widget.setFocus()
                break
