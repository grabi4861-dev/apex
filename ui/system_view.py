"""System Monitor & App Launcher screen for APEX Cockpit."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from desktop.apps import launch_application
from system.health_monitor import collect_full_health_report
from system.monitor import get_system_snapshot
from system.network import get_network_interfaces
from system.processes import list_processes, list_systemd_services


class SystemMonitorScreen(QWidget):
    """Live Linux hardware, thermal sensors, health alerts, processes, services, network, and application launcher."""

    def __init__(self, service=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        # Header + App Launcher
        hdr = QFrame()
        hdr.setObjectName("Card")
        hdr_layout = QHBoxLayout(hdr)
        hdr_layout.setContentsMargins(14, 12, 14, 12)
        hdr_layout.setSpacing(10)

        title = QLabel("SYSTEM MONITOR & APP CONTROL")
        title.setObjectName("SectionHeading")
        hdr_layout.addWidget(title)
        hdr_layout.addStretch()

        self.app_input = QLineEdit()
        self.app_input.setPlaceholderText("Launch app by name (e.g. Firefox, Files)...")
        self.app_input.setFixedWidth(260)
        self.app_input.returnPressed.connect(self._launch_app)
        launch_btn = QPushButton("Launch App")
        launch_btn.setObjectName("PrimaryButton")
        launch_btn.clicked.connect(self._launch_app)
        refresh_btn = QPushButton("Refresh Now")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self.refresh_all)

        hdr_layout.addWidget(self.app_input)
        hdr_layout.addWidget(launch_btn)
        hdr_layout.addWidget(refresh_btn)
        root.addWidget(hdr)

        # Summary telemetry strip
        self.summary_lbl = QLabel("Loading telemetry...")
        self.summary_lbl.setStyleSheet(
            "background-color: #14171F; border: 1px solid #262B35; border-radius: 8px; padding: 10px 14px; color: #E2E6EE;"
        )
        root.addWidget(self.summary_lbl)

        # Tabs: Processes, Services, Network
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            "QTabWidget::pane { border: 1px solid #242833; background: #111318; border-radius: 8px; }"
            "QTabBar::tab { background: #0E1015; color: #9AA3B5; padding: 8px 16px; border: 1px solid #242833; }"
            "QTabBar::tab:selected { background: #0D3B36; color: #FFFFFF; border-bottom: 2px solid #14B8A6; }"
        )

        self.proc_table = QTableWidget(0, 6)
        self.proc_table.setHorizontalHeaderLabels(["PID", "Name", "User", "CPU %", "RAM (MB)", "Alert"])
        self.proc_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.proc_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        self.svc_table = QTableWidget(0, 4)
        self.svc_table.setHorizontalHeaderLabels(["Unit", "Active", "Sub", "Description"])
        self.svc_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.svc_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        self.net_table = QTableWidget(0, 4)
        self.net_table.setHorizontalHeaderLabels(["Interface", "State", "Speed (Mbps)", "Addresses"])
        self.net_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.net_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        self.health_table = QTableWidget(0, 4)
        self.health_table.setHorizontalHeaderLabels(["Metric / Alert", "Category", "Value / Severity", "Details / Timestamp"])
        self.health_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.health_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        self.tabs.addTab(self.proc_table, "Processes")
        self.tabs.addTab(self.health_table, "Health & Sensors")
        self.tabs.addTab(self.svc_table, "Systemd Services")
        self.tabs.addTab(self.net_table, "Network Interfaces")
        root.addWidget(self.tabs, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(4000)
        self._timer.timeout.connect(self.refresh_summary_and_procs)
        self.refresh_all()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.refresh_summary_and_procs()
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._timer.stop()
        super().hideEvent(event)

    def _launch_app(self) -> None:
        name = self.app_input.text().strip()
        if not name:
            return
        res = launch_application(name)
        if res.get("launched"):
            self.app_input.clear()
            QMessageBox.information(self, "App Launched", f"Launched {res.get('name')} (PID {res.get('pid')}).")
        else:
            QMessageBox.warning(self, "Launch Failed", str(res.get("error", "Unknown error")))

    def refresh_all(self) -> None:
        self.refresh_summary_and_procs()
        self._refresh_services()
        self._refresh_network()

    def refresh_summary_and_procs(self) -> None:
        snap = get_system_snapshot()
        report = collect_full_health_report()
        thermals = report.get("temperature") or {}
        temp_str = f" | CPU Temp: {thermals['max_cpu_c']}°C" if thermals.get("available") and thermals.get("max_cpu_c") is not None else " | Temp: N/A"
        bat = f" | Battery: {snap.battery_percent}% ({'AC' if snap.battery_plugged else 'Discharging'})" if snap.battery_percent is not None else " | Battery: N/A"
        self.summary_lbl.setText(
            f"CPU: {snap.cpu_percent}% (Load: {snap.load_avg_1m}){temp_str}  |  "
            f"RAM: {snap.ram_used_gb}/{snap.ram_total_gb} GiB ({snap.ram_percent}%)  |  "
            f"Disk: {snap.disk_used_gb}/{snap.disk_total_gb} GiB ({snap.disk_percent}%)  |  "
            f"Uptime: {snap.uptime_hours}h{bat}"
        )

        # Populate Health & Sensors tab
        rows: list[tuple[str, str, str, str]] = []
        bat_d = report.get("battery") or {}
        rows.append((
            "Battery",
            "power",
            f"{bat_d['percent']}% ({bat_d['state']})" if bat_d.get("available") else "Unavailable",
            bat_d.get("message") or ("Plugged in" if bat_d.get("power_plugged") else "Discharging"),
        ))
        if thermals.get("available"):
            for s in thermals.get("sensors") or []:
                rows.append((
                    f"{s['chip']} ({s['label']})",
                    "thermal",
                    f"{s['current_c']}°C",
                    f"High: {s['high_c']}°C | Crit: {s['critical_c']}°C" if s.get("high_c") else "Active sensor",
                ))
        else:
            rows.append(("Thermal Sensors", "thermal", "Unavailable", str(thermals.get("message", "No sensors"))))
        for fs in report.get("storage") or []:
            rows.append((
                f"Disk {fs['mountpoint']}",
                "storage",
                f"{fs['free_gb']} GB free ({fs['percent_used']}% used)",
                f"{fs['device']} ({fs['fstype']})",
            ))
        if self.service is not None and hasattr(self.service, "health_monitor"):
            for al in self.service.health_monitor.list_alerts(limit=15):
                rows.append((
                    al["title"],
                    f"alert:{al['category']}",
                    f"{al['severity'].upper()} ({al['metric_value']})",
                    f"{al['created_at']} — {al['message']}",
                ))
        self.health_table.setRowCount(len(rows))
        for r, row_vals in enumerate(rows):
            for c, v in enumerate(row_vals):
                self.health_table.setItem(r, c, QTableWidgetItem(str(v)))

        procs = list_processes(limit=25, sort_by="cpu")
        self.proc_table.setRowCount(len(procs))
        for r, p in enumerate(procs):
            vals = [str(p.pid), p.name, p.username, f"{p.cpu_percent:.1f}", f"{p.memory_mb:.1f}", p.suspicious_reason]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 5 and v:
                    item.setForeground(Qt.GlobalColor.red)
                self.proc_table.setItem(r, c, item)

    def _refresh_services(self) -> None:
        svcs = list_systemd_services(limit=35)
        self.svc_table.setRowCount(len(svcs))
        for r, s in enumerate(svcs):
            for c, k in enumerate(("unit", "active", "sub", "description")):
                self.svc_table.setItem(r, c, QTableWidgetItem(str(s.get(k, ""))))

    def _refresh_network(self) -> None:
        ifaces = get_network_interfaces()
        self.net_table.setRowCount(len(ifaces))
        for r, iface in enumerate(ifaces):
            addrs = ", ".join(a["address"] for a in iface["addresses"])
            vals = [
                iface["interface"],
                "UP" if iface["is_up"] else "DOWN",
                str(iface["speed_mbps"]),
                addrs,
            ]
            for c, v in enumerate(vals):
                self.net_table.setItem(r, c, QTableWidgetItem(v))
