"""Automation and Schedules Cockpit Screen (cron jobs, systemd timers, system triggers, history)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from automation.scheduler import AutomationScheduler, parse_schedule_request


class AutomationSchedulesScreen(QWidget):
    """Create, edit, pause, resume, delete, and inspect persistent APEX schedules & triggers."""

    def __init__(self, scheduler: AutomationScheduler, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.scheduler = scheduler

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        # Create Card
        create_card = QFrame()
        create_card.setObjectName("Card")
        c_layout = QVBoxLayout(create_card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(8)

        hdr = QLabel("AUTOMATION, CRON SCHEDULES & SYSTEM TRIGGERS")
        hdr.setObjectName("SectionHeading")
        c_layout.addWidget(hdr)

        nl_row = QHBoxLayout()
        self.nl_input = QLineEdit()
        self.nl_input.setPlaceholderText("Quick schedule (e.g., 'Every morning at 7 AM, prepare today's news' or 'Remind me to take a break every 60 minutes')")
        nl_btn = QPushButton("Smart Add")
        nl_btn.setObjectName("PrimaryButton")
        nl_btn.clicked.connect(self._add_from_nl)
        nl_row.addWidget(self.nl_input, 1)
        nl_row.addWidget(nl_btn)
        c_layout.addLayout(nl_row)

        form_row = QHBoxLayout()
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Job name")
        self.type_combo = QComboBox()
        for label, key in (
            ("Daily (HH:MM)", "daily"),
            ("Weekly (mon@HH:MM)", "weekly"),
            ("Interval (Nm)", "interval"),
            ("One-Time (Nm or ISO)", "once"),
            ("Battery Low (%)", "battery_low"),
            ("Storage Low (GB)", "storage_low"),
            ("Temp High (C)", "temp_high"),
            ("Network Up", "network_up"),
        ):
            self.type_combo.addItem(label, key)
        self.spec_input = QLineEdit("07:00")
        self.spec_input.setMaximumWidth(130)
        self.action_combo = QComboBox()
        for label, key in (
            ("Prepare News", "prepare_news"),
            ("System Summary", "system_summary"),
            ("Security Check", "security_check"),
            ("Break Reminder", "break_reminder"),
            ("Alert Notification", "notification"),
        ):
            self.action_combo.addItem(label, key)
        add_btn = QPushButton("Create Job")
        add_btn.setObjectName("SecondaryButton")
        add_btn.clicked.connect(self._create_manual)

        form_row.addWidget(self.name_input, 1)
        form_row.addWidget(self.type_combo)
        form_row.addWidget(self.spec_input)
        form_row.addWidget(self.action_combo)
        form_row.addWidget(add_btn)
        c_layout.addLayout(form_row)
        root.addWidget(create_card)

        # Active Jobs + History Split
        body = QHBoxLayout()
        body.setSpacing(12)

        jobs_card = QFrame()
        jobs_card.setObjectName("Card")
        j_layout = QVBoxLayout(jobs_card)
        j_layout.setContentsMargins(14, 14, 14, 14)
        j_layout.addWidget(QLabel("PERSISTENT JOBS"))
        self.jobs_list = QListWidget()
        j_layout.addWidget(self.jobs_list, 1)

        btn_row = QHBoxLayout()
        for label, fn in (
            ("Run Now", self._run_selected),
            ("Pause", lambda: self._toggle_selected(False)),
            ("Resume", lambda: self._toggle_selected(True)),
            ("Delete", self._delete_selected),
            ("Refresh", self.refresh),
        ):
            b = QPushButton(label)
            b.setObjectName("DangerButton" if label == "Delete" else "SecondaryButton")
            b.clicked.connect(fn)
            btn_row.addWidget(b)
        j_layout.addLayout(btn_row)
        body.addWidget(jobs_card, 1)

        hist_card = QFrame()
        hist_card.setObjectName("Card")
        h_layout = QVBoxLayout(hist_card)
        h_layout.setContentsMargins(14, 14, 14, 14)
        h_layout.addWidget(QLabel("EXECUTION HISTORY"))
        self.history_box = QPlainTextEdit()
        self.history_box.setReadOnly(True)
        h_layout.addWidget(self.history_box, 1)
        body.addWidget(hist_card, 1)

        root.addLayout(body, 1)
        self.refresh()

    def _add_from_nl(self) -> None:
        txt = self.nl_input.text().strip()
        parsed = parse_schedule_request(txt)
        if not parsed:
            QMessageBox.warning(self, "Automation", "Could not safely parse that schedule request.")
            return
        try:
            self.scheduler.create_job(**parsed)
            self.nl_input.clear()
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "Automation Error", str(exc))

    def _create_manual(self) -> None:
        name = self.name_input.text().strip() or f"{self.action_combo.currentText()} ({self.spec_input.text().strip()})"
        try:
            self.scheduler.create_job(
                name=name,
                schedule_type=str(self.type_combo.currentData()),
                schedule_spec=self.spec_input.text().strip(),
                action_type=str(self.action_combo.currentData()),
                action_payload={"message": name},
            )
            self.name_input.clear()
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "Automation Error", str(exc))

    def _selected_job_id(self) -> str | None:
        item = self.jobs_list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _run_selected(self) -> None:
        jid = self._selected_job_id()
        if jid:
            self.scheduler.run_job_now(jid)
            self.refresh()

    def _toggle_selected(self, enabled: bool) -> None:
        jid = self._selected_job_id()
        if jid:
            if enabled:
                self.scheduler.resume_job(jid)
            else:
                self.scheduler.pause_job(jid)
            self.refresh()

    def _delete_selected(self) -> None:
        jid = self._selected_job_id()
        if jid:
            self.scheduler.delete_job(jid)
            self.refresh()

    def refresh(self) -> None:
        self.jobs_list.clear()
        for job in self.scheduler.list_jobs():
            st = "ACTIVE" if job.enabled else "PAUSED"
            nxt = f" | next={job.next_run_at}" if job.next_run_at else ""
            item = QListWidgetItem(
                f"[{st}] {job.name} ({job.schedule_type}: {job.schedule_spec} -> {job.action_type}, runs={job.run_count}{nxt})"
            )
            item.setData(Qt.ItemDataRole.UserRole, job.job_id)
            self.jobs_list.addItem(item)

        runs = self.scheduler.list_runs(limit=40)
        lines = [
            f"{r['executed_at']} | {r['status'].upper()} | {r['job_name']} | {r['summary']} ({r['duration_ms']:.0f}ms)"
            for r in runs
        ]
        self.history_box.setPlainText("\n".join(lines) or "No scheduled job executions recorded yet.")
