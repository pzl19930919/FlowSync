"""忽略规则页：全局规则编辑、规则速查、命中测试与项目级规则概览。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core.config_store import ConfigError
from ...core.ignore_rules import IgnoreMatcher, IgnoreRuleError, normalize_rel
from ...core.models import DEFAULT_GLOBAL_IGNORE
from .. import theme
from ..controller import AppController
from ..widgets import (
    Badge,
    Banner,
    Button,
    Card,
    ElidedLabel,
    IconBubble,
    IconButton,
    PageHeader,
    SelectBox,
)

CHEATS = [
    ("*.log", "忽略任意层级下所有 .log 文件"),
    ("build/", "忽略 build 文件夹及其内部全部内容"),
    ("/dist", "仅忽略项目根目录下的 dist"),
    ("!important.log", "取消之前对 important.log 的忽略"),
    ("temp/**/cache", "匹配 temp 下任意层级的 cache"),
]


class IgnorePage(QWidget):
    def __init__(self, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._saved_text = controller.store.settings.global_ignore
        self._rules_card_rows: list[QWidget] = []
        self._build_ui()
        self.editor.blockSignals(True)
        self.editor.setPlainText(self._saved_text)
        self.editor.blockSignals(False)
        self._set_dirty(False)
        controller.config_changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 16, 26, 20)
        root.setSpacing(12)
        self.header = PageHeader(
            "忽略规则",
            "格式与 .gitignore 一致。全局规则对所有项目生效，项目级规则仅作用于单个项目，并可用 ! 覆盖全局忽略。",
        )
        root.addWidget(self.header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        columns = QHBoxLayout(content)
        columns.setContentsMargins(0, 2, 4, 4)
        columns.setSpacing(14)

        # ---------------- 左：全局规则编辑
        left_card = Card(padding=(20, 18, 20, 18), spacing=10)
        left_card.setMinimumHeight(470)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        head.addWidget(IconBubble("shield", size=38, bg=theme.PRIMARY_SOFT, fg=theme.PRIMARY, icon_size=19), 0, Qt.AlignVCenter)
        htexts = QVBoxLayout()
        htexts.setContentsMargins(0, 0, 0, 0)
        htexts.setSpacing(1)
        title = QLabel("全局忽略规则")
        title.setObjectName("SectionTitle")
        sub = QLabel("命中规则的文件或文件夹变化会被直接跳过，不进入上传队列。")
        sub.setObjectName("Muted")
        htexts.addWidget(title)
        htexts.addWidget(sub)
        self.dirty_badge = Badge("有未保存修改", "warning")
        head.addLayout(htexts, 1)
        head.addWidget(self.dirty_badge, 0, Qt.AlignTop)
        left_card.body.addLayout(head)

        # 说明与操作按钮统一放在规则输入框上方
        self.tip_label = QLabel(
            "以 # 开头为注释 · ! 开头表示取消忽略 · / 结尾只匹配文件夹 · 以 / 开头表示仅匹配项目根目录；"
            "全局规则在上、项目规则在下，因此项目内可用 ! 取消全局忽略。"
        )
        self.tip_label.setObjectName("TinyMuted")
        self.tip_label.setWordWrap(True)
        left_card.body.addWidget(self.tip_label)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)
        self.reset_btn = Button("恢复默认", "ghost", "refresh", height=36)
        self.reset_btn.clicked.connect(self._restore_default)
        self.save_btn = Button("保存规则", "primary", "check", height=36, min_width=110)
        self.save_btn.clicked.connect(self._save)
        footer.addWidget(self.reset_btn)
        footer.addStretch(1)
        footer.addWidget(self.save_btn)
        left_card.body.addLayout(footer)

        self.banner = Banner()
        left_card.body.addWidget(self.banner)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("# 每行一条规则，例如：\n*.log\nnode_modules/\nbuild/\n!important.log")
        self.editor.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.editor.setMinimumHeight(270)
        self.editor.textChanged.connect(self._on_text_changed)
        left_card.body.addWidget(self.editor, 1)
        columns.addWidget(left_card, 11)

        # ---------------- 右：速查 + 测试 + 项目规则
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(14)

        cheat_card = Card(padding=(18, 16, 18, 14), spacing=9)
        ct = QLabel("规则速查")
        ct.setObjectName("SectionTitle")
        cheat_card.body.addWidget(ct)
        grid = QVBoxLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(7)
        for pattern, desc in CHEATS:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(10)
            chip = QLabel(pattern)
            chip.setStyleSheet(
                "font-family: 'Consolas', 'Microsoft YaHei UI', monospace; font-size: 12px; color: #33415C;"
                "background-color: #F1F4FA; border: 1px solid #E5EBF4; border-radius: 6px; padding: 3px 8px;"
            )
            chip.setFixedWidth(142)
            chip.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            d = QLabel(desc)
            d.setStyleSheet("font-size: 12px; color: #5C6A82;")
            d.setWordWrap(True)
            row.addWidget(chip, 0, Qt.AlignTop)
            row.addWidget(d, 1)
            grid.addLayout(row)
        cheat_card.body.addLayout(grid)
        right.addWidget(cheat_card)

        # 命中测试
        test_card = Card(padding=(18, 16, 18, 16), spacing=8)
        tt = QLabel("命中测试")
        tt.setObjectName("SectionTitle")
        ts = QLabel("输入项目内的相对路径，立即检查是否会触发同步（使用编辑框中的最新规则）。")
        ts.setObjectName("Muted")
        ts.setWordWrap(True)
        test_card.body.addWidget(tt)
        test_card.body.addWidget(ts)
        scope_row = QHBoxLayout()
        scope_row.setContentsMargins(0, 0, 0, 0)
        scope_row.setSpacing(8)
        self.scope_combo = SelectBox()
        self.dir_check = QCheckBox("按文件夹匹配")
        scope_row.addWidget(self.scope_combo, 1)
        scope_row.addWidget(self.dir_check, 0)
        test_card.body.addLayout(scope_row)
        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(8)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("例如 logs/app.log 或 build/index.html")
        self.path_edit.setClearButtonEnabled(True)
        self.path_edit.textChanged.connect(self._schedule_evaluate)
        self.test_btn = Button("测试", "secondary", height=38, min_width=70)
        self.test_btn.clicked.connect(self._evaluate)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.test_btn, 0)
        test_card.body.addLayout(path_row)
        self.test_banner = Banner()
        test_card.body.addWidget(self.test_banner)
        self.scope_combo.currentIndexChanged.connect(lambda _i: self._schedule_evaluate())
        self.dir_check.toggled.connect(lambda _c: self._schedule_evaluate())
        right.addWidget(test_card)

        # 项目独立规则
        proj_card = Card(padding=(18, 16, 18, 14), spacing=8)
        phead = QHBoxLayout()
        phead.setContentsMargins(0, 0, 0, 0)
        pt = QLabel("项目独立规则")
        pt.setObjectName("SectionTitle")
        phint = QLabel("仅作用于单个项目")
        phint.setObjectName("TinyMuted")
        phead.addWidget(pt)
        phead.addStretch(1)
        phead.addWidget(phint)
        proj_card.body.addLayout(phead)
        self.rules_layout = QVBoxLayout()
        self.rules_layout.setContentsMargins(0, 0, 0, 0)
        self.rules_layout.setSpacing(2)
        proj_card.body.addLayout(self.rules_layout)
        self.no_projects_label = QLabel("还没有项目。创建项目后，可在项目设置中填写独立忽略规则。")
        self.no_projects_label.setObjectName("Muted")
        self.no_projects_label.setWordWrap(True)
        proj_card.body.addWidget(self.no_projects_label)
        right.addWidget(proj_card)
        right.addStretch(1)

        columns.addLayout(right, 9)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

    # ------------------------------------------------------------------ refresh
    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        """配置变化时同步项目列表与测试范围，不覆盖未保存的编辑内容。"""
        if not self._is_dirty():
            saved = self.controller.store.settings.global_ignore
            self._saved_text = saved
            self.editor.blockSignals(True)
            self.editor.setPlainText(saved)
            self.editor.blockSignals(False)
            self._set_dirty(False)
        self._rebuild_scope_combo()
        self._rebuild_project_rules()
        self._evaluate()

    def _rebuild_scope_combo(self) -> None:
        previous = self.scope_combo.currentData()
        self.scope_combo.blockSignals(True)
        self.scope_combo.clear()
        self.scope_combo.addItem("仅使用全局规则", "__global__")
        for p in self.controller.store.projects:
            self.scope_combo.addItem(f"项目：{p.name}（全局 + 项目规则）", p.id)
        idx = self.scope_combo.findData(previous)
        self.scope_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.scope_combo.blockSignals(False)

    def _rebuild_project_rules(self) -> None:
        while self._rules_card_rows:
            w = self._rules_card_rows.pop()
            self.rules_layout.removeWidget(w)
            w.deleteLater()
        projects = list(self.controller.store.projects)
        self.no_projects_label.setVisible(not projects)
        for idx, project in enumerate(projects):
            row = QWidget()
            row.setAttribute(Qt.WA_StyledBackground, True)
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 5, 0, 5)
            h.setSpacing(8)
            h.addWidget(IconBubble("folder", size=28, bg="#EEF1FF", fg="#4F5FF7", icon_size=14), 0, Qt.AlignVCenter)
            texts = QVBoxLayout()
            texts.setContentsMargins(0, 0, 0, 0)
            texts.setSpacing(0)
            name = ElidedLabel(project.name, Qt.ElideRight)
            name.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #24314B;")
            rules = [ln.strip() for ln in (project.ignore_rules or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
            snippet = "  ".join(rules[:3]) + (" …" if len(rules) > 3 else "") if rules else "未设置项目规则，沿用全局规则"
            desc = ElidedLabel(snippet, Qt.ElideRight)
            desc.setStyleSheet(
                "font-family: 'Consolas', 'Microsoft YaHei UI', monospace; font-size: 11.5px;"
                + (" color: #34435E;" if rules else " color: #93A0B4;")
            )
            texts.addWidget(name)
            texts.addWidget(desc)
            edit_btn = IconButton("edit", "编辑项目规则", size=28, icon_size=14)
            pid = project.id
            edit_btn.clicked.connect(lambda _c=False, _pid=pid: self._edit_project(_pid))
            h.addLayout(texts, 1)
            h.addWidget(edit_btn, 0, Qt.AlignVCenter)
            self.rules_layout.addWidget(row)
            self._rules_card_rows.append(row)

    def _edit_project(self, project_id: str) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.open_edit_project(project_id)

    # ------------------------------------------------------------------ editor state
    def _is_dirty(self) -> bool:
        return self.editor.toPlainText() != self._saved_text

    def _set_dirty(self, dirty: bool) -> None:
        self.dirty_badge.setVisible(dirty)
        self.save_btn.setText("保存规则" if not dirty else "保存修改")

    def _on_text_changed(self) -> None:
        self._set_dirty(self._is_dirty())
        if self.banner.isVisible():
            self.banner.clear()
        self._schedule_evaluate()

    def _restore_default(self) -> None:
        self.editor.setPlainText(DEFAULT_GLOBAL_IGNORE)
        self.banner.set_message("已填入默认规则，点击「保存修改」后生效。", "info")

    def _save(self) -> None:
        text = self.editor.toPlainText()
        try:
            self.controller.save_settings(global_ignore=text)
        except ConfigError as exc:
            self.banner.set_message(str(exc), "error")
            return
        self._saved_text = self.controller.store.settings.global_ignore
        self._set_dirty(False)
        self.banner.set_message("全局忽略规则已保存，正在运行的项目已即时应用新规则。", "success")
        if self.controller.main_window is not None:
            self.controller.main_window.show_toast("全局忽略规则已保存")
        self._evaluate()

    # ------------------------------------------------------------------ tester
    def _schedule_evaluate(self) -> None:
        QTimer.singleShot(0, self._evaluate)

    def _evaluate(self) -> None:
        raw = self.path_edit.text().strip()
        if not raw:
            self.test_banner.clear()
            return
        scope = self.scope_combo.currentData() or "__global__"
        project_rules = ""
        if scope != "__global__":
            project = self.controller.store.project_by_id(scope)
            project_rules = project.ignore_rules if project else ""
        try:
            matcher = IgnoreMatcher(self.editor.toPlainText(), project_rules)
        except IgnoreRuleError as exc:
            self.test_banner.set_message(str(exc), "error")
            return
        rel = normalize_rel(raw.replace("\\", "/"))
        if not rel:
            self.test_banner.clear()
            return
        ignored = matcher.is_ignored(rel, self.dir_check.isChecked())
        if ignored:
            self.test_banner.set_message(
                f"将被忽略：「{rel}」的变化不会触发同步（命中当前规则）。", "warning"
            )
        else:
            self.test_banner.set_message(
                f"不会忽略：「{rel}」的变化会正常进入同步队列。", "success"
            )
