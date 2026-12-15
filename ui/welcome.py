"""Startup Welcome Experience with dynamic local clock greeting and lightweight fade transition."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.config import LOGO_PATH, ApexSettings
from ui.widgets import ApexLogoWidget


def compute_time_greeting(dt: Optional[datetime] = None) -> str:
    """Return dynamic time-of-day greeting from the actual system clock."""
    now = dt or datetime.now().astimezone()
    hour = now.hour
    if 5 <= hour < 12:
        return "GOOD MORNING"
    if 12 <= hour < 17:
        return "GOOD AFTERNOON"
    if 17 <= hour < 21:
        return "GOOD EVENING"
    return "GOOD NIGHT"


def build_startup_greeting_message(
    user_name: str = "",
    dt: Optional[datetime] = None,
) -> tuple[str, str]:
    """Return (short_header, full_greeting_sentence) tailored to actual local OS time."""
    now = dt or datetime.now().astimezone()
    hour = now.hour
    clean_name = user_name.strip()
    name_part = f", {clean_name}" if clean_name else ""
    if 5 <= hour < 12:
        return "GOOD MORNING", f"Good morning! Welcome back{name_part}. APEX is ready."
    if 12 <= hour < 17:
        return "GOOD AFTERNOON", f"Good afternoon! Welcome back{name_part}. Your personal AI executive is online."
    if 17 <= hour < 21:
        return "GOOD EVENING", f"Good evening! Welcome back{name_part}. All systems are ready."
    return "GOOD NIGHT", f"Good night! Welcome back{name_part}. APEX is ready when you are."


def format_welcome_datetime(dt: Optional[datetime] = None) -> tuple[str, str, str]:
    """Return (greeting, formatted_date, formatted_time) using the system clock."""
    now = dt or datetime.now().astimezone()
    greeting = compute_time_greeting(now)
    date_str = now.strftime("%d %B %Y").lstrip("0")
    time_str = now.strftime("%I:%M %p")
    return greeting, date_str, time_str


class WelcomeExperienceWidget(QWidget):
    """Polished APEX startup welcome screen shown before transitioning into the main interface."""

    finished = Signal()

    def __init__(
        self,
        settings: ApexSettings,
        auto_advance_ms: int = 2600,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self._auto_advance_ms = max(0, int(auto_advance_ms))
        self._completed = False
        self._user_name = ""

        self.setObjectName("WelcomeOverlay")
        self.setStyleSheet(
            "QWidget#WelcomeOverlay { background-color: #0B0D10; }"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 32, 32, 32)
        outer.addStretch(1)

        card = QFrame()
        card.setObjectName("Card")
        card.setMaximumWidth(560)
        card.setStyleSheet(
            "QFrame#Card {"
            "  background-color: #14181F;"
            "  border: 1px solid #232934;"
            "  border-radius: 18px;"
            "}"
        )
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(36, 36, 36, 32)
        c_layout.setSpacing(10)
        c_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        logo = ApexLogoWidget(LOGO_PATH, size=96)
        c_layout.addWidget(logo, alignment=Qt.AlignmentFlag.AlignCenter)

        title = QLabel("APEX")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            "color: #F3F5F8; font-size: 32px; font-weight: 800; letter-spacing: 6px; margin-top: 6px;"
        )
        c_layout.addWidget(title)

        full_name = QLabel("AUTONOMOUS PERSONAL EXECUTIVE")
        full_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        full_name.setStyleSheet(
            "color: #9AA3B2; font-size: 11px; font-weight: 700; letter-spacing: 3px;"
        )
        c_layout.addWidget(full_name)

        dev_lbl = QLabel(f"Developer: {settings.developer}")
        dev_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dev_lbl.setStyleSheet("color: #687385; font-size: 11px; margin-bottom: 10px;")
        c_layout.addWidget(dev_lbl)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setMinimumWidth(260)
        sep.setStyleSheet("background-color: #232934;")
        c_layout.addWidget(sep, alignment=Qt.AlignmentFlag.AlignCenter)

        self.greeting_lbl = QLabel("")
        self.greeting_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.greeting_lbl.setStyleSheet(
            "color: #14B8A6; font-size: 20px; font-weight: 700; letter-spacing: 3px; margin-top: 10px;"
        )
        c_layout.addWidget(self.greeting_lbl)

        self.date_lbl = QLabel("")
        self.date_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.date_lbl.setStyleSheet("color: #F3F5F8; font-size: 15px; font-weight: 600;")
        c_layout.addWidget(self.date_lbl)

        self.time_lbl = QLabel("")
        self.time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.time_lbl.setStyleSheet(
            "color: #D4A853; font-size: 24px; font-weight: 700; font-family: 'JetBrains Mono', monospace;"
        )
        c_layout.addWidget(self.time_lbl)

        self.welcome_back_lbl = QLabel("Welcome back.")
        self.welcome_back_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.welcome_back_lbl.setWordWrap(True)
        self.welcome_back_lbl.setStyleSheet("color: #9AA3B5; font-size: 13px; margin-top: 4px;")
        c_layout.addWidget(self.welcome_back_lbl)

        self.audio_notice_lbl = QLabel("")
        self.audio_notice_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.audio_notice_lbl.setWordWrap(True)
        self.audio_notice_lbl.setStyleSheet("color: #F59E0B; font-size: 11px; margin-top: 2px;")
        self.audio_notice_lbl.setVisible(False)
        c_layout.addWidget(self.audio_notice_lbl)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 14, 0, 0)
        self.enter_btn = QPushButton("Enter Cockpit")
        self.enter_btn.setObjectName("PrimaryButton")
        self.enter_btn.setMinimumWidth(160)
        self.enter_btn.clicked.connect(self.dismiss)
        btn_row.addStretch()
        btn_row.addWidget(self.enter_btn)
        btn_row.addStretch()
        c_layout.addLayout(btn_row)

        outer.addWidget(card, alignment=Qt.AlignmentFlag.AlignCenter)
        outer.addStretch(1)

        self.refresh_clock()

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self.refresh_clock)

        self._opacity = QGraphicsOpacityEffect(card)
        card.setGraphicsEffect(self._opacity)
        self._fade_anim = QPropertyAnimation(self._opacity, b"opacity", self)
        self._fade_anim.setDuration(420)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._advance_timer = QTimer(self)
        self._advance_timer.setSingleShot(True)
        self._advance_timer.timeout.connect(self.dismiss)

    def set_user_name(self, name: str) -> None:
        self._user_name = name.strip()
        self.refresh_clock()

    def set_audio_notice(self, message: str) -> None:
        clean = message.strip()
        self.audio_notice_lbl.setText(clean)
        self.audio_notice_lbl.setVisible(bool(clean))

    def refresh_clock(self) -> None:
        now = datetime.now().astimezone()
        greeting, date_str, time_str = format_welcome_datetime(now)
        _title, sentence = build_startup_greeting_message(self._user_name, dt=now)
        self.greeting_lbl.setText(greeting)
        self.date_lbl.setText(date_str)
        self.time_lbl.setText(time_str)
        self.welcome_back_lbl.setText(sentence)

    def start_sequence(self) -> None:
        """Start fade-in animation, live clock tick, and automatic transition."""
        self._completed = False
        self.refresh_clock()
        self._clock_timer.start()
        self._fade_anim.start()
        if self._auto_advance_ms > 0:
            self._advance_timer.start(self._auto_advance_ms)

    def dismiss(self) -> None:
        if self._completed:
            return
        self._completed = True
        self._clock_timer.stop()
        self._advance_timer.stop()
        self.finished.emit()
