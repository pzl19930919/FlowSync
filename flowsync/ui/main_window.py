"""主窗口：无边框窗口、侧栏导航、标题栏、托盘联动与页面调度。"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from functools import partial

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.models import now_text
from ..paths import resource_path
from . import theme
from .controller import AppController
from .dialogs import ConfirmDialog, ProjectDialog
from .icons import brand_icon, brand_pixmap, icon, icon_pixmap
from .pages.dashboard import DashboardPage
from .pages.history import HistoryPage
from .pages.ignore import IgnorePage
from .pages.projects import ProjectsPage
from .pages.servers import ServersPage
from .pages.settings import SettingsPage
from .tray import TrayIcon
from .widgets import Toast

RESIZE_MARGIN = 6

NAV_ITEMS = [
    ("dashboard", "首页", "home", "工作台"),
    ("projects", "项目", "folder", "工作台"),
    ("servers", "服务器", "server", "工作台"),
    ("history", "同步记录", "activity", "工作台"),
    ("ignore", "忽略规则", "shield", "配置"),
    ("settings", "设置", "settings", "配置"),
]

PAGE_META = {
    "dashboard": ("工作台", "同步总览"),
    "projects": ("工作台", "项目"),
    "servers": ("工作台", "服务器"),
    "history": ("工作台", "同步记录"),
    "ignore": ("配置", "忽略规则"),
    "settings": ("配置", "设置"),
}


# --------------------------------------------------------------------------- Windows frameless helpers
if sys.platform == "win32":
    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class _RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class _MINMAXINFO(ctypes.Structure):
        _fields_ = [
            ("ptReserved", _POINT),
            ("ptMaxSize", _POINT),
            ("ptMaxPosition", _POINT),
            ("ptMinTrackSize", _POINT),
            ("ptMaxTrackSize", _POINT),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", wintypes.DWORD)]


# --------------------------------------------------------------------------- root container / resize edges
class RootContainer(QWidget):
    """透明外层容器：负责无边框窗口四边的拖拽缩放。"""

    def __init__(self, window: "MainWindow"):
        super().__init__(window)
        self._window = window
        self.setMouseTracking(True)

    def _edges_at(self, pos: QPoint) -> Qt.Edges:
        if self._window.is_maximized_state():
            return Qt.Edges()
        w, h = self.width(), self.height()
        m = RESIZE_MARGIN + 1
        edges = Qt.Edges()
        if pos.x() <= m:
            edges |= Qt.LeftEdge
        elif pos.x() >= w - m:
            edges |= Qt.RightEdge
        if pos.y() <= m:
            edges |= Qt.TopEdge
        elif pos.y() >= h - m:
            edges |= Qt.BottomEdge
        return edges

    @staticmethod
    def _cursor_for(edges: Qt.Edges):
        horizontal = bool(edges & (Qt.LeftEdge | Qt.RightEdge))
        vertical = bool(edges & (Qt.TopEdge | Qt.BottomEdge))
        if horizontal and vertical:
            if edges in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
                return Qt.SizeFDiagCursor
            return Qt.SizeBDiagCursor
        if horizontal:
            return Qt.SizeHorCursor
        if vertical:
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def mouseMoveEvent(self, event):
        edges = self._edges_at(event.position().toPoint())
        self.setCursor(self._cursor_for(edges))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.unsetCursor()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self._window.is_maximized_state():
            edges = self._edges_at(event.position().toPoint())
            if edges:
                handle = self.window().windowHandle()
                if handle is not None:
                    handle.startSystemResize(edges)
                    event.accept()
                    return
        super().mousePressEvent(event)


# --------------------------------------------------------------------------- window buttons / title bar
class WinButton(QPushButton):
    def __init__(self, kind: str, tooltip: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.kind = kind
        self._hover = False
        self.setFixedSize(36, 28)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setFocusPolicy(Qt.NoFocus)

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(0, 0, self.width(), self.height())
        if self._hover:
            if self.kind == "close":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#E5484D"))
                p.drawRoundedRect(rect, 7, 7)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#E7ECF4"))
                p.drawRoundedRect(rect, 7, 7)
        color = QColor("#FFFFFF") if (self._hover and self.kind == "close") else QColor("#4E5C76")
        pen = QPen(color, 1.35)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        if self.kind == "min":
            p.drawLine(int(cx - 5), int(cy + 0.5), int(cx + 5), int(cy + 0.5))
        elif self.kind == "max":
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(cx - 4.5, cy - 4.5, 9, 9), 1.2, 1.2)
        elif self.kind == "restore":
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(cx - 5, cy - 3.5, 8.5, 8), 1.2, 1.2)
            p.drawPolyline([
                QPointF(cx - 2.5, cy - 3.5), QPointF(cx - 2.5, cy - 5.5),
                QPointF(cx + 5, cy - 5.5), QPointF(cx + 5, cy + 2),
            ])
        else:  # close
            p.drawLine(int(cx - 4.5), int(cy - 4.5), int(cx + 4.5), int(cy + 4.5))
            p.drawLine(int(cx + 4.5), int(cy - 4.5), int(cx - 4.5), int(cy + 4.5))
        p.end()


class TitleBar(QWidget):
    def __init__(self, window: "MainWindow", parent: QWidget | None = None):
        super().__init__(parent)
        self._window = window
        # 标题栏承担窗口拖动，整块不参与文本选中，避免按下标题文字时无法拖动
        self.setProperty("noSelectText", True)
        self.setFixedHeight(46)
        h = QHBoxLayout(self)
        h.setContentsMargins(26, 4, 10, 0)
        h.setSpacing(4)
        self.crumb = QLabel("工作台  /  同步总览")
        self.crumb.setStyleSheet("font-size: 12px; color: #8D99AD;")
        h.addWidget(self.crumb)
        h.addStretch(1)
        self.min_btn = WinButton("min", "最小化")
        self.max_btn = WinButton("max", "最大化")
        self.close_btn = WinButton("close", "关闭（隐藏到系统托盘）")
        self.min_btn.clicked.connect(window.showMinimized)
        self.max_btn.clicked.connect(window.toggle_maximize)
        self.close_btn.clicked.connect(window.close)
        h.addWidget(self.min_btn)
        h.addWidget(self.max_btn)
        h.addWidget(self.close_btn)

    def set_crumb(self, section: str, page: str) -> None:
        self.crumb.setText(f"{section}  /  {page}")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self._window.is_maximized_state():
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._window.toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


# --------------------------------------------------------------------------- sidebar
class NavButton(QPushButton):
    def __init__(self, key: str, text: str, icon_name: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.key = key
        self._icon_name = icon_name
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setFixedHeight(42)
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.toggled.connect(self._on_toggled)
        self._apply_icon(False)

    def _apply_icon(self, checked: bool) -> None:
        color = "#FFFFFF" if checked else "#A7B4CD"
        self.setIcon(icon(self._icon_name, color, 18, 1.9))

    def _on_toggled(self, checked: bool) -> None:
        self._apply_icon(checked)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#8B97FF"))
            p.drawRoundedRect(QRectF(0, 10, 3.2, self.height() - 20), 1.6, 1.6)
            p.end()


class Sidebar(QWidget):
    nav_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedWidth(216)
        # 侧边栏是导航区域，整体不开启文本选中（保持手型指针与点击手感）
        self.setProperty("noSelectText", True)
        self._maximized = False
        self._buttons: dict[str, NavButton] = {}
        self._active = "dashboard"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 20, 14, 14)
        layout.setSpacing(0)

        # 品牌
        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 0, 0)
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(brand_pixmap(36))
        logo.setFixedSize(36, 36)
        btexts = QVBoxLayout()
        btexts.setContentsMargins(0, 0, 0, 0)
        btexts.setSpacing(0)
        name = QLabel("FlowSync")
        name.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF; letter-spacing: 0.4px;")
        sub = QLabel("SFTP 数据同步")
        sub.setStyleSheet("font-size: 10.5px; color: rgba(203, 213, 235, 140);")
        btexts.addWidget(name)
        btexts.addWidget(sub)
        brand.addWidget(logo, 0, Qt.AlignVCenter)
        brand.addLayout(btexts, 1)
        layout.addLayout(brand)
        layout.addSpacing(22)

        last_section = None
        for key, label, icon_name, section in NAV_ITEMS:
            if section != last_section:
                if last_section is not None:
                    layout.addSpacing(12)
                sec = QLabel(section)
                sec.setStyleSheet(
                    "font-size: 11px; color: rgba(190, 203, 230, 110); padding-left: 12px; padding-bottom: 5px;"
                )
                layout.addWidget(sec)
                last_section = section
            btn = NavButton(key, label, icon_name)
            btn.clicked.connect(partial(self.nav_requested.emit, key))
            self._buttons[key] = btn
            layout.addWidget(btn)
            layout.addSpacing(3)

        layout.addStretch(1)

        # 底部监听状态
        status = QFrame()
        status.setObjectName("SidebarStatus")
        sl = QHBoxLayout(status)
        sl.setContentsMargins(12, 10, 12, 10)
        sl.setSpacing(9)
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(9, 9)
        self.status_dot.setStyleSheet("background-color: #64748B; border-radius: 4px;")
        stexts = QVBoxLayout()
        stexts.setContentsMargins(0, 0, 0, 0)
        stexts.setSpacing(1)
        self.status_title = QLabel("监听已停止")
        self.status_title.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #F1F5FF;")
        self.status_sub = QLabel("等待启动监听")
        self.status_sub.setStyleSheet("font-size: 11px; color: rgba(203, 213, 235, 145);")
        stexts.addWidget(self.status_title)
        stexts.addWidget(self.status_sub)
        sl.addWidget(self.status_dot, 0, Qt.AlignTop)
        sl.addLayout(stexts, 1)
        layout.addWidget(status)
        layout.addSpacing(10)
        ver = QLabel(f"FlowSync  v{__version__}")
        ver.setAlignment(Qt.AlignCenter)
        ver.setStyleSheet("font-size: 10.5px; color: rgba(190, 203, 230, 95);")
        layout.addWidget(ver)

    def set_active(self, key: str) -> None:
        self._active = key
        for k, btn in self._buttons.items():
            btn.setChecked(k == key)

    def set_maximized(self, maximized: bool) -> None:
        self._maximized = maximized
        self.update()

    def update_status(self, snap: dict) -> None:
        totals = snap.get("totals", {})
        running = bool(snap.get("running"))
        if running:
            active = int(totals.get("active_runtimes", 0))
            queued = int(totals.get("queued", 0))
            failed = int(totals.get("failed", 0))
            self.status_dot.setStyleSheet("background-color: #34D399; border-radius: 4px;")
            self.status_title.setText("监听运行中")
            parts = [f"{active} 个项目在线"]
            if queued:
                parts.append(f"{queued} 个待传")
            if failed:
                parts.append(f"{failed} 个异常")
            self.status_sub.setText(" · ".join(parts))
        else:
            self.status_dot.setStyleSheet("background-color: #7C8AA2; border-radius: 4px;")
            self.status_title.setText("监听已停止")
            enabled = int(totals.get("enabled_projects", 0))
            self.status_sub.setText("等待启动监听" if not enabled else f"{enabled} 个已启用项目待启动")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        r = 0.0 if self._maximized else 14.0
        path = QPainterPath()
        if r > 0:
            path.moveTo(r, 0)
            path.lineTo(w, 0)
            path.lineTo(w, h)
            path.lineTo(r, h)
            path.quadTo(0, h, 0, h - r)
            path.lineTo(0, r)
            path.quadTo(0, 0, r, 0)
            path.closeSubpath()
        else:
            path.addRect(QRectF(0, 0, w, h))
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor("#0C1730"))
        grad.setColorAt(0.55, QColor("#101D3A"))
        grad.setColorAt(1.0, QColor("#142445"))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawPath(path)
        p.save()
        p.setClipPath(path)
        # 顶部蓝紫光晕
        glow = QRadialGradient(w * 0.15, 30, 260)
        glow.setColorAt(0.0, QColor(86, 102, 255, 78))
        glow.setColorAt(0.55, QColor(86, 102, 255, 22))
        glow.setColorAt(1.0, QColor(86, 102, 255, 0))
        p.setBrush(glow)
        p.drawEllipse(QRectF(-120, -120, 420, 420))
        # 底部青色微光
        glow2 = QRadialGradient(w * 0.95, h - 90, 200)
        glow2.setColorAt(0.0, QColor(45, 212, 191, 34))
        glow2.setColorAt(1.0, QColor(45, 212, 191, 0))
        p.setBrush(glow2)
        p.drawEllipse(QRectF(w - 180, h - 260, 360, 360))
        # 细点装饰
        p.setBrush(QColor(255, 255, 255, 22))
        for i in range(5):
            for j in range(4):
                p.drawEllipse(QRectF(w - 58 + i * 10, 24 + j * 10, 1.6, 1.6))
        p.restore()
        p.end()


# --------------------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self, controller: AppController, start_hidden: bool = False):
        super().__init__()
        self.controller = controller
        self.controller.main_window = self
        self.really_quit = False
        self._tray_hint_shown = False
        self._maximized_state = False
        self._pages: dict[str, QWidget] = {}
        self._current_key = "dashboard"

        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("FlowSync · SFTP 数据同步")
        ico = resource_path("icon.ico")
        self.setWindowIcon(QIcon(str(ico)) if ico.exists() else brand_icon())
        self.setMinimumSize(1100, 680)

        self._build_ui()
        self._setup_tray()
        self._position_initial()

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(500)
        self._tick_timer.timeout.connect(self._on_tick)
        self._tick_timer.start()

        self.controller.engine_changed.connect(self._on_engine_changed)
        self.navigate_to("dashboard", initial=True)
        self._on_tick()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        self.root = RootContainer(self)
        self.setCentralWidget(self.root)
        self.root_layout = QVBoxLayout(self.root)
        self.root_layout.setContentsMargins(RESIZE_MARGIN, RESIZE_MARGIN, RESIZE_MARGIN, RESIZE_MARGIN)
        self.root_layout.setSpacing(0)

        self.frame = QFrame(self.root)
        self.frame.setObjectName("WindowFrame")
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(30)
        self._shadow.setOffset(0, 6)
        self._shadow.setColor(QColor(15, 23, 42, 62))
        self.frame.setGraphicsEffect(self._shadow)
        self.root_layout.addWidget(self.frame)

        frame_layout = QHBoxLayout(self.frame)
        frame_layout.setContentsMargins(0, 0, 0, 0)
        frame_layout.setSpacing(0)

        self.sidebar = Sidebar(self.frame)
        self.sidebar.nav_requested.connect(self.navigate_to)
        frame_layout.addWidget(self.sidebar)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.title_bar = TitleBar(self, self.frame)
        right.addWidget(self.title_bar)

        self.stack = QStackedWidget(self.frame)
        self.stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        self.pages = {
            "dashboard": DashboardPage(self.controller),
            "projects": ProjectsPage(self.controller),
            "servers": ServersPage(self.controller),
            "history": HistoryPage(self.controller),
            "ignore": IgnorePage(self.controller),
            "settings": SettingsPage(self.controller),
        }
        for key, _label, _icon, _section in NAV_ITEMS:
            self.stack.addWidget(self.pages[key])
            self._pages[key] = self.pages[key]
        right.addWidget(self.stack, 1)
        frame_layout.addLayout(right, 1)

        self.toast = Toast(self.frame)

    def _setup_tray(self) -> None:
        self.tray: TrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = TrayIcon(self.controller, self)
            self.tray.show()
        else:
            self.tray = None

    def _position_initial(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            self.resize(1300, 780)
            return
        avail = screen.availableGeometry()
        width = max(self.minimumWidth(), min(1320, avail.width() - 36))
        height = max(self.minimumHeight(), min(820, avail.height() - 20))
        width = min(width, max(avail.width(), self.minimumWidth()))
        height = min(height, max(avail.height(), self.minimumHeight()))
        x = avail.left() + max(0, (avail.width() - width) // 2)
        y = avail.top() + max(0, (avail.height() - height) // 2)
        self.setGeometry(x, y, width, height)

    # ------------------------------------------------------------------ window chrome
    def is_maximized_state(self) -> bool:
        return self._maximized_state

    def toggle_maximize(self) -> None:
        if self.is_maximized_state() or self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _apply_window_state(self) -> None:
        maximized = self.isMaximized() or self.isFullScreen()
        if maximized == self._maximized_state:
            return
        self._maximized_state = maximized
        margin = 0 if maximized else RESIZE_MARGIN
        self.root_layout.setContentsMargins(margin, margin, margin, margin)
        self.frame.setProperty("maximized", maximized)
        style = self.frame.style()
        style.unpolish(self.frame)
        style.polish(self.frame)
        self._shadow.setEnabled(not maximized)
        self.sidebar.set_maximized(maximized)
        self.title_bar.max_btn.set_kind("restore" if maximized else "max")
        self.title_bar.max_btn.setToolTip("还原" if maximized else "最大化")
        self.frame.update()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            QTimer.singleShot(0, self._apply_window_state)

    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and self._handle_win_message(eventType, message):
            return True, 0
        return super().nativeEvent(eventType, message)

    def _handle_win_message(self, eventType, message) -> bool:
        try:
            etype = bytes(eventType) if not isinstance(eventType, (bytes, str)) else eventType
            if isinstance(etype, str):
                etype = etype.encode()
            if etype not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                return False
            msg = wintypes.MSG.from_address(int(message))
            if msg.message != 0x0024:  # WM_GETMINMAXINFO
                return False
            user32 = ctypes.windll.user32
            hmon = user32.MonitorFromWindow(msg.hWnd, 2)  # MONITOR_DEFAULTTONEAREST
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                return False
            mmi = ctypes.cast(msg.lParam, ctypes.POINTER(_MINMAXINFO)).contents
            work, mon = info.rcWork, info.rcMonitor
            mmi.ptMaxPosition.x = work.left - mon.left
            mmi.ptMaxPosition.y = work.top - mon.top
            mmi.ptMaxSize.x = work.right - work.left
            mmi.ptMaxSize.y = work.bottom - work.top
            mmi.ptMaxTrackSize.x = work.right - work.left
            mmi.ptMaxTrackSize.y = work.bottom - work.top
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ navigation
    def navigate_to(self, key: str, initial: bool = False) -> None:
        if key not in self.pages:
            return
        self._current_key = key
        self.stack.setCurrentWidget(self.pages[key])
        self.sidebar.set_active(key)
        section, page = PAGE_META[key]
        self.title_bar.set_crumb(section, page)
        page_widget = self.pages[key]
        if hasattr(page_widget, "on_show"):
            page_widget.on_show()
        if not initial:
            self._on_tick()

    def show_window(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        self._on_tick()

    def show_toast(self, text: str) -> None:
        if self.isVisible():
            self.toast.setGeometry(0, 0, self.frame.width(), self.frame.height())
            self.toast.show_message(text)
        elif self.tray is not None:
            self.tray.notify("FlowSync", text, 2600)

    # ------------------------------------------------------------------ project dialogs
    def open_new_project(self) -> None:
        self.show_window()
        self.navigate_to("projects")
        if not self.controller.store.servers:
            ConfirmDialog.inform(
                self,
                "还没有服务器",
                "创建项目前，需要先添加一台 SFTP 服务器。",
                "添加服务器并测试连接后，即可选择服务器，并自动读取目录列表来选择目标路径。",
            )
            self.navigate_to("servers")
            self.pages["servers"]._open_add()
            return
        dlg = ProjectDialog(self, self.controller.store)
        if dlg.exec() and dlg.saved_project is not None:
            self.controller.notify_config_changed()
            self.show_toast(f"已创建项目「{dlg.saved_project.name}」")

    def open_edit_project(self, project_id: str) -> None:
        self.show_window()
        self.navigate_to("projects")
        self.pages["projects"]._on_edit(project_id)

    # ------------------------------------------------------------------ tick / lifecycle
    def _on_engine_changed(self, _running: bool) -> None:
        self._on_tick()

    def _on_tick(self) -> None:
        snap = self.controller.engine.snapshot()
        self.sidebar.update_status(snap)
        if self.tray is not None:
            self.tray.update_tooltip(snap)
        if not self.isVisible():
            return
        if self._current_key == "dashboard":
            self.pages["dashboard"].on_tick(snap)
        else:
            page = self.pages[self._current_key]
            if hasattr(page, "on_tick"):
                page.on_tick(snap)
            self.pages["dashboard"].on_tick(snap)

    def closeEvent(self, event) -> None:
        if self.really_quit:
            event.accept()
            return
        if self.tray is not None:
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                QTimer.singleShot(
                    180,
                    lambda: self.tray.notify(
                        "FlowSync 仍在后台运行",
                        "窗口已隐藏到系统托盘，文件监听与同步会继续进行。右键托盘图标可开始/停止监听或退出程序。",
                        4200,
                    ),
                )
            return
        # 没有系统托盘时关闭窗口即退出，避免应用无法再被访问
        self.really_quit = True
        event.accept()
        QTimer.singleShot(0, QApplication.quit)

    def quit_app(self) -> None:
        if self.really_quit:
            return
        self.really_quit = True
        if self.tray is not None:
            self.tray.hide()
        self.controller.quit()

    def cleanup(self) -> None:
        try:
            self._tick_timer.stop()
            self.controller.engine.stop()
        finally:
            if self.tray is not None:
                self.tray.hide()
            self.controller.close()
