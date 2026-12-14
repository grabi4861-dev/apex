"""First-time APEX Onboarding: Welcome + Gemini API Key Activation + Optional Phone QR Pairing."""

from __future__ import annotations

import platform
import socket
import time
from typing import Any, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import LOGO_PATH, ApexSettings
from core.conversation import ConversationService
from ui.widgets import ApexLogoWidget


def save_user_display_name(service: ConversationService, raw_name: str) -> str:
    """Persist user display name locally in app_state and personal_memory (no account needed)."""
    clean = " ".join(raw_name.strip().split())[:48] or "User"
    service.db.set_state("user_display_name", clean)
    service.preferences.upsert_memory(
        key="user_display_name",
        value=clean,
        category="identity",
        approved_by_user=True,
    )
    return clean


def mark_onboarding_completed(service: ConversationService) -> None:
    service.db.set_state("onboarding_completed", "true")


def is_onboarding_completed(service: ConversationService) -> bool:
    return (service.db.get_state("onboarding_completed") or "") == "true"


def needs_first_time_onboarding(service: ConversationService, settings: ApexSettings) -> bool:
    """Return True if first-time setup or Gemini API key activation is required."""
    return (not is_onboarding_completed(service)) or (not settings.has_gemini_key())


class _GeminiActivationWorker(QThread):
    """Runs live Gemini API key validation off the Qt UI thread."""

    status_update = Signal(str)
    finished_result = Signal(object)

    def __init__(self, service: ConversationService, api_key: str) -> None:
        super().__init__()
        self._service = service
        self._api_key = api_key

    def run(self) -> None:
        res = self._service.verify_and_save_gemini_key(
            self._api_key,
            persist=True,
            progress_cb=self.status_update.emit,
        )
        self.finished_result.emit(res)


class FirstTimeOnboardingWidget(QWidget):
    """Premium 3-step onboarding: Welcome/Name -> Gemini API Key Activation -> Activation & QR Pairing."""

    completed = Signal()

    def __init__(
        self,
        settings: ApexSettings,
        service: ConversationService,
        remote_server=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.service = service
        self.remote_server = remote_server
        self._qr_expires_mono: float = 0.0
        self._paired_device_id: str = ""
        self._verify_worker: Optional[_GeminiActivationWorker] = None

        self.setObjectName("OnboardingRoot")
        self.setStyleSheet("QWidget#OnboardingRoot { background-color: #07080B; }")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 24, 32, 24)
        outer.addStretch(1)

        card = QFrame()
        card.setObjectName("Card")
        card.setMaximumWidth(720)
        card.setStyleSheet(
            "QFrame#Card { background-color: #14181F; border: 1px solid #232934; border-radius: 16px; }"
        )
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(34, 28, 34, 26)
        c_layout.setSpacing(12)

        self.pages = QStackedWidget()
        c_layout.addWidget(self.pages)

        # --- Page 0: Welcome + Name Input ---
        step1 = QWidget()
        s1 = QVBoxLayout(step1)
        s1.setSpacing(10)
        s1.setAlignment(Qt.AlignmentFlag.AlignCenter)

        logo1 = ApexLogoWidget(LOGO_PATH, size=86)
        s1.addWidget(logo1, alignment=Qt.AlignmentFlag.AlignCenter)

        h1 = QLabel("APEX")
        h1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h1.setStyleSheet("color: #F2F4F8; font-size: 28px; font-weight: 800; letter-spacing: 6px; margin-top: 4px;")
        s1.addWidget(h1)

        sub1 = QLabel("AUTONOMOUS PERSONAL EXECUTIVE")
        sub1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub1.setStyleSheet("color: #14B8A6; font-size: 11px; font-weight: 700; letter-spacing: 3px;")
        s1.addWidget(sub1)

        quote1 = QLabel('"Connect your intelligence. Activate your assistant."')
        quote1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        quote1.setStyleSheet("color: #C4C9D4; font-size: 13px; font-style: italic; margin-top: 4px;")
        s1.addWidget(quote1)

        ask_lbl = QLabel("WHAT SHOULD APEX CALL YOU?")
        ask_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ask_lbl.setStyleSheet("color: #E2E6EE; font-size: 13px; font-weight: 700; margin-top: 14px;")
        s1.addWidget(ask_lbl)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Enter your name (e.g., Sujith)")
        self.name_input.setMinimumWidth(320)
        self.name_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_input.returnPressed.connect(self._on_name_continue)
        s1.addWidget(self.name_input, alignment=Qt.AlignmentFlag.AlignCenter)

        self.step1_status = QLabel("")
        self.step1_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.step1_status.setStyleSheet("color: #38D996; font-size: 13px; font-weight: 700;")
        s1.addWidget(self.step1_status)

        self.continue_btn = QPushButton("Continue")
        self.continue_btn.setObjectName("PrimaryButton")
        self.continue_btn.setMinimumWidth(190)
        self.continue_btn.clicked.connect(self._on_name_continue)
        s1.addWidget(self.continue_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        # --- Page 1: User Gemini API Key Input & Verification ---
        step_key = QWidget()
        sk = QVBoxLayout(step_key)
        sk.setSpacing(10)

        logo2 = ApexLogoWidget(LOGO_PATH, size=56)
        sk.addWidget(logo2, alignment=Qt.AlignmentFlag.AlignCenter)

        self.key_greeting_lbl = QLabel("CONNECT YOUR INTELLIGENCE")
        self.key_greeting_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.key_greeting_lbl.setStyleSheet("color: #F2F4F8; font-size: 20px; font-weight: 800; letter-spacing: 2px;")
        sk.addWidget(self.key_greeting_lbl)

        key_explain = QLabel(
            "Enter your personal Google Gemini API key to activate cloud reasoning. "
            "No APEX account is created — your key is verified directly with Google Gemini "
            "and saved in your OS credential store."
        )
        key_explain.setAlignment(Qt.AlignmentFlag.AlignCenter)
        key_explain.setWordWrap(True)
        key_explain.setStyleSheet("color: #A8B0C0; font-size: 12px;")
        sk.addWidget(key_explain)

        link_lbl = QLabel(
            'Need a key? <a href="https://aistudio.google.com/apikey" '
            'style="color: #14B8A6; font-weight: 600;">https://aistudio.google.com/apikey</a>'
        )
        link_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        link_lbl.setOpenExternalLinks(True)
        link_lbl.setTextFormat(Qt.TextFormat.RichText)
        sk.addWidget(link_lbl)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.api_key_input = QLineEdit()
        self.api_key_input.setPlaceholderText("Paste your Google Gemini API key (e.g., AIza...)")
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.returnPressed.connect(self.start_gemini_activation)

        self.toggle_key_btn = QPushButton("Show")
        self.toggle_key_btn.setObjectName("SecondaryButton")
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.toggled.connect(self._on_toggle_key_visibility)
        key_row.addWidget(self.api_key_input, 1)
        key_row.addWidget(self.toggle_key_btn)
        sk.addLayout(key_row)

        self.key_status_lbl = QLabel("")
        self.key_status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.key_status_lbl.setStyleSheet("color: #F59E0B; font-size: 13px; font-weight: 700;")
        sk.addWidget(self.key_status_lbl)

        self.key_error_lbl = QLabel("")
        self.key_error_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.key_error_lbl.setWordWrap(True)
        self.key_error_lbl.setStyleSheet("color: #FF5C66; font-size: 12px;")
        sk.addWidget(self.key_error_lbl)

        act_row = QHBoxLayout()
        act_row.addStretch()
        self.activate_btn = QPushButton("Connect & Activate APEX")
        self.activate_btn.setObjectName("PrimaryButton")
        self.activate_btn.setMinimumWidth(220)
        self.activate_btn.clicked.connect(self.start_gemini_activation)
        self.retry_btn = QPushButton("Retry")
        self.retry_btn.setObjectName("SecondaryButton")
        self.retry_btn.setVisible(False)
        self.retry_btn.clicked.connect(self.start_gemini_activation)
        act_row.addWidget(self.activate_btn)
        act_row.addWidget(self.retry_btn)
        act_row.addStretch()
        sk.addLayout(act_row)

        # --- Page 2: Activation Success + Module Readiness + Optional Phone QR Pairing ---
        step2 = QWidget()
        s2 = QVBoxLayout(step2)
        s2.setSpacing(10)

        self.step2_welcome = QLabel("APEX Activated.")
        self.step2_welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.step2_welcome.setStyleSheet("color: #38D996; font-size: 14px; font-weight: 800; letter-spacing: 2px;")
        s2.addWidget(self.step2_welcome)

        h2 = QLabel("SYSTEM ACTIVATED · CONNECT YOUR PHONE")
        h2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h2.setStyleSheet("color: #F2F4F8; font-size: 19px; font-weight: 800; letter-spacing: 1.5px;")
        s2.addWidget(h2)

        self.readiness_lbl = QLabel("")
        self.readiness_lbl.setWordWrap(True)
        self.readiness_lbl.setStyleSheet(
            "background: #14171F; border: 1px solid #242834; border-radius: 8px; padding: 8px; color: #C4C9D4; font-size: 11px;"
        )
        s2.addWidget(self.readiness_lbl)

        sub2 = QLabel("Optional: Scan this QR code using APEX Remote on Android, or launch dashboard now.")
        sub2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub2.setWordWrap(True)
        sub2.setStyleSheet("color: #9AA3B5; font-size: 12px;")
        s2.addWidget(sub2)

        qr_row = QHBoxLayout()
        qr_row.setSpacing(18)

        self.qr_lbl = QLabel("QR Pending")
        self.qr_lbl.setFixedSize(224, 224)
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_lbl.setStyleSheet("background: #FFFFFF; border: 2px solid #14B8A6; border-radius: 10px; color: #0B0D10; padding: 6px;")
        qr_row.addWidget(self.qr_lbl)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(6)
        self.device_lbl = QLabel(f"Laptop: {socket.gethostname()}")
        self.device_lbl.setStyleSheet("color: #E2E6EE; font-weight: 700;")
        self.os_lbl = QLabel(f"OS: {platform.system()} ({platform.release()})")
        self.os_lbl.setObjectName("MutedLabel")
        self.code_lbl = QLabel("Pairing Code: --")
        self.code_lbl.setStyleSheet("color: #2DD4BF; font-family: 'JetBrains Mono', monospace; font-weight: 700;")
        self.countdown_lbl = QLabel("Expires in: --")
        self.countdown_lbl.setStyleSheet("color: #F59E0B; font-family: 'JetBrains Mono', monospace;")
        self.pair_status_lbl = QLabel("Status: Waiting for phone scan...")
        self.pair_status_lbl.setWordWrap(True)
        self.pair_status_lbl.setStyleSheet("color: #C4C9D4; font-weight: 600;")

        meta_col.addWidget(self.device_lbl)
        meta_col.addWidget(self.os_lbl)
        meta_col.addWidget(self.code_lbl)
        meta_col.addWidget(self.countdown_lbl)
        meta_col.addWidget(self.pair_status_lbl)
        meta_col.addStretch()
        qr_row.addLayout(meta_col, 1)
        s2.addLayout(qr_row)

        btn_row = QHBoxLayout()
        self.regen_btn = QPushButton("Regenerate QR")
        self.regen_btn.setObjectName("SecondaryButton")
        self.regen_btn.clicked.connect(self.refresh_qr)
        self.revoke_btn = QPushButton("Revoke Access")
        self.revoke_btn.setObjectName("DangerButton")
        self.revoke_btn.setVisible(False)
        self.revoke_btn.clicked.connect(self._revoke_paired_phone)
        self.cancel_pair_btn = QPushButton("Open APEX Dashboard")
        self.cancel_pair_btn.setObjectName("PrimaryButton")
        self.cancel_pair_btn.clicked.connect(self._finish_onboarding)

        btn_row.addWidget(self.regen_btn)
        btn_row.addWidget(self.revoke_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.cancel_pair_btn)
        s2.addLayout(btn_row)

        self.pages.addWidget(step1)      # index 0
        self.pages.addWidget(step_key)   # index 1
        self.pages.addWidget(step2)      # index 2

        outer.addWidget(card, alignment=Qt.AlignmentFlag.AlignCenter)
        outer.addStretch(1)

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(500)
        self._countdown_timer.timeout.connect(self._tick_countdown)

    def _on_toggle_key_visibility(self, checked: bool) -> None:
        self.api_key_input.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.toggle_key_btn.setText("Hide" if checked else "Show")

    def open_name_step(self) -> None:
        self.pages.setCurrentIndex(0)

    def open_api_key_step(self) -> None:
        name = (self.service.db.get_state("user_display_name") or "").strip()
        if name:
            self.key_greeting_lbl.setText(f"WELCOME, {name.upper()} · CONNECT GEMINI")
        else:
            self.key_greeting_lbl.setText("CONNECT YOUR INTELLIGENCE")
        self.pages.setCurrentIndex(1)

    def _on_name_continue(self) -> None:
        raw = self.name_input.text().strip()
        if not raw:
            self.step1_status.setStyleSheet("color: #FF5C66; font-size: 12px;")
            self.step1_status.setText("Please enter what APEX should call you.")
            return
        name = save_user_display_name(self.service, raw)
        upper = name.upper()
        self.step1_status.setStyleSheet("color: #38D996; font-size: 13px; font-weight: 700;")
        self.step1_status.setText(f"WELCOME, {upper}. CONNECT YOUR INTELLIGENCE NEXT.")
        self.key_greeting_lbl.setText(f"WELCOME, {upper} · CONNECT GEMINI")
        self.step2_welcome.setText(f"APEX Activated — Welcome, {upper}.")
        # Always advance through the Gemini API key activation step unless already saved and caller explicitly jumped
        self.pages.setCurrentIndex(1)

    def start_gemini_activation(self) -> None:
        """Validate non-empty key, connect live to Google Gemini API, store securely, and activate APEX."""
        key = self.api_key_input.text().strip()
        if not key:
            self.key_status_lbl.setStyleSheet("color: #FF5C66; font-size: 13px; font-weight: 700;")
            self.key_status_lbl.setText("Invalid API Key.")
            self.key_error_lbl.setText("Please enter your Google Gemini API key before continuing.")
            return

        if self._verify_worker is not None and self._verify_worker.isRunning():
            return

        self.activate_btn.setEnabled(False)
        self.retry_btn.setVisible(False)
        self.api_key_input.setEnabled(False)
        self.key_error_lbl.setText("")
        self.key_status_lbl.setStyleSheet("color: #F59E0B; font-size: 13px; font-weight: 700;")
        self.key_status_lbl.setText("Connecting to Gemini...")

        self._verify_worker = _GeminiActivationWorker(self.service, key)
        self._verify_worker.status_update.connect(self._on_gemini_status_update)
        self._verify_worker.finished_result.connect(self._on_gemini_finished)
        self._verify_worker.start()

    def _on_gemini_status_update(self, status_text: str) -> None:
        if "Connected" in status_text or "Activated" in status_text:
            self.key_status_lbl.setStyleSheet("color: #38D996; font-size: 13px; font-weight: 700;")
        elif "Invalid" in status_text or "Failed" in status_text:
            self.key_status_lbl.setStyleSheet("color: #FF5C66; font-size: 13px; font-weight: 700;")
        else:
            self.key_status_lbl.setStyleSheet("color: #F59E0B; font-size: 13px; font-weight: 700;")
        self.key_status_lbl.setText(status_text)

    def _on_gemini_finished(self, result_obj: object) -> None:
        res = result_obj if isinstance(result_obj, dict) else {}
        self.activate_btn.setEnabled(True)
        self.api_key_input.setEnabled(True)
        if not res.get("ok"):
            self.retry_btn.setVisible(True)
            self.key_status_lbl.setStyleSheet("color: #FF5C66; font-size: 13px; font-weight: 700;")
            self.key_status_lbl.setText(str(res.get("status") or "Connection Failed."))
            self.key_error_lbl.setText(str(res.get("error") or "Please verify your API key and retry."))
            return

        self.retry_btn.setVisible(False)

        self.api_key_input.clear()
        self.key_status_lbl.setStyleSheet("color: #38D996; font-size: 13px; font-weight: 700;")
        self.key_status_lbl.setText("APEX Activated.")
        self.key_error_lbl.setText("")
        model_used = str(res.get("model_used") or self.settings.gemini_model)
        backend = str(res.get("storage_backend") or "OS Credential Storage")
        saved_name = (self.service.db.get_state("user_display_name") or "User").strip()
        self.step2_welcome.setText(
            f"APEX Activated · Gemini ({model_used}) Saved in {backend} · Welcome, {saved_name}"
        )
        self._populate_readiness(res.get("readiness") or self.service.get_module_readiness())
        self._open_qr_step()

    def _populate_readiness(self, readiness: list[dict[str, Any]]) -> None:
        lines: list[str] = []
        for item in readiness:
            tag = "READY" if item.get("ready") else "NOTICE"
            lines.append(f"[{tag}] {item.get('module')}: {item.get('status')}")
        self.readiness_lbl.setText("\n".join(lines))

    def _open_qr_step(self) -> None:
        if not self.readiness_lbl.text().strip():
            self._populate_readiness(self.service.get_module_readiness())
        self.pages.setCurrentIndex(2)
        self.refresh_qr()
        self._countdown_timer.start()

    def refresh_qr(self) -> None:
        if self.remote_server is None:
            self.qr_lbl.setText("Remote Server\nUnavailable")
            self.pair_status_lbl.setText("Status: Remote pairing server is disabled or offline.")
            self._qr_expires_mono = 0.0
            return
        if hasattr(self.remote_server, "running") and not self.remote_server.running:
            try:
                self.remote_server.start()
            except Exception as exc:
                self.qr_lbl.setText("Server\nUnavailable")
                self.pair_status_lbl.setText(f"Status: Pairing server failed to start ({exc})")
                self._qr_expires_mono = 0.0
                return
        try:
            meta, png_bytes = self.remote_server.generate_qr_pairing(ttl_seconds=180)
        except Exception as exc:
            self.qr_lbl.setText("Network\nUnavailable")
            self.pair_status_lbl.setText(f"Status: {exc}")
            self._qr_expires_mono = 0.0
            return
        pix = QPixmap()
        pix.loadFromData(png_bytes, "PNG")
        self.qr_lbl.setPixmap(pix.scaled(210, 210, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation))
        self.device_lbl.setText(f"Laptop: {meta['payload'].get('laptop_name', socket.gethostname())}")
        self.code_lbl.setText(f"Code: {meta['short_code']}")
        self._qr_expires_mono = time.monotonic() + 180.0
        self.pair_status_lbl.setText("Status: Waiting for APEX Remote scan...")
        self.revoke_btn.setVisible(False)
        self._tick_countdown()

    def _tick_countdown(self) -> None:
        if self._paired_device_id:
            self.countdown_lbl.setText("Paired & Active")
            return
        if self.remote_server is not None and hasattr(self.remote_server, "auth"):
            snap = self.remote_server.auth.get_pairing_state_snapshot()
            active_qr = snap.get("active_session")
            pending = snap.get("pending_requests") or []
            if pending:
                rem = max(0, int(pending[0].get("expires_in_sec", 0)))
                mins, secs = divmod(rem, 60)
                self.countdown_lbl.setText(f"Approval pending: {mins:02d}:{secs:02d}")
                self.pair_status_lbl.setText("Status: Waiting for approval...")
                return
            if active_qr is not None:
                rem = max(0, int(active_qr.get("remaining_seconds", 0)))
                mins, secs = divmod(rem, 60)
                self.countdown_lbl.setText(f"Expires in: {mins:02d}:{secs:02d}")
                return
            if snap.get("state") == "expired":
                self.countdown_lbl.setText("QR Expired — click Regenerate QR")
                self.pair_status_lbl.setText("Status: Pairing QR expired.")
                return
        if self._qr_expires_mono <= 0:
            self.countdown_lbl.setText("Expires in: --")
            return
        rem = int(max(0.0, self._qr_expires_mono - time.monotonic()))
        if rem == 0:
            self.countdown_lbl.setText("QR Expired — click Regenerate QR")
            self.pair_status_lbl.setText("Status: Pairing QR expired.")
        else:
            mins, secs = divmod(rem, 60)
            self.countdown_lbl.setText(f"Expires in: {mins:02d}:{secs:02d}")

    def on_phone_paired(self, device_info: dict[str, Any]) -> None:
        self._paired_device_id = str(device_info.get("device_id") or "")
        dev_name = str(device_info.get("device_name") or "Android Phone")
        self.pair_status_lbl.setStyleSheet("color: #38D996; font-weight: 700;")
        self.pair_status_lbl.setText(f"PHONE CONNECTED\nAPEX REMOTE IS READY\nDevice: {dev_name}")
        self.revoke_btn.setVisible(True)
        self.cancel_pair_btn.setText("Open APEX Dashboard")

    def _revoke_paired_phone(self) -> None:
        if self.remote_server and self._paired_device_id:
            self.remote_server.revoke_device(self._paired_device_id)
        self._paired_device_id = ""
        self.pair_status_lbl.setStyleSheet("color: #FF5C66; font-weight: 600;")
        self.pair_status_lbl.setText("Access revoked. Regenerate QR to pair a phone.")
        self.revoke_btn.setVisible(False)

    def _finish_onboarding(self) -> None:
        self._countdown_timer.stop()
        mark_onboarding_completed(self.service)
        self.completed.emit()
