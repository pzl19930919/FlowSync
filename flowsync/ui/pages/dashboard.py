"""首页：监听总览、实时统计、项目状态与最近同步动态。"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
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

from ...core.engine import human_size
from ...core.models import ProjectConfig
from .. import theme
from ..controller import AppController, describe_project_state
from ..icons import icon, icon_pixmap
from ..widgets import (
    Badge,
    Button,
    Card,
    CheckBox,
    ElidedLabel,
    EmptyState,
    IconBubble,
    PageHeader,
    ToggleSwitch,
)

LEVEL_TONES = {
    "success": ("#E7F8F1", "#0E9F6E", "check"),
    "warning": ("#FFF4E0", "#D9870F", "alert-triangle"),
    "error": ("#FDECEC", "#D63C42", "alert-circle"),
    "info": ("#EBF2FF", "#2F6FED", "info"),
}

STATE_ICONS = {
    "listening": ("wifi", theme.SUCCESS_SOFT, theme.SUCCESS),
    "syncing": ("upload-cloud", theme.INFO_SOFT, theme.INFO),
    "waiting": ("clock", theme.WARNING_SOFT, theme.WARNING),
    "missing": ("folder", theme.DANGER_SOFT, theme.DANGER),
    "error": ("alert-triangle", theme.DANGER_SOFT, theme.DANGER),
    "stopped": ("power", "#F0F3F8", "#7C889D"),
    "disabled": ("power", "#F0F3E8", "#98A3B6"),
}


def _font(px: int, weight: QFont.Weight = QFont.Normal) -> QFont:
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def _time_short(ts: str) -> str:
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").strftime("%H:%M:%S")
    except Exception:
        return ts[-8:] if len(ts) >= 8 else ts


def describe_activity(act: dict) -> tuple[str, str, str, str, str]:
    """把活动记录转为动态列表的 (标题, 说明, 图标, 背景色, 前景色)。"""
    level = act.get("level", "info")
    action = act.get("action", "system")
    rel = act.get("rel_path", "") or ""
    project = act.get("project_name", "系统") or "系统"
    ts = _time_short(act.get("ts", ""))
    message = act.get("message", "") or ""
    bg, fg, ic = LEVEL_TONES.get(level, LEVEL_TONES["info"])

    if action == "upload":
        if level == "success":
            retry = "重试成功 · " if "重试成功" in message else ""
            dur = act.get("duration_ms", 0) or 0
            dur_text = f"{dur / 1000:.2f} s" if dur >= 1000 else f"{dur:.0f} ms"
            title = rel
            sub = f"{project} · {retry}{human_size(act.get('size', 0))} · {dur_text} · {ts}"
            return title, sub, ic, bg, fg
        if level == "warning" and rel:
            return f"补传排队：{rel}", f"{project} · 文件在上传期间发生变化 · {ts}", ic, bg, fg
        return f"上传失败：{rel or '未知文件'}", f"{project} · {message} · {ts}", ic, bg, fg
    if action == "delete":
        if level == "success":
            return f"已删除 {rel}", f"{project} · {ts}", ic, bg, fg
        return f"删除失败：{rel}", f"{project} · {message} · {ts}", ic, bg, fg
    # 系统消息
    if project == "系统":
        return message, f"系统 · {ts}", ic, bg, fg
    return message, f"{project} · {ts}", ic, bg, fg


class HeroCard(QFrame):
    """首页顶部渐变状态卡，自绘背景、光晕、同步环与文字。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(136)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._running = False
        self._pill = "监听已停止"
        self._headline = "监听已停止，随时可以重新启动"
        self._subtitle = ""

    def set_state(self, running: bool, pill: str, headline: str, subtitle: str) -> None:
        if (running, pill, headline, subtitle) == (self._running, self._pill, self._headline, self._subtitle):
            return
        self._running = running
        self._pill = pill
        self._headline = headline
        self._subtitle = subtitle
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 16, 16)
        grad = QLinearGradient(0, 0, w * 0.85, h)
        if self._running:
            grad.setColorAt(0.0, QColor("#111D3B"))
            grad.setColorAt(0.55, QColor("#1A2D60"))
            grad.setColorAt(1.0, QColor("#263F8B"))
        else:
            grad.setColorAt(0.0, QColor("#1B2438"))
            grad.setColorAt(0.55, QColor("#26324B"))
            grad.setColorAt(1.0, QColor("#34415E"))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawPath(path)

        p.save()
        p.setClipPath(path)
        # 光晕装饰
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 9))
        p.drawEllipse(QPointF(w - 40, -60), 210, 190)
        p.setBrush(QColor(113, 128, 255, 34 if self._running else 16))
        p.drawEllipse(QPointF(w - 220, h + 80), 230, 150)
        p.setBrush(QColor(94, 234, 212, 16 if self._running else 6))
        p.drawEllipse(QPointF(w * 0.46, -110), 280, 130)

        # 细网格点装饰（右上）
        p.setBrush(QColor(255, 255, 255, 36))
        for row in range(4):
            for col in range(7):
                p.drawEllipse(QPointF(w - 196 + col * 15, 22 + row * 15), 1.15, 1.15)
        p.restore()

        text_w = max(120.0, w - 190.0)

        # 状态胶囊
        pill_font = _font(12, QFont.DemiBold)
        p.setFont(pill_font)
        fm = p.fontMetrics()
        pill_w = fm.horizontalAdvance(self._pill) + 38
        pill_rect = QRectF(24, 17, pill_w, 26)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 28))
        p.drawRoundedRect(pill_rect, 13, 13)
        dot = QColor("#4ADE80") if self._running else QColor("#A8B4C8")
        p.setBrush(dot)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(24 + 15, 30), 3.6, 3.6)
        if self._running:
            p.setBrush(QColor(74, 222, 128, 48))
            p.drawEllipse(QPointF(24 + 15, 30), 7.0, 7.0)
            p.setBrush(dot)
            p.drawEllipse(QPointF(24 + 15, 30), 3.6, 3.6)
        p.setPen(QColor(255, 255, 255, 235))
        p.drawText(QRectF(24 + 26, 17, pill_w - 30, 26), int(Qt.AlignLeft | Qt.AlignVCenter), self._pill)

        # 主标题
        head_font = _font(21, QFont.Bold)
        p.setFont(head_font)
        p.setPen(QColor("#FFFFFF"))
        head = p.fontMetrics().elidedText(self._headline, Qt.ElideRight, int(text_w))
        p.drawText(QRectF(24, 54, text_w, 32), int(Qt.AlignLeft | Qt.AlignVCenter), head)

        # 副标题
        sub_font = _font(12)
        p.setFont(sub_font)
        p.setPen(QColor(226, 232, 250, 190))
        sub = p.fontMetrics().elidedText(self._subtitle, Qt.ElideRight, int(text_w))
        p.drawText(QRectF(24, 92, text_w, 22), int(Qt.AlignLeft | Qt.AlignVCenter), sub)

        # 右侧同步环
        cx, cy = w - 76.0, h / 2.0
        r = 40.0
        ring_pen = QPen(QColor(255, 255, 255, 34))
        ring_pen.setWidthF(6.0)
        p.setPen(ring_pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r, r)
        arc_pen = QPen(QColor("#8C9BFF") if self._running else QColor("#93A1BA"))
        arc_pen.setWidthF(6.0)
        arc_pen.setCapStyle(Qt.RoundCap)
        p.setPen(arc_pen)
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 90 * 16, -265 * 16)
        if self._running:
            # 青绿色高亮弧段
            accent = QPen(QColor("#5EEAD4"))
            accent.setWidthF(6.0)
            accent.setCapStyle(Qt.RoundCap)
            p.setPen(accent)
            p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 10 * 16, -42 * 16)
        inner = QColor(255, 255, 255, 22)
        p.setPen(Qt.NoPen)
        p.setBrush(inner)
        p.drawEllipse(QPointF(cx, cy), 27, 27)
        pix = icon_pixmap("zap" if self._running else "power", "#FFFFFF", 24, 2.0)
        p.drawPixmap(QPointF(cx - 12, cy - 12), pix)
        p.end()


class StatCard(QFrame):
    def __init__(self, icon_name: str, title: str, fg: str, bg: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setFixedHeight(92)
        self._fg = fg
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 12, 14, 12)
        h.setSpacing(12)
        self.bubble = IconBubble(icon_name, size=40, bg=bg, fg=fg, icon_size=19)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(0)
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet("font-size: 12px; color: #7C889D;")
        self.value_label = QLabel("0")
        self.value_label.setStyleSheet("font-size: 24px; font-weight: 700; color: #101C34;")
        self.sub_label = QLabel("")
        self.sub_label.setStyleSheet("font-size: 11px; color: #93A0B4;")
        texts.addWidget(self.title_label)
        texts.addWidget(self.value_label)
        texts.addWidget(self.sub_label)
        h.addWidget(self.bubble, 0, Qt.AlignVCenter)
        h.addLayout(texts, 1)
        self._icon_name = icon_name
        self._bg = bg
        self._fg = fg

    def set_data(
        self,
        value: str,
        sub: str,
        icon_name: str | None = None,
        fg: str | None = None,
        bg: str | None = None,
        value_color: str = "#101C34",
    ) -> None:
        if self.value_label.text() != value:
            self.value_label.setText(value)
        self.sub_label.setText(sub)
        if self.value_label.styleSheet().find(value_color) < 0:
            self.value_label.setStyleSheet(f"font-size: 24px; font-weight: 700; color: {value_color};")
        icon_name = icon_name or self._icon_name
        fg = fg or self._fg
        bg = bg or self._bg
        if (icon_name, fg, bg) != (self._icon_name, self._fg, self._bg):
            self._icon_name, self._fg, self._bg = icon_name, fg, bg
            self.bubble.set_icon(icon_name, fg, bg)


class FeedItem(QWidget):
    def __init__(self, act: dict, parent: QWidget | None = None):
        super().__init__(parent)
        title, sub, ic, bg, fg = describe_activity(act)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 7, 0, 7)
        h.setSpacing(10)
        bubble = IconBubble(ic, size=30, bg=bg, fg=fg, icon_size=15)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        self.title_label = ElidedLabel(title, Qt.ElideMiddle)
        self.title_label.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #25324B;")
        self.sub_label = ElidedLabel(sub, Qt.ElideRight)
        self.sub_label.setStyleSheet("font-size: 11.5px; color: #8A96AA;")
        self.sub_label.setToolTip(sub)
        texts.addWidget(self.title_label)
        texts.addWidget(self.sub_label)
        h.addWidget(bubble, 0, Qt.AlignTop)
        h.addLayout(texts, 1)


class ProjectMonitorRow(QWidget):
    selected_changed = Signal(str, bool)

    def __init__(self, project: ProjectConfig, server_name: str, controller: AppController, parent=None):
        super().__init__(parent)
        self.setObjectName("DashRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(64)
        self._controller = controller
        self.project_id = project.id
        h = QHBoxLayout(self)
        h.setContentsMargins(6, 8, 6, 8)
        h.setSpacing(9)
        self.check = CheckBox(False)
        self.check.setToolTip("勾选后可通过右上角批量启动 / 批量停止操作")
        self.check.toggled.connect(lambda checked: self.selected_changed.emit(self.project_id, checked))
        h.addWidget(self.check, 0, Qt.AlignVCenter)
        self.bubble = IconBubble("power", size=36, bg="#F0F3F8", fg="#7C889D", icon_size=17)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(2)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(7)
        self.name_label = ElidedLabel(project.name, Qt.ElideRight)
        self.name_label.setStyleSheet("font-size: 13px; font-weight: 600; color: #1B2740;")
        self.badge = Badge("未启动", "neutral")
        top.addWidget(self.name_label, 0)
        top.addWidget(self.badge, 0)
        top.addStretch(1)
        target = f"{project.local_path}  →  {server_name}:{project.remote_path}"
        self.path_label = ElidedLabel(target, Qt.ElideMiddle)
        self.path_label.setStyleSheet("font-size: 11.5px; color: #8A96AA;")
        self.path_label.setToolTip(target)
        texts.addLayout(top)
        texts.addWidget(self.path_label)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)
        right.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.queue_label = QLabel("")
        self.queue_label.setAlignment(Qt.AlignRight)
        self.queue_label.setStyleSheet("font-size: 11px; color: #8A96AA;")
        self.switch = ToggleSwitch(checked=project.enabled)
        self.switch.setToolTip("启用或关闭该项目")
        self.switch.toggled.connect(self._on_switch)
        right.addWidget(self.queue_label, 0, Qt.AlignRight)
        right.addWidget(self.switch, 0, Qt.AlignRight)

        h.addWidget(self.bubble, 0, Qt.AlignVCenter)
        h.addLayout(texts, 1)
        h.addLayout(right, 0)
        self.update_state(project, False, {})

    def _on_switch(self, checked: bool) -> None:
        pid = self.project_id
        QTimer.singleShot(0, lambda: self._commit(pid, checked))

    def set_selected(self, selected: bool) -> None:
        if self.check.isChecked() == bool(selected):
            return
        self.check.blockSignals(True)
        self.check.setChecked(bool(selected))
        self.check.blockSignals(False)

    def _commit(self, pid: str, checked: bool) -> None:
        try:
            self._controller.set_project_enabled(pid, checked)
        except Exception as exc:  # noqa: BLE001
            if self._controller.main_window is not None:
                self._controller.main_window.show_toast(f"更新项目状态失败：{exc}")

    def update_state(self, project: ProjectConfig, running: bool, snapshot: dict) -> None:
        status, label, tone, message = describe_project_state(project, running, snapshot)
        self.badge.update_state(label, tone)
        icon_name, bg, fg = STATE_ICONS.get(status, STATE_ICONS["stopped"])
        self.bubble.set_icon(icon_name, fg, bg)
        info = snapshot.get("projects", {}).get(project.id, {})
        if not project.enabled:
            queue_text = "已禁用"
        elif not running:
            queue_text = "等待启动"
        elif status == "syncing":
            queue_text = f"队列 {info.get('queued', 0)}"
        elif status == "waiting":
            queue_text = f"重试 {max(1, info.get('failed', 0))}"
        elif status == "listening":
            queue_text = "队列 0"
        else:
            queue_text = ""
        self.queue_label.setText(queue_text)
        self.queue_label.setToolTip(message or "")
        self.switch.blockSignals(True)
        self.switch.setChecked(project.enabled)
        self.switch.blockSignals(False)


class DashboardPage(QWidget):
    def __init__(self, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._rows: dict[str, ProjectMonitorRow] = {}
        self._selected: set[str] = set()
        self._feed_widgets: list[QWidget] = []
        self._last_snapshot: dict = {}
        self._build_ui()
        controller.config_changed.connect(self.refresh)
        controller.engine_changed.connect(self._on_engine_changed)
        controller.activity_received.connect(self._on_activity)
        controller.activities_cleared.connect(self._render_history)
        self.refresh()
        self._render_history()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 16, 26, 20)
        root.setSpacing(14)

        self.header = PageHeader(
            "同步总览",
            "实时掌握每个项目的文件变化与上传状态，所有上传均在后台静默完成。",
        )
        self.restart_btn = Button("重启监听", "secondary", "restart", height=36)
        self.stop_btn = Button("停止监听", "danger", "stop", height=36)
        self.start_btn = Button("启动监听", "primary", "play", height=36, min_width=104)
        self.restart_btn.clicked.connect(self._on_restart)
        self.stop_btn.clicked.connect(self._on_stop)
        self.start_btn.clicked.connect(self._on_start)
        self.header.add_action(self.restart_btn)
        self.header.add_action(self.stop_btn)
        self.header.add_action(self.start_btn)
        root.addWidget(self.header)

        self.hero = HeroCard()
        root.addWidget(self.hero)

        stats = QHBoxLayout()
        stats.setContentsMargins(0, 0, 0, 0)
        stats.setSpacing(14)
        self.stat_projects = StatCard("layers", "监听项目", theme.PRIMARY, theme.PRIMARY_SOFT)
        self.stat_queue = StatCard("upload-cloud", "待上传队列", theme.INFO, theme.INFO_SOFT)
        self.stat_uploaded = StatCard("check-circle", "已同步文件", theme.SUCCESS, theme.SUCCESS_SOFT)
        self.stat_failed = StatCard("alert-triangle", "异常任务", "#B5650A", theme.WARNING_SOFT)
        for card in (self.stat_projects, self.stat_queue, self.stat_uploaded, self.stat_failed):
            stats.addWidget(card, 1)
        root.addLayout(stats)

        lower = QHBoxLayout()
        lower.setContentsMargins(0, 0, 0, 0)
        lower.setSpacing(14)

        # ---- 左：项目监听状态
        projects_card = Card(padding=(18, 14, 18, 10), spacing=8)
        projects_card.setMinimumHeight(220)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        title = QLabel("项目监听状态")
        title.setObjectName("SectionTitle")
        self.projects_badge = Badge("0 个监听中", "neutral")
        self.batch_start_btn = Button("批量启动", "secondary", "play", height=30, icon_size=13)
        self.batch_stop_btn = Button("批量停止", "secondary", "stop", height=30, icon_size=13)
        self.batch_start_btn.setToolTip("启用已勾选的项目；监听总开关未运行时同时开启监听")
        self.batch_stop_btn.setToolTip("关闭已勾选的项目，使其不再参与同步（不影响其他项目）")
        self.batch_start_btn.clicked.connect(self._on_batch_start)
        self.batch_stop_btn.clicked.connect(self._on_batch_stop)
        manage_btn = Button("管理项目 →", "link", height=28)
        manage_btn.clicked.connect(lambda: self._navigate("projects"))
        sel_wrap = QWidget()
        sel_l = QHBoxLayout(sel_wrap)
        sel_l.setContentsMargins(0, 0, 0, 0)
        sel_l.setSpacing(4)
        self.select_all = CheckBox(False)
        self.select_all.setToolTip("全选 / 取消全选全部项目")
        self.select_all.toggled.connect(self._on_toggle_all)
        sel_label = QLabel("全选")
        sel_label.setStyleSheet("font-size: 12px; color: #7C889D;")
        sel_l.addWidget(self.select_all)
        sel_l.addWidget(sel_label)
        head.addWidget(title)
        head.addWidget(self.projects_badge)
        head.addStretch(1)
        head.addWidget(sel_wrap)
        head.addWidget(self.batch_start_btn)
        head.addWidget(self.batch_stop_btn)
        head.addWidget(manage_btn)
        projects_card.body.addLayout(head)

        self.projects_stack = QStackedWidget()
        self.projects_stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        empty_projects = EmptyState(
            "folder",
            "还没有同步项目",
            "创建项目并选择本地目录与服务器路径，监听启动后文件变化会自动上传。",
            "新建项目",
            "plus",
        )
        if empty_projects.button is not None:
            empty_projects.button.clicked.connect(self._new_project)
        self.projects_stack.addWidget(empty_projects)
        self.projects_scroll = QScrollArea()
        self.projects_scroll.setWidgetResizable(True)
        self.projects_scroll.setFrameShape(QFrame.NoFrame)
        self.projects_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.projects_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.projects_container = QWidget()
        self.projects_layout = QVBoxLayout(self.projects_container)
        self.projects_layout.setContentsMargins(0, 0, 4, 0)
        self.projects_layout.setSpacing(0)
        self.projects_layout.addStretch(1)
        self.projects_scroll.setWidget(self.projects_container)
        self.projects_stack.addWidget(self.projects_scroll)
        projects_card.body.addWidget(self.projects_stack, 1)
        lower.addWidget(projects_card, 13)

        # ---- 右：最近同步
        recent_card = Card(padding=(18, 14, 18, 12), spacing=8)
        recent_card.setMinimumHeight(220)
        rhead = QHBoxLayout()
        rhead.setContentsMargins(0, 0, 0, 0)
        rhead.setSpacing(8)
        rtitle = QLabel("最近同步")
        rtitle.setObjectName("SectionTitle")
        all_btn = Button("查看全部 →", "link", height=28)
        all_btn.clicked.connect(lambda: self._navigate("history"))
        rhead.addWidget(rtitle)
        rhead.addStretch(1)
        rhead.addWidget(all_btn)
        recent_card.body.addLayout(rhead)

        self.recent_stack = QStackedWidget()
        self.recent_stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        recent_empty = QWidget()
        ev = QVBoxLayout(recent_empty)
        ev.setContentsMargins(10, 24, 10, 16)
        ev.setSpacing(8)
        ev.setAlignment(Qt.AlignCenter)
        ev.addWidget(IconBubble("inbox", size=52, bg="#F1F4FA", fg="#94A3B8", icon_size=23), 0, Qt.AlignHCenter)
        et = QLabel("暂无同步动态")
        et.setAlignment(Qt.AlignCenter)
        et.setStyleSheet("font-size: 13px; font-weight: 600; color: #4A5872;")
        es = QLabel("修改项目内的文件后，同步结果会实时显示在这里")
        es.setAlignment(Qt.AlignCenter)
        es.setWordWrap(True)
        es.setStyleSheet("font-size: 12px; color: #8A96AA;")
        ev.addWidget(et)
        ev.addWidget(es)
        self.recent_stack.addWidget(recent_empty)

        self.recent_scroll = QScrollArea()
        self.recent_scroll.setWidgetResizable(True)
        self.recent_scroll.setFrameShape(QFrame.NoFrame)
        self.recent_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.recent_container = QWidget()
        self.recent_layout = QVBoxLayout(self.recent_container)
        self.recent_layout.setContentsMargins(0, 0, 4, 0)
        self.recent_layout.setSpacing(0)
        self.recent_layout.addStretch(1)
        self.recent_scroll.setWidget(self.recent_container)
        self.recent_stack.addWidget(self.recent_scroll)
        recent_card.body.addWidget(self.recent_stack, 1)
        lower.addWidget(recent_card, 9)

        root.addLayout(lower, 1)
        self._refresh_actions()

    # ------------------------------------------------------------------ helpers
    def _navigate(self, key: str) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.navigate_to(key)

    def _new_project(self) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.open_new_project()

    def _toast(self, text: str) -> None:
        if self.controller.main_window is not None:
            self.controller.main_window.show_toast(text)

    # ------------------------------------------------------------------ actions
    def _on_start(self) -> None:
        self.controller.start_engine()
        self._toast("监听已启动")

    def _on_stop(self) -> None:
        self.controller.stop_engine()
        self._toast("监听已停止")

    def _on_restart(self) -> None:
        self.controller.restart_engine()
        self._toast("监听已重启，配置已重新加载")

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

    def _selected_projects(self) -> list[ProjectConfig]:
        return [p for p in self.controller.store.projects if p.id in self._selected]

    def _on_row_selected(self, project_id: str, checked: bool) -> None:
        if checked:
            self._selected.add(project_id)
        else:
            self._selected.discard(project_id)
        self._refresh_actions()

    def _on_toggle_all(self, checked: bool) -> None:
        projects = list(self.controller.store.projects)
        self._selected = {p.id for p in projects} if checked else set()
        for pid, row in self._rows.items():
            row.set_selected(checked)
        self._refresh_actions()

    def _on_engine_changed(self, _running: bool) -> None:
        self._refresh_actions()
        self.on_tick(self.controller.engine.snapshot())

    def _refresh_actions(self) -> None:
        running = self.controller.engine.is_running
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.restart_btn.setEnabled(running)
        projects = list(self.controller.store.projects)
        all_checked = bool(projects) and all(p.id in self._selected for p in projects)
        partial = any(p.id in self._selected for p in projects) and not all_checked
        self.select_all.blockSignals(True)
        self.select_all.setChecked(all_checked)
        self.select_all.setPartial(partial)
        self.select_all.blockSignals(False)
        self.select_all.setEnabled(bool(projects))

        selected = [p for p in projects if p.id in self._selected]
        has_sel = bool(selected)
        self.batch_start_btn.setEnabled(has_sel and (not running or any(not p.enabled for p in selected)))
        self.batch_stop_btn.setEnabled(has_sel and any(p.enabled for p in selected))

    # ------------------------------------------------------------------ data rendering
    def refresh(self) -> None:
        """配置变化时重建项目列表（保留实时状态由 tick 填充）。"""
        # 清除旧行
        self._rows.clear()
        while self.projects_layout.count() > 1:
            item = self.projects_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        projects = self.controller.store.projects
        self._selected &= {p.id for p in projects}
        servers = {s.id: s for s in self.controller.store.servers}
        for idx, project in enumerate(projects):
            server = servers.get(project.server_id)
            row = ProjectMonitorRow(project, server.name if server else "未知服务器", self.controller)
            row.set_selected(project.id in self._selected)
            row.selected_changed.connect(self._on_row_selected)
            self.projects_layout.insertWidget(idx, row)
            self._rows[project.id] = row
        self.projects_stack.setCurrentIndex(1 if projects else 0)
        self._refresh_actions()
        self.on_tick(self.controller.engine.snapshot())

    def on_tick(self, snap: dict) -> None:
        self._last_snapshot = snap
        totals = snap.get("totals", {})
        running = bool(snap.get("running"))
        projects = self.controller.store.projects
        by_id = {p.id: p for p in projects}
        self._refresh_actions()

        enabled = int(totals.get("enabled_projects", 0))
        total = int(totals.get("total_projects", 0))
        active = int(totals.get("active_runtimes", 0)) if running else 0
        queued = int(totals.get("queued", 0))
        retrying = int(totals.get("retrying", 0))
        failed = int(totals.get("failed", 0))
        syncing = int(totals.get("syncing", 0))
        listening = int(totals.get("listening", 0))
        session_uploads = int(totals.get("session_uploads", 0))
        session_bytes = int(totals.get("session_bytes", 0))

        # 顶部渐变卡
        if running:
            if active == 0:
                headline = "监听已就绪，等待项目启用"
                subtitle = f"共 {total} 个项目 · 0 个正在监听 · 请启用或新建项目"
            elif syncing:
                headline = "所有变更，正在被实时捕获"
                subtitle = f"{active} 个项目在线 · {syncing} 个正在同步 · {listening} 个空闲待命"
            else:
                headline = "监听已就绪，等待文件变化"
                subtitle = f"{active} 个项目在线 · {enabled} 个已启用 · {total - enabled} 个已关闭不参与同步"
            self.hero.set_state(True, "监听运行中", headline, subtitle)
        else:
            if enabled:
                headline = "监听已停止，随时可以重新启动"
                subtitle = f"{enabled} 个项目已启用，启动后将立即监听本地变化"
            else:
                headline = "监听已停止，等待启用项目"
                subtitle = "新建项目并启用后，点击右上角「启动监听」开始同步"
            self.hero.set_state(False, "监听已停止", headline, subtitle)

        # 统计卡
        self.stat_projects.set_data(str(active), f"{enabled} 已启用 / {total} 全部")
        if retrying:
            self.stat_queue.set_data(str(queued), f"其中 {retrying} 个等待重试")
        else:
            self.stat_queue.set_data(str(queued), "已合并高频事件，按序上传")
        if session_uploads:
            self.stat_uploaded.set_data(str(session_uploads), f"本次运行 · 共 {human_size(session_bytes)}")
        else:
            self.stat_uploaded.set_data("0", "本次运行尚未上传文件")
        if failed:
            self.stat_failed.set_data(
                str(failed), "失败任务自动退避重试中", "alert-triangle", theme.DANGER, theme.DANGER_SOFT, theme.DANGER
            )
        else:
            self.stat_failed.set_data(
                "0", "全部正常，无异常任务", "check-circle", theme.SUCCESS, theme.SUCCESS_SOFT
            )

        # 项目列表徽标
        total_projects = len(projects)
        self.projects_badge.update_state(
            f"{active}/{total_projects} 监听中" if total_projects else "暂无项目",
            "primary" if running and active else "neutral",
        )
        for pid, row in self._rows.items():
            project = by_id.get(pid)
            if project is not None:
                row.update_state(project, running, snap)

    # ------------------------------------------------------------------ recent feed
    def _render_history(self) -> None:
        while self._feed_widgets:
            w = self._feed_widgets.pop()
            self.recent_layout.removeWidget(w)
            w.deleteLater()
        for act in self.controller.recent_activities(14):
            self._append_feed(act)
        self.recent_stack.setCurrentIndex(1 if self._feed_widgets else 0)

    def _append_feed(self, act: dict) -> None:
        widget = FeedItem(act)
        self.recent_layout.insertWidget(0, widget)
        self._feed_widgets.append(widget)
        while len(self._feed_widgets) > 14:
            old = self._feed_widgets.pop(0)
            self.recent_layout.removeWidget(old)
            old.deleteLater()
        self.recent_stack.setCurrentIndex(1)
        QTimer.singleShot(0, lambda: self.recent_scroll.verticalScrollBar().setValue(0))

    def _on_activity(self, act: dict) -> None:
        self._append_feed(act)
