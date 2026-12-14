"""APEX Precision Titanium (Dark) & Alabaster Ceramic (Light) Desktop Workstation Theme."""

from __future__ import annotations

DARK_COLORS = {
    "bg_root": "#0B0D10",
    "bg_rail": "#0F1217",
    "bg_panel": "#14181F",
    "bg_elevated": "#1A2029",
    "bg_input": "#0E1116",
    "border": "#232934",
    "border_hover": "#353F50",
    "text_primary": "#F3F5F8",
    "text_secondary": "#9AA3B2",
    "text_muted": "#687385",
    "accent": "#14B8A6",
    "accent_hover": "#2DD4BF",
    "accent_on": "#061A17",
    "accent_subtle": "#0D3B36",
    "gold": "#D4A853",
    "green_online": "#22C55E",
    "amber_warn": "#EAB308",
    "danger": "#EF4444",
    "danger_subtle": "#341014",
}

LIGHT_COLORS = {
    "bg_root": "#F6F6F3",
    "bg_rail": "#ECECE7",
    "bg_panel": "#FFFFFF",
    "bg_elevated": "#F8F9FA",
    "bg_input": "#F1F3F5",
    "border": "#D4DAE3",
    "border_hover": "#B5C0CF",
    "text_primary": "#11151C",
    "text_secondary": "#4B5563",
    "text_muted": "#788292",
    "accent": "#0D9488",
    "accent_hover": "#0F766E",
    "accent_on": "#FFFFFF",
    "accent_subtle": "#CCFBF1",
    "gold": "#B4822C",
    "green_online": "#16A34A",
    "amber_warn": "#CA8A04",
    "danger": "#DC2626",
    "danger_subtle": "#FEE2E2",
}

# Compatibility mapping preserving existing keys with the new Precision Titanium palette
COLORS = {
    "bg_root": DARK_COLORS["bg_root"],
    "bg_panel": DARK_COLORS["bg_panel"],
    "bg_elevated": DARK_COLORS["bg_elevated"],
    "bg_input": DARK_COLORS["bg_input"],
    "border": DARK_COLORS["border"],
    "border_hover": DARK_COLORS["border_hover"],
    "silver_bright": DARK_COLORS["text_primary"],
    "silver_mid": DARK_COLORS["text_secondary"],
    "silver_dim": DARK_COLORS["text_muted"],
    "red_neon": DARK_COLORS["accent"],
    "red_glow": DARK_COLORS["accent_hover"],
    "red_subtle": DARK_COLORS["accent_subtle"],
    "green_online": DARK_COLORS["green_online"],
    "amber_warn": DARK_COLORS["amber_warn"],
    "gold": DARK_COLORS["gold"],
}


def get_theme_palette(mode: str = "dark") -> dict[str, str]:
    return LIGHT_COLORS if mode.strip().lower() == "light" else DARK_COLORS


def build_cockpit_qss(mode: str = "dark") -> str:
    c = get_theme_palette(mode)
    return f"""
QMainWindow, QWidget#CockpitRoot {{
    background-color: {c['bg_root']};
    color: {c['text_primary']};
    font-family: "Plus Jakarta Sans", "Inter", "Ubuntu", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QFrame#NavRail {{
    background-color: {c['bg_rail']};
    border-right: 1px solid {c['border']};
}}

QFrame#Card, QFrame#Panel {{
    background-color: {c['bg_panel']};
    border: 1px solid {c['border']};
    border-radius: 12px;
}}

QFrame#ElevatedCard {{
    background-color: {c['bg_elevated']};
    border: 1px solid {c['border']};
    border-radius: 10px;
}}

QLabel#TitleLabel {{
    color: {c['text_primary']};
    font-size: 18px;
    font-weight: 700;
    letter-spacing: 1.5px;
}}

QLabel#TaglineLabel {{
    color: {c['accent']};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.8px;
}}

QLabel#SectionHeading {{
    color: {c['text_secondary']};
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.8px;
}}

QLabel#MutedLabel {{
    color: {c['text_muted']};
    font-size: 12px;
}}

QPushButton#NavButton {{
    background-color: transparent;
    color: {c['text_secondary']};
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 9px 12px;
    text-align: left;
    font-weight: 600;
}}

QPushButton#NavButton:hover {{
    background-color: {c['bg_elevated']};
    color: {c['text_primary']};
    border: 1px solid {c['border']};
}}

QPushButton#NavButton[active="true"] {{
    background-color: {c['accent_subtle']};
    color: {c['text_primary']};
    border: 1px solid {c['accent']};
}}

QPushButton#PrimaryButton {{
    background-color: {c['accent']};
    color: {c['accent_on']};
    border: none;
    border-radius: 8px;
    padding: 8px 16px;
    font-weight: 700;
}}

QPushButton#PrimaryButton:hover {{
    background-color: {c['accent_hover']};
}}

QPushButton#PrimaryButton:disabled {{
    background-color: {c['border']};
    color: {c['text_muted']};
}}

QPushButton#SecondaryButton {{
    background-color: {c['bg_elevated']};
    color: {c['text_primary']};
    border: 1px solid {c['border']};
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}}

QPushButton#SecondaryButton:hover {{
    border-color: {c['accent']};
}}

QPushButton#DangerButton {{
    background-color: {c['danger_subtle']};
    color: {c['danger']};
    border: 1px solid {c['danger']};
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 700;
}}

QPushButton#DangerButton:hover {{
    background-color: {c['danger']};
    color: #FFFFFF;
}}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {c['bg_input']};
    color: {c['text_primary']};
    border: 1px solid {c['border']};
    border-radius: 8px;
    padding: 8px 10px;
    selection-background-color: {c['accent']};
    selection-color: {c['accent_on']};
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
    border: 1px solid {c['accent']};
}}

QListWidget {{
    background-color: {c['bg_input']};
    color: {c['text_primary']};
    border: 1px solid {c['border']};
    border-radius: 8px;
    padding: 4px;
    outline: none;
}}

QListWidget::item {{
    padding: 9px 10px;
    border-radius: 6px;
    margin-bottom: 2px;
}}

QListWidget::item:hover {{
    background-color: {c['bg_elevated']};
}}

QListWidget::item:selected {{
    background-color: {c['accent_subtle']};
    border: 1px solid {c['accent']};
    color: {c['text_primary']};
}}

QTabWidget::pane {{
    border: none;
}}

QTabBar::tab {{
    background: {c['bg_panel']};
    color: {c['text_secondary']};
    padding: 8px 16px;
    border: 1px solid {c['border']};
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    margin-right: 4px;
    font-weight: 600;
}}

QTabBar::tab:selected {{
    background: {c['accent_subtle']};
    color: {c['text_primary']};
    border-color: {c['accent']};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background: {c['border_hover']};
    border-radius: 4px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: {c['accent']};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""


COCKPIT_QSS = build_cockpit_qss("dark")
