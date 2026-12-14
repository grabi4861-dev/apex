"""QR Pairing, Paired Phone Management & Health Threshold configuration dialogs."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class RemotePairingDialog(QDialog):
    """Displays live TLS QR pairing code and paired Android Remote devices with instant revoke."""

    def __init__(self, remote_server, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.remote_server = remote_server
        self.setWindowTitle("APEX Remote — Android Pairing & Devices")
        self.resize(520, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        self.info_lbl = QLabel("")
        self.info_lbl.setWordWrap(True)
        self.info_lbl.setObjectName("MutedLabel")
        root.addWidget(self.info_lbl)

        self.qr_label = QLabel("Click 'Generate Fresh QR Code' to pair a phone.")
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setMinimumHeight(284)
        self.qr_label.setStyleSheet(
            "background-color: #FFFFFF; border: 2px solid #14B8A6; border-radius: 12px; padding: 12px; color: #0B0D10;"
        )
        root.addWidget(self.qr_label)

        self.exp_lbl = QLabel("")
        self.exp_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.exp_lbl.setStyleSheet("color: #14B8A6; font-weight: 700;")
        root.addWidget(self.exp_lbl)

        self.pending_frame = QFrame()
        self.pending_frame.setObjectName("ElevatedCard")
        self.pending_frame.setVisible(False)
        pf_row = QHBoxLayout(self.pending_frame)
        self.pending_lbl = QLabel("")
        self.pending_lbl.setWordWrap(True)
        self._pending_req_id = ""
        app_btn = QPushButton("Approve")
        app_btn.setObjectName("PrimaryButton")
        app_btn.clicked.connect(self._approve_pending)
        dec_btn = QPushButton("Decline")
        dec_btn.setObjectName("DangerButton")
        dec_btn.clicked.connect(self._decline_pending)
        pf_row.addWidget(self.pending_lbl, 1)
        pf_row.addWidget(app_btn)
        pf_row.addWidget(dec_btn)
        root.addWidget(self.pending_frame)

        qr_btns = QHBoxLayout()
        gen_btn = QPushButton("Generate Fresh QR Code")
        gen_btn.setObjectName("PrimaryButton")
        gen_btn.clicked.connect(self._generate_qr)
        self.cancel_btn = QPushButton("Cancel Session")
        self.cancel_btn.setObjectName("SecondaryButton")
        self.cancel_btn.clicked.connect(self._cancel_session)
        test_btn = QPushButton("Send Test Phone Alert")
        test_btn.setObjectName("SecondaryButton")
        test_btn.clicked.connect(self._send_test_alert)
        qr_btns.addWidget(gen_btn)
        qr_btns.addWidget(self.cancel_btn)
        qr_btns.addWidget(test_btn)
        root.addLayout(qr_btns)

        root.addWidget(QLabel("PAIRED PHONES:"))
        self.devices_list = QListWidget()
        root.addWidget(self.devices_list, 1)

        dev_btns = QHBoxLayout()
        ref_btn = QPushButton("Refresh Devices")
        ref_btn.setObjectName("SecondaryButton")
        ref_btn.clicked.connect(self._refresh_devices)
        revoke_btn = QPushButton("Unpair / Revoke Selected")
        revoke_btn.setObjectName("DangerButton")
        revoke_btn.clicked.connect(self._revoke_selected)
        close_btn = QPushButton("Close")
        close_btn.setObjectName("SecondaryButton")
        close_btn.clicked.connect(self.accept)
        dev_btns.addWidget(ref_btn)
        dev_btns.addWidget(revoke_btn)
        dev_btns.addStretch()
        dev_btns.addWidget(close_btn)
        root.addLayout(dev_btns)

        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._sync_countdown)
        self._timer.start()

        self._generate_qr()
        self._refresh_devices()

    def _generate_qr(self) -> None:
        if self.remote_server is None:
            self.info_lbl.setText("Remote server is not initialized.")
            return
        if not self.remote_server.running:
            try:
                self.remote_server.start()
            except Exception as exc:
                self.info_lbl.setText(f"Pairing server unavailable: {exc}")
                self.qr_label.clear()
                self.qr_label.setText("Server Unavailable\nCheck Diagnostics")
                return
        info = self.remote_server.get_connection_info()
        try:
            meta, png_bytes = self.remote_server.generate_qr_pairing(ttl_seconds=180, require_running=True)
        except Exception as exc:
            self.info_lbl.setText(f"Pairing unavailable: {exc}")
            self.qr_label.clear()
            self.qr_label.setText("Network Unavailable")
            return
        pix = QPixmap()
        pix.loadFromData(png_bytes, "PNG")
        self.qr_label.setPixmap(
            pix.scaled(260, 260, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        )
        pin_short = (info.get("spki_sha256") or info.get("cert_sha256") or "")[:24]
        self.info_lbl.setText(
            f"Laptop: {info['laptop_name']} ({info['laptop_id']})  |  "
            f"LAN: {info['host']}  |  HTTPS: {info['https_port']}  |  WSS: {info['wss_port']}\n"
            f"SPKI Key Pin: {pin_short}..."
        )
        self._short_code = str(meta.get("short_code", ""))
        self.cancel_btn.setEnabled(True)
        self._sync_countdown()

    def _cancel_session(self) -> None:
        if self.remote_server is None:
            return
        self.remote_server.cancel_qr_pairing()
        self.cancel_btn.setEnabled(False)
        self.pending_frame.setVisible(False)
        self._pending_req_id = ""
        self.qr_label.clear()
        self.qr_label.setText("Pairing Session Cancelled")
        self.exp_lbl.setText("Pairing session cancelled.")

    def _approve_pending(self) -> None:
        if self.remote_server and self._pending_req_id:
            self.remote_server.auth.approve_pending_request(self._pending_req_id)
            self._pending_req_id = ""
            self.pending_frame.setVisible(False)
            self._refresh_devices()
            self._sync_countdown()

    def _decline_pending(self) -> None:
        if self.remote_server and self._pending_req_id:
            self.remote_server.auth.decline_pending_request(self._pending_req_id)
            self._pending_req_id = ""
            self.pending_frame.setVisible(False)
            self._sync_countdown()

    def _sync_countdown(self) -> None:
        if self.remote_server is None:
            return
        snap = self.remote_server.auth.get_pairing_state_snapshot()
        state = snap.get("state", "idle")
        pending = snap.get("pending_requests") or []
        active_qr = snap.get("active_session")
        if pending:
            req = pending[0]
            self._pending_req_id = str(req.get("request_id") or "")
            self.pending_lbl.setText(f"Approve {req.get('device_name', 'Android Phone')} ({req.get('client_ip', '')})?")
            self.pending_frame.setVisible(True)
            rem = max(0, int(req.get("expires_in_sec", 0)))
            m, s = divmod(rem, 60)
            self.exp_lbl.setText(f"Awaiting laptop approval · {m:02d}:{s:02d} remaining")
            self.cancel_btn.setEnabled(True)
            return
        self.pending_frame.setVisible(False)
        if active_qr is not None:
            rem = max(0, int(active_qr.get("remaining_seconds", 0)))
            m, s = divmod(rem, 60)
            self.exp_lbl.setText(f"Manual Code: {active_qr.get('short_code', '')}  |  Expires in {m:02d}:{s:02d}")
            self.cancel_btn.setEnabled(True)
            return
        self.cancel_btn.setEnabled(False)
        if state == "expired":
            self.qr_label.clear()
            self.qr_label.setText("QR Expired\nClick Generate Fresh QR Code")
            self.exp_lbl.setText("Pairing session expired — generate a fresh QR code.")
        elif state == "cancelled":
            self.qr_label.clear()
            self.qr_label.setText("Pairing Session Cancelled")
            self.exp_lbl.setText("Pairing session cancelled.")
        elif state == "approved":
            self.qr_label.clear()
            self.qr_label.setText("Connected")
            self.exp_lbl.setText("Connected — device approved and paired.")
            self._refresh_devices()

    def _refresh_devices(self) -> None:
        self.devices_list.clear()
        if self.remote_server is None:
            return
        devices = self.remote_server.auth.list_devices()
        for dev in devices:
            item = QListWidgetItem(
                f"{dev.device_name} ({dev.device_model or 'Android'}) — Last seen: {dev.last_seen_at} | Expires: {dev.session_expires_at}"
            )
            item.setData(Qt.ItemDataRole.UserRole, dev.device_id)
            self.devices_list.addItem(item)
        if not devices:
            self.devices_list.addItem("No paired phones currently active.")

    def _revoke_selected(self) -> None:
        if self.remote_server is None:
            return
        item = self.devices_list.currentItem()
        if item is None:
            return
        did = item.data(Qt.ItemDataRole.UserRole)
        if not did:
            return
        if self.remote_server.revoke_device(str(did)):
            QMessageBox.information(self, "Phone Unpaired", "Device access revoked immediately.")
            self._refresh_devices()

    def _send_test_alert(self) -> None:
        if self.remote_server is None:
            return
        alert = self.remote_server.health_monitor.create_test_alert(
            "Diagnostic health notification from APEX laptop."
        )
        self.remote_server.broadcast_health_alert(alert)
        QMessageBox.information(
            self,
            "Test Alert Queued",
            f"Alert '{alert.title}' dispatched to connected phones (and queued for offline phones).",
        )


class HealthThresholdsDialog(QDialog):
    """Configure battery, thermal, storage, RAM, and break reminder thresholds."""

    def __init__(self, health_monitor, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.health_monitor = health_monitor
        self.setWindowTitle("Laptop Health Notification Thresholds")
        self.resize(420, 400)

        prefs = self.health_monitor.get_preferences()
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.enabled_cb = QCheckBox("Enable phone health notifications")
        self.enabled_cb.setChecked(prefs.notifications_enabled)

        self.bat_spin = QSpinBox()
        self.bat_spin.setRange(5, 60)
        self.bat_spin.setValue(prefs.battery_low_percent)
        self.bat_spin.setSuffix(" %")

        self.temp_spin = QDoubleSpinBox()
        self.temp_spin.setRange(55.0, 105.0)
        self.temp_spin.setValue(prefs.temp_warning_c)
        self.temp_spin.setSuffix(" °C")

        self.storage_spin = QDoubleSpinBox()
        self.storage_spin.setRange(1.0, 100.0)
        self.storage_spin.setValue(prefs.storage_low_gb)
        self.storage_spin.setSuffix(" GB free")

        self.mem_spin = QDoubleSpinBox()
        self.mem_spin.setRange(60.0, 99.0)
        self.mem_spin.setValue(prefs.memory_high_percent)
        self.mem_spin.setSuffix(" %")

        self.rest_cb = QCheckBox("Enable break reminders")
        self.rest_cb.setChecked(prefs.rest_reminder_enabled)

        self.rest_spin = QSpinBox()
        self.rest_spin.setRange(15, 240)
        self.rest_spin.setValue(prefs.rest_interval_minutes)
        self.rest_spin.setSuffix(" min")

        form.addRow(self.enabled_cb)
        form.addRow("Low Battery Alert:", self.bat_spin)
        form.addRow("High Temp Alert:", self.temp_spin)
        form.addRow("Low Storage Alert:", self.storage_spin)
        form.addRow("High RAM Alert:", self.mem_spin)
        form.addRow(self.rest_cb)
        form.addRow("Break Interval:", self.rest_spin)
        layout.addLayout(form)

        btns = QHBoxLayout()
        save_btn = QPushButton("Save Thresholds")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._save)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("SecondaryButton")
        cancel_btn.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(save_btn)
        btns.addWidget(cancel_btn)
        layout.addLayout(btns)

    def _save(self) -> None:
        self.health_monitor.update_preferences({
            "notifications_enabled": self.enabled_cb.isChecked(),
            "battery_low_percent": self.bat_spin.value(),
            "temp_warning_c": self.temp_spin.value(),
            "storage_low_gb": self.storage_spin.value(),
            "memory_high_percent": self.mem_spin.value(),
            "rest_reminder_enabled": self.rest_cb.isChecked(),
            "rest_interval_minutes": self.rest_spin.value(),
        })
        self.accept()
