"""让界面中的静态文本可鼠标选中并通过 Ctrl+C / 右键菜单复制。

应用级事件过滤器会在 QLabel 显示时自动开启 ``TextSelectableByMouse | TextSelectableByKeyboard``；
需要保留点击 / 拖动行为的区域（窗口标题栏、侧边栏、对话框标题栏）可以设置动态属性
``noSelectText = True`` 来整块排除（该属性对子控件同样生效）。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QLabel, QMenu

# 这些控件只是状态徽标 / 悬浮提示，不需要也不应该被选中
SKIP_OBJECT_NAMES = {"Badge", "Toast"}


def has_no_select_ancestor(widget) -> bool:
    """控件自身或任一祖先是否标记了 noSelectText。"""
    current = widget
    while current is not None:
        if bool(current.property("noSelectText")):
            return True
        current = current.parentWidget()
    return False


def enable_label_selection(label: QLabel) -> bool:
    """为单个 QLabel 开启鼠标 / 键盘选中与复制，返回是否做了修改。"""
    if bool(label.property("textSelectReady")):
        return False
    label.setProperty("textSelectReady", True)
    if label.objectName() in SKIP_OBJECT_NAMES:
        return False
    if has_no_select_ancestor(label):
        return False
    # 纯图片标签（图标、Logo）不开启，避免鼠标变成文本光标
    if not label.text() and label.pixmap() is not None and not label.pixmap().isNull():
        return False
    flags = label.textInteractionFlags()
    if flags & (Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard):
        return False
    # 富文本浏览器 / 文本编辑交互标签保持原有行为（普通 QLabel 默认只带 LinksAccessibleByMouse，可放心追加选中标志）
    if (flags & Qt.TextBrowserInteraction) == Qt.TextBrowserInteraction:
        return False
    if (flags & Qt.TextEditorInteraction) == Qt.TextEditorInteraction:
        return False
    label.setTextInteractionFlags(flags | Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    return True


class _TextSelectionFilter(QObject):
    def eventFilter(self, obj, event):  # noqa: N802
        etype = event.type()
        if etype != QEvent.Type.Show and etype != QEvent.Type.ContextMenu:
            return False
        if not isinstance(obj, QLabel):
            return False
        if etype == QEvent.Type.Show:
            enable_label_selection(obj)
        elif etype == QEvent.Type.ContextMenu:
            if obj.property("customContextMenu"):
                return False
            flags = obj.textInteractionFlags()
            if flags & (Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard):
                self._show_menu(obj, event)
                return True
        return False

    @staticmethod
    def _show_menu(label: QLabel, event) -> None:
        """统一的中文右键菜单：复制选中文字 / 全选 / 复制全部文本。"""
        menu = QMenu(label)
        act_copy = menu.addAction("复制")
        act_copy.setEnabled(label.hasSelectedText())
        act_select_all = menu.addAction("全选")
        act_copy_all = menu.addAction("复制全部文本")
        chosen = menu.exec(event.globalPos())
        if chosen is act_copy:
            QApplication.clipboard().setText(label.selectedText())
        elif chosen is act_select_all:
            label.setSelection(0, len(label.text()))
            label.setFocus()
        elif chosen is act_copy_all:
            QApplication.clipboard().setText(label.text())


def install_text_selection(app: QApplication) -> None:
    """在应用级别安装过滤器，后续显示出来的文本标签都会自动可选中复制。"""
    if bool(getattr(app, "_flowsync_text_select_installed", False)):
        return
    filter_obj = _TextSelectionFilter(app)
    app.installEventFilter(filter_obj)
    app._flowsync_text_select_filter = filter_obj  # 防止被垃圾回收
    app._flowsync_text_select_installed = True
