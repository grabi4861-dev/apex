"""Cybersecurity Tools & Security Posture Audit screen."""

from __future__ import annotations

import json

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.tool_router import ToolRouter
from security.cyber_tools import get_installed_security_tools, run_authorized_nmap_scan, run_local_security_audit


class _CyberWorker(QObject):
    done = Signal(str)

    def __init__(self, fn) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            res = self._fn()
            self.done.emit(json.dumps(res, indent=2, ensure_ascii=False))
        except Exception as exc:
            self.done.emit(f"Error: {exc}")


class CybersecurityScreen(QWidget):
    """Authorized Linux cybersecurity diagnostics, tool inventory, and Nmap assistance."""

    explain_requested = Signal(str)

    def __init__(self, tool_router: ToolRouter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tool_router = tool_router
        self._thread: QThread | None = None
        self._worker: _CyberWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        hdr = QFrame()
        hdr.setObjectName("Card")
        h_layout = QVBoxLayout(hdr)
        h_layout.setContentsMargins(16, 14, 16, 14)
        h_layout.setSpacing(8)

        title = QLabel("AUTHORIZED CYBERSECURITY & NETWORK AUDIT")
        title.setObjectName("SectionHeading")
        h_layout.addWidget(title)

        tools = get_installed_security_tools()
        avail = [k for k, v in tools.items() if v]
        missing = [k for k, v in tools.items() if not v]
        inv_lbl = QLabel(
            f"Installed: {', '.join(avail) or 'None'}  |  Not Installed: {', '.join(missing) or 'None'}"
        )
        inv_lbl.setObjectName("MutedLabel")
        inv_lbl.setWordWrap(True)
        h_layout.addWidget(inv_lbl)

        row1 = QHBoxLayout()
        audit_btn = QPushButton("Run Local Security Audit")
        audit_btn.setObjectName("PrimaryButton")
        audit_btn.clicked.connect(lambda: self._run_bg(run_local_security_audit))

        explain_btn = QPushButton("Ask APEX to Explain & Harden")
        explain_btn.setObjectName("SecondaryButton")
        explain_btn.clicked.connect(self._explain)

        row1.addWidget(audit_btn)
        row1.addWidget(explain_btn)
        row1.addStretch()
        h_layout.addLayout(row1)

        scan_row = QHBoxLayout()
        self.target_input = QLineEdit()
        self.target_input.setPlaceholderText("Authorized target IP / hostname (e.g. 127.0.0.1)")
        self.profile_combo = QComboBox()
        self.profile_combo.addItem("Quick Top-50 TCP Scan", "quick")
        self.profile_combo.addItem("Service Version Scan (-sV)", "service_version")
        scan_btn = QPushButton("Run Authorized Nmap Scan")
        scan_btn.setObjectName("SecondaryButton")
        scan_btn.clicked.connect(self._run_nmap)

        scan_row.addWidget(self.target_input, 1)
        scan_row.addWidget(self.profile_combo)
        scan_row.addWidget(scan_btn)
        h_layout.addLayout(scan_row)
        root.addWidget(hdr)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Security posture audit and scan outputs appear here...")
        self.output.setStyleSheet(
            "QPlainTextEdit { font-family: 'JetBrains Mono', 'Ubuntu Mono', monospace; font-size: 12px; background: #0B0D11; }"
        )
        root.addWidget(self.output, 1)

    def _run_bg(self, fn) -> None:
        if self._thread is not None:
            return
        self.output.setPlainText("Running security check...")
        self._thread = QThread(self)
        self._worker = _CyberWorker(fn)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self.output.setPlainText)
        self._worker.done.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup)
        self._thread.start()

    def _cleanup(self) -> None:
        if self._worker:
            self._worker.deleteLater()
            self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None

    def _run_nmap(self) -> None:
        if self.tool_router.emergency_stopped:
            QMessageBox.warning(self, "Emergency Stop", "Disable Emergency Stop before scanning.")
            return
        target = self.target_input.text().strip()
        if not target:
            return
        ans = QMessageBox.question(
            self,
            "Authorized Scan Confirmation (Level 2)",
            f"Confirm you are authorized to scan target '{target}'?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        prof = self.profile_combo.currentData()
        self._run_bg(lambda: run_authorized_nmap_scan(target, scan_profile=prof))

    def _explain(self) -> None:
        txt = self.output.toPlainText().strip()
        if not txt:
            return
        self.explain_requested.emit(
            f"Analyze these Linux security audit / scan results and suggest concrete hardening improvements:\n\n{txt[:5000]}"
        )
