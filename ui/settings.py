"""Settings & Security/Memory overview screen for Phase 1."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.config import DB_PATH, ApexSettings
from app.lifecycle import EnvironmentReport
from app.updater import check_for_updates
from core.conversation import ConversationService
from services.autostart import (
    disable_autostart,
    enable_autostart,
    get_autostart_status,
    restart_service,
    start_service,
    stop_service,
)
from services.launcher import create_desktop_shortcut, get_launcher_status, install_desktop_launcher
from ui.remote_dialog import HealthThresholdsDialog, RemotePairingDialog


class SettingsScreen(QWidget):
    """Displays verified system config, Gemini status (never exposing key), and safety controls."""

    def __init__(
        self,
        settings: ApexSettings,
        env_report: EnvironmentReport,
        service: ConversationService,
        remote_server=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.env_report = env_report
        self.service = service
        self.remote_server = remote_server
        self._key_worker = None
        self._update_worker = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # AI & Environment Card
        env_card = QFrame()
        env_card.setObjectName("Card")
        env_layout = QVBoxLayout(env_card)
        env_layout.setContentsMargins(18, 16, 18, 16)
        env_layout.setSpacing(6)

        heading = QLabel("GENERAL, VERSION & PLATFORM SETTINGS")
        heading.setObjectName("SectionHeading")
        env_layout.addWidget(heading)

        key_status = "Configured (Secured in OS credential storage — never displayed)" if settings.has_gemini_key() else "Not Configured"
        rows = [
            f"APEX Version: v{env_report.app_version} ({env_report.apex_env} profile)",
            f"Operating System: {env_report.distro} ({env_report.os_name} {env_report.os_release} · {env_report.arch})",
            f"Python Runtime: {env_report.python_version}  |  Display Session: {env_report.display_session}",
            f"AI Provider: {service.provider.name} ({service.provider.model_name})",
            f"Gemini API Key: {key_status}",
            f"Official Logo Asset: {'Loaded' if env_report.logo_present else 'Missing'}",
            f"SQLite Storage: {DB_PATH}  |  Cleanup TZ: {settings.timezone}",
        ]
        for row in rows:
            lbl = QLabel(row)
            lbl.setStyleSheet("color: #C4C9D4;")
            env_layout.addWidget(lbl)

        upd_row = QHBoxLayout()
        self.update_status_lbl = QLabel(f"Installed Version: v{env_report.app_version}")
        self.update_status_lbl.setStyleSheet("color: #9AA3B5;")
        self.check_update_btn = QPushButton("Check for Updates")
        self.check_update_btn.setObjectName("SecondaryButton")
        self.check_update_btn.clicked.connect(self._check_for_updates)
        upd_row.addWidget(self.update_status_lbl, 1)
        upd_row.addWidget(self.check_update_btn)
        env_layout.addLayout(upd_row)
        root.addWidget(env_card)

        # Gemini API Key Management Card (Verify -> Replace / Remove in OS Credential Storage)
        key_card = QFrame()
        key_card.setObjectName("Card")
        k_layout = QVBoxLayout(key_card)
        k_layout.setContentsMargins(18, 16, 18, 16)
        k_layout.setSpacing(8)

        k_hdr = QLabel("GEMINI API KEY & OS CREDENTIAL STORAGE")
        k_hdr.setObjectName("SectionHeading")
        k_layout.addWidget(k_hdr)

        self.gemini_status_lbl = QLabel("")
        self.gemini_status_lbl.setWordWrap(True)
        k_layout.addWidget(self.gemini_status_lbl)

        k_input_row = QHBoxLayout()
        self.new_key_input = QLineEdit()
        self.new_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.new_key_input.setPlaceholderText("Enter new Google Gemini API key to connect/replace...")
        self.toggle_key_vis_btn = QPushButton("Show")
        self.toggle_key_vis_btn.setObjectName("SecondaryButton")
        self.toggle_key_vis_btn.setCheckable(True)
        self.toggle_key_vis_btn.toggled.connect(self._toggle_key_echo)
        k_input_row.addWidget(self.new_key_input, 1)
        k_input_row.addWidget(self.toggle_key_vis_btn)
        k_layout.addLayout(k_input_row)

        k_btn_row = QHBoxLayout()
        self.update_key_btn = QPushButton("Verify & Save Key")
        self.update_key_btn.setObjectName("PrimaryButton")
        self.update_key_btn.clicked.connect(self.save_updated_gemini_key)
        self.remove_key_btn = QPushButton("Remove Key")
        self.remove_key_btn.setObjectName("DangerButton")
        self.remove_key_btn.clicked.connect(self.remove_saved_gemini_key)
        k_btn_row.addWidget(self.update_key_btn)
        k_btn_row.addWidget(self.remove_key_btn)
        k_btn_row.addStretch()
        k_layout.addLayout(k_btn_row)

        root.addWidget(key_card)

        # Memory & Privacy Controls
        mem_card = QFrame()
        mem_card.setObjectName("Card")
        mem_layout = QVBoxLayout(mem_card)
        mem_layout.setContentsMargins(18, 16, 18, 16)
        mem_layout.setSpacing(10)

        mem_heading = QLabel("DAILY CLEANUP & SECURITY CONTROLS")
        mem_heading.setObjectName("SectionHeading")
        mem_layout.addWidget(mem_heading)

        saved_cleanup = self.service.db.get_state("auto_cleanup_enabled")
        cleanup_on = (
            saved_cleanup == "true"
            if saved_cleanup is not None
            else settings.auto_cleanup_enabled
        )
        self.cleanup_cb = QCheckBox(
            f"Enable automatic daily conversation deletion at 12:00 AM {settings.timezone} (preserves personal memory)"
        )
        self.cleanup_cb.setChecked(cleanup_on)
        self.cleanup_cb.toggled.connect(self._on_cleanup_toggled)
        mem_layout.addWidget(self.cleanup_cb)

        btn_row = QHBoxLayout()
        self.estop_btn = QPushButton("EMERGENCY STOP: OFF")
        self.estop_btn.setObjectName("DangerButton")
        self.estop_btn.setCheckable(True)
        self.estop_btn.toggled.connect(self._on_estop_toggled)
        btn_row.addWidget(self.estop_btn)
        btn_row.addStretch()
        mem_layout.addLayout(btn_row)

        root.addWidget(mem_card)

        # Autostart & Background Service Card
        auto_card = QFrame()
        auto_card.setObjectName("Card")
        a_layout = QVBoxLayout(auto_card)
        a_layout.setContentsMargins(18, 16, 18, 16)
        a_layout.setSpacing(10)

        os_fam = self.service.platform_adapter.capabilities.os_family
        hdr_text = (
            "LINUX AUTOSTART & BACKGROUND SERVICE (SYSTEMD USER)"
            if os_fam == "linux"
            else f"{os_fam.upper()} LOGIN STARTUP & BACKGROUND SERVICE"
        )
        a_hdr = QLabel(hdr_text)
        a_hdr.setObjectName("SectionHeading")
        a_layout.addWidget(a_hdr)

        self.autostart_lbl = QLabel("")
        self.autostart_lbl.setStyleSheet("color: #A8B0C0;")
        a_layout.addWidget(self.autostart_lbl)

        self.start_min_cb = QCheckBox("Keep Cockpit hidden in system tray on background startup")
        saved_min = self.service.db.get_state("start_minimized_to_tray")
        self.start_min_cb.setChecked(True if saved_min is None else saved_min == "true")
        self.start_min_cb.toggled.connect(
            lambda c: self.service.db.set_state("start_minimized_to_tray", "true" if c else "false")
        )
        a_layout.addWidget(self.start_min_cb)

        a_btns = QHBoxLayout()
        en_btn = QPushButton("Enable Autostart")
        en_btn.setObjectName("PrimaryButton")
        en_btn.clicked.connect(self._enable_autostart)
        dis_btn = QPushButton("Disable Autostart")
        dis_btn.setObjectName("SecondaryButton")
        dis_btn.clicked.connect(self._disable_autostart)
        start_btn = QPushButton("Start Service")
        start_btn.setObjectName("SecondaryButton")
        start_btn.clicked.connect(self._start_service)
        stop_btn = QPushButton("Stop Service")
        stop_btn.setObjectName("DangerButton")
        stop_btn.clicked.connect(self._stop_service)
        restart_btn = QPushButton("Restart Service")
        restart_btn.setObjectName("SecondaryButton")
        restart_btn.clicked.connect(self._restart_service)
        status_btn = QPushButton("Refresh Status")
        status_btn.setObjectName("SecondaryButton")
        status_btn.clicked.connect(self._refresh_autostart_status)
        for b in (en_btn, dis_btn, start_btn, stop_btn, restart_btn, status_btn):
            a_btns.addWidget(b)
        a_btns.addStretch()
        a_layout.addLayout(a_btns)

        root.addWidget(auto_card)

        # Desktop Launcher & Shortcut Card
        desk_card = QFrame()
        desk_card.setObjectName("Card")
        d_layout = QVBoxLayout(desk_card)
        d_layout.setContentsMargins(18, 16, 18, 16)
        d_layout.setSpacing(10)

        d_hdr = QLabel(
            "LINUX DESKTOP LAUNCHER & DOCK INTEGRATION"
            if os_fam == "linux"
            else f"{os_fam.upper()} DESKTOP INTEGRATION"
        )
        d_hdr.setObjectName("SectionHeading")
        d_layout.addWidget(d_hdr)

        self.launcher_lbl = QLabel("")
        self.launcher_lbl.setStyleSheet("color: #A8B0C0;")
        self.launcher_lbl.setWordWrap(True)
        d_layout.addWidget(self.launcher_lbl)

        d_btns = QHBoxLayout()
        inst_btn = QPushButton("Install / Repair App Launcher")
        inst_btn.setObjectName("PrimaryButton")
        inst_btn.clicked.connect(self._install_launcher)
        short_btn = QPushButton("Create Desktop Shortcut")
        short_btn.setObjectName("SecondaryButton")
        short_btn.clicked.connect(self._create_shortcut)
        if os_fam != "linux":
            inst_btn.setVisible(False)
            short_btn.setVisible(False)
        d_btns.addWidget(inst_btn)
        d_btns.addWidget(short_btn)
        d_btns.addStretch()
        d_layout.addLayout(d_btns)

        root.addWidget(desk_card)

        # Android Remote & Health Notifications Card
        rem_card = QFrame()
        rem_card.setObjectName("Card")
        r_layout = QVBoxLayout(rem_card)
        r_layout.setContentsMargins(18, 16, 18, 16)
        r_layout.setSpacing(8)

        r_hdr = QLabel("APEX ANDROID VOICE REMOTE & HEALTH NOTIFICATIONS")
        r_hdr.setObjectName("SectionHeading")
        r_layout.addWidget(r_hdr)

        self.remote_lbl = QLabel("")
        self.remote_lbl.setStyleSheet("color: #A8B0C0;")
        self.remote_lbl.setWordWrap(True)
        r_layout.addWidget(self.remote_lbl)

        r_btns = QHBoxLayout()
        pair_btn = QPushButton("Pair Phone (QR Code)")
        pair_btn.setObjectName("PrimaryButton")
        pair_btn.clicked.connect(self._open_pairing_dialog)
        thresh_btn = QPushButton("Health Thresholds")
        thresh_btn.setObjectName("SecondaryButton")
        thresh_btn.clicked.connect(self._open_thresholds_dialog)
        test_notif_btn = QPushButton("Send Test Phone Alert")
        test_notif_btn.setObjectName("SecondaryButton")
        test_notif_btn.clicked.connect(self._send_test_phone_alert)
        r_btns.addWidget(pair_btn)
        r_btns.addWidget(thresh_btn)
        r_btns.addWidget(test_notif_btn)
        r_btns.addStretch()
        r_layout.addLayout(r_btns)

        root.addWidget(rem_card)
        root.addStretch()
        self._refresh_autostart_status()
        self._refresh_launcher_status()
        self.refresh_remote_status()
        self.refresh_gemini_status()

    def _refresh_autostart_status(self) -> None:
        if self.service.platform_adapter.capabilities.os_family != "linux":
            self.autostart_lbl.setText(
                f"Startup adapter: {self.service.platform_adapter.capabilities.display_name} native login startup."
            )
            return
        st = get_autostart_status()
        self.autostart_lbl.setText(
            f"Service: {st['service_name']}  |  Installed: {st['installed']}  |  "
            f"Enabled: {st['enabled']}  |  Active: {st['active']} ({st['substate']})  |  PID: {st['main_pid'] or '-'}"
        )

    def _refresh_launcher_status(self) -> None:
        if self.service.platform_adapter.capabilities.os_family != "linux":
            self.launcher_lbl.setText("Desktop shortcut integration is managed by the native OS installer on this platform.")
            return
        lst = get_launcher_status()
        self.launcher_lbl.setText(
            f"App Launcher: {'Installed' if lst['launcher_installed'] else 'Missing'} ({lst['launcher_path']})  |  "
            f"Logo Icon: {'Installed' if lst['icon_installed'] else 'Missing'}  |  "
            f"Desktop Shortcut: {'Present' if lst['shortcut_present'] else 'Not Created'}"
        )

    def _enable_autostart(self) -> None:
        if self.service.platform_adapter.capabilities.os_family != "linux":
            res = self.service.platform_adapter.configure_startup(True)
            self._refresh_autostart_status()
            if not res.get("ok"):
                QMessageBox.warning(self, "Startup Notice", str(res))
            return
        res = enable_autostart()
        self._refresh_autostart_status()
        if not res.get("ok"):
            QMessageBox.warning(self, "Autostart Notice", str(res.get("stderr") or res.get("note") or res))

    def _disable_autostart(self) -> None:
        if self.service.platform_adapter.capabilities.os_family != "linux":
            self.service.platform_adapter.configure_startup(False)
            self._refresh_autostart_status()
            return
        disable_autostart()
        self._refresh_autostart_status()

    def _check_for_updates(self) -> None:
        self.check_update_btn.setEnabled(False)
        self.update_status_lbl.setStyleSheet("color: #F59E0B;")
        self.update_status_lbl.setText("Checking release manifest...")

        class _UpdateWorker(QThread):
            done = Signal(object)

            def __init__(self, url: str, cur_ver: str) -> None:
                super().__init__()
                self._url = url
                self._cur_ver = cur_ver

            def run(self) -> None:
                self.done.emit(check_for_updates(self._url, current_version=self._cur_ver))

        self._update_worker = _UpdateWorker(self.settings.update_manifest_url, self.env_report.app_version)
        self._update_worker.done.connect(self._on_update_checked)
        self._update_worker.start()

    def _on_update_checked(self, res: object) -> None:
        self.check_update_btn.setEnabled(True)
        if not hasattr(res, "ok"):
            return
        if not res.ok:
            self.update_status_lbl.setStyleSheet("color: #FF5C66;")
            self.update_status_lbl.setText(res.error or "Update check failed.")
            return
        if res.update_available:
            self.update_status_lbl.setStyleSheet("color: #38D996;")
            self.update_status_lbl.setText(
                f"Update available: v{res.latest_version} ({res.release_date}) — {res.download_url}"
            )
        else:
            self.update_status_lbl.setStyleSheet("color: #38D996;")
            self.update_status_lbl.setText(f"Up to date (v{res.current_version} · latest v{res.latest_version}).")

    def _start_service(self) -> None:
        res = start_service()
        self._refresh_autostart_status()
        if not res.get("ok"):
            QMessageBox.warning(self, "Service Notice", str(res.get("stderr") or res.get("error") or res))

    def _stop_service(self) -> None:
        res = stop_service()
        self._refresh_autostart_status()
        if not res.get("ok"):
            QMessageBox.warning(self, "Service Notice", str(res.get("stderr") or res.get("error") or res))

    def _restart_service(self) -> None:
        res = restart_service()
        self._refresh_autostart_status()
        if not res.get("ok"):
            QMessageBox.warning(self, "Service Notice", str(res.get("stderr") or res.get("error") or res))

    def _install_launcher(self) -> None:
        res = install_desktop_launcher()
        self._refresh_launcher_status()
        if res.get("ok"):
            QMessageBox.information(
                self,
                "Launcher Installed",
                "APEX desktop launcher installed. Search 'APEX' in the Ubuntu Applications menu and pin it to your dock.",
            )
        else:
            QMessageBox.warning(self, "Launcher Error", str(res.get("validation_message") or res))

    def _create_shortcut(self) -> None:
        res = create_desktop_shortcut()
        self._refresh_launcher_status()
        if res.get("ok"):
            QMessageBox.information(self, "Shortcut Created", f"Created desktop shortcut: {res['shortcut_path']}")
        else:
            QMessageBox.warning(self, "Shortcut Notice", str(res.get("error") or res))

    def _on_cleanup_toggled(self, checked: bool) -> None:
        self.service.db.set_state("auto_cleanup_enabled", "true" if checked else "false")

    def _on_estop_toggled(self, checked: bool) -> None:
        self.service.tool_router.emergency_stopped = checked
        self.estop_btn.setText("EMERGENCY STOP: ACTIVE" if checked else "EMERGENCY STOP: OFF")
        if checked:
            QMessageBox.warning(
                self,
                "Emergency Stop Active",
                "All APEX tool executions have been halted until Emergency Stop is turned off.",
            )

    def set_remote_server(self, remote_server) -> None:
        self.remote_server = remote_server
        self.refresh_remote_status()

    def refresh_remote_status(self) -> None:
        if self.remote_server is None:
            self.remote_lbl.setText("Phone Remote Service: Standby (starts automatically with APEX background/cockpit).")
            return
        info = self.remote_server.get_connection_info()
        state = "ONLINE (TLS)" if info.get("running") else "STOPPED"
        self.remote_lbl.setText(
            f"Remote Server: {state}  |  LAN: {info['host']}:{info['https_port']} (WSS {info['wss_port']})  |  "
            f"Paired Phones: {info['paired_count']}  |  Connected Now: {info['connected_count']}"
        )

    def _open_pairing_dialog(self) -> None:
        if self.remote_server is None:
            QMessageBox.information(self, "Remote Service", "Remote server is not active in this session.")
            return
        dlg = RemotePairingDialog(self.remote_server, parent=self)
        dlg.exec()
        self.refresh_remote_status()

    def _open_thresholds_dialog(self) -> None:
        dlg = HealthThresholdsDialog(self.service.health_monitor, parent=self)
        dlg.exec()

    def _send_test_phone_alert(self) -> None:
        alert = self.service.health_monitor.create_test_alert(
            "Test health notification from APEX Laptop Cockpit."
        )
        if self.remote_server is not None:
            self.remote_server.broadcast_health_alert(alert)
        QMessageBox.information(self, "Alert Sent", f"Health alert queued/dispatched: {alert.title}")

    def _toggle_key_echo(self, checked: bool) -> None:
        self.new_key_input.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.toggle_key_vis_btn.setText("Hide" if checked else "Show")

    def refresh_gemini_status(self) -> None:
        backend = self.service.credential_store.describe_backend().backend_name
        if self.settings.has_gemini_key():
            self.gemini_status_lbl.setStyleSheet("color: #38D996;")
            self.gemini_status_lbl.setText(
                f"Status: Gemini Connected Successfully · Key secured via {backend} (never displayed)."
            )
            self.remove_key_btn.setEnabled(True)
        else:
            self.gemini_status_lbl.setStyleSheet("color: #F59E0B;")
            self.gemini_status_lbl.setText(
                f"Status: Not Configured · Enter your personal key from https://aistudio.google.com/apikey ({backend})."
            )
            self.remove_key_btn.setEnabled(False)

    def save_updated_gemini_key(self) -> None:
        candidate = self.new_key_input.text().strip()
        if not candidate:
            self.gemini_status_lbl.setStyleSheet("color: #FF5C66;")
            self.gemini_status_lbl.setText("Invalid API Key: please enter a non-empty Gemini API key.")
            return

        self.update_key_btn.setEnabled(False)
        self.gemini_status_lbl.setStyleSheet("color: #F59E0B;")
        self.gemini_status_lbl.setText("Connecting to Gemini... Validating API key...")

        class _VerifyWorker(QThread):
            done = Signal(object)

            def __init__(self, svc, raw_key: str) -> None:
                super().__init__()
                self._svc = svc
                self._raw_key = raw_key

            def run(self) -> None:
                self.done.emit(self._svc.verify_and_save_gemini_key(self._raw_key, persist=True))

        self._key_worker = _VerifyWorker(self.service, candidate)
        self._key_worker.done.connect(self._on_key_update_finished)
        self._key_worker.start()

    def _on_key_update_finished(self, res_obj: object) -> None:
        res = res_obj if isinstance(res_obj, dict) else {}
        self.update_key_btn.setEnabled(True)
        if not res.get("ok"):
            self.gemini_status_lbl.setStyleSheet("color: #FF5C66;")
            self.gemini_status_lbl.setText(
                f"{res.get('status', 'Connection Failed.')} {res.get('error', '')} Existing key preserved."
            )
            return
        self.new_key_input.clear()
        self.gemini_status_lbl.setStyleSheet("color: #38D996;")
        self.gemini_status_lbl.setText(
            f"Gemini Connected Successfully ({res.get('model_used')}) · Saved in {res.get('storage_backend')}."
        )
        self.remove_key_btn.setEnabled(True)

    def remove_saved_gemini_key(self) -> None:
        self.service.remove_gemini_key()
        self.new_key_input.clear()
        self.refresh_gemini_status()
