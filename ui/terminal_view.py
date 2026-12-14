"""Terminal Assistant screen with command validator, safe execution, and AI explanation."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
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

from core.tool_router import LEVEL_CONFIRMATION, ToolRouter
from terminal.executor import TerminalExecutor
from terminal.validator import validate_command


class TerminalAssistantScreen(QWidget):
    """Validated Linux terminal assistant — never runs shell=True or unrestricted root."""

    ask_ai_requested = Signal(str)

    def __init__(self, tool_router: ToolRouter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tool_router = tool_router
        self.executor = TerminalExecutor()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        hdr = QFrame()
        hdr.setObjectName("Card")
        hdr_layout = QVBoxLayout(hdr)
        hdr_layout.setContentsMargins(16, 14, 16, 14)
        hdr_layout.setSpacing(8)

        title = QLabel("VALIDATED LINUX TERMINAL ASSISTANT")
        title.setObjectName("SectionHeading")
        hdr_layout.addWidget(title)

        cmd_row = QHBoxLayout()
        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText("Enter allowlisted command (e.g. ip addr, ss -tulpn, df -h, git status)...")
        self.cmd_input.textChanged.connect(self._update_validation_badge)
        self.cmd_input.returnPressed.connect(self.run_command)

        run_btn = QPushButton("Run Command")
        run_btn.setObjectName("PrimaryButton")
        run_btn.clicked.connect(self.run_command)

        explain_btn = QPushButton("Ask APEX to Explain")
        explain_btn.setObjectName("SecondaryButton")
        explain_btn.clicked.connect(self._ask_apex_to_explain)

        cmd_row.addWidget(self.cmd_input, 1)
        cmd_row.addWidget(run_btn)
        cmd_row.addWidget(explain_btn)
        hdr_layout.addLayout(cmd_row)

        self.val_label = QLabel("Validation: Enter a command to inspect its permission tier.")
        self.val_label.setObjectName("MutedLabel")
        hdr_layout.addWidget(self.val_label)

        quick_row = QHBoxLayout()
        for label, cmd in (
            ("Failed Services", "systemctl --failed --no-pager"),
            ("Recent Errors", "journalctl -p err -n 25 --no-pager"),
            ("Listening Ports", "ss -tulpn"),
            ("IP Addresses", "ip addr"),
            ("Disk Usage", "df -h"),
        ):
            qbtn = QPushButton(label)
            qbtn.setObjectName("SecondaryButton")
            qbtn.clicked.connect(lambda _c=False, command=cmd: self._run_quick(command))
            quick_row.addWidget(qbtn)
        quick_row.addStretch()
        hdr_layout.addLayout(quick_row)
        root.addWidget(hdr)

        self.output_box = QPlainTextEdit()
        self.output_box.setReadOnly(True)
        self.output_box.setStyleSheet(
            "QPlainTextEdit { font-family: 'JetBrains Mono', 'Ubuntu Mono', monospace; font-size: 12px; background: #0B0D11; }"
        )
        root.addWidget(self.output_box, 1)

    def _run_quick(self, command: str) -> None:
        self.cmd_input.setText(command)
        self.run_command()

    def _update_validation_badge(self, text: str) -> None:
        val = validate_command(text)
        if not text.strip():
            self.val_label.setText("Validation: Enter a command to inspect its permission tier.")
            self.val_label.setStyleSheet("color: #7D8596;")
            return
        if not val.allowed:
            self.val_label.setText(f"BLOCKED — {val.reason}")
            self.val_label.setStyleSheet("color: #FF5C66; font-weight: 600;")
        else:
            self.val_label.setText(f"ALLOWED (Permission Level {val.permission_level}) — {val.reason}")
            color = "#22C55E" if val.permission_level == 1 else "#F59E0B"
            self.val_label.setStyleSheet(f"color: {color}; font-weight: 600;")

    def run_command(self) -> None:
        cmd = self.cmd_input.text().strip()
        if not cmd:
            return
        if self.tool_router.emergency_stopped:
            QMessageBox.warning(self, "Emergency Stop Active", "Disable Emergency Stop in Settings to run commands.")
            return

        val = validate_command(cmd)
        if not val.allowed:
            self.output_box.setPlainText(f"[BLOCKED] {val.reason}")
            return

        if val.permission_level >= LEVEL_CONFIRMATION:
            ans = QMessageBox.question(
                self,
                f"Permission Level {val.permission_level} Confirmation",
                f"Execute validated command?\n\n{cmd}\n\nReason: {val.reason}",
            )
            if ans != QMessageBox.StandardButton.Yes:
                self.output_box.setPlainText("[DENIED] Command declined by user.")
                return

        res = self.executor.run_validated(cmd)
        text = f"$ {res.command}\n[Exit Code: {res.returncode} | Level {res.permission_level}]\n\n"
        if res.stdout:
            text += res.stdout + "\n"
        if res.stderr:
            text += f"--- STDERR ---\n{res.stderr}\n"
        self.output_box.setPlainText(text)

    def _ask_apex_to_explain(self) -> None:
        content = self.output_box.toPlainText().strip()
        if not content:
            return
        prompt = f"Explain this Linux terminal output and suggest any fixes if needed:\n\n```\n{content[:4000]}\n```"
        self.ask_ai_requested.emit(prompt)
