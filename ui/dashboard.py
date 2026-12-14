"""Home Dashboard screen for the APEX Cockpit."""

from __future__ import annotations

import os
import psutil
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.config import LOGO_PATH, ApexSettings
from app.lifecycle import EnvironmentReport
from core.conversation import ConversationService
from system.health_monitor import read_battery_health
from ui.theme import COLORS
from ui.welcome import format_welcome_datetime
from ui.widgets import ApexLogoWidget, StatusBadge, WaveformWidget


class _MetricCard(QFrame):
    def __init__(self, title: str, initial_value: str = "--", subtext: str = "") -> None:
        super().__init__()
        self.setObjectName("ElevatedCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)

        self._title = QLabel(title.upper())
        self._title.setObjectName("MutedLabel")
        self._title.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 1px;")
        self._value = QLabel(initial_value)
        self._value.setStyleSheet("font-size: 20px; font-weight: 700;")
        self._sub = QLabel(subtext)
        self._sub.setObjectName("MutedLabel")
        self._sub.setStyleSheet("font-size: 11px;")

        layout.addWidget(self._title)
        layout.addWidget(self._value)
        layout.addWidget(self._sub)

    def set_metric(self, value: str, subtext: str = "") -> None:
        self._value.setText(value)
        if subtext:
            self._sub.setText(subtext)


class DashboardScreen(QWidget):
    """APEX Home Dashboard showing identity, quick command bar, waveform, real telemetry, and provider status."""

    open_chat_requested = Signal()
    new_chat_requested = Signal()
    quick_command_requested = Signal(str)
    open_section_requested = Signal(str)

    def __init__(
        self,
        settings: ApexSettings,
        env_report: EnvironmentReport,
        service: ConversationService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.env_report = env_report
        self.service = service

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        # Hero Identity Banner
        hero = QFrame()
        hero.setObjectName("Card")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(18, 16, 18, 16)
        hero_layout.setSpacing(16)

        logo = ApexLogoWidget(LOGO_PATH, size=62)
        hero_layout.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        name_lbl = QLabel("APEX // AUTONOMOUS PERSONAL EXECUTIVE")
        name_lbl.setObjectName("TitleLabel")
        tag_lbl = QLabel(settings.tagline)
        tag_lbl.setObjectName("TaglineLabel")
        self._clock_lbl = QLabel("")
        self._clock_lbl.setStyleSheet("color: #14B8A6; font-size: 12px; font-weight: 700;")
        sys_lbl = QLabel(
            f"Developer: {settings.developer}  |  {env_report.distro}  |  Session: {env_report.display_session}"
        )
        sys_lbl.setObjectName("MutedLabel")
        title_col.addWidget(name_lbl)
        title_col.addWidget(tag_lbl)
        title_col.addWidget(self._clock_lbl)
        title_col.addWidget(sys_lbl)
        hero_layout.addLayout(title_col, 1)

        btn_col = QVBoxLayout()
        btn_col.setSpacing(8)
        self.status_badge = StatusBadge(
            "GEMINI READY" if settings.has_gemini_key() else "LOCAL BRAIN",
            COLORS["green_online"] if settings.has_gemini_key() else COLORS["amber_warn"],
        )
        open_btn = QPushButton("AI Workspace")
        open_btn.setObjectName("PrimaryButton")
        open_btn.clicked.connect(self.open_chat_requested.emit)
        new_btn = QPushButton("New Session")
        new_btn.setObjectName("SecondaryButton")
        new_btn.clicked.connect(self.new_chat_requested.emit)
        btn_col.addWidget(self.status_badge, alignment=Qt.AlignmentFlag.AlignRight)
        btn_col.addWidget(open_btn)
        btn_col.addWidget(new_btn)
        hero_layout.addLayout(btn_col)
        root.addWidget(hero)

        # Quick Command Center (Local-first + Hybrid Router directly from Home)
        cmd_card = QFrame()
        cmd_card.setObjectName("Card")
        cmd_layout = QVBoxLayout(cmd_card)
        cmd_layout.setContentsMargins(16, 12, 16, 12)
        cmd_layout.setSpacing(8)
        cmd_hdr = QHBoxLayout()
        cmd_title = QLabel("COMMAND CENTER")
        cmd_title.setObjectName("SectionHeading")
        self._route_badge = QLabel("Router: Local-First + Gemini Hybrid Ready")
        self._route_badge.setObjectName("MutedLabel")
        cmd_hdr.addWidget(cmd_title)
        cmd_hdr.addStretch()
        cmd_hdr.addWidget(self._route_badge)
        cmd_layout.addLayout(cmd_hdr)

        cmd_row = QHBoxLayout()
        self.quick_input = QLineEdit()
        self.quick_input.setPlaceholderText("Ask APEX or issue a command (e.g., 'Open Chrome', 'Check battery', 'Look at my screen', 'Today's news')...")
        self.quick_input.returnPressed.connect(self._submit_quick_command)
        run_cmd_btn = QPushButton("Execute")
        run_cmd_btn.setObjectName("PrimaryButton")
        run_cmd_btn.clicked.connect(self._submit_quick_command)
        voice_jump_btn = QPushButton("Voice")
        voice_jump_btn.setObjectName("SecondaryButton")
        voice_jump_btn.clicked.connect(lambda: self.open_section_requested.emit("voice"))
        term_jump_btn = QPushButton("Terminal")
        term_jump_btn.setObjectName("SecondaryButton")
        term_jump_btn.clicked.connect(lambda: self.open_section_requested.emit("terminal"))
        notif_jump_btn = QPushButton("Notifications")
        notif_jump_btn.setObjectName("SecondaryButton")
        notif_jump_btn.clicked.connect(lambda: self.open_section_requested.emit("notifications"))
        cmd_row.addWidget(self.quick_input, 1)
        cmd_row.addWidget(run_cmd_btn)
        cmd_row.addWidget(voice_jump_btn)
        cmd_row.addWidget(term_jump_btn)
        cmd_row.addWidget(notif_jump_btn)
        cmd_layout.addLayout(cmd_row)
        root.addWidget(cmd_card)

        # Neural / Voice Waveform Panel
        wave_card = QFrame()
        wave_card.setObjectName("Card")
        wave_layout = QVBoxLayout(wave_card)
        wave_layout.setContentsMargins(18, 12, 18, 12)
        wave_layout.setSpacing(8)
        wave_hdr = QHBoxLayout()
        wave_title = QLabel("NEURAL & VOICE ACTIVITY MONITOR")
        wave_title.setObjectName("SectionHeading")
        self._voice_state_lbl = QLabel("Voice Engine · State: READY")
        self._voice_state_lbl.setStyleSheet("color: #14B8A6; font-weight: 700;")
        wave_hdr.addWidget(wave_title)
        wave_hdr.addStretch()
        wave_hdr.addWidget(self._voice_state_lbl)
        wave_layout.addLayout(wave_hdr)

        self.waveform = WaveformWidget()
        wave_layout.addWidget(self.waveform)
        root.addWidget(wave_card)

        # Telemetry Grid (Real Hardware Data Only)
        grid = QGridLayout()
        grid.setSpacing(12)
        self._cpu_card = _MetricCard("CPU Utilization", "--%", "Detecting...")
        self._ram_card = _MetricCard("Memory (RAM)", "--", "Loading...")
        self._disk_card = _MetricCard("Root Storage", "--", "/")
        self._battery_card = _MetricCard("Laptop Battery", "--", "Checking power...")
        self._ai_card = _MetricCard(
            "Hybrid AI Core",
            service.provider.name,
            f"Local Fast + {service.provider.model_name}",
        )
        self._conv_card = _MetricCard("Conversations & Memory", "0 / 0", f"TZ: {settings.timezone}")

        grid.addWidget(self._cpu_card, 0, 0)
        grid.addWidget(self._ram_card, 0, 1)
        grid.addWidget(self._disk_card, 0, 2)
        grid.addWidget(self._battery_card, 1, 0)
        grid.addWidget(self._ai_card, 1, 1)
        grid.addWidget(self._conv_card, 1, 2)
        root.addLayout(grid)
        root.addStretch()

        self._timer = QTimer(self)
        self._timer.setInterval(2500)
        self._timer.timeout.connect(self.refresh_metrics)
        self.refresh_metrics()

    def _submit_quick_command(self) -> None:
        text = self.quick_input.text().strip()
        if not text:
            return
        self.quick_input.clear()
        self.quick_command_requested.emit(text)

    def set_last_route_info(self, path_name: str, duration_ms: float) -> None:
        self._route_badge.setText(f"Last Path: {path_name} · {duration_ms:.0f} ms")

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.refresh_metrics()
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._timer.stop()
        super().hideEvent(event)

    def set_voice_state(self, state: str) -> None:
        pretty = {
            "LISTENING_WAKE": "LISTENING ('APEX')",
            "LISTENING": "LISTENING",
            "SPEECH_DETECTED": "SPEECH DETECTED",
            "TRANSCRIBING": "TRANSCRIBING",
            "UNDERSTANDING": "UNDERSTANDING",
            "PLANNING": "UNDERSTANDING",
            "THINKING": "UNDERSTANDING",
            "ACTIVATED": "UNDERSTANDING",
            "EXECUTING": "EXECUTING",
            "EXECUTING_ACTION": "EXECUTING",
            "VERIFYING": "VERIFYING",
            "SPEAKING": "RESPONDING",
            "SLEEPING": "READY",
            "STOPPED": "STOPPED (MIC RELEASED)",
            "MUTED": "MUTED",
            "PERMISSION_REQUIRED": "MIC PERMISSION REQUIRED",
            "MIC_DISCONNECTED": "MIC DISCONNECTED (RECOVERING)",
            "AUDIO_UNAVAILABLE": "AUDIO UNAVAILABLE",
        }.get(state, state)
        self._voice_state_lbl.setText(f"Voice Engine · State: {pretty}")
        self.waveform.set_active(
            state in {
                "LISTENING", "LISTENING_WAKE", "SPEECH_DETECTED", "TRANSCRIBING",
                "UNDERSTANDING", "PLANNING", "ACTIVATED", "EXECUTING",
                "EXECUTING_ACTION", "VERIFYING", "SPEAKING", "THINKING",
            }
        )

    def set_thinking(self, thinking: bool) -> None:
        self.waveform.set_active(thinking)
        if thinking:
            self.status_badge.set_status("THINKING", COLORS["red_glow"])
        else:
            ok = self.settings.has_gemini_key()
            self.status_badge.set_status(
                "ONLINE" if ok else "KEY MISSING",
                COLORS["green_online"] if ok else COLORS["amber_warn"],
            )

    def refresh_metrics(self) -> None:
        greeting, date_str, time_str = format_welcome_datetime()
        self._clock_lbl.setText(f"{greeting}  ·  {date_str}  ·  {time_str}")

        cpu = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage(os.path.abspath(os.sep))
        bat = read_battery_health()
        convs = self.service.conversations.list_conversations(include_archived=False, limit=500)
        mems = self.service.preferences.list_memories()

        self._cpu_card.set_metric(f"{cpu:.1f}%", f"{psutil.cpu_count()} logical cores")
        self._ram_card.set_metric(
            f"{vm.percent:.1f}%",
            f"{vm.used / (1024**3):.2f} / {vm.total / (1024**3):.2f} GiB",
        )
        self._disk_card.set_metric(
            f"{disk.percent:.1f}%",
            f"{disk.free / (1024**3):.1f} GiB free",
        )
        if bat.get("available"):
            self._battery_card.set_metric(f"{bat.get('percent')}%", str(bat.get("state") or "Battery"))
        else:
            self._battery_card.set_metric("AC / N/A", str(bat.get("message") or "No battery sensor"))
        self._conv_card.set_metric(f"{len(convs)} / {len(mems)}", f"Today chats / Saved memory ({self.settings.timezone})")
        routes = self.service.hybrid_router.recent_routes(limit=1)
        if routes:
            last = routes[0]
            self._route_badge.setText(f"Last Route: {last['path']} · {last['duration_ms']:.0f} ms ({last['provider']})")
