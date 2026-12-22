"""界面主题：配色与全局样式表。"""

from __future__ import annotations

# 调色板
BG = "#F4F6FB"
CARD = "#FFFFFF"
BORDER = "#E7EBF3"
BORDER_STRONG = "#D9E1ED"
TEXT = "#111C33"
TEXT_2 = "#53617A"
MUTED = "#8A96AA"
PRIMARY = "#4F5FF7"
PRIMARY_HOVER = "#4150EA"
PRIMARY_PRESSED = "#3543D6"
PRIMARY_SOFT = "#EEF1FF"
SUCCESS = "#0EA472"
SUCCESS_BRIGHT = "#10B981"
SUCCESS_SOFT = "#E7F8F1"
WARNING = "#D97706"
WARNING_BRIGHT = "#F59E0B"
WARNING_SOFT = "#FFF5E3"
DANGER = "#DC3D43"
DANGER_BRIGHT = "#EF4444"
DANGER_SOFT = "#FDEDED"
INFO = "#2F6FED"
INFO_SOFT = "#EBF2FF"
SIDEBAR_TOP = "#0B152B"
SIDEBAR_BOTTOM = "#12203F"

FONT_FAMILY = '"Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif'
MONO_FAMILY = '"Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace'

APP_QSS = f"""
* {{
    font-family: {FONT_FAMILY};
    font-size: 13px;
    color: #243049;
    outline: 0;
}}
QWidget {{ background: transparent; }}
QToolTip {{
    color: #FFFFFF;
    background-color: #0F1B33;
    border: 1px solid #22314F;
    padding: 5px 9px;
    border-radius: 6px;
    font-size: 12px;
}}

/* ---------- 文字层级 ---------- */
QLabel#PageTitle {{ font-size: 24px; font-weight: 700; color: #0F1B33; }}
QLabel#PageSubtitle {{ font-size: 13px; color: #7C889D; }}
QLabel#SectionTitle {{ font-size: 15px; font-weight: 700; color: #111C33; }}
QLabel#CardTitle {{ font-size: 14px; font-weight: 700; color: #17233D; }}
QLabel#FieldLabel {{ font-size: 12px; font-weight: 600; color: #43516A; }}
QLabel#Muted {{ font-size: 12px; color: #7C889D; }}
QLabel#TinyMuted {{ font-size: 11px; color: #93A0B4; }}
QLabel#ErrorText {{ font-size: 12px; color: #DC3D43; }}
QLabel#SuccessText {{ font-size: 12px; color: #0E9F6E; }}
QLabel#HintBox {{
    background: #F4F7FD;
    border: 1px solid #E4EBF7;
    border-radius: 9px;
    padding: 9px 12px;
    color: #5C6B83;
    font-size: 12px;
}}

/* ---------- 卡片 ---------- */
QFrame#Card {{
    background: #FFFFFF;
    border: 1px solid #E7EBF3;
    border-radius: 14px;
}}
QFrame#InsetCard {{
    background: #F8FAFD;
    border: 1px solid #E9EEF6;
    border-radius: 11px;
}}
QFrame#DialogFrame {{
    background: #FFFFFF;
    border: 1px solid #DCE3EE;
    border-radius: 16px;
}}
QFrame#Divider {{ background: #EEF1F6; border: none; max-height: 1px; min-height: 1px; }}
QWidget#DashRow {{
    border-bottom: 1px solid #F0F3F8;
    border-radius: 8px;
}}
QWidget#DashRow:hover {{ background-color: #F9FBFE; }}
QWidget#ProjectRow {{
    border-bottom: 1px solid #F0F3F8;
}}
QWidget#ProjectRow:hover {{ background-color: #FAFBFE; }}
QWidget#TableHeader {{
    background-color: #F9FBFD;
    border-top-left-radius: 13px;
    border-top-right-radius: 13px;
    border-bottom: 1px solid #E9EEF6;
}}
QFrame#PageCard {{
    background: #FFFFFF;
    border: 1px solid #E7EBF3;
    border-radius: 14px;
}}

/* ---------- 按钮 ---------- */
QPushButton {{ border: none; background: transparent; }}
QPushButton[variant="primary"] {{
    background-color: #4F5FF7;
    color: #FFFFFF;
    border-radius: 9px;
    padding: 0 16px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton[variant="primary"]:hover {{ background-color: #4150EA; }}
QPushButton[variant="primary"]:pressed {{ background-color: #3543D6; }}
QPushButton[variant="primary"]:disabled {{ background-color: #C6CDFA; color: #F7F8FF; }}

QPushButton[variant="secondary"] {{
    background-color: #FFFFFF;
    color: #33415C;
    border: 1px solid #D9E1EE;
    border-radius: 9px;
    padding: 0 14px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton[variant="secondary"]:hover {{ background-color: #F7F9FD; border-color: #C4D0E2; color: #1E2C48; }}
QPushButton[variant="secondary"]:pressed {{ background-color: #EEF2F9; }}
QPushButton[variant="secondary"]:disabled {{ color: #A9B4C6; background-color: #F8FAFD; border-color: #E6EBF3; }}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    color: #56647C;
    border-radius: 9px;
    padding: 0 12px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton[variant="ghost"]:hover {{ background-color: #EEF2F8; color: #27354F; }}
QPushButton[variant="ghost"]:pressed {{ background-color: #E5EBF4; }}
QPushButton[variant="ghost"]:disabled {{ color: #B4BECC; }}

QPushButton[variant="danger"] {{
    background-color: #FFFFFF;
    color: #D63C42;
    border: 1px solid #F3C9CB;
    border-radius: 9px;
    padding: 0 14px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton[variant="danger"]:hover {{ background-color: #FEF3F3; border-color: #EDA9AC; }}
QPushButton[variant="danger"]:pressed {{ background-color: #FCE7E7; }}
QPushButton[variant="danger"]:disabled {{ color: #E4B6B8; background-color: #FFF9F9; border-color: #F7E1E2; }}

QPushButton[variant="dangerSolid"] {{
    background-color: #E5484D;
    color: #FFFFFF;
    border-radius: 9px;
    padding: 0 16px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton[variant="dangerSolid"]:hover {{ background-color: #D63C42; }}
QPushButton[variant="dangerSolid"]:pressed {{ background-color: #BE3036; }}

QPushButton[variant="link"] {{
    background: transparent;
    color: #4F5FF7;
    padding: 0 4px;
    font-weight: 600;
    font-size: 12px;
}}
QPushButton[variant="link"]:hover {{ color: #3543D6; }}

QPushButton#IconButton {{
    background-color: transparent;
    border-radius: 8px;
    padding: 0;
}}
QPushButton#IconButton:hover {{ background-color: #EFF3F9; }}
QPushButton#IconButton:pressed {{ background-color: #E4EAF3; }}
QPushButton#IconButton[tone="danger"]:hover {{ background-color: #FDECEC; }}
QPushButton#IconButton:disabled {{ background-color: transparent; }}

QPushButton#WinButton {{
    background-color: transparent;
    border-radius: 7px;
    padding: 0;
}}
QPushButton#WinButton:hover {{ background-color: #E9EEF6; }}
QPushButton#WinButton:pressed {{ background-color: #DEE5F0; }}
QPushButton#WinButton#CloseButton:hover {{ background-color: #E5484D; }}
QPushButton#WinButton#CloseButton:pressed {{ background-color: #C93A3F; }}

/* ---------- 输入控件 ---------- */
QLineEdit, QSpinBox, QComboBox#SelectBox {{
    background-color: #FFFFFF;
    border: 1px solid #D9E1EE;
    border-radius: 9px;
    padding: 0 12px;
    min-height: 38px;
    max-height: 38px;
    color: #17233D;
    selection-background-color: #4F5FF7;
    selection-color: #FFFFFF;
    font-size: 13px;
}}
QLineEdit:hover, QSpinBox:hover, QComboBox#SelectBox:hover {{ border-color: #BFCBE0; }}
QLineEdit:focus, QSpinBox:focus, QComboBox#SelectBox:focus {{ border: 1px solid #4F5FF7; }}
QLineEdit:disabled, QSpinBox:disabled {{ background-color: #F5F7FB; color: #98A3B6; }}
QLineEdit[invalid="true"] {{ border: 1px solid #E5484D; background-color: #FFFAFA; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0px; height: 0px; border: none; }}
QComboBox#SelectBox {{ padding-right: 32px; }}
QComboBox#SelectBox::drop-down {{ border: none; width: 30px; background: transparent; }}
QComboBox#SelectBox::down-arrow {{ image: none; width: 0px; height: 0px; }}
QComboBox QAbstractItemView {{
    background-color: #FFFFFF;
    border: 1px solid #DDE4EF;
    border-radius: 8px;
    padding: 6px;
    outline: 0;
    selection-background-color: #EEF1FF;
    selection-color: #3948E0;
}}
QComboBox QAbstractItemView::item {{ min-height: 32px; padding: 0 8px; border-radius: 6px; }}

QPlainTextEdit {{
    background-color: #FAFBFD;
    border: 1px solid #D9E1EE;
    border-radius: 10px;
    padding: 10px 12px;
    font-family: {MONO_FAMILY};
    font-size: 13px;
    color: #24314B;
    selection-background-color: #C7D2FE;
    selection-color: #17233D;
}}
QPlainTextEdit:focus {{ border: 1px solid #4F5FF7; background-color: #FFFFFF; }}

QCheckBox {{ spacing: 8px; color: #3A4862; font-size: 13px; }}
QCheckBox::indicator {{ width: 17px; height: 17px; border-radius: 5px; border: 1px solid #C5D0E2; background: #FFFFFF; }}
QCheckBox::indicator:hover {{ border-color: #4F5FF7; }}
QCheckBox::indicator:checked {{ background-color: #4F5FF7; border-color: #4F5FF7; image: none; }}

/* ---------- 滚动区域 ---------- */
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px 1px; }}
QScrollBar::handle:vertical {{ background: #D3DBE8; min-height: 36px; border-radius: 3px; }}
QScrollBar::handle:vertical:hover {{ background: #B5C1D5; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; background: transparent; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 1px 2px; }}
QScrollBar::handle:horizontal {{ background: #D3DBE8; min-width: 36px; border-radius: 3px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; background: transparent; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

/* ---------- 列表 / 表格 ---------- */
QListWidget {{ background: #FFFFFF; border: none; outline: 0; }}
QListWidget::item {{ border-radius: 7px; padding: 7px 9px; color: #33415C; }}
QListWidget::item:hover {{ background: #F5F8FD; }}
QListWidget::item:selected {{ background: #EEF1FF; color: #3948E0; }}

QTableWidget {{
    background-color: #FFFFFF;
    border: none;
    gridline-color: transparent;
    selection-background-color: #F5F7FF;
    selection-color: #24314B;
    outline: 0;
}}
QTableWidget::item {{ padding: 6px 12px; border-bottom: 1px solid #F0F3F8; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background-color: #F8FAFD;
    color: #7B889D;
    border: none;
    border-bottom: 1px solid #E9EEF6;
    padding: 9px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: #F8FAFD; border: none; }}

/* ---------- 菜单 ---------- */
QMenu {{
    background-color: #FFFFFF;
    border: 1px solid #DDE4EF;
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 8px 28px 8px 12px;
    border-radius: 6px;
    color: #34415B;
    font-size: 13px;
}}
QMenu::item:selected {{ background-color: #F0F3FF; color: #3C4BE6; }}
QMenu::item:disabled {{ color: #AAB4C4; }}
QMenu::separator {{ height: 1px; background: #EDF0F6; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 6px; }}

/* ---------- 徽标 ---------- */
QLabel#Badge {{
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#Badge[tone="success"] {{ background-color: #E7F8F1; color: #0B8A62; }}
QLabel#Badge[tone="warning"] {{ background-color: #FFF4E0; color: #B5650A; }}
QLabel#Badge[tone="danger"] {{ background-color: #FDECEC; color: #C9373D; }}
QLabel#Badge[tone="info"] {{ background-color: #EAF2FF; color: #2563D9; }}
QLabel#Badge[tone="primary"] {{ background-color: #EEF1FF; color: #3D4CE2; }}
QLabel#Badge[tone="neutral"] {{ background-color: #F0F3F8; color: #6B788E; }}

/* ---------- 对话框 ---------- */
QDialog {{ background: transparent; }}
QLabel#DialogTitle {{ font-size: 17px; font-weight: 700; color: #101B31; }}
QLabel#DialogSubtitle {{ font-size: 12px; color: #7C889D; }}

/* ---------- 主窗口外壳与侧栏 ---------- */
QFrame#WindowFrame {{
    background-color: #F4F6FB;
    border: 1px solid #D3DBE9;
    border-radius: 14px;
}}
QFrame#WindowFrame[maximized="true"] {{
    border-radius: 0px;
    border: none;
}}
QFrame#SidebarStatus {{
    background-color: rgba(255, 255, 255, 20);
    border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 12px;
}}
QPushButton#NavButton {{
    background-color: transparent;
    color: rgba(221, 229, 246, 190);
    border: none;
    border-radius: 10px;
    text-align: left;
    padding: 0 12px;
    font-size: 13.5px;
    font-weight: 500;
}}
QPushButton#NavButton:hover {{
    background-color: rgba(255, 255, 255, 18);
    color: #FFFFFF;
}}
QPushButton#NavButton:checked {{
    background-color: rgba(99, 112, 255, 72);
    color: #FFFFFF;
    font-weight: 600;
}}
"""
