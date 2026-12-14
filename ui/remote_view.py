"""Connected Devices, QR Pairing with Countdown, Non-Blocking Approval, and Live Camera Sharing Screen."""

from __future__ import annotations

import time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.conversation import ConversationService
from desktop.webcam import list_cameras
from system.wol import get_wol_capabilities


class RemoteDevicesScreen(QWidget):
    """Manages Android QR pairing, live approval requests, paired device revocation, WoL, and live camera sharing."""

    def __init__(self, service: ConversationService, remote_server=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.remote_server = remote_server
        self._qr_expires_mono: float = 0.0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        container = QWidget()
        scroll.setWidget(container)
        root = QVBoxLayout(container)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # 0. Non-blocking Pending Phone Approval Card (visible when an Android phone scans QR)
        self.pending_card = QFrame()
        self.pending_card.setObjectName("ElevatedCard")
        self.pending_card.setVisible(False)
        pc_layout = QHBoxLayout(self.pending_card)
        pc_layout.setContentsMargins(16, 14, 16, 14)
        pc_layout.setSpacing(12)
        self.pending_lbl = QLabel("")
        self.pending_lbl.setWordWrap(True)
        self.pending_lbl.setStyleSheet("font-weight: 700; font-size: 13px;")
        self._pending_req_id = ""
        approve_btn = QPushButton("Approve Device")
        approve_btn.setObjectName("PrimaryButton")
        approve_btn.clicked.connect(self._approve_pending)
        decline_btn = QPushButton("Decline")
        decline_btn.setObjectName("DangerButton")
        decline_btn.clicked.connect(self._decline_pending)
        pc_layout.addWidget(self.pending_lbl, 1)
        pc_layout.addWidget(approve_btn)
        pc_layout.addWidget(decline_btn)
        root.addWidget(self.pending_card)

        # 1. Server & QR Pairing Card
        pair_card = QFrame()
        pair_card.setObjectName("Card")
        p_layout = QHBoxLayout(pair_card)
        p_layout.setContentsMargins(18, 16, 18, 16)
        p_layout.setSpacing(18)

        info_col = QVBoxLayout()
        info_col.setSpacing(8)
        hdr = QLabel("CONNECT ANDROID DEVICE · QR PAIRING & RELAY")
        hdr.setObjectName("SectionHeading")
        self.server_lbl = QLabel("")
        self.server_lbl.setWordWrap(True)
        self.server_lbl.setObjectName("MutedLabel")
        self.code_lbl = QLabel("Click 'Connect Android Device (Generate QR)' to start a pairing session.")
        self.code_lbl.setStyleSheet("color: #14B8A6; font-size: 14px; font-weight: 700;")
        self.countdown_lbl = QLabel("")
        self.countdown_lbl.setStyleSheet("color: #D4A853; font-size: 12px; font-weight: 600;")

        btn_row = QHBoxLayout()
        gen_btn = QPushButton("Connect Android Device (Generate QR)")
        gen_btn.setObjectName("PrimaryButton")
        gen_btn.clicked.connect(self._generate_qr)
        self.cancel_qr_btn = QPushButton("Cancel Session")
        self.cancel_qr_btn.setObjectName("SecondaryButton")
        self.cancel_qr_btn.setEnabled(False)
        self.cancel_qr_btn.clicked.connect(self._cancel_qr)
        test_notif_btn = QPushButton("Send Test Alert")
        test_notif_btn.setObjectName("SecondaryButton")
        test_notif_btn.clicked.connect(self._send_test_notif)
        diag_btn = QPushButton("Run Diagnostics")
        diag_btn.setObjectName("SecondaryButton")
        diag_btn.clicked.connect(self._show_diagnostics)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(gen_btn)
        btn_row.addWidget(self.cancel_qr_btn)
        btn_row.addWidget(test_notif_btn)
        btn_row.addWidget(diag_btn)
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()

        self.diag_lbl = QLabel("")
        self.diag_lbl.setWordWrap(True)
        self.diag_lbl.setObjectName("MutedLabel")
        info_col.addWidget(hdr)
        info_col.addWidget(self.server_lbl)
        info_col.addWidget(self.code_lbl)
        info_col.addWidget(self.countdown_lbl)
        info_col.addWidget(self.diag_lbl)
        info_col.addLayout(btn_row)
        p_layout.addLayout(info_col, 1)

        self.qr_lbl = QLabel("QR Code")
        self.qr_lbl.setFixedSize(256, 256)
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_lbl.setStyleSheet("background: #FFFFFF; border: 2px solid #14B8A6; border-radius: 12px; color: #0B0D10; padding: 6px;")
        p_layout.addWidget(self.qr_lbl)
        root.addWidget(pair_card)

        # 2. Paired Devices & Emergency Revoke
        dev_card = QFrame()
        dev_card.setObjectName("Card")
        d_layout = QVBoxLayout(dev_card)
        d_layout.setContentsMargins(16, 14, 16, 14)
        d_layout.setSpacing(8)
        d_hdr = QHBoxLayout()
        dev_title = QLabel("PAIRED MOBILE DEVICES")
        dev_title.setObjectName("SectionHeading")
        d_hdr.addWidget(dev_title)
        revoke_one_btn = QPushButton("Revoke Selected")
        revoke_one_btn.setObjectName("SecondaryButton")
        revoke_one_btn.clicked.connect(self._revoke_selected)
        revoke_all_btn = QPushButton("Emergency Revoke All")
        revoke_all_btn.setObjectName("DangerButton")
        revoke_all_btn.clicked.connect(self._revoke_all)
        d_hdr.addStretch()
        d_hdr.addWidget(revoke_one_btn)
        d_hdr.addWidget(revoke_all_btn)
        d_layout.addLayout(d_hdr)

        self.devices_list = QListWidget()
        self.devices_list.setMaximumHeight(160)
        d_layout.addWidget(self.devices_list)
        root.addWidget(dev_card)

        # 3. Live Camera Sharing & Wake-on-LAN Status
        hw_card = QFrame()
        hw_card.setObjectName("Card")
        hw_layout = QVBoxLayout(hw_card)
        hw_layout.setContentsMargins(16, 14, 16, 14)
        hw_layout.setSpacing(8)
        hw_hdr_row = QHBoxLayout()
        hw_hdr = QLabel("LIVE CAMERA SHARING & WAKE-ON-LAN")
        hw_hdr.setObjectName("SectionHeading")
        self.stop_cam_btn = QPushButton("Stop Active Camera Stream")
        self.stop_cam_btn.setObjectName("DangerButton")
        self.stop_cam_btn.clicked.connect(self._stop_camera_stream)
        hw_hdr_row.addWidget(hw_hdr)
        hw_hdr_row.addStretch()
        hw_hdr_row.addWidget(self.stop_cam_btn)
        hw_layout.addLayout(hw_hdr_row)

        self.cam_lbl = QLabel("")
        self.cam_lbl.setWordWrap(True)
        self.wol_lbl = QLabel("")
        self.wol_lbl.setWordWrap(True)
        self.wol_lbl.setObjectName("MutedLabel")
        hw_layout.addWidget(self.cam_lbl)
        hw_layout.addWidget(self.wol_lbl)
        root.addWidget(hw_card)
        root.addStretch()

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(500)
        self._countdown_timer.timeout.connect(self._tick_countdown)
        self._countdown_timer.start()

        self.refresh()

    def set_remote_server(self, remote_server) -> None:
        self.remote_server = remote_server
        self.refresh()

    def show_pending_request(self, req: dict) -> None:
        self._pending_req_id = str(req.get("request_id") or "")
        name = req.get("device_name") or "Android Phone"
        model = req.get("device_model") or ""
        ip = req.get("client_ip") or ""
        self.pending_lbl.setText(
            f"Incoming Pairing Request: {name} ({model}) from {ip}. Approve access to this laptop?"
        )
        self.pending_card.setVisible(bool(self._pending_req_id))

    def _approve_pending(self) -> None:
        if self.remote_server and self._pending_req_id:
            self.remote_server.auth.approve_pending_request(self._pending_req_id)
            self._pending_req_id = ""
            self.pending_card.setVisible(False)
            self.refresh()

    def _decline_pending(self) -> None:
        if self.remote_server and self._pending_req_id:
            self.remote_server.auth.decline_pending_request(self._pending_req_id)
            self._pending_req_id = ""
            self.pending_card.setVisible(False)
            self.refresh()

    def _tick_countdown(self) -> None:
        if self.remote_server is None:
            return
        snap = self.remote_server.auth.get_pairing_state_snapshot()
        state = snap.get("state", "idle")
        pending = snap.get("pending_requests") or []
        active_qr = snap.get("active_session")

        if pending:
            req = pending[0]
            if not self.pending_card.isVisible() or self._pending_req_id != req.get("request_id"):
                self.show_pending_request(req)
            rem = max(0, int(req.get("expires_in_sec", 0)))
            mins, secs = divmod(rem, 60)
            self.countdown_lbl.setText(f"Approval required on laptop · {mins:02d}:{secs:02d} remaining")
            self.cancel_qr_btn.setEnabled(True)
            self._qr_expires_mono = 0.0
            return

        if self.pending_card.isVisible():
            self.pending_card.setVisible(False)
            self._pending_req_id = ""

        if active_qr is not None:
            rem = max(0, int(active_qr.get("remaining_seconds", 0)))
            mins, secs = divmod(rem, 60)
            self.countdown_lbl.setText(f"QR expires in {mins:02d}:{secs:02d} (single-use encrypted token)")
            self.cancel_qr_btn.setEnabled(True)
            return

        self._qr_expires_mono = 0.0
        self.cancel_qr_btn.setEnabled(False)
        if state == "expired":
            self.qr_lbl.clear()
            self.qr_lbl.setText("QR Expired\nClick Generate QR")
            self.countdown_lbl.setText("QR expired — click 'Connect Android Device (Generate QR)' for a fresh code.")
        elif state == "cancelled":
            self.qr_lbl.clear()
            self.qr_lbl.setText("Session Cancelled")
            self.countdown_lbl.setText("Pairing session cancelled.")
        elif state == "approved":
            self.qr_lbl.clear()
            self.qr_lbl.setText("Phone Connected")
            self.countdown_lbl.setText("Connected — device approved and authenticated.")
            self.code_lbl.setText("Device paired! Ready for remote commands, notifications, and camera.")

    def refresh(self) -> None:
        if self.remote_server is not None:
            info = self.remote_server.get_connection_info()
            relay_info = info.get("relay") or {}
            relay_mode = relay_info.get("mode", "local_lan_tls")
            hosts_str = ", ".join(info.get("hosts") or [info["host"]])
            reassigned = info.get("port_reassignments") or {}
            port_note = f" (Fallback ports: {reassigned})" if reassigned else ""
            self.server_lbl.setText(
                f"Server: {'Running' if info['running'] else 'Stopped'}  |  "
                f"Hosts: {hosts_str}  |  HTTPS: {info['https_port']}  |  WSS: {info['wss_port']}{port_note}  |  "
                f"Laptop ID: {info['laptop_id']}  |  Connected: {info['connected_count']}  |  "
                f"Transport: {relay_mode}"
            )
            diag = self.remote_server.get_diagnostics(probe_relay=False) if hasattr(self.remote_server, "get_diagnostics") else {}
            issues = diag.get("issues") or []
            if issues:
                top = issues[0]
                self.diag_lbl.setText(f"[{top.get('code')}] {top.get('explanation')} — {top.get('corrective_action')}")
            else:
                excluded = diag.get("virtual_ips_excluded") or []
                excl_txt = f" (Excluded virtual: {', '.join(excluded)})" if excluded else ""
                self.diag_lbl.setText(f"Diagnostics: {diag.get('summary', 'Ready')}{excl_txt}")
            self.devices_list.clear()
            for dev in self.remote_server.auth.list_devices():
                it = QListWidgetItem(
                    f"{dev.device_name} ({dev.device_model}) · id={dev.device_id} · last={dev.last_seen_at}"
                )
                it.setData(Qt.ItemDataRole.UserRole, dev.device_id)
                self.devices_list.addItem(it)
            if self.devices_list.count() == 0:
                self.devices_list.addItem("No paired Android devices.")

            pending = self.remote_server.auth.list_pending_requests()
            if pending:
                self.show_pending_request(pending[0])
            else:
                self.pending_card.setVisible(False)
        else:
            self.server_lbl.setText("APEX Remote TLS Server is not started in this session.")

        wol = get_wol_capabilities()
        prim = wol.get("primary") or {}
        if prim:
            self.wol_lbl.setText(
                f"Wake-on-LAN ({prim.get('interface')} · MAC {prim.get('mac')}): "
                f"Supported={wol['supported']} · Enabled={wol['enabled']} — {wol['note']}"
            )
        else:
            self.wol_lbl.setText(f"Wake-on-LAN: {wol['note']}")

        cams = list_cameras()
        cam_active = bool(self.remote_server and self.remote_server.camera_stream.is_active)
        self.stop_cam_btn.setEnabled(cam_active)
        if cams:
            names = ", ".join(f"{c['name']} ({c['device']})" for c in cams[:3])
            state_txt = "ACTIVE STREAMING" if cam_active else "Idle (Requires Explicit Approval)"
            self.cam_lbl.setText(f"Cameras: {names}  |  Status: {state_txt}")
        else:
            self.cam_lbl.setText("Cameras: No video capture camera hardware detected.")

    def _generate_qr(self) -> None:
        if self.remote_server is None:
            QMessageBox.information(self, "Remote Pairing", "Remote TLS server is not running.")
            return
        if not self.remote_server.running:
            try:
                self.remote_server.start()
            except Exception as exc:
                QMessageBox.warning(
                    self,
                    "Remote Server Unavailable",
                    f"Cannot generate QR because the pairing server could not start:\n{exc}",
                )
                self.refresh()
                return
        ttl = 180
        try:
            meta, png_bytes = self.remote_server.generate_qr_pairing(ttl_seconds=ttl, require_running=True)
        except Exception as exc:
            QMessageBox.warning(self, "Pairing Unavailable", str(exc))
            self.refresh()
            return
        pix = QPixmap()
        pix.loadFromData(png_bytes, "PNG")
        self.qr_lbl.setPixmap(pix.scaled(240, 240, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation))
        self.code_lbl.setText(f"Manual Pairing Code: {meta['short_code']}  |  Scan QR in APEX Remote")
        self._qr_expires_mono = time.monotonic() + ttl
        self.cancel_qr_btn.setEnabled(True)
        self._tick_countdown()
        self.refresh()

    def _show_diagnostics(self) -> None:
        if self.remote_server is None:
            QMessageBox.information(self, "Connection Diagnostics", "Remote server is not initialized.")
            return
        diag = self.remote_server.get_diagnostics(probe_relay=True)
        lines = [
            f"Healthy: {diag.get('healthy')}",
            f"OS Family: {diag.get('os_family')}  |  Primary Host: {diag.get('primary_host') or 'None'}",
            f"LAN IPv4: {', '.join(diag.get('lan_ipv4') or []) or 'None'}",
            f"LAN IPv6: {', '.join(diag.get('lan_ipv6') or []) or 'None'}",
            f"VPN IPs: {', '.join(diag.get('vpn_ips') or []) or 'None'}",
            f"Excluded Virtual IPs: {', '.join(diag.get('virtual_ips_excluded') or []) or 'None'}",
            f"Ports: HTTPS={diag.get('https_port')} · WSS={diag.get('wss_port')} · UDP={diag.get('discovery_port')}",
            f"Firewall: {diag.get('firewall', {}).get('backend')} (active={diag.get('firewall', {}).get('active')})",
        ]
        for iss in diag.get("issues") or []:
            lines.append(f"\n[{iss['code']}] {iss['title']}\n  {iss['explanation']}\n  Fix: {iss['corrective_action']}")
        QMessageBox.information(self, "APEX Connection Diagnostics", "\n".join(lines))

    def _cancel_qr(self) -> None:
        if self.remote_server is None:
            return
        self.remote_server.cancel_qr_pairing()
        self._qr_expires_mono = 0.0
        self.pending_card.setVisible(False)
        self._pending_req_id = ""
        self.cancel_qr_btn.setEnabled(False)
        self.qr_lbl.clear()
        self.qr_lbl.setText("Session Cancelled")
        self.code_lbl.setText("Pairing session cancelled. Generate a new QR code to connect.")
        self.countdown_lbl.setText("Pairing session cancelled.")

    def _stop_camera_stream(self) -> None:
        if self.remote_server is not None:
            self.remote_server.camera_stream.stop_stream(reason="Stopped from Desktop Cockpit")
            self.refresh()

    def _send_test_notif(self) -> None:
        if self.remote_server is None:
            return
        alert = self.remote_server.health_monitor.create_test_alert()
        self.remote_server.broadcast_health_alert(alert)
        QMessageBox.information(self, "Remote Notification", "Test alert queued and broadcast to connected devices.")

    def _revoke_selected(self) -> None:
        if self.remote_server is None:
            return
        item = self.devices_list.currentItem()
        did = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not did:
            return
        self.remote_server.revoke_device(str(did))
        self.refresh()

    def _revoke_all(self) -> None:
        if self.remote_server is None:
            return
        ans = QMessageBox.warning(
            self,
            "Emergency Revoke All",
            "Immediately revoke ALL paired Android devices and disconnect active remote sessions?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            cnt = self.remote_server.revoke_all_devices()
            QMessageBox.information(self, "Revoked", f"Revoked {cnt} paired device(s).")
            self.refresh()
