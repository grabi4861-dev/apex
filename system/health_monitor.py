"""Lightweight Linux laptop health monitoring, configurable alerts, and persistent alert queue."""

from __future__ import annotations

import json
import logging
import platform
import shutil
import socket
import subprocess
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, time as dtime
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import psutil

from memory.database import DatabaseManager
from system.processes import list_processes

logger = logging.getLogger("apex.system.health_monitor")

_PREFS_STATE_KEY = "health_monitor_prefs_v1"
_IGNORED_FS_TYPES = frozenset({"squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs", "cgroup2"})
_IGNORED_MOUNTS = ("/snap/", "/boot/efi", "/run/", "/sys/", "/proc/")


@dataclass
class HealthPreferences:
    notifications_enabled: bool = True
    battery_alerts_enabled: bool = True
    temp_alerts_enabled: bool = True
    storage_alerts_enabled: bool = True
    perf_alerts_enabled: bool = True
    command_alerts_enabled: bool = True
    battery_low_percent: int = 20
    battery_critical_percent: int = 10
    temp_warning_c: float = 85.0
    temp_critical_c: float = 95.0
    storage_low_gb: float = 10.0
    storage_high_percent: float = 92.0
    memory_high_percent: float = 90.0
    cpu_high_percent: float = 92.0
    rest_reminder_enabled: bool = True
    rest_interval_minutes: int = 60
    quiet_hours_enabled: bool = False
    quiet_start: str = "23:00"
    quiet_end: str = "07:00"
    cooldown_minutes: int = 15

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HealthPreferences":
        valid = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in data.items() if k in valid}
        return cls(**filtered)


@dataclass
class HealthAlert:
    alert_id: str
    category: str  # battery | temperature | storage | memory | cpu | rest
    severity: str  # info | warning | critical
    title: str
    message: str
    metric_value: str
    created_at: str
    acknowledged: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _safe_cpu_freq():
    fn = getattr(psutil, "cpu_freq", None)
    if fn is None:
        return None
    try:
        return fn()
    except Exception:
        return None


def read_battery_health() -> dict[str, Any]:
    """Read real battery state via psutil/sysfs; never fabricate if unavailable."""
    fn = getattr(psutil, "sensors_battery", None)
    try:
        bat = fn() if fn is not None else None
    except Exception:
        bat = None
    if bat is None:
        return {
            "available": False,
            "state": "unavailable",
            "percent": None,
            "power_plugged": None,
            "secs_left": None,
            "message": "Battery information is unavailable on this machine.",
        }
    pct = round(float(bat.percent), 1)
    plugged = bool(bat.power_plugged)
    if plugged:
        state = "full" if pct >= 99.0 else "charging"
    else:
        state = "discharging"
    secs = None if bat.secsleft in (psutil.POWER_TIME_UNKNOWN, psutil.POWER_TIME_UNLIMITED) else int(bat.secsleft)
    return {
        "available": True,
        "state": state,
        "percent": pct,
        "power_plugged": plugged,
        "secs_left": secs,
    }


def read_thermal_sensors() -> dict[str, Any]:
    """Read real CPU and system thermal sensors; report unavailable cleanly if none exist."""
    if not hasattr(psutil, "sensors_temperatures"):
        return {"available": False, "sensors": [], "max_cpu_c": None, "max_system_c": None, "message": "Thermal sensors unavailable."}
    try:
        raw = psutil.sensors_temperatures(fahrenheit=False) or {}
    except Exception as exc:
        return {"available": False, "sensors": [], "max_cpu_c": None, "max_system_c": None, "message": f"Thermal sensor read error: {exc}"}

    sensors: list[dict[str, Any]] = []
    cpu_temps: list[float] = []
    all_temps: list[float] = []
    for chip, entries in raw.items():
        for entry in entries:
            cur = getattr(entry, "current", None)
            if cur is None or cur <= 0.0 or cur >= 150.0:
                continue
            cur_r = round(float(cur), 1)
            label = str(getattr(entry, "label", "") or chip).strip()
            high = getattr(entry, "high", None)
            crit = getattr(entry, "critical", None)
            high_r = round(float(high), 1) if (high is not None and 0 < high < 150) else None
            crit_r = round(float(crit), 1) if (crit is not None and 0 < crit < 150) else None
            sensors.append({
                "chip": chip,
                "label": label,
                "current_c": cur_r,
                "high_c": high_r,
                "critical_c": crit_r,
            })
            all_temps.append(cur_r)
            if any(k in chip.lower() or k in label.lower() for k in ("coretemp", "k10temp", "package", "core", "cpu", "tctl")):
                cpu_temps.append(cur_r)

    if not sensors:
        return {
            "available": False,
            "sensors": [],
            "max_cpu_c": None,
            "max_system_c": None,
            "message": "No readable CPU or system thermal sensors were found.",
        }

    return {
        "available": True,
        "sensors": sensors,
        "max_cpu_c": max(cpu_temps) if cpu_temps else max(all_temps),
        "max_system_c": max(all_temps),
    }


def read_storage_health() -> list[dict[str, Any]]:
    """Read real mounted disk usage excluding read-only snap/virtual filesystems."""
    seen_devices: set[str] = set()
    filesystems: list[dict[str, Any]] = []
    for part in psutil.disk_partitions(all=False):
        if part.fstype.lower() in _IGNORED_FS_TYPES:
            continue
        if any(part.mountpoint.startswith(prefix) for prefix in _IGNORED_MOUNTS):
            continue
        if part.device in seen_devices and part.mountpoint != "/":
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        if usage.total <= 0:
            continue
        seen_devices.add(part.device)
        filesystems.append({
            "mountpoint": part.mountpoint,
            "device": part.device,
            "fstype": part.fstype,
            "total_gb": round(usage.total / (1024**3), 2),
            "used_gb": round(usage.used / (1024**3), 2),
            "free_gb": round(usage.free / (1024**3), 2),
            "percent_used": round(usage.percent, 1),
        })
    return filesystems


def read_desktop_idle_seconds() -> Optional[float]:
    """Query GNOME Mutter IdleMonitor for real user idle duration if available."""
    if not shutil.which("gdbus"):
        return None
    try:
        proc = subprocess.run(
            [
                "gdbus", "call", "--session",
                "--dest", "org.gnome.Mutter.IdleMonitor",
                "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0:
            # Output format: "(uint64 1234,)"
            digits = "".join(ch for ch in proc.stdout if ch.isdigit())
            if digits:
                return int(digits) / 1000.0
    except Exception:
        pass
    return None


def collect_full_health_report(scope: str = "all") -> dict[str, Any]:
    """Collect real-time laptop hardware metrics (supports fast targeted scopes: ram/storage/battery/temperature/all)."""
    sc = (scope or "all").strip().lower()
    now_iso = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")

    if sc == "ram":
        vm = psutil.virtual_memory()
        sm = psutil.swap_memory()
        return {
            "timestamp": now_iso,
            "memory": {
                "used_gb": round(vm.used / (1024**3), 2),
                "available_gb": round(vm.available / (1024**3), 2),
                "total_gb": round(vm.total / (1024**3), 2),
                "percent": round(vm.percent, 1),
                "swap_used_gb": round(sm.used / (1024**3), 2),
                "swap_total_gb": round(sm.total / (1024**3), 2),
                "swap_percent": round(sm.percent, 1),
            },
        }
    if sc == "storage":
        return {"timestamp": now_iso, "storage": read_storage_health()}
    if sc == "battery":
        return {"timestamp": now_iso, "battery": read_battery_health()}
    if sc == "temperature":
        return {"timestamp": now_iso, "temperature": read_thermal_sensors()}
    if sc == "cpu":
        cpu_pct = round(float(psutil.cpu_percent(interval=None)), 1)
        freq = _safe_cpu_freq()
        return {
            "timestamp": now_iso,
            "cpu": {
                "percent": cpu_pct,
                "logical_cores": psutil.cpu_count() or 1,
                "freq_mhz": round(freq.current, 0) if freq else 0.0,
            },
        }

    cpu_pct = round(float(psutil.cpu_percent(interval=0.1)), 1)
    freq = _safe_cpu_freq()
    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()
    load_1m, load_5m, load_15m = psutil.getloadavg() if hasattr(psutil, "getloadavg") else (0.0, 0.0, 0.0)
    distro_name = platform.system()
    try:
        os_rel = platform.freedesktop_os_release()
        distro_name = str(os_rel.get("PRETTY_NAME") or os_rel.get("NAME") or distro_name)
    except Exception:
        pass
    battery = read_battery_health()
    thermals = read_thermal_sensors()
    storage = read_storage_health()
    heavy = [
        {"pid": p.pid, "name": p.name, "cpu_percent": p.cpu_percent, "memory_mb": p.memory_mb}
        for p in list_processes(limit=5, sort_by="cpu")
    ]
    return {
        "timestamp": now_iso,
        "hostname": socket.gethostname() or "APEX-Laptop",
        "distro": distro_name,
        "cpu": {
            "percent": cpu_pct,
            "cores_physical": psutil.cpu_count(logical=False) or psutil.cpu_count(logical=True),
            "cores_logical": psutil.cpu_count(logical=True),
            "freq_ghz": round(freq.current / 1000.0, 2) if freq and freq.current else None,
            "load_avg": [round(load_1m, 2), round(load_5m, 2), round(load_15m, 2)],
        },
        "memory": {
            "used_gb": round(vm.used / (1024**3), 2),
            "available_gb": round(vm.available / (1024**3), 2),
            "total_gb": round(vm.total / (1024**3), 2),
            "percent": round(vm.percent, 1),
            "swap_used_gb": round(sm.used / (1024**3), 2),
            "swap_total_gb": round(sm.total / (1024**3), 2),
            "swap_percent": round(sm.percent, 1),
        },
        "battery": battery,
        "temperature": thermals,
        "storage": storage,
        "heavy_processes": heavy,
        "uptime_hours": round(max(0.0, time.time() - psutil.boot_time()) / 3600.0, 2),
    }


class LaptopHealthMonitorService:
    """Continuous background laptop health monitor with alert persistence, dedup, quiet hours, and rest reminders."""

    def __init__(
        self,
        db: DatabaseManager,
        timezone_name: str = "Asia/Kolkata",
        poll_interval_sec: float = 30.0,
    ) -> None:
        self.db = db
        self.timezone = ZoneInfo(timezone_name)
        self.poll_interval_sec = max(5.0, poll_interval_sec)
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_alert_ts: dict[str, float] = {}
        self._active_session_start: float = time.monotonic()
        self._rest_snoozed_until: float = 0.0
        self._high_cpu_streak: int = 0
        self._latest_report: dict[str, Any] = {}
        self.on_alert: Optional[Callable[[HealthAlert], None]] = None

    def get_preferences(self) -> HealthPreferences:
        raw = self.db.get_state(_PREFS_STATE_KEY)
        if not raw:
            return HealthPreferences()
        try:
            return HealthPreferences.from_dict(json.loads(raw))
        except Exception:
            return HealthPreferences()

    def update_preferences(self, updates: dict[str, Any]) -> HealthPreferences:
        with self._lock:
            current = self.get_preferences().to_dict()
            current.update({k: v for k, v in updates.items() if k in current})
            prefs = HealthPreferences.from_dict(current)
            self.db.set_state(_PREFS_STATE_KEY, json.dumps(prefs.to_dict()))
            return prefs

    def snooze_rest_reminder(self, minutes: int = 15) -> dict[str, Any]:
        mins = max(5, min(120, int(minutes)))
        self._rest_snoozed_until = time.monotonic() + mins * 60.0
        return {"ok": True, "snoozed_minutes": mins}

    def reset_rest_timer(self) -> None:
        self._active_session_start = time.monotonic()

    def get_latest_report(self) -> dict[str, Any]:
        with self._lock:
            if not self._latest_report:
                self._latest_report = collect_full_health_report()
            return dict(self._latest_report)

    def _in_quiet_hours(self, prefs: HealthPreferences, now: datetime) -> bool:
        if not prefs.quiet_hours_enabled:
            return False
        try:
            sh, sm = [int(x) for x in prefs.quiet_start.split(":", 1)]
            eh, em = [int(x) for x in prefs.quiet_end.split(":", 1)]
            start_t = dtime(sh, sm)
            end_t = dtime(eh, em)
            cur_t = now.time()
            if start_t <= end_t:
                return start_t <= cur_t < end_t
            return cur_t >= start_t or cur_t < end_t
        except Exception:
            return False

    def _can_emit(self, dedup_key: str, cooldown_sec: float) -> bool:
        if dedup_key not in self._last_alert_ts:
            return True
        last = self._last_alert_ts[dedup_key]
        return (time.monotonic() - last) >= cooldown_sec

    def _persist_and_emit(
        self,
        *,
        category: str,
        severity: str,
        title: str,
        message: str,
        metric_value: str,
        dedup_key: str,
        cooldown_sec: float,
        prefs: HealthPreferences,
        now: datetime,
    ) -> Optional[HealthAlert]:
        if not prefs.notifications_enabled:
            return None
        if severity != "critical" and self._in_quiet_hours(prefs, now):
            return None
        if not self._can_emit(dedup_key, cooldown_sec):
            return None

        alert = HealthAlert(
            alert_id=f"alt_{uuid.uuid4().hex[:16]}",
            category=category,
            severity=severity,
            title=title,
            message=message,
            metric_value=metric_value,
            created_at=now.isoformat(timespec="seconds"),
        )
        self._last_alert_ts[dedup_key] = time.monotonic()
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO health_alerts
                (alert_id, category, severity, title, message, metric_value, created_at, acknowledged, delivered_devices_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, '[]')
                """,
                (
                    alert.alert_id,
                    alert.category,
                    alert.severity,
                    alert.title,
                    alert.message,
                    alert.metric_value,
                    alert.created_at,
                ),
            )
            conn.commit()
        if self.on_alert:
            try:
                self.on_alert(alert)
            except Exception:
                logger.warning("Alert callback failed for %s", alert.alert_id)
        return alert

    def evaluate_once(self, report_override: Optional[dict[str, Any]] = None) -> list[HealthAlert]:
        """Inspect real laptop metrics against thresholds and emit deduplicated alerts."""
        prefs = self.get_preferences()
        now = datetime.now(self.timezone)
        report = report_override or collect_full_health_report()
        with self._lock:
            self._latest_report = report

        cooldown_sec = max(60.0, prefs.cooldown_minutes * 60.0)
        emitted: list[HealthAlert] = []

        # 1. Battery monitoring
        bat = report.get("battery") or {}
        if prefs.battery_alerts_enabled and bat.get("available") and not bat.get("power_plugged"):
            pct = float(bat.get("percent", 100.0))
            if pct <= prefs.battery_critical_percent:
                a = self._persist_and_emit(
                    category="battery",
                    severity="critical",
                    title="APEX Battery Critical",
                    message=f"APEX — Laptop battery is critically low ({pct:.0f}%). Connect the charger.",
                    metric_value=f"{pct:.0f}%",
                    dedup_key="battery_critical",
                    cooldown_sec=min(cooldown_sec, 300.0),
                    prefs=prefs,
                    now=now,
                )
                if a:
                    emitted.append(a)
            elif pct <= prefs.battery_low_percent:
                a = self._persist_and_emit(
                    category="battery",
                    severity="warning",
                    title="APEX Battery Low",
                    message=f"APEX — Laptop battery is low. Current charge: {pct:.0f}%.",
                    metric_value=f"{pct:.0f}%",
                    dedup_key="battery_low",
                    cooldown_sec=cooldown_sec,
                    prefs=prefs,
                    now=now,
                )
                if a:
                    emitted.append(a)

        # 2. Thermal monitoring
        temp = report.get("temperature") or {}
        if prefs.temp_alerts_enabled and temp.get("available") and temp.get("max_cpu_c") is not None:
            max_c = float(temp["max_cpu_c"])
            if max_c >= prefs.temp_critical_c:
                a = self._persist_and_emit(
                    category="temperature",
                    severity="critical",
                    title="APEX Temperature Critical",
                    message=f"APEX — Elevated system temperature detected ({max_c:.1f}°C). Check cooling immediately.",
                    metric_value=f"{max_c:.1f}°C",
                    dedup_key="temp_critical",
                    cooldown_sec=min(cooldown_sec, 300.0),
                    prefs=prefs,
                    now=now,
                )
                if a:
                    emitted.append(a)
            elif max_c >= prefs.temp_warning_c:
                a = self._persist_and_emit(
                    category="temperature",
                    severity="warning",
                    title="APEX Temperature Elevated",
                    message=f"APEX — Elevated system temperature detected ({max_c:.1f}°C). Consider reducing heavy workloads.",
                    metric_value=f"{max_c:.1f}°C",
                    dedup_key="temp_warning",
                    cooldown_sec=cooldown_sec,
                    prefs=prefs,
                    now=now,
                )
                if a:
                    emitted.append(a)

        # 3. Storage monitoring
        if prefs.storage_alerts_enabled:
            for fs in report.get("storage") or []:
                free_gb = float(fs.get("free_gb", 999.0))
                pct_used = float(fs.get("percent_used", 0.0))
                mount = str(fs.get("mountpoint", "/"))
                if free_gb <= prefs.storage_low_gb or pct_used >= prefs.storage_high_percent:
                    sev = "critical" if free_gb <= 3.0 else "warning"
                    a = self._persist_and_emit(
                        category="storage",
                        severity=sev,
                        title="APEX Storage Low",
                        message=f"APEX — Your laptop storage is almost full on {mount}. Only {free_gb:.1f} GB available ({pct_used:.1f}% used).",
                        metric_value=f"{free_gb:.1f} GB free ({mount})",
                        dedup_key=f"storage_{mount}",
                        cooldown_sec=max(cooldown_sec, 1800.0),
                        prefs=prefs,
                        now=now,
                    )
                    if a:
                        emitted.append(a)

        # 4. RAM & CPU monitoring
        mem = report.get("memory") or {}
        ram_pct = float(mem.get("percent", 0.0))
        if prefs.perf_alerts_enabled and ram_pct >= prefs.memory_high_percent:
            top = (report.get("heavy_processes") or [{}])[0]
            top_note = f" Top process: {top.get('name', 'unknown')} ({top.get('memory_mb', 0)} MB)." if top else ""
            a = self._persist_and_emit(
                category="memory",
                severity="warning",
                title="APEX High Memory Usage",
                message=f"APEX — High memory usage detected ({ram_pct:.1f}%, {mem.get('used_gb')} / {mem.get('total_gb')} GB).{top_note}",
                metric_value=f"{ram_pct:.1f}%",
                dedup_key="memory_high",
                cooldown_sec=cooldown_sec,
                prefs=prefs,
                now=now,
            )
            if a:
                emitted.append(a)

        cpu_pct = float((report.get("cpu") or {}).get("percent", 0.0))
        if cpu_pct >= prefs.cpu_high_percent:
            self._high_cpu_streak += 1
        else:
            self._high_cpu_streak = 0
        if prefs.perf_alerts_enabled and self._high_cpu_streak >= 2:
            a = self._persist_and_emit(
                category="cpu",
                severity="warning",
                title="APEX High CPU Load",
                message=f"APEX — CPU utilization has remained high ({cpu_pct:.1f}%).",
                metric_value=f"{cpu_pct:.1f}%",
                dedup_key="cpu_high",
                cooldown_sec=cooldown_sec,
                prefs=prefs,
                now=now,
            )
            if a:
                emitted.append(a)

        # 5. Active-session Rest Reminder (no medical/eye-strain claims)
        if prefs.rest_reminder_enabled and time.monotonic() >= self._rest_snoozed_until:
            idle_sec = read_desktop_idle_seconds()
            if idle_sec is not None and idle_sec >= 600.0:
                # User stepped away for >= 10 min; reset continuous active timer
                self._active_session_start = time.monotonic()
            else:
                active_mins = int((time.monotonic() - self._active_session_start) / 60.0)
                if active_mins >= max(10, prefs.rest_interval_minutes):
                    a = self._persist_and_emit(
                        category="rest",
                        severity="info",
                        title="APEX Break Reminder",
                        message="APEX — You have been using your laptop for a long time. Consider taking a short break.",
                        metric_value=f"{active_mins} min active",
                        dedup_key="rest_reminder",
                        cooldown_sec=max(10, prefs.rest_interval_minutes) * 60.0,
                        prefs=prefs,
                        now=now,
                    )
                    if a:
                        emitted.append(a)
                        self._active_session_start = time.monotonic()

        return emitted

    def list_alerts(self, limit: int = 40) -> list[dict[str, Any]]:
        with self.db._lock:
            conn = self.db.connect()
            rows = conn.execute(
                """
                SELECT alert_id, category, severity, title, message, metric_value, created_at, acknowledged, delivered_devices_json
                FROM health_alerts
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, min(200, limit)),),
            ).fetchall()
        return [
            {
                "alert_id": r["alert_id"],
                "category": r["category"],
                "severity": r["severity"],
                "title": r["title"],
                "message": r["message"],
                "metric_value": r["metric_value"],
                "created_at": r["created_at"],
                "acknowledged": bool(r["acknowledged"]),
                "delivered_devices": json.loads(r["delivered_devices_json"] or "[]"),
            }
            for r in rows
        ]

    def get_pending_alerts_for_device(self, device_id: str, limit: int = 25) -> list[dict[str, Any]]:
        """Return alerts that have not yet been delivered to this paired phone."""
        alerts = self.list_alerts(limit=max(limit, 50))
        pending: list[dict[str, Any]] = []
        for a in reversed(alerts):  # oldest-first delivery
            if device_id not in a["delivered_devices"]:
                pending.append(a)
        return pending[-limit:]

    def mark_alerts_delivered(self, device_id: str, alert_ids: list[str]) -> int:
        if not device_id or not alert_ids:
            return 0
        updated = 0
        with self.db._lock:
            conn = self.db.connect()
            for aid in alert_ids:
                row = conn.execute(
                    "SELECT delivered_devices_json FROM health_alerts WHERE alert_id = ?",
                    (aid,),
                ).fetchone()
                if row is None:
                    continue
                devices = json.loads(row["delivered_devices_json"] or "[]")
                if device_id not in devices:
                    devices.append(device_id)
                    conn.execute(
                        "UPDATE health_alerts SET delivered_devices_json = ? WHERE alert_id = ?",
                        (json.dumps(devices), aid),
                    )
                    updated += 1
            conn.commit()
        return updated

    def acknowledge_alerts(self, alert_ids: list[str] | None = None) -> int:
        with self.db._lock:
            conn = self.db.connect()
            if alert_ids:
                placeholders = ",".join("?" for _ in alert_ids)
                cur = conn.execute(
                    f"UPDATE health_alerts SET acknowledged = 1 WHERE alert_id IN ({placeholders})",
                    tuple(alert_ids),
                )
            else:
                cur = conn.execute("UPDATE health_alerts SET acknowledged = 1 WHERE acknowledged = 0")
            conn.commit()
            return int(cur.rowcount or 0)

    def clear_alerts(self, alert_ids: list[str] | None = None) -> int:
        with self.db._lock:
            conn = self.db.connect()
            if alert_ids:
                placeholders = ",".join("?" for _ in alert_ids)
                cur = conn.execute(
                    f"DELETE FROM health_alerts WHERE alert_id IN ({placeholders})",
                    tuple(alert_ids),
                )
            else:
                cur = conn.execute("DELETE FROM health_alerts")
            conn.commit()
            return int(cur.rowcount or 0)

    def emit_custom_alert(
        self,
        *,
        category: str,
        severity: str,
        title: str,
        message: str,
        metric_value: str = "",
    ) -> HealthAlert:
        """Persist and dispatch a custom notification alert (e.g. from AutomationScheduler)."""
        now = datetime.now(self.timezone)
        alert = HealthAlert(
            alert_id=f"alt_{uuid.uuid4().hex[:16]}",
            category=category,
            severity=severity,
            title=title,
            message=message,
            metric_value=metric_value,
            created_at=now.isoformat(timespec="seconds"),
        )
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO health_alerts
                (alert_id, category, severity, title, message, metric_value, created_at, acknowledged, delivered_devices_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, '[]')
                """,
                (alert.alert_id, alert.category, alert.severity, alert.title, alert.message, alert.metric_value, alert.created_at),
            )
            conn.commit()
        if self.on_alert:
            try:
                self.on_alert(alert)
            except Exception:
                pass
        return alert

    def create_test_alert(self, message: str = "Test laptop health notification from APEX.") -> HealthAlert:
        """Emit an explicit diagnostic notification for end-to-end phone notification testing."""
        now = datetime.now(self.timezone)
        alert = HealthAlert(
            alert_id=f"alt_{uuid.uuid4().hex[:16]}",
            category="system_test",
            severity="info",
            title="APEX Laptop Notification Test",
            message=message,
            metric_value="Verified",
            created_at=now.isoformat(timespec="seconds"),
        )
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO health_alerts
                (alert_id, category, severity, title, message, metric_value, created_at, acknowledged, delivered_devices_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, '[]')
                """,
                (alert.alert_id, alert.category, alert.severity, alert.title, alert.message, alert.metric_value, alert.created_at),
            )
            conn.commit()
        if self.on_alert:
            try:
                self.on_alert(alert)
            except Exception:
                pass
        return alert

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="ApexHealthMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.evaluate_once()
            except Exception:
                logger.exception("Health monitor evaluation failed")
            self._stop_event.wait(self.poll_interval_sec)
