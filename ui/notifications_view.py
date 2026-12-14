"""Desktop Notification Center, Command Timeline, and Ecosystem Diagnostics screen."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.conversation import ConversationService
from services.autostart import get_autostart_status


class NotificationsDiagnosticsScreen(QWidget):
    """Unified Desktop Notification Center, Command Latency Timeline, and Service Diagnostics."""

    def __init__(
        self,
        service: ConversationService,
        voice_service=None,
        remote_server=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.voice_service = voice_service
        self.remote_server = remote_server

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

        # 1. Native Notification Center
        notif_card = QFrame()
        notif_card.setObjectName("Card")
        nl = QVBoxLayout(notif_card)
        nl.setContentsMargins(18, 16, 18, 16)
        nl.setSpacing(10)

        n_hdr = QHBoxLayout()
        n_title = QLabel("NOTIFICATION CENTER (DESKTOP + HEALTH + REMOTE)")
        n_title.setObjectName("SectionHeading")
        test_btn = QPushButton("Send Test Notification")
        test_btn.setObjectName("PrimaryButton")
        test_btn.clicked.connect(self._send_test_notification)
        clear_btn = QPushButton("Clear Feed")
        clear_btn.setObjectName("SecondaryButton")
        clear_btn.clicked.connect(self._clear_notifications)
        ref_btn = QPushButton("Refresh")
        ref_btn.setObjectName("SecondaryButton")
        ref_btn.clicked.connect(self.refresh)
        n_hdr.addWidget(n_title)
        n_hdr.addStretch()
        n_hdr.addWidget(test_btn)
        n_hdr.addWidget(clear_btn)
        n_hdr.addWidget(ref_btn)
        nl.addLayout(n_hdr)

        self.notif_list = QListWidget()
        self.notif_list.setMinimumHeight(180)
        nl.addWidget(self.notif_list)
        root.addWidget(notif_card)

        # 2. Command Execution Timeline & Latency Profiler
        cmd_card = QFrame()
        cmd_card.setObjectName("Card")
        cl = QVBoxLayout(cmd_card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(8)
        c_title = QLabel("COMMAND TIMELINE & EXECUTION LATENCY PROFILER")
        c_title.setObjectName("SectionHeading")
        cl.addWidget(c_title)
        self.timeline_list = QListWidget()
        self.timeline_list.setMinimumHeight(160)
        cl.addWidget(self.timeline_list)
        root.addWidget(cmd_card)

        # 3. Live Ecosystem Diagnostics
        diag_card = QFrame()
        diag_card.setObjectName("Card")
        dl = QVBoxLayout(diag_card)
        dl.setContentsMargins(18, 16, 18, 16)
        dl.setSpacing(6)
        d_title = QLabel("ECOSYSTEM DIAGNOSTICS")
        d_title.setObjectName("SectionHeading")
        dl.addWidget(d_title)
        self.diag_lbl = QLabel("")
        self.diag_lbl.setWordWrap(True)
        self.diag_lbl.setObjectName("MutedLabel")
        dl.addWidget(self.diag_lbl)
        root.addWidget(diag_card)
        root.addStretch()

        self._timer = QTimer(self)
        self._timer.setInterval(4000)
        self._timer.timeout.connect(self.refresh)
        self.refresh()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.refresh()
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._timer.stop()
        super().hideEvent(event)

    def _send_test_notification(self) -> None:
        if self.remote_server is not None:
            self.remote_server.desktop_notify.notify(
                category="diagnostic",
                title="APEX Desktop Notification",
                message="Native workstation notifications and ecosystem alert feed are active.",
                severity="info",
                cooldown_sec=0.0,
            )
            alert = self.service.health_monitor.create_test_alert(
                "Diagnostic alert triggered from Desktop Notification Center."
            )
            self.remote_server.broadcast_health_alert(alert)
        else:
            self.service.platform_adapter.send_desktop_notification(
                "APEX Desktop Notification",
                "Native workstation notifications are active.",
            )
        self.refresh()

    def _clear_notifications(self) -> None:
        if self.remote_server is not None:
            self.remote_server.desktop_notify.clear_history()
        self.service.health_monitor.clear_alerts()
        self.refresh()

    def refresh(self) -> None:
        self.notif_list.clear()
        if self.remote_server is not None:
            for item in self.remote_server.desktop_notify.list_history(limit=25):
                sev = str(item.get("severity", "info")).upper()
                self.notif_list.addItem(
                    QListWidgetItem(f"[{sev}] {item.get('title')} — {item.get('message')} ({item.get('timestamp')})")
                )
        for alert in self.service.health_monitor.list_alerts(limit=20):
            self.notif_list.addItem(
                QListWidgetItem(
                    f"[HEALTH:{alert.get('severity', '').upper()}] {alert.get('title')} — {alert.get('message')} ({alert.get('created_at')})"
                )
            )
        if self.notif_list.count() == 0:
            self.notif_list.addItem("No notifications recorded in this session yet.")

        self.timeline_list.clear()
        for r in self.service.hybrid_router.recent_routes(limit=25):
            st = "OK" if r.get("success") else "ERR"
            self.timeline_list.addItem(
                QListWidgetItem(
                    f"{r.get('timestamp')} | {r.get('path'):<18} | {r.get('duration_ms'):>6.1f} ms | {st} | {r.get('query')}"
                )
            )
        if self.timeline_list.count() == 0:
            self.timeline_list.addItem("Issue a voice or text command to inspect live route & latency telemetry.")

        auto_st = get_autostart_status()
        vs_running = self.voice_service.is_running() if self.voice_service else False
        vs_state = self.voice_service.display_state if self.voice_service else "UNKNOWN"
        srv_info = self.remote_server.get_connection_info() if self.remote_server else {"running": False}
        caps = self.service.platform_adapter.capabilities
        self.diag_lbl.setText(
            f"Platform Adapter: {caps.display_name} (Tested={caps.tested_on_hardware})\n"
            f"Background Service (systemd): Installed={auto_st.get('installed')} · Enabled={auto_st.get('enabled')} · Active={auto_st.get('active')}\n"
            f"Voice Listener: Running={vs_running} · Stage={vs_state}\n"
            f"Remote Server: Running={srv_info.get('running')} · Host={srv_info.get('host', '--')} · "
            f"Connected Phones={srv_info.get('connected_count', 0)} · Camera Active={srv_info.get('camera_active', False)}"
        )
