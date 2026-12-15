"""Main PySide6 APEX Cockpit window."""

from __future__ import annotations

import json
import threading
from typing import Any

from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import LOGO_PATH, TEMP_DIR, ApexSettings
from app.lifecycle import EnvironmentReport
from core.conversation import ConversationService
from memory.cleanup import DailyCleanupService
from security.audit import AuditLogStore
from services.autostart import spawn_detached_restart
from services.background import ApexTrayManager
from ui.automation_view import AutomationSchedulesScreen
from ui.browser_view import BrowserControlScreen
from ui.chat import ChatScreen
from ui.cyber_view import CybersecurityScreen
from ui.dashboard import DashboardScreen
from ui.history import HistoryScreen
from ui.macros_view import QuickMacrosScreen
from ui.memory_view import MemoryManagementScreen
from ui.news_view import NewsResearchScreen
from ui.notifications_view import NotificationsDiagnosticsScreen
from ui.remote_view import RemoteDevicesScreen
from ui.security_view import SecurityPermissionsScreen
from ui.settings import SettingsScreen
from ui.system_view import SystemMonitorScreen
from ui.terminal_view import TerminalAssistantScreen
from ui.theme import COCKPIT_QSS, build_cockpit_qss
from ui.onboarding import (
    FirstTimeOnboardingWidget,
    is_onboarding_completed,
    needs_first_time_onboarding,
)
from ui.vision_view import ScreenVisionScreen
from ui.voice_view import VoiceSettingsScreen
from ui.welcome import WelcomeExperienceWidget, build_startup_greeting_message
from ui.widgets import ApexLogoWidget
from voice.pipeline import VoiceAssistantService


class _ConfirmationBridge(QObject):
    """Thread-safe bridge to ask user permission from background tool calls on the Qt main thread."""

    prompt_requested = Signal(str, int, str, object)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._parent = parent
        self.prompt_requested.connect(self._show_dialog)

    def ask(self, tool_name: str, level: int, args: dict[str, Any]) -> bool:
        event = threading.Event()
        holder = {"approved": False}
        args_preview = json.dumps(args, indent=2, ensure_ascii=False)
        self.prompt_requested.emit(tool_name, level, args_preview, (event, holder))
        event.wait(timeout=120)
        return bool(holder["approved"])

    def _show_dialog(self, tool_name: str, level: int, args_preview: str, sync_obj: object) -> None:
        event, holder = sync_obj  # type: ignore[misc]
        # Use top-level dialog when cockpit is hidden in background so Wayland displays it cleanly
        parent = self._parent if self._parent.isVisible() else None
        box = QMessageBox(parent)
        box.setWindowTitle(f"APEX Permission Level {level} Approval")
        box.setIcon(QMessageBox.Icon.Question)
        if parent is None:
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.setText(f"APEX requests permission to run:\n\n{tool_name}")
        box.setInformativeText(f"Arguments:\n{args_preview}")
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        ans = box.exec()
        holder["approved"] = ans == QMessageBox.StandardButton.Yes
        event.set()


class _PairingApprovalBridge(QObject):
    """Thread-safe Qt signal bridge for incoming Android QR pairing & live camera authorization."""

    approval_requested = Signal(object, object)
    pending_notified = Signal(object)
    paired_notified = Signal(object)
    camera_auth_requested = Signal(object, object)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._parent = parent
        self.approval_requested.connect(self._show_approval)
        self.camera_auth_requested.connect(self._show_camera_auth)

    def ask_approval(self, req: dict[str, Any]) -> bool:
        event = threading.Event()
        holder = {"approved": False}
        self.approval_requested.emit(req, (event, holder))
        event.wait(timeout=60.0)
        return bool(holder["approved"])

    def ask_camera_auth(self, req: dict[str, Any]) -> bool:
        event = threading.Event()
        holder = {"approved": False}
        self.camera_auth_requested.emit(req, (event, holder))
        event.wait(timeout=45.0)
        return bool(holder["approved"])

    def _show_approval(self, req: object, sync_obj: object) -> None:
        event, holder = sync_obj  # type: ignore[misc]
        info = req if isinstance(req, dict) else {}
        dev_name = str(info.get("device_name") or "Android Phone")
        dev_model = str(info.get("device_model") or "")
        parent = self._parent if self._parent.isVisible() else None
        box = QMessageBox(parent)
        box.setWindowTitle("APEX Remote Pairing Approval")
        box.setIcon(QMessageBox.Icon.Question)
        if parent is None:
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.setText(f"Approve pairing request from '{dev_name}'?")
        box.setInformativeText(f"Model: {dev_model or 'Android Device'}\nTarget Laptop: {info.get('laptop_name', 'APEX')}")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.Yes)
        ans = box.exec()
        holder["approved"] = ans == QMessageBox.StandardButton.Yes
        event.set()

    def _show_camera_auth(self, req: object, sync_obj: object) -> None:
        event, holder = sync_obj  # type: ignore[misc]
        info = req if isinstance(req, dict) else {}
        dev_name = str(info.get("device_name") or "Android Phone")
        cam_name = str(info.get("camera_name") or "Laptop Camera")
        parent = self._parent if self._parent.isVisible() else None
        box = QMessageBox(parent)
        box.setWindowTitle("APEX Live Camera Authorization")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.setText(f"Allow '{dev_name}' to view live stream from '{cam_name}'?")
        box.setInformativeText(
            "A visible CAMERA ACTIVE banner will remain on screen while streaming. You can stop the stream anytime."
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        ans = box.exec()
        holder["approved"] = ans == QMessageBox.StandardButton.Yes
        event.set()


class _VoiceSignalBridge(QObject):
    state_changed = Signal(str)
    level_changed = Signal(float)
    transcript_ready = Signal(str)
    turn_completed = Signal(int)
    lifecycle_action = Signal(str)
    voice_error = Signal(str)
    ipc_command = Signal(str)
    capture_indicator = Signal(bool, str)
    webcam_indicator = Signal(bool, str)
    greeting_notice = Signal(str)


class ApexCockpitWindow(QMainWindow):
    """Primary APEX desktop cockpit window."""

    def __init__(
        self,
        settings: ApexSettings,
        env_report: EnvironmentReport,
        service: ConversationService,
        voice_service: VoiceAssistantService | None = None,
        cleanup_service: DailyCleanupService | None = None,
        remote_server=None,
    ) -> None:
        super().__init__()
        self.settings = settings
        self.env_report = env_report
        self.service = service
        self.remote_server = remote_server
        self.voice_service = voice_service or VoiceAssistantService(conversation_service=service)
        self.cleanup_service = cleanup_service or DailyCleanupService(
            db=service.db,
            temp_dir=TEMP_DIR,
            timezone_name=settings.timezone,
            default_enabled=settings.auto_cleanup_enabled,
        )

        self.setWindowTitle("APEX — Autonomous Personal Executive")
        self.resize(1240, 780)
        self.setMinimumSize(960, 620)
        if LOGO_PATH.is_file():
            self.setWindowIcon(QIcon(str(LOGO_PATH)))
        self._theme_mode = (service.db.get_state("cockpit_theme_mode") or "dark").strip().lower()
        if self._theme_mode not in ("dark", "light"):
            self._theme_mode = "dark"
        self.setStyleSheet(build_cockpit_qss(self._theme_mode))

        self._confirm_bridge = _ConfirmationBridge(self)
        self.service.tool_router.set_confirmation_callback(self._confirm_bridge.ask)

        self._root_stack = QStackedWidget()
        self._root_stack.setObjectName("CockpitRoot")
        self.setCentralWidget(self._root_stack)

        self.welcome_widget = WelcomeExperienceWidget(settings=settings, auto_advance_ms=2600)
        self.welcome_widget.finished.connect(self._finish_welcome)
        self.onboarding_widget = FirstTimeOnboardingWidget(
            settings=settings,
            service=service,
            remote_server=remote_server,
        )
        self.onboarding_widget.completed.connect(self._finish_onboarding)

        self._voice_bridge = _VoiceSignalBridge(self)
        self._pairing_bridge = _PairingApprovalBridge(self)
        self._pairing_bridge.paired_notified.connect(self._on_remote_device_paired)
        self._pairing_bridge.pending_notified.connect(self._on_remote_pending_pair)
        if remote_server is not None:
            remote_server.desktop_notify.set_tray_fallback(
                lambda t, m, sev: self.tray_manager.show_notification(t, m, sev)
            )
            remote_server.auth.set_approval_callback(self._pairing_bridge.ask_approval)
            remote_server.auth.set_on_pending_callback(self._pairing_bridge.pending_notified.emit)
            remote_server.auth.set_on_paired_callback(self._pairing_bridge.paired_notified.emit)
            remote_server.camera_stream.set_authorize_callback(self._pairing_bridge.ask_camera_auth)
            remote_server.camera_stream.on_indicator_changed = self._voice_bridge.webcam_indicator.emit

        cockpit_container = QWidget()
        cockpit_container.setObjectName("CockpitRoot")
        outer = QHBoxLayout(cockpit_container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Navigation Rail (10 Primary Sections)
        rail = QFrame()
        rail.setObjectName("NavRail")
        rail.setFixedWidth(226)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(14, 18, 14, 14)
        rail_layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_logo = ApexLogoWidget(LOGO_PATH, size=38)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        lbl_apex = QLabel("APEX")
        lbl_apex.setObjectName("TitleLabel")
        lbl_tag = QLabel("BEYOND LIMITS")
        lbl_tag.setObjectName("TaglineLabel")
        brand_text.addWidget(lbl_apex)
        brand_text.addWidget(lbl_tag)
        brand_row.addWidget(brand_logo)
        brand_row.addLayout(brand_text)
        rail_layout.addLayout(brand_row)
        rail_layout.addSpacing(10)

        self.stack = QStackedWidget()
        self.dashboard_screen = DashboardScreen(settings, env_report, service)
        self.voice_screen = VoiceSettingsScreen(self.voice_service)
        self.vision_screen = ScreenVisionScreen(service)
        self.browser_screen = BrowserControlScreen(service.browser)
        self.news_screen = NewsResearchScreen(service=service)
        self.system_screen = SystemMonitorScreen(service=service)
        self.terminal_screen = TerminalAssistantScreen(service.tool_router)
        self.notifications_screen = NotificationsDiagnosticsScreen(
            service=service,
            voice_service=self.voice_service,
            remote_server=remote_server,
        )
        self.automation_screen = AutomationSchedulesScreen(service.scheduler)
        self.remote_screen = RemoteDevicesScreen(service, remote_server=remote_server)
        self.macros_screen = QuickMacrosScreen(service)
        self.security_screen = SecurityPermissionsScreen(
            service.tool_router,
            AuditLogStore(service.db),
            service.notifications,
        )
        self.cyber_screen = CybersecurityScreen(service.tool_router)
        self.memory_screen = MemoryManagementScreen(service, self.cleanup_service)
        self.settings_screen = SettingsScreen(settings, env_report, service, remote_server=remote_server)
        self.chat_screen = ChatScreen(service, voice_service=self.voice_service)
        self.history_screen = HistoryScreen(service)

        # Tabbed hubs preserve all capabilities cleanly inside the workstation nav
        self.system_hub = QTabWidget()
        self.system_hub.addTab(self.system_screen, "System Health & Processes")
        self.system_hub.addTab(self.terminal_screen, "Terminal Assistant")
        self.system_hub.addTab(self.notifications_screen, "Notifications & Diagnostics")

        self.security_hub = QTabWidget()
        self.security_hub.addTab(self.security_screen, "Security & Permissions")
        self.security_hub.addTab(self.cyber_screen, "Cybersecurity Tools")
        self.security_hub.addTab(self.memory_screen, "Memory & Cleanup")
        self.security_hub.addTab(self.settings_screen, "General Settings")

        self._pages = [
            ("Cockpit Home", self.dashboard_screen),
            ("Voice Engine", self.voice_screen),
            ("Screen Vision", self.vision_screen),
            ("Browser Control", self.browser_screen),
            ("News & Briefings", self.news_screen),
            ("System & Terminal", self.system_hub),
            ("Scheduler", self.automation_screen),
            ("Devices & Camera", self.remote_screen),
            ("Quick Actions", self.macros_screen),
            ("Security & Settings", self.security_hub),
        ]
        # Hidden pages in stack (preserving 12-page stack & full chat/history access)
        self._extra_pages = [
            ("AI Conversation", self.chat_screen),
            ("Conversation History", self.history_screen),
        ]
        self._chat_page_idx = 10
        self._history_page_idx = 11

        self.terminal_screen.ask_ai_requested.connect(self._send_terminal_to_chat)
        self.browser_screen.summarize_requested.connect(self._send_terminal_to_chat)
        self.cyber_screen.explain_requested.connect(self._send_terminal_to_chat)
        self.news_screen.summarize_requested.connect(self._send_terminal_to_chat)

        self._voice_bridge.state_changed.connect(self.dashboard_screen.set_voice_state)
        self._voice_bridge.state_changed.connect(self.voice_screen.set_voice_state_label)
        self._voice_bridge.level_changed.connect(self.voice_screen.set_live_level)
        self._voice_bridge.transcript_ready.connect(self.voice_screen.set_recognized_transcript)
        self._voice_bridge.turn_completed.connect(self._on_voice_turn_ui)
        self._voice_bridge.lifecycle_action.connect(self._on_voice_lifecycle_action)
        self._voice_bridge.voice_error.connect(self.voice_screen.set_last_error)
        self._voice_bridge.ipc_command.connect(self.handle_ipc_command)
        self._voice_bridge.capture_indicator.connect(self._on_capture_indicator)
        self._voice_bridge.webcam_indicator.connect(self._on_webcam_indicator)
        self.voice_service.on_state_changed = self._voice_bridge.state_changed.emit
        self.voice_service.on_level = self._voice_bridge.level_changed.emit
        self.voice_service.on_transcript = self._voice_bridge.transcript_ready.emit
        self.voice_service.on_turn_completed = lambda cid, _u, _a: self._voice_bridge.turn_completed.emit(cid)
        self.voice_service.on_lifecycle_action = self._voice_bridge.lifecycle_action.emit
        self.voice_service.on_error = self._voice_bridge.voice_error.emit
        self.service.screen_vision.on_indicator_changed = self._voice_bridge.capture_indicator.emit
        self.service.webcam.on_indicator_changed = self._voice_bridge.webcam_indicator.emit
        self.service.set_cockpit_action_callback(self.emit_ipc_command)
        self._nav_buttons: list[QPushButton] = []

        for idx, (label, widget) in enumerate(self._pages):
            self.stack.addWidget(widget)
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.clicked.connect(lambda _checked=False, i=idx: self.switch_page(i))
            rail_layout.addWidget(btn)
            self._nav_buttons.append(btn)

        for _label, widget in self._extra_pages:
            self.stack.addWidget(widget)

        rail_layout.addStretch()
        self.theme_toggle_btn = QPushButton(
            "Theme: Light (Ceramic)" if self._theme_mode == "light" else "Theme: Dark (Obsidian)"
        )
        self.theme_toggle_btn.setObjectName("SecondaryButton")
        self.theme_toggle_btn.clicked.connect(self.toggle_theme_mode)
        rail_layout.addWidget(self.theme_toggle_btn)

        quick_hist_btn = QPushButton("AI Chat & History")
        quick_hist_btn.setObjectName("SecondaryButton")
        quick_hist_btn.clicked.connect(lambda: self.switch_page(self._history_page_idx))
        rail_layout.addWidget(quick_hist_btn)

        footer = QLabel(f"LinuxSujith · {env_report.os_name} · v{env_report.app_version}")
        footer.setObjectName("MutedLabel")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rail_layout.addWidget(footer)

        # Right workspace column: live privacy/capture banner + stacked content
        workspace_col = QWidget()
        ws_layout = QVBoxLayout(workspace_col)
        ws_layout.setContentsMargins(0, 0, 0, 0)
        ws_layout.setSpacing(0)

        self.privacy_banner = QFrame()
        self.privacy_banner.setVisible(False)
        self.privacy_banner.setStyleSheet("background: #0D3B36; border-bottom: 2px solid #14B8A6;")
        pb_layout = QHBoxLayout(self.privacy_banner)
        pb_layout.setContentsMargins(16, 8, 16, 8)
        self.privacy_banner_lbl = QLabel("CAMERA / CAPTURE ACTIVE")
        self.privacy_banner_lbl.setStyleSheet("color: #99F6E4; font-weight: 700;")
        self.privacy_stop_btn = QPushButton("Stop Immediately")
        self.privacy_stop_btn.setObjectName("DangerButton")
        self.privacy_stop_btn.clicked.connect(self._stop_active_capture)
        pb_layout.addWidget(self.privacy_banner_lbl, 1)
        pb_layout.addWidget(self.privacy_stop_btn)
        ws_layout.addWidget(self.privacy_banner)
        ws_layout.addWidget(self.stack, 1)

        # Keyboard shortcuts for fast workstation control
        for i in range(min(9, len(self._pages))):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda idx=i: self.switch_page(idx))
        QShortcut(QKeySequence("Ctrl+K"), self, activated=lambda: self.switch_page(self._chat_page_idx))
        QShortcut(QKeySequence("Ctrl+M"), self, activated=lambda: self.set_voice_listening(self.voice_service.mic.muted))
        QShortcut(QKeySequence("Ctrl+H"), self, activated=self.hide_to_background)

        outer.addWidget(rail)
        outer.addWidget(workspace_col, 1)

        self._root_stack.addWidget(cockpit_container)
        self._root_stack.addWidget(self.welcome_widget)
        self._root_stack.addWidget(self.onboarding_widget)
        self._root_stack.setCurrentWidget(cockpit_container)

        # Cross-screen signals
        self.dashboard_screen.open_chat_requested.connect(lambda: self.switch_page(self._chat_page_idx))
        self.dashboard_screen.new_chat_requested.connect(self._start_new_and_open_chat)
        self.dashboard_screen.quick_command_requested.connect(self._send_terminal_to_chat)
        self.dashboard_screen.open_section_requested.connect(self._jump_to_named_section)
        self.chat_screen.processing_changed.connect(self.dashboard_screen.set_thinking)
        self.chat_screen.conversations_changed.connect(self.history_screen.refresh)
        self.chat_screen.conversations_changed.connect(self.dashboard_screen.refresh_metrics)
        self.history_screen.open_conversation_requested.connect(self._open_conv_in_chat)
        self.history_screen.history_mutated.connect(self.chat_screen.refresh_sidebar)
        self.history_screen.history_mutated.connect(self.dashboard_screen.refresh_metrics)

        self.switch_page(0)
        self._force_exit = False
        self._restart_requested = False
        self._background_mode = False
        self._startup_greeting_spoken = False
        self._voice_bridge.greeting_notice.connect(self.welcome_widget.set_audio_notice)
        self.tray_manager = ApexTrayManager(self)
        self._voice_bridge.state_changed.connect(self.tray_manager.set_status_from_voice)
        self.chat_screen.mode_combo.currentIndexChanged.connect(lambda _i: self.tray_manager.sync_controls())

    def switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _finish_welcome(self) -> None:
        self._root_stack.setCurrentIndex(0)

    def _finish_onboarding(self) -> None:
        self.settings_screen.refresh_gemini_status()
        self.dashboard_screen.refresh_metrics()
        self.remote_screen.refresh()
        self._root_stack.setCurrentIndex(0)
        self._trigger_startup_greeting_once()

    def toggle_theme_mode(self) -> None:
        self._theme_mode = "light" if self._theme_mode == "dark" else "dark"
        self.service.db.set_state("cockpit_theme_mode", self._theme_mode)
        self.setStyleSheet(build_cockpit_qss(self._theme_mode))
        self.theme_toggle_btn.setText(
            "Theme: Light (Ceramic)" if self._theme_mode == "light" else "Theme: Dark (Obsidian)"
        )

    def _on_remote_pending_pair(self, req_info: object) -> None:
        if isinstance(req_info, dict):
            if self.remote_server is not None:
                self.remote_server.desktop_notify.notify_async(
                    category="pairing",
                    title="APEX Pairing Request",
                    message=f"{req_info.get('device_name', 'Android Phone')} requested pairing approval.",
                    severity="warning",
                    dedup_key=f"pair_req:{req_info.get('request_id', '')}",
                )
            self.remote_screen.show_pending_request(req_info)
            self.switch_page(7)
            self.show_cockpit()

    def _on_remote_device_paired(self, device_info: object) -> None:
        if isinstance(device_info, dict):
            if self.remote_server is not None:
                self.remote_server.desktop_notify.notify_async(
                    category="pairing",
                    title="APEX Pairing Approved",
                    message=f"{device_info.get('device_name', 'Android Phone')} is now paired.",
                    severity="info",
                    dedup_key=f"pair_ok:{device_info.get('device_id', '')}",
                )
            self.onboarding_widget.on_phone_paired(device_info)
        self.remote_screen.refresh()

    def _trigger_startup_greeting_once(self) -> None:
        """Compute local-time greeting and speak it once per application launch if audio output is enabled."""
        if self._startup_greeting_spoken:
            return
        self._startup_greeting_spoken = True

        saved_name = (self.service.db.get_state("user_display_name") or "").strip()
        _short, spoken_text = build_startup_greeting_message(saved_name)
        voice_out_pref = self.service.db.get_state("voice_output_enabled")
        voice_enabled = True if voice_out_pref is None else (voice_out_pref == "true")
        quiet_mode = (self.service.db.get_state("quiet_mode") == "true")

        if not self.voice_service.mic.permission_granted:
            self.welcome_widget.set_audio_notice(
                "Microphone permission is off — greeting displayed visually. Enable mic access in Voice Settings for hands-free listening."
            )

        if quiet_mode or not voice_enabled or self.voice_service.tts.volume <= 0.0:
            return

        def _speak_bg() -> None:
            try:
                res = self.voice_service.speak_startup_greeting(
                    spoken_text,
                    quiet_mode=quiet_mode,
                    voice_output_enabled=voice_enabled,
                )
                if not res.get("ok") and res.get("error"):
                    self._voice_bridge.greeting_notice.emit(
                        f"Voice greeting unavailable ({res['error']}). Displayed visually."
                    )
            except Exception as exc:
                self._voice_bridge.greeting_notice.emit(
                    f"Voice greeting unavailable ({exc}). Displayed visually."
                )

        threading.Thread(target=_speak_bg, name="ApexStartupGreeting", daemon=True).start()

    def show_welcome_experience(self) -> None:
        """Display onboarding if incomplete or API key missing, else skip directly to welcome/cockpit."""
        saved_name = self.service.db.get_state("user_display_name") or ""
        self.welcome_widget.set_user_name(saved_name)
        if needs_first_time_onboarding(self.service, self.settings):
            if is_onboarding_completed(self.service) and not self.settings.has_gemini_key():
                self.onboarding_widget.open_api_key_step()
            else:
                self.onboarding_widget.open_name_step()
            self._root_stack.setCurrentWidget(self.onboarding_widget)
            return
        self._root_stack.setCurrentWidget(self.welcome_widget)
        self.welcome_widget.start_sequence()
        self._trigger_startup_greeting_once()

    def _on_capture_indicator(self, active: bool, label: str) -> None:
        self.vision_screen.set_capture_indicator(active, label)
        cam_live = bool(self.remote_server and self.remote_server.camera_stream.is_active)
        self.privacy_banner.setVisible(active or self.service.webcam.is_active or cam_live)
        if active:
            self.privacy_banner_lbl.setText(label or "Screen Vision Capture Active")

    def _on_webcam_indicator(self, active: bool, label: str) -> None:
        cam_live = bool(self.remote_server and self.remote_server.camera_stream.is_active)
        self.privacy_banner.setVisible(active or self.service.screen_vision.is_capturing or cam_live)
        if active:
            self.privacy_banner_lbl.setText(label or "CAMERA ACTIVE")
        if self.remote_server is not None:
            self.remote_server.desktop_notify.notify_async(
                category="camera",
                title="APEX Camera Started" if active else "APEX Camera Stopped",
                message=label or ("Laptop camera streaming active." if active else "Laptop camera stopped and released."),
                severity="warning" if active else "info",
                dedup_key=f"cam:{'on' if active else 'off'}",
                cooldown_sec=1.5,
            )
        self.remote_screen.refresh()

    def _stop_active_capture(self) -> None:
        self.service.screen_vision.stop_capture()
        self.service.webcam.cancel()
        if self.remote_server is not None:
            self.remote_server.camera_stream.stop_stream(reason="Stopped from Cockpit privacy banner")
        self.privacy_banner.setVisible(False)
        self.remote_screen.refresh()

    def _jump_to_named_section(self, name: str) -> None:
        low = name.strip().lower()
        if low == "voice":
            self.switch_page(1)
        elif low == "terminal":
            self.switch_page(5)
            self.system_hub.setCurrentWidget(self.terminal_screen)
        elif low in ("notifications", "diagnostics"):
            self.switch_page(5)
            self.system_hub.setCurrentWidget(self.notifications_screen)
        elif low == "vision":
            self.switch_page(2)
        elif low == "chat":
            self.switch_page(self._chat_page_idx)

    def _start_new_and_open_chat(self) -> None:
        self.chat_screen.start_new_conversation()
        self.switch_page(self._chat_page_idx)

    def _open_conv_in_chat(self, conv_id: int) -> None:
        self.chat_screen.load_conversation(conv_id)
        self.switch_page(self._chat_page_idx)

    def _send_terminal_to_chat(self, prompt: str) -> None:
        self.switch_page(self._chat_page_idx)
        self.chat_screen.prompt_input.setText(prompt)
        self.chat_screen.send_current_prompt()

    def _on_voice_turn_ui(self, conv_id: int) -> None:
        self.chat_screen.load_conversation(conv_id)
        self.history_screen.refresh()
        self.dashboard_screen.refresh_metrics()
        self.voice_screen.refresh_diagnostics()

    def show_cockpit(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def hide_to_background(self) -> None:
        self.hide()

    def is_background_listening_enabled(self) -> bool:
        val = self.service.db.get_state("background_listening_enabled")
        if val is None:
            return self.service.db.get_state("mic_permission_granted") == "true"
        return val == "true"

    def set_background_listening_enabled(self, enabled: bool) -> None:
        self.service.db.set_state("background_listening_enabled", "true" if enabled else "false")
        from services.autostart import disable_autostart, enable_autostart

        if enabled:
            enable_autostart(start_now=False)
            self.set_voice_listening(True)
        else:
            disable_autostart(stop_now=False)
            self.set_voice_listening(False)
        self.voice_screen.sync_from_service()
        self.tray_manager.sync_controls()

    def set_voice_listening(self, enabled: bool) -> None:
        if enabled:
            if not self.voice_service.mic.permission_granted:
                self.voice_service.mic.set_permission(True)
                self.service.db.set_state("mic_permission_granted", "true")
            self.voice_service.mic.set_muted(False)
            started = self.voice_service.start_wake_loop()
            if not started:
                self.tray_manager.set_status_from_voice(self.voice_service.state)
        else:
            # Stop the wake loop completely so microphone hardware resources are released immediately
            self.voice_service.stop_wake_loop()
            self.tray_manager.set_status("Offline")
        self.voice_screen.sync_from_service()
        self.tray_manager.sync_controls()

    def restart_voice_service(self) -> None:
        self.voice_service.stop_wake_loop()
        if not self.voice_service.mic.permission_granted:
            self.voice_service.mic.set_permission(True)
            self.service.db.set_state("mic_permission_granted", "true")
        self.voice_service.mic.set_muted(False)
        self.voice_service.start_wake_loop()
        self.voice_screen.sync_from_service()
        self.tray_manager.sync_controls()

    def _on_voice_lifecycle_action(self, action: str) -> None:
        if action == "open_dashboard":
            self.switch_page(0)
            self.show_cockpit()
        elif action == "wake_up":
            self.show_cockpit()
        elif action == "close_window":
            self.hide_to_background()
        elif action == "stop_listening":
            self.voice_screen.sync_from_service()
            self.tray_manager.set_status("Muted")
        elif action == "start_listening":
            self.set_voice_listening(True)
        elif action == "shutdown_confirmed":
            self.tray_manager.quit_cleanly()
        elif action == "restart_confirmed":
            self.request_restart()

    def emit_ipc_command(self, cmd: str) -> None:
        self._voice_bridge.ipc_command.emit(cmd)

    def handle_ipc_command(self, cmd: str) -> None:
        low = cmd.strip().upper()
        if low == "SHOW":
            self.show_cockpit()
        elif low == "HIDE":
            self.hide_to_background()
        elif low == "START_LISTENING":
            self.set_voice_listening(True)
        elif low == "STOP_LISTENING":
            self.set_voice_listening(False)
        elif low == "RESTART_VOICE":
            self.restart_voice_service()
        elif low == "ENABLE_BACKGROUND":
            self.set_background_listening_enabled(True)
        elif low == "DISABLE_BACKGROUND":
            self.set_background_listening_enabled(False)
        elif low == "RESTART":
            self.request_restart()
        elif low == "QUIT":
            self.tray_manager.quit_cleanly()

    def request_restart(self) -> None:
        self._restart_requested = True
        self.tray_manager.quit_cleanly()

    def force_quit(self) -> None:
        self._force_exit = True
        self.close()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        # Closing the cockpit window MUST keep the background service & wake-word listener alive
        if not self._force_exit:
            event.ignore()
            self.hide()
            return
        self.voice_service.stop_wake_loop()
        if self.remote_server is not None:
            self.remote_server.stop()
        if hasattr(self.service, "health_monitor"):
            self.service.health_monitor.stop()
        self.service.notifications.stop()
        self.service.browser.close()
        if self.tray_manager.tray is not None:
            self.tray_manager.tray.hide()
        super().closeEvent(event)
        if self._restart_requested:
            spawn_detached_restart(background=self._background_mode)
            app = QApplication.instance()
            if app is not None:
                app.quit()
