"""Security & Permissions screen: 3-tier rules, audit logs, notification privacy, emergency stop."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.tool_router import ToolRouter
from notifications.listener import NotificationListener
from security.audit import AuditLogStore
from security.permissions import PERMISSION_TIERS


class SecurityPermissionsScreen(QWidget):
    """Displays 3-tier security rules, SQLite audit log, notification privacy, and Emergency Stop."""

    def __init__(
        self,
        tool_router: ToolRouter,
        audit_store: AuditLogStore,
        notifications: NotificationListener,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tool_router = tool_router
        self.audit_store = audit_store
        self.notifications = notifications

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        # Top tier & emergency stop card
        top = QFrame()
        top.setObjectName("Card")
        t_layout = QVBoxLayout(top)
        t_layout.setContentsMargins(16, 14, 16, 14)
        t_layout.setSpacing(6)

        hdr_row = QHBoxLayout()
        hdr = QLabel("SECURITY TIERS, PRIVACY & EMERGENCY STOP")
        hdr.setObjectName("SectionHeading")
        self.estop_btn = QPushButton("EMERGENCY STOP: OFF")
        self.estop_btn.setObjectName("DangerButton")
        self.estop_btn.setCheckable(True)
        self.estop_btn.toggled.connect(self._on_estop)
        hdr_row.addWidget(hdr)
        hdr_row.addStretch()
        hdr_row.addWidget(self.estop_btn)
        t_layout.addLayout(hdr_row)

        for lvl, tier in PERMISSION_TIERS.items():
            lbl = QLabel(f"Level {lvl} — {tier.name}: {tier.description}")
            lbl.setStyleSheet("color: #C4C9D4;")
            lbl.setWordWrap(True)
            t_layout.addWidget(lbl)

        # Notification privacy controls
        notif_row = QHBoxLayout()
        self.notif_enable_cb = QCheckBox("Read desktop notifications (when supported by OS)")
        self.notif_enable_cb.setChecked(self.notifications.enabled)
        self.notif_redact_cb = QCheckBox("Redact notification body text for privacy")
        self.notif_redact_cb.setChecked(self.notifications.redact_body)
        self.notif_enable_cb.toggled.connect(self._update_notif_privacy)
        self.notif_redact_cb.toggled.connect(self._update_notif_privacy)
        notif_row.addWidget(self.notif_enable_cb)
        notif_row.addWidget(self.notif_redact_cb)
        notif_row.addStretch()
        t_layout.addLayout(notif_row)
        root.addWidget(top)

        # Audit log table
        audit_hdr = QHBoxLayout()
        audit_hdr.addWidget(QLabel("ACTION AUDIT LOG"))
        refresh_btn = QPushButton("Refresh Audit Log")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self.refresh_audit)
        audit_hdr.addStretch()
        audit_hdr.addWidget(refresh_btn)
        root.addLayout(audit_hdr)

        self.audit_table = QTableWidget(0, 5)
        self.audit_table.setHorizontalHeaderLabels(["Timestamp", "Action", "Level", "Status", "Details"])
        self.audit_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.audit_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.audit_table, 1)

        self.refresh_audit()

    def _on_estop(self, checked: bool) -> None:
        self.tool_router.emergency_stopped = checked
        self.estop_btn.setText("EMERGENCY STOP: ACTIVE" if checked else "EMERGENCY STOP: OFF")
        if checked:
            QMessageBox.warning(self, "Emergency Stop", "All APEX tool actions are halted.")

    def _update_notif_privacy(self) -> None:
        self.notifications.set_privacy(
            enabled=self.notif_enable_cb.isChecked(),
            redact_body=self.notif_redact_cb.isChecked(),
        )

    def refresh_audit(self) -> None:
        entries = self.audit_store.list_recent(limit=80)
        self.audit_table.setRowCount(len(entries))
        for r, e in enumerate(entries):
            vals = [e.timestamp, e.action, str(e.permission_level), e.status, str(e.details)[:180]]
            for c, v in enumerate(vals):
                self.audit_table.setItem(r, c, QTableWidgetItem(v))
