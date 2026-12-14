"""System tray icon, live status indicators, and background menu for APEX."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.config import ASSETS_DIR, LOGO_PATH

# Map internal voice/brain states to required user-visible tray indicators
_STATUS_META = {
    "Online": ("#22C55E", "APEX — Online (Listener Stopped)"),
    "Listening": ("#0D9488", "APEX — Listening for 'APEX'"),
    "Processing": ("#D4A853", "APEX — Processing"),
    "Speaking": ("#2DD4BF", "APEX — Speaking"),
    "Muted": ("#9AA3B5", "APEX — Microphone Muted"),
    "Offline": ("#6B7280", "APEX — Listener Stopped"),
}


class ApexTrayManager:
    """Manages the APEX system tray icon using the official uploaded logo + live status dot."""

    def __init__(self, cockpit_window) -> None:
        self.window = cockpit_window
        self.tray: QSystemTrayIcon | None = None
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self._current_status = "Online"
        self._base_pixmap: QPixmap | None = None

        if not self.available:
            return

        icon_source = ASSETS_DIR / "apex_icon.png"
        if not icon_source.is_file():
            icon_source = LOGO_PATH
        if icon_source.is_file():
            pix = QPixmap(str(icon_source))
            if not pix.isNull():
                self._base_pixmap = pix.scaled(
                    64,
                    64,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )

        self.tray = QSystemTrayIcon(self._build_status_icon("Online"), cockpit_window)
        self.tray.setToolTip(_STATUS_META["Online"][1])

        menu = QMenu()
        self.status_act = QAction("Status: Online", menu)
        self.status_act.setEnabled(False)
        menu.addAction(self.status_act)
        menu.addSeparator()

        open_act = QAction("Open Cockpit", menu)
        open_act.triggered.connect(self.show_cockpit)

        hide_act = QAction("Hide Cockpit", menu)
        hide_act.triggered.connect(self.hide_cockpit)

        self.start_listen_act = QAction("Start Listening", menu)
        self.start_listen_act.triggered.connect(lambda: self.window.set_voice_listening(True))

        self.stop_listen_act = QAction("Stop Listening", menu)
        self.stop_listen_act.triggered.connect(lambda: self.window.set_voice_listening(False))

        self.bg_listen_act = QAction("Enable Background Listening on Login", menu)
        self.bg_listen_act.setCheckable(True)
        self.bg_listen_act.setChecked(self.window.is_background_listening_enabled())
        self.bg_listen_act.triggered.connect(self._toggle_background_listening)

        self.listening_act = self.start_listen_act  # backwards-compatible reference

        # Mode selection (Companion / Operator / Auto)
        mode_group = QActionGroup(menu)
        mode_group.setExclusive(True)
        self.auto_mode_act = QAction("Auto Mode", menu, checkable=True)
        self.companion_mode_act = QAction("Companion Mode", menu, checkable=True)
        self.operator_mode_act = QAction("Operator Mode", menu, checkable=True)
        self.auto_mode_act.setChecked(True)
        for act, mode_val in (
            (self.auto_mode_act, "auto"),
            (self.companion_mode_act, "companion"),
            (self.operator_mode_act, "operator"),
        ):
            mode_group.addAction(act)
            act.triggered.connect(lambda _checked=False, m=mode_val: self._set_mode(m))

        restart_voice_act = QAction("Restart Voice Service", menu)
        restart_voice_act.triggered.connect(self.window.restart_voice_service)

        restart_act = QAction("Restart APEX", menu)
        restart_act.triggered.connect(self.window.request_restart)

        quit_act = QAction("Quit APEX Completely", menu)
        quit_act.triggered.connect(self.quit_cleanly)

        menu.addAction(open_act)
        menu.addAction(hide_act)
        menu.addSeparator()
        menu.addAction(self.start_listen_act)
        menu.addAction(self.stop_listen_act)
        menu.addAction(self.bg_listen_act)
        menu.addAction(restart_voice_act)
        menu.addSeparator()
        menu.addAction(self.companion_mode_act)
        menu.addAction(self.operator_mode_act)
        menu.addAction(self.auto_mode_act)
        menu.addSeparator()
        menu.addAction(restart_act)
        menu.addAction(quit_act)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.show()

    def _build_status_icon(self, status: str) -> QIcon:
        color_hex, _ = _STATUS_META.get(status, _STATUS_META["Online"])
        if self._base_pixmap is None:
            return QIcon(str(LOGO_PATH)) if LOGO_PATH.is_file() else QIcon()

        canvas = QPixmap(self._base_pixmap)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dot_size = 18
        x = canvas.width() - dot_size - 2
        y = canvas.height() - dot_size - 2
        painter.setBrush(QColor(color_hex))
        painter.setPen(QPen(QColor("#090A0D"), 3))
        painter.drawEllipse(x, y, dot_size, dot_size)
        painter.end()
        return QIcon(canvas)

    def _is_listening_active(self) -> bool:
        vs = self.window.voice_service
        return vs.is_running() and not vs.mic.muted and vs.mic.permission_granted

    def sync_controls(self) -> None:
        if not self.tray:
            return
        active = self._is_listening_active()
        self.start_listen_act.setEnabled(not active)
        self.stop_listen_act.setEnabled(active)
        self.bg_listen_act.blockSignals(True)
        self.bg_listen_act.setChecked(self.window.is_background_listening_enabled())
        self.bg_listen_act.blockSignals(False)

        mode_val = self.window.chat_screen.mode_combo.currentData()
        self.companion_mode_act.setChecked(mode_val == "companion")
        self.operator_mode_act.setChecked(mode_val == "operator")
        self.auto_mode_act.setChecked(mode_val not in ("companion", "operator"))

    def set_status_from_voice(self, voice_state: str) -> None:
        if not self.window.voice_service.is_running() or voice_state in {"STOPPED", "SLEEPING"}:
            status = "Offline"
        elif voice_state in {"LISTENING_WAKE", "LISTENING", "ACTIVATED", "ACTIVE_CONVERSATION", "SPEECH_DETECTED"}:
            status = "Listening"
        elif voice_state in {"TRANSCRIBING", "UNDERSTANDING", "PLANNING", "THINKING", "EXECUTING", "EXECUTING_ACTION", "VERIFYING", "PROCESSING"}:
            status = "Processing"
        elif voice_state == "SPEAKING":
            status = "Speaking"
        elif voice_state in {"MUTED", "PAUSED"}:
            status = "Muted"
        elif voice_state in {"AUDIO_UNAVAILABLE", "MIC_DISCONNECTED", "PERMISSION_REQUIRED", "OFFLINE"}:
            status = "Offline"
        else:
            status = "Online"
        self.set_status(status)

    def set_status(self, status: str) -> None:
        if status not in _STATUS_META:
            status = "Online"
        self._current_status = status
        if not self.tray:
            return
        _, tip = _STATUS_META[status]
        self.status_act.setText(f"Status: {status}")
        self.tray.setToolTip(tip)
        self.tray.setIcon(self._build_status_icon(status))
        self.sync_controls()

    def show_notification(self, title: str, message: str, severity: str = "info") -> None:
        if not self.tray:
            return
        icon = (
            QSystemTrayIcon.MessageIcon.Critical
            if severity == "critical"
            else QSystemTrayIcon.MessageIcon.Warning
            if severity == "warning"
            else QSystemTrayIcon.MessageIcon.Information
        )
        self.tray.showMessage(title, message, icon, 4500)

    def show_cockpit(self) -> None:
        self.window.show_cockpit()

    def hide_cockpit(self) -> None:
        self.window.hide_to_background()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.window.isVisible():
                self.hide_cockpit()
            else:
                self.show_cockpit()

    def _toggle_listening(self, checked: bool) -> None:
        self.window.set_voice_listening(checked)

    def _toggle_background_listening(self, checked: bool) -> None:
        self.window.set_background_listening_enabled(checked)

    def _set_mode(self, mode: str) -> None:
        idx = self.window.chat_screen.mode_combo.findData(mode)
        if idx >= 0:
            self.window.chat_screen.mode_combo.setCurrentIndex(idx)
        self.sync_controls()

    def quit_cleanly(self) -> None:
        self.set_status("Offline")
        if self.tray is not None:
            self.tray.hide()
        self.window.force_quit()
        app = QApplication.instance()
        if app is not None:
            app.quit()
