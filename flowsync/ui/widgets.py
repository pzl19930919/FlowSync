"""通用界面组件：按钮、开关、卡片、徽标、输入框、空状态、提示条等。"""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .icons import icon, icon_pixmap


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def lerp_color(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
        int(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


_VARIANT_ICON_COLORS = {
    "primary": "#FFFFFF",
    "secondary": "#485671",
    "ghost": "#56647C",
    "danger": "#D63C42",
    "dangerSolid": "#FFFFFF",
    "link": "#4F5FF7",
}


class Button(QPushButton):
    def __init__(
        self,
        text: str = "",
        variant: str = "primary",
        icon_name: str | None = None,
        parent: QWidget | None = None,
        height: int = 36,
        icon_size: int = 16,
        min_width: int | None = None,
    ):
        super().__init__(text, parent)
        self._variant = variant
        self._icon_name = icon_name
        self._icon_size_px = icon_size
        self.setProperty("variant", variant)
        self.setFixedHeight(height)
        self.setIconSize(QSize(icon_size, icon_size))
        self.setCursor(Qt.PointingHandCursor)
        if min_width:
            self.setMinimumWidth(min_width)
        if icon_name:
            self._apply_icon()

    def _apply_icon(self) -> None:
        if not self._icon_name:
            return
        color = _VARIANT_ICON_COLORS.get(self._variant, "#485671")
        self.setIcon(icon(self._icon_name, color, self._icon_size_px, 2.0))

    def set_icon(self, name: str | None) -> None:
        self._icon_name = name
        if name:
            self._apply_icon()
        else:
            self.setIcon(QIcon())

    def set_variant(self, variant: str) -> None:
        if variant == self._variant:
            return
        self._variant = variant
        self.setProperty("variant", variant)
        self._apply_icon()
        repolish(self)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)

    @property
    def variant(self) -> str:
        return self._variant


class IconButton(QPushButton):
    def __init__(
        self,
        icon_name: str,
        tooltip: str = "",
        tone: str = "default",
        size: int = 32,
        icon_size: int = 16,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._icon_name = icon_name
        self._tone = tone
        self._icon_size_px = icon_size
        self.setObjectName("IconButton")
        self.setProperty("tone", tone)
        self.setFixedSize(size, size)
        self.setIconSize(QSize(icon_size, icon_size))
        self.setCursor(Qt.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)
        self._apply_icon()

    def _apply_icon(self) -> None:
        color = "#D9575C" if self._tone == "danger" else "#6B788E"
        self.setIcon(icon(self._icon_name, color, self._icon_size_px, 1.9))

    def set_icon_name(self, name: str) -> None:
        self._icon_name = name
        self._apply_icon()

    def set_tone(self, tone: str) -> None:
        self._tone = tone
        self.setProperty("tone", tone)
        self._apply_icon()
        repolish(self)


class ToggleSwitch(QAbstractButton):
    """iOS 风格开关，带 140ms 滑块动画。"""

    def __init__(self, parent: QWidget | None = None, checked: bool = False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(44, 24)
        self.setCursor(Qt.PointingHandCursor)
        self._knob = 1.0 if checked else 0.0
        self.setChecked(checked)
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_knob(self) -> float:
        return self._knob

    def _set_knob(self, value: float) -> None:
        self._knob = float(value)
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._knob)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        super().setChecked(checked)
        if hasattr(self, "_anim"):
            self._anim.stop()
        self._knob = 1.0 if checked else 0.0
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        off = QColor("#C9D3E2") if self.isEnabled() else QColor("#DDE4EE")
        on = QColor(theme.PRIMARY) if self.isEnabled() else QColor("#B9C0F7")
        track = lerp_color(off, on, self._knob)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        d = h - 6
        x = 3 + self._knob * (w - 6 - d)
        p.setBrush(QColor(15, 23, 42, 24))
        p.drawEllipse(QRectF(x, 3.6, d, d))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, 3, d, d))
        p.end()

    def sizeHint(self) -> QSize:
        return QSize(44, 24)


class CheckBox(QAbstractButton):
    """圆角复选框，自绘勾选/半选状态，用于列表选择与全选。"""

    def __init__(self, checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self._partial = False
        self._hover = False
        self.setFixedSize(20, 20)
        self.setCursor(Qt.PointingHandCursor)
        super().setChecked(bool(checked))

    def setPartial(self, partial: bool) -> None:
        partial = bool(partial)
        if self._partial != partial:
            self._partial = partial
            self.update()

    def isPartial(self) -> bool:
        return self._partial

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        super().setChecked(bool(checked))
        if not checked:
            self._partial = False
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(20, 20)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        active = self.isChecked() or self._partial
        box = QRectF((self.width() - 17) / 2.0, (self.height() - 17) / 2.0, 17, 17)
        if active:
            fill = QColor(theme.PRIMARY) if self.isEnabled() else QColor("#B9C0F7")
            p.setPen(QPen(fill, 1.0))
            p.setBrush(fill)
        else:
            border = QColor(theme.PRIMARY) if (self._hover and self.isEnabled()) else QColor("#C5D0E2")
            p.setPen(QPen(border, 1.0))
            p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(box, 5, 5)
        if active:
            pen = QPen(QColor("#FFFFFF"), 1.9)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            cx, cy = box.center().x(), box.center().y()
            if self._partial:
                p.drawLine(QPointF(cx - 4.0, cy), QPointF(cx + 4.0, cy))
            else:
                path = QPainterPath()
                path.moveTo(cx - 4.2, cy + 0.1)
                path.lineTo(cx - 1.3, cy + 3.0)
                path.lineTo(cx + 4.3, cy - 3.0)
                p.drawPath(path)
        p.end()


class Badge(QLabel):
    def __init__(self, text: str = "", tone: str = "neutral", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setObjectName("Badge")
        self.setProperty("tone", tone)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setMinimumHeight(22)

    def sizeHint(self) -> QSize:
        base = super().sizeHint()
        width = self.fontMetrics().horizontalAdvance(self.text()) + 22
        return QSize(max(base.width(), width), max(22, base.height()))

    def set_tone(self, tone: str) -> None:
        if self.property("tone") == tone:
            return
        self.setProperty("tone", tone)
        repolish(self)

    def update_state(self, text: str, tone: str) -> None:
        self.setText(text)
        self.set_tone(tone)
        self.adjustSize()


class ElidedLabel(QLabel):
    """单行路径/文本标签：根据可用宽度自动省略，支持鼠标选中与复制，完整内容放入 tooltip。"""

    def __init__(self, text: str = "", mode: Qt.TextElideMode = Qt.ElideMiddle, parent: QWidget | None = None):
        super().__init__(parent)
        self._full_text = ""
        self._shown_text = ""
        self._mode = mode
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setTextFormat(Qt.PlainText)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.setProperty("textSelectReady", True)
        self.setProperty("customContextMenu", True)
        self._apply_text(text or "")

    def _apply_text(self, text: str) -> None:
        self._full_text = text
        self.setToolTip(text)
        self._refresh_elide()
        self.updateGeometry()

    def setText(self, text: str) -> None:  # noqa: N802
        self._apply_text(text or "")

    def text(self) -> str:
        return self._full_text

    def set_mode(self, mode: Qt.TextElideMode) -> None:
        self._mode = mode
        self._refresh_elide()
        self.update()

    def _refresh_elide(self) -> None:
        width = max(0, self.contentsRect().width())
        if width <= 0:
            shown = self._full_text
        else:
            shown = self.fontMetrics().elidedText(self._full_text, self._mode, width)
        if shown != self._shown_text:
            self._shown_text = shown
            super().setText(shown)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(min(fm.horizontalAdvance(self._full_text) + 4, 520), fm.height() + 4)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, self.fontMetrics().height() + 4)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_elide()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "_shown_text"):
            self._refresh_elide()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        act_copy = menu.addAction("复制")
        act_copy.setEnabled(self.hasSelectedText())
        act_copy_all = menu.addAction("复制完整内容")
        act_select_all = menu.addAction("全选")
        chosen = menu.exec(event.globalPos())
        if chosen is act_copy:
            QApplication.clipboard().setText(self.selectedText())
        elif chosen is act_copy_all:
            QApplication.clipboard().setText(self._full_text)
        elif chosen is act_select_all:
            self.setSelection(0, len(self._shown_text))
            self.setFocus()


class Card(QFrame):
    def __init__(
        self,
        parent: QWidget | None = None,
        padding: tuple[int, int, int, int] = (20, 18, 20, 18),
        spacing: int = 12,
        object_name: str = "Card",
    ):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*padding)
        self.body.setSpacing(spacing)


class IconBubble(QWidget):
    """浅色圆角图标底座。"""

    def __init__(
        self,
        icon_name: str,
        size: int = 40,
        bg: str = theme.PRIMARY_SOFT,
        fg: str = theme.PRIMARY,
        icon_size: int | None = None,
        radius: float | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._size = size
        self._bg = QColor(bg)
        self._fg = fg
        self._icon_name = icon_name
        self._icon_size = icon_size or max(14, int(round(size * 0.5)))
        self._radius = radius if radius is not None else size * 0.3
        self._pix = icon_pixmap(icon_name, fg, self._icon_size)
        self.setFixedSize(size, size)

    def set_icon(self, icon_name: str, fg: str | None = None, bg: str | None = None) -> None:
        self._icon_name = icon_name
        if fg is not None:
            self._fg = fg
        if bg is not None:
            self._bg = QColor(bg)
        self._pix = icon_pixmap(icon_name, self._fg, self._icon_size)
        self.update()

    def set_bg(self, bg: str) -> None:
        self._bg = QColor(bg)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(self._bg)
        p.drawRoundedRect(QRectF(0, 0, self._size, self._size), self._radius, self._radius)
        logical = self._icon_size
        x = (self._size - logical) / 2.0
        y = (self._size - logical) / 2.0
        p.drawPixmap(QPointF(x, y), self._pix)
        p.end()


class Divider(QFrame):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setFixedHeight(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(10)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("PageTitle")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("PageSubtitle")
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setVisible(bool(subtitle))
        self.actions = QHBoxLayout()
        self.actions.setContentsMargins(0, 0, 0, 0)
        self.actions.setSpacing(8)
        top.addWidget(self.title_label, 0, Qt.AlignVCenter)
        top.addStretch(1)
        top.addLayout(self.actions)
        root.addLayout(top)
        root.addWidget(self.subtitle_label)

    def add_action(self, widget: QWidget) -> None:
        self.actions.addWidget(widget, 0, Qt.AlignVCenter)

    def set_subtitle(self, text: str) -> None:
        self.subtitle_label.setText(text)
        self.subtitle_label.setVisible(bool(text))


class EmptyState(QWidget):
    def __init__(
        self,
        icon_name: str,
        title: str,
        description: str,
        button_text: str | None = None,
        button_icon: str = "plus",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 36, 24, 36)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignCenter)
        bubble = IconBubble(icon_name, size=68, bg=theme.PRIMARY_SOFT, fg=theme.PRIMARY, icon_size=30)
        layout.addWidget(bubble, 0, Qt.AlignHCenter)
        layout.addSpacing(4)
        title_label = QLabel(title)
        title_label.setAlignment(Qt.AlignCenter)
        title_label.setStyleSheet("font-size: 16px; font-weight: 700; color: #17233D;")
        layout.addWidget(title_label)
        desc_label = QLabel(description)
        desc_label.setAlignment(Qt.AlignCenter)
        desc_label.setWordWrap(True)
        desc_label.setMaximumWidth(430)
        desc_label.setStyleSheet("font-size: 13px; color: #7C889D; line-height: 20px;")
        layout.addWidget(desc_label, 0, Qt.AlignHCenter)
        self.button: Button | None = None
        if button_text:
            layout.addSpacing(8)
            self.button = Button(button_text, "primary", button_icon, height=38)
            layout.addWidget(self.button, 0, Qt.AlignHCenter)


class Banner(QLabel):
    """内联提示条（表单错误、连接测试结果等）。"""

    _STYLES = {
        "info": ("#F1F5FE", "#3C5C9A", "#DFE8F8"),
        "success": ("#EAF9F2", "#0C7F5B", "#C9EFDF"),
        "warning": ("#FFF6E6", "#A35E08", "#F8E3BD"),
        "error": ("#FDEEEE", "#BE3339", "#F7D2D3"),
    }

    def __init__(self, text: str = "", tone: str = "info", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setVisible(bool(text))
        if text:
            self.set_message(text, tone)

    def set_message(self, text: str, tone: str = "info") -> None:
        bg, fg, border = self._STYLES.get(tone, self._STYLES["info"])
        self.setStyleSheet(
            f"QLabel {{ background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            f"border-radius: 9px; padding: 9px 12px; font-size: 12px; }}"
        )
        self.setText(text)
        self.setVisible(bool(text))

    def clear(self) -> None:
        self.setText("")
        self.setVisible(False)


class Toast(QLabel):
    """主窗口内的轻提示，显示在底部居中，自动消失。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            "QLabel#Toast { background-color: rgba(15, 27, 51, 236); color: #FFFFFF; "
            "border-radius: 11px; padding: 10px 20px; font-size: 13px; font-weight: 600; }"
        )
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self._parent = parent

    def show_message(self, text: str, duration: int = 2300) -> None:
        self.setText(text)
        self.adjustSize()
        parent = self._parent
        x = max(12, (parent.width() - self.width()) // 2)
        y = max(12, parent.height() - self.height() - 26)
        self.move(x, y)
        self.raise_()
        self.show()
        self._timer.start(duration)


class SelectBox(QComboBox):
    """统一样式的下拉选择框，右侧自绘箭头。"""

    def __init__(self, parent: QWidget | None = None, placeholder: str = ""):
        super().__init__(parent)
        self.setObjectName("SelectBox")
        self.setCursor(Qt.PointingHandCursor)
        self.setMaxVisibleItems(12)
        view = QListView(self)
        view.setSpacing(1)
        self.setView(view)
        if placeholder:
            self.setPlaceholderText(placeholder)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor("#7C889D"), 1.8)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        x = self.width() - 21.0
        y = self.height() / 2.0 - 1.0
        p.drawPolyline([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)])
        p.end()


class PasswordEdit(QLineEdit):
    def __init__(self, parent: QWidget | None = None, placeholder: str = "请输入密码"):
        super().__init__(parent)
        self.setEchoMode(QLineEdit.Password)
        self.setPlaceholderText(placeholder)
        self._action = self.addAction(icon("eye", "#8A96AA", 18), QLineEdit.TrailingPosition)
        self._action.setToolTip("显示密码")
        self._action.triggered.connect(self._toggle)

    def _toggle(self) -> None:
        if self.echoMode() == QLineEdit.Password:
            self.setEchoMode(QLineEdit.Normal)
            self._action.setIcon(icon("eye-off", "#4F5FF7", 18))
            self._action.setToolTip("隐藏密码")
        else:
            self.setEchoMode(QLineEdit.Password)
            self._action.setIcon(icon("eye", "#8A96AA", 18))
            self._action.setToolTip("显示密码")


class SearchEdit(QLineEdit):
    def __init__(self, placeholder: str = "搜索", parent: QWidget | None = None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self.addAction(icon("search", "#94A0B4", 16), QLineEdit.LeadingPosition)
        self.setMinimumWidth(220)


def field_label(text: str, required: bool = False) -> QLabel:
    label = QLabel()
    label.setObjectName("FieldLabel")
    if required:
        label.setText(f'{text} <span style="color:#E5484D;">*</span>')
    else:
        label.setText(text)
    return label


def hline() -> Divider:
    return Divider()
