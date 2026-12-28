"""Color palettes and Qt stylesheets for Lionia (Black/Gold/Blue and White/Gold/Blue)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_CHECK_ICON_PATH = (
    Path(__file__).resolve().parent.parent / "assets" / "check.svg"
).as_posix()


@dataclass(frozen=True)
class ThemePalette:
    name: str
    bg_primary: str
    bg_secondary: str
    bg_card: str
    bg_input: str
    border: str
    text_primary: str
    text_secondary: str
    gold: str
    gold_hover: str
    gold_text: str
    blue: str
    blue_hover: str
    blue_text: str
    danger: str
    danger_hover: str
    success: str


DARK_PALETTE = ThemePalette(
    name="dark",
    bg_primary="#0B0D12",
    bg_secondary="#111622",
    bg_card="#161C2C",
    bg_input="#0F1420",
    border="#253047",
    text_primary="#F8FAFC",
    text_secondary="#94A3B8",
    gold="#D4AF37",
    gold_hover="#E5C158",
    gold_text="#0B0D12",
    blue="#2563EB",
    blue_hover="#3B82F6",
    blue_text="#FFFFFF",
    danger="#DC2626",
    danger_hover="#EF4444",
    success="#10B981",
)

LIGHT_PALETTE = ThemePalette(
    name="light",
    bg_primary="#FFFFFF",
    bg_secondary="#F4F6FA",
    bg_card="#FFFFFF",
    bg_input="#F8FAFC",
    border="#CBD5E1",
    text_primary="#0F172A",
    text_secondary="#475569",
    gold="#C59B27",
    gold_hover="#D4AF37",
    gold_text="#0F172A",
    blue="#1D4ED8",
    blue_hover="#2563EB",
    blue_text="#FFFFFF",
    danger="#DC2626",
    danger_hover="#EF4444",
    success="#059669",
)


def get_palette(theme_name: str) -> ThemePalette:
    return LIGHT_PALETTE if theme_name == "light" else DARK_PALETTE


def build_stylesheet(theme_name: str) -> str:
    p = get_palette(theme_name)
    return f"""
    QWidget {{
        background-color: {p.bg_primary};
        color: {p.text_primary};
        font-family: "Segoe UI", Arial, sans-serif;
        font-size: 13px;
    }}

    QDialog, QMainWindow {{
        background-color: {p.bg_primary};
    }}

    QFrame#Sidebar {{
        background-color: {p.bg_secondary};
        border-right: 1px solid {p.border};
    }}

    QFrame#TopBar {{
        background-color: {p.bg_secondary};
        border-bottom: 1px solid {p.border};
    }}

    QFrame#Card {{
        background-color: {p.bg_card};
        border: 1px solid {p.border};
        border-radius: 12px;
    }}
    QFrame#Card:disabled {{
        background-color: {p.bg_secondary};
        border: 1px solid {p.border};
    }}

    QLabel:disabled {{
        color: {p.text_secondary};
    }}

    QFrame#GoldCard {{
        background-color: {p.bg_card};
        border: 1px solid {p.gold};
        border-radius: 12px;
    }}

    QLabel {{
        background-color: transparent;
    }}

    QLabel#BrandTitle {{
        font-size: 24px;
        font-weight: 800;
        color: {p.gold};
        letter-spacing: 1px;
    }}

    QLabel#PageTitle {{
        font-size: 22px;
        font-weight: 700;
        color: {p.text_primary};
    }}

    QLabel#SectionTitle {{
        font-size: 15px;
        font-weight: 700;
        color: {p.gold};
    }}

    QLabel#Muted {{
        color: {p.text_secondary};
        font-size: 12px;
    }}

    QLabel#PointsBadge {{
        background-color: {p.bg_card};
        border: 1px solid {p.gold};
        border-radius: 14px;
        padding: 5px 12px;
        color: {p.gold};
        font-weight: 700;
        font-size: 13px;
    }}

    QLabel#BlueTag {{
        background-color: {p.blue};
        color: {p.blue_text};
        border-radius: 6px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 600;
    }}

    QLabel#GoldTag {{
        background-color: {p.gold};
        color: {p.gold_text};
        border-radius: 6px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 700;
    }}

    QLabel#PrioLow {{
        background-color: #1E3A5F;
        color: #93C5FD;
        border-radius: 6px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 700;
    }}

    QLabel#PrioMedium {{
        background-color: #78550A;
        color: #FDE68A;
        border-radius: 6px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 700;
    }}

    QLabel#PrioHigh {{
        background-color: #7F1D1D;
        color: #FCA5A5;
        border-radius: 6px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 700;
    }}

    QLabel#DangerTag {{
        background-color: {p.danger};
        color: #FFFFFF;
        border-radius: 6px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 700;
    }}

    QPushButton#IconChoice {{
        background-color: {p.bg_input};
        border: 1px solid {p.border};
        border-radius: 8px;
        font-size: 18px;
        padding: 4px;
    }}
    QPushButton#IconChoice:hover {{
        border-color: {p.blue};
    }}
    QPushButton#IconChoice:checked {{
        background-color: {p.gold};
        color: {p.gold_text};
        border: 2px solid {p.gold};
    }}

    QPushButton {{
        background-color: {p.bg_card};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 7px 14px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        border-color: {p.blue};
        color: {p.blue};
    }}
    QPushButton:disabled {{
        background-color: {p.bg_secondary};
        color: {p.text_secondary};
        border: 1px solid {p.border};
    }}

    QPushButton#GoldButton {{
        background-color: {p.gold};
        color: {p.gold_text};
        border: none;
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 700;
    }}
    QPushButton#GoldButton:hover {{
        background-color: {p.gold_hover};
        color: {p.gold_text};
    }}
    QPushButton#GoldButton:disabled {{
        background-color: {p.bg_secondary};
        color: {p.text_secondary};
        border: 1px solid {p.border};
    }}

    QPushButton#BlueButton {{
        background-color: {p.blue};
        color: {p.blue_text};
        border: none;
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 600;
    }}
    QPushButton#BlueButton:hover {{
        background-color: {p.blue_hover};
        color: {p.blue_text};
    }}
    QPushButton#BlueButton:disabled {{
        background-color: {p.bg_secondary};
        color: {p.text_secondary};
        border: 1px solid {p.border};
    }}

    QPushButton#DangerButton {{
        background-color: transparent;
        color: {p.danger};
        border: 1px solid {p.danger};
        border-radius: 8px;
        padding: 6px 12px;
        font-weight: 600;
    }}
    QPushButton#DangerButton:hover {{
        background-color: {p.danger};
        color: #FFFFFF;
    }}
    QPushButton#DangerButton:disabled {{
        color: {p.text_secondary};
        border-color: {p.border};
    }}

    QPushButton#NavButton {{
        background-color: transparent;
        color: {p.text_secondary};
        border: none;
        border-radius: 8px;
        padding: 10px 14px;
        text-align: left;
        font-size: 14px;
        font-weight: 600;
    }}
    QPushButton#NavButton:hover {{
        background-color: {p.bg_card};
        color: {p.text_primary};
    }}
    QPushButton#NavButton[active="true"] {{
        background-color: {p.bg_card};
        color: {p.gold};
        border-left: 3px solid {p.gold};
    }}

    QPushButton#IconButton {{
        background-color: {p.bg_card};
        color: {p.gold};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 6px 11px;
        font-size: 16px;
        font-weight: 700;
    }}
    QPushButton#IconButton:hover {{
        border-color: {p.gold};
        background-color: {p.bg_input};
    }}

    QPushButton#FilterButton {{
        background-color: {p.bg_secondary};
        color: {p.text_secondary};
        border: 1px solid {p.border};
        border-radius: 14px;
        padding: 5px 14px;
        font-weight: 600;
    }}
    QPushButton#FilterButton[active="true"] {{
        background-color: {p.blue};
        color: {p.blue_text};
        border-color: {p.blue};
    }}

    QLineEdit, QTextEdit, QSpinBox, QComboBox, QDateEdit, QTimeEdit {{
        background-color: {p.bg_input};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 7px 10px;
    }}
    QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus, QDateEdit:focus, QTimeEdit:focus {{
        border-color: {p.gold};
    }}
    QLineEdit:disabled, QTextEdit:disabled, QSpinBox:disabled, QComboBox:disabled, QDateEdit:disabled, QTimeEdit:disabled {{
        background-color: {p.bg_secondary};
        color: {p.text_secondary};
        border-color: {p.border};
    }}

    QComboBox QAbstractItemView {{
        background-color: {p.bg_card};
        color: {p.text_primary};
        selection-background-color: {p.blue};
        selection-color: #FFFFFF;
        border: 1px solid {p.border};
    }}

    QCheckBox {{
        spacing: 10px;
        background-color: transparent;
    }}
    QCheckBox:disabled {{
        color: {p.text_secondary};
    }}
    QCheckBox::indicator {{
        width: 20px;
        height: 20px;
        border-radius: 6px;
        border: 2px solid {p.blue};
        background-color: {p.bg_input};
    }}
    QCheckBox::indicator:disabled {{
        border-color: {p.border};
        background-color: {p.bg_secondary};
    }}
    QCheckBox::indicator:hover {{
        border-color: {p.gold};
    }}
    QCheckBox::indicator:checked {{
        background-color: {p.gold};
        border-color: {p.gold};
        image: url("{_CHECK_ICON_PATH}");
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px 0;
    }}
    QScrollBar::handle:vertical {{
        background: {p.border};
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {p.gold};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}

    QSplitter::handle {{
        background-color: {p.border};
        width: 2px;
        margin: 4px 2px;
    }}
    QSplitter::handle:hover {{
        background-color: {p.gold};
    }}

    QTabWidget::pane {{
        border: 1px solid {p.border};
        border-radius: 10px;
        background-color: {p.bg_card};
    }}
    QTabBar::tab {{
        background-color: {p.bg_secondary};
        color: {p.text_secondary};
        padding: 8px 18px;
        border-top-left-radius: 8px;
        border-top-right-radius: 8px;
        margin-right: 4px;
        font-weight: 600;
    }}
    QTabBar::tab:selected {{
        background-color: {p.bg_card};
        color: {p.gold};
        border-bottom: 2px solid {p.gold};
    }}

    QScrollArea {{
        border: none;
        background-color: transparent;
    }}

    QCalendarWidget QWidget {{
        background-color: {p.bg_card};
        color: {p.text_primary};
    }}
    QCalendarWidget QWidget#qt_calendar_navigationbar {{
        background-color: {p.bg_secondary};
        border-bottom: 1px solid {p.border};
        border-top-left-radius: 10px;
        border-top-right-radius: 10px;
        padding: 6px 8px;
    }}
    QCalendarWidget QToolButton {{
        background-color: transparent;
        color: {p.gold};
        font-weight: 700;
        font-size: 13px;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 4px 10px;
    }}
    QCalendarWidget QToolButton:hover {{
        background-color: {p.bg_card};
        border-color: {p.blue};
    }}
    QCalendarWidget QToolButton::menu-indicator {{
        image: none;
    }}
    QCalendarWidget QSpinBox {{
        background-color: {p.bg_input};
        color: {p.gold};
        border: 1px solid {p.border};
        border-radius: 6px;
        padding: 2px 6px;
        font-weight: 700;
    }}
    QCalendarWidget QMenu {{
        background-color: {p.bg_card};
        color: {p.text_primary};
        border: 1px solid {p.border};
    }}
    QCalendarWidget QMenu::item:selected {{
        background-color: {p.blue};
        color: #FFFFFF;
    }}
    QCalendarWidget QAbstractItemView:enabled {{
        background-color: {p.bg_card};
        color: {p.text_primary};
        selection-background-color: {p.gold};
        selection-color: {p.gold_text};
        outline: 0;
    }}
    QCalendarWidget QAbstractItemView:disabled {{
        color: {p.text_secondary};
    }}
    """
