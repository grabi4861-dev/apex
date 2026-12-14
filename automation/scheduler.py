"""Persistent Automation & Cron Scheduler backed by SQLite, systemd --user timers, and system-state triggers."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from app.config import BASE_DIR
from memory.database import DatabaseManager
from system.health_monitor import read_battery_health, read_storage_health, read_thermal_sensors

logger = logging.getLogger("apex.automation.scheduler")

MAX_AUTOMATION_JOBS = 25
ALLOWED_ACTION_TYPES = frozenset({
    "prepare_news",
    "system_summary",
    "security_check",
    "break_reminder",
    "notification",
})

_BLOCKED_UNSAFE_ACTION_RE = re.compile(
    r"\b(delete|rm\b|format|shutdown|poweroff|reboot|sudo|transfer|payment|purchase|send_message|upload|webcam)\b",
    re.IGNORECASE,
)

_WEEKDAY_MAP = {
    "mon": 0, "monday": 0,
    "tue": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2,
    "thu": 3, "thursday": 3,
    "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5,
    "sun": 6, "sunday": 6,
}


@dataclass(frozen=True)
class AutomationJob:
    job_id: str
    name: str
    schedule_type: str  # daily | weekly | once | interval | battery_low | storage_low | temp_high | network_up
    schedule_spec: str
    action_type: str
    action_payload: dict[str, Any]
    enabled: bool
    last_run_at: str
    next_run_at: str
    run_count: int
    systemd_unit: str
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "name": self.name,
            "schedule_type": self.schedule_type,
            "schedule_spec": self.schedule_spec,
            "action_type": self.action_type,
            "action_payload": self.action_payload,
            "enabled": self.enabled,
            "last_run_at": self.last_run_at,
            "next_run_at": self.next_run_at,
            "run_count": self.run_count,
            "systemd_unit": self.systemd_unit,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def compute_next_run_iso(
    schedule_type: str,
    schedule_spec: str,
    *,
    now: Optional[datetime] = None,
    timezone_name: str = "Asia/Kolkata",
) -> str:
    tz = ZoneInfo(timezone_name)
    cur = now or datetime.now(tz)
    st = schedule_type.strip().lower()
    spec = schedule_spec.strip()

    if st == "daily":
        hh, mm = _parse_hhmm(spec or "07:00")
        cand = cur.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cand <= cur:
            cand += timedelta(days=1)
        return cand.isoformat(timespec="seconds")

    if st == "weekly":
        day_part, time_part = (spec.split("@", 1) if "@" in spec else ("mon", spec or "09:00"))
        target_wd = _WEEKDAY_MAP.get(day_part.strip().lower(), 0)
        hh, mm = _parse_hhmm(time_part)
        days_ahead = (target_wd - cur.weekday()) % 7
        cand = (cur + timedelta(days=days_ahead)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cand <= cur:
            cand += timedelta(days=7)
        return cand.isoformat(timespec="seconds")

    if st == "interval":
        mins = max(1, min(1440, _parse_minutes(spec or "60")))
        return (cur + timedelta(minutes=mins)).isoformat(timespec="seconds")

    if st == "once":
        try:
            dt = datetime.fromisoformat(spec)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=tz)
            return dt.isoformat(timespec="seconds")
        except ValueError:
            mins = max(1, _parse_minutes(spec or "15"))
            return (cur + timedelta(minutes=mins)).isoformat(timespec="seconds")

    return ""


def _parse_hhmm(spec: str) -> tuple[int, int]:
    m = re.match(r"^(\d{1,2}):(\d{2})$", spec.strip())
    if not m:
        return 7, 0
    return max(0, min(23, int(m.group(1)))), max(0, min(59, int(m.group(2))))


def _parse_minutes(spec: str) -> int:
    m = re.search(r"(\d+)", spec)
    return int(m.group(1)) if m else 60


def parse_schedule_request(text: str) -> Optional[dict[str, Any]]:
    """Parse natural-language scheduling requests cleanly."""
    clean = " ".join((text or "").strip().split())
    low = clean.lower()
    if not clean or _BLOCKED_UNSAFE_ACTION_RE.search(low):
        return None

    if "battery" in low and ("below" in low or "under" in low or "drops" in low):
        m = re.search(r"(\d{1,2})\s*%?", low)
        pct = max(5, min(90, int(m.group(1)) if m else 20))
        return {
            "name": f"Battery Below {pct}% Alert",
            "schedule_type": "battery_low",
            "schedule_spec": str(pct),
            "action_type": "notification",
            "action_payload": {"message": f"Laptop battery dropped below {pct}%."},
        }

    if "storage" in low or "disk" in low:
        m = re.search(r"(\d{1,3})\s*gb", low)
        gb = max(1, min(500, int(m.group(1)) if m else 10))
        return {
            "name": f"Low Storage Alert (<{gb} GB)",
            "schedule_type": "storage_low",
            "schedule_spec": str(gb),
            "action_type": "notification",
            "action_payload": {"message": f"Free disk space is below {gb} GB."},
        }

    if "break" in low or "remind me" in low:
        m = re.search(r"every\s+(\d{1,3})\s*(?:min|minute|minutes|m\b|hour|hours|hr)", low)
        mins = 60
        if m:
            val = int(m.group(1))
            mins = val * 60 if "hour" in m.group(0) or "hr" in m.group(0) else val
        return {
            "name": f"Break Reminder (every {mins}m)",
            "schedule_type": "interval",
            "schedule_spec": f"{mins}m",
            "action_type": "break_reminder",
            "action_payload": {"message": "Time for a quick break — stretch and rest your eyes."},
        }

    if "news" in low and ("every" in low or "morning" in low or "daily" in low):
        hh, mm = 7, 0
        m_t = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", low)
        if m_t:
            hh = int(m_t.group(1))
            mm = int(m_t.group(2) or 0)
            ampm = (m_t.group(3) or "").lower()
            if ampm == "pm" and hh < 12:
                hh += 12
            elif ampm == "am" and hh == 12:
                hh = 0
        return {
            "name": "Daily Morning News Briefing",
            "schedule_type": "daily",
            "schedule_spec": f"{hh:02d}:{mm:02d}",
            "action_type": "prepare_news",
            "action_payload": {"save_document": True},
        }

    if "system usage" in low or "summarize my system" in low:
        return {
            "name": "Evening System Usage Summary",
            "schedule_type": "daily",
            "schedule_spec": "20:00",
            "action_type": "system_summary",
            "action_payload": {},
        }

    if "security update" in low or "security check" in low:
        return {
            "name": "Daily Security Posture Check",
            "schedule_type": "daily",
            "schedule_spec": "09:00",
            "action_type": "security_check",
            "action_payload": {},
        }

    return None


class AutomationScheduler:
    """Manages persistent schedules, system-state triggers, optional systemd timers, and execution logs."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        timezone_name: str = "Asia/Kolkata",
        systemd_user_dir: Optional[Path] = None,
        enable_systemd_timers: bool = True,
        on_alert: Optional[Callable[[str, str, str], None]] = None,
        action_runner: Optional[Callable[[AutomationJob], dict[str, Any]]] = None,
    ) -> None:
        self.db = db
        self.timezone_name = timezone_name
        self.systemd_user_dir = systemd_user_dir or (Path.home() / ".config" / "systemd" / "user")
        self.enable_systemd_timers = enable_systemd_timers
        self.on_alert = on_alert
        self.action_runner = action_runner
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._trigger_cooldown: dict[str, float] = {}
        self._last_network_online: Optional[bool] = None

    def start(self, interval_sec: float = 30.0) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            args=(max(5.0, interval_sec),),
            name="ApexAutomationScheduler",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def _loop(self, interval_sec: float) -> None:
        while not self._stop_event.is_set():
            try:
                self.evaluate_due_jobs()
            except Exception as exc:
                logger.debug("Automation loop tick error: %s", exc)
            self._stop_event.wait(interval_sec)

    def create_job(
        self,
        *,
        name: str,
        schedule_type: str,
        schedule_spec: str,
        action_type: str,
        action_payload: Optional[dict[str, Any]] = None,
        enabled: bool = True,
    ) -> AutomationJob:
        clean_name = " ".join(name.strip().split())[:100]
        if not clean_name:
            raise ValueError("Job name cannot be empty.")
        st = schedule_type.strip().lower()
        if st not in ("daily", "weekly", "once", "interval", "battery_low", "storage_low", "temp_high", "network_up"):
            raise ValueError(f"Unsupported schedule_type: {schedule_type}")
        act = action_type.strip().lower()
        if act not in ALLOWED_ACTION_TYPES:
            raise ValueError(f"Action '{action_type}' is not permitted for autonomous background schedules.")
        if _BLOCKED_UNSAFE_ACTION_RE.search(clean_name):
            raise ValueError("Destructive or privileged actions cannot be scheduled automatically.")

        existing = self.list_jobs()
        if len(existing) >= MAX_AUTOMATION_JOBS:
            raise ValueError(f"Maximum limit of {MAX_AUTOMATION_JOBS} scheduled jobs reached.")

        job_id = f"job_{uuid.uuid4().hex[:10]}"
        now_iso = self.db.now_iso()
        next_iso = compute_next_run_iso(st, schedule_spec, timezone_name=self.timezone_name) if enabled else ""
        payload_json = json.dumps(action_payload or {}, ensure_ascii=False)
        unit_name = f"apex-cron-{job_id}.timer" if st in ("daily", "weekly", "once") else ""

        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO automation_jobs
                (job_id, name, schedule_type, schedule_spec, action_type, action_payload, enabled, last_run_at, next_run_at, run_count, systemd_unit, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, 0, ?, ?, ?)
                """,
                (
                    job_id,
                    clean_name,
                    st,
                    schedule_spec.strip(),
                    act,
                    payload_json,
                    1 if enabled else 0,
                    next_iso,
                    unit_name,
                    now_iso,
                    now_iso,
                ),
            )
            conn.commit()

        job = self.get_job(job_id)
        assert job is not None
        if self.enable_systemd_timers and unit_name and enabled:
            self._sync_systemd_timer(job)
        return job

    def get_job(self, job_id: str) -> Optional[AutomationJob]:
        with self.db._lock:
            conn = self.db.connect()
            row = conn.execute("SELECT * FROM automation_jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def list_jobs(self) -> list[AutomationJob]:
        with self.db._lock:
            conn = self.db.connect()
            rows = conn.execute("SELECT * FROM automation_jobs ORDER BY created_at DESC").fetchall()
        return [self._row_to_job(r) for r in rows]

    def update_job(
        self,
        job_id: str,
        *,
        name: Optional[str] = None,
        schedule_spec: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> Optional[AutomationJob]:
        cur = self.get_job(job_id)
        if cur is None:
            return None
        new_name = name.strip()[:100] if name is not None and name.strip() else cur.name
        new_spec = schedule_spec.strip() if schedule_spec is not None else cur.schedule_spec
        new_en = cur.enabled if enabled is None else bool(enabled)
        next_iso = compute_next_run_iso(cur.schedule_type, new_spec, timezone_name=self.timezone_name) if new_en else ""

        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                UPDATE automation_jobs
                SET name = ?, schedule_spec = ?, enabled = ?, next_run_at = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (new_name, new_spec, 1 if new_en else 0, next_iso, self.db.now_iso(), job_id),
            )
            conn.commit()
        updated = self.get_job(job_id)
        if updated and self.enable_systemd_timers and updated.systemd_unit:
            if updated.enabled:
                self._sync_systemd_timer(updated)
            else:
                self._remove_systemd_timer(updated.job_id)
        return updated

    def pause_job(self, job_id: str) -> Optional[AutomationJob]:
        return self.update_job(job_id, enabled=False)

    def resume_job(self, job_id: str) -> Optional[AutomationJob]:
        return self.update_job(job_id, enabled=True)

    def delete_job(self, job_id: str) -> bool:
        with self.db._lock:
            conn = self.db.connect()
            cur = conn.execute("DELETE FROM automation_jobs WHERE job_id = ?", (job_id,))
            conn.commit()
            deleted = cur.rowcount > 0
        if deleted and self.enable_systemd_timers:
            self._remove_systemd_timer(job_id)
        return deleted

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.db._lock:
            conn = self.db.connect()
            rows = conn.execute(
                "SELECT id, job_id, job_name, status, summary, duration_ms, executed_at FROM automation_runs ORDER BY id DESC LIMIT ?",
                (max(1, min(200, limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    def run_job_now(self, job_id: str) -> dict[str, Any]:
        job = self.get_job(job_id)
        if job is None:
            return {"ok": False, "error": "Job not found."}
        return self._execute_job(job)

    def evaluate_due_jobs(self, *, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        """Check time-based schedules and system-state triggers, executing any due jobs."""
        tz = ZoneInfo(self.timezone_name)
        cur_dt = now or datetime.now(tz)
        results: list[dict[str, Any]] = []

        for job in self.list_jobs():
            if not job.enabled:
                continue
            due = False
            if job.schedule_type in ("daily", "weekly", "once", "interval"):
                if job.next_run_at:
                    try:
                        nxt = datetime.fromisoformat(job.next_run_at)
                        if nxt.tzinfo is None:
                            nxt = nxt.replace(tzinfo=tz)
                        due = cur_dt >= nxt
                    except ValueError:
                        due = False
            else:
                due = self._check_state_trigger(job)

            if due:
                results.append(self._execute_job(job, now=cur_dt))
        return results

    def _check_state_trigger(self, job: AutomationJob) -> bool:
        now_m = time.monotonic()
        if (now_m - self._trigger_cooldown.get(job.job_id, 0.0)) < 600.0:
            return False
        st = job.schedule_type
        try:
            thr = float(job.schedule_spec or 0)
        except ValueError:
            thr = 0.0

        fired = False
        if st == "battery_low":
            bat = read_battery_health()
            if bat.get("available") and not bat.get("plugged") and float(bat.get("percent", 100)) <= (thr or 20.0):
                fired = True
        elif st == "storage_low":
            disks = read_storage_health()
            if disks and float(disks[0].get("free_gb", 999)) <= (thr or 10.0):
                fired = True
        elif st == "temp_high":
            therm = read_thermal_sensors()
            if therm.get("available") and therm.get("max_cpu_c") is not None and float(therm["max_cpu_c"]) >= (thr or 85.0):
                fired = True
        elif st == "network_up":
            online = self._probe_network_up()
            if self._last_network_online is False and online:
                fired = True
            self._last_network_online = online

        if fired:
            self._trigger_cooldown[job.job_id] = now_m
        return fired

    @staticmethod
    def _probe_network_up() -> bool:
        import socket

        try:
            s = socket.create_connection(("1.1.1.1", 53), timeout=1.2)
            s.close()
            return True
        except OSError:
            return False

    def _execute_job(self, job: AutomationJob, *, now: Optional[datetime] = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        tz = ZoneInfo(self.timezone_name)
        cur_dt = now or datetime.now(tz)
        status = "ok"
        summary = ""
        try:
            if self.action_runner is not None:
                res = self.action_runner(job)
                summary = str(res.get("summary") or res.get("message") or "Executed.")
                if res.get("ok") is False:
                    status = "failed"
            else:
                summary = self._run_builtin_action(job)
        except Exception as exc:
            status = "failed"
            summary = f"Error: {exc}"

        dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        exec_iso = cur_dt.isoformat(timespec="seconds")
        disable_after = job.schedule_type == "once"
        next_iso = "" if disable_after else compute_next_run_iso(
            job.schedule_type, job.schedule_spec, now=cur_dt, timezone_name=self.timezone_name
        )

        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                UPDATE automation_jobs
                SET last_run_at = ?, next_run_at = ?, run_count = run_count + 1,
                    enabled = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (exec_iso, next_iso, 0 if disable_after else (1 if job.enabled else 0), exec_iso, job.job_id),
            )
            conn.execute(
                """
                INSERT INTO automation_runs (job_id, job_name, status, summary, duration_ms, executed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (job.job_id, job.name, status, summary, dur_ms, exec_iso),
            )
            conn.commit()

        if self.on_alert and summary:
            try:
                self.on_alert(job.action_type, job.name, summary)
            except Exception:
                pass
        return {"ok": status == "ok", "job_id": job.job_id, "status": status, "summary": summary, "duration_ms": dur_ms}

    def _run_builtin_action(self, job: AutomationJob) -> str:
        act = job.action_type
        if act in ("break_reminder", "notification"):
            msg = str(job.action_payload.get("message") or job.name)
            return msg
        if act == "system_summary":
            bat = read_battery_health()
            disks = read_storage_health()
            free_gb = disks[0]["free_gb"] if disks else "--"
            bat_txt = f"{bat.get('percent')}%" if bat.get("available") else "AC"
            return f"System summary: Battery {bat_txt}, Root disk {free_gb} GB free."
        if act == "security_check":
            from security.cyber_tools import run_local_security_audit

            audit = run_local_security_audit()
            return f"Security posture check complete ({len(audit.get('findings') or [])} findings)."
        if act == "prepare_news":
            from news.collector import fetch_news
            from news.documents import create_and_open_news_document
            from news.summarizer import build_daily_briefing

            arts = fetch_news(limit_per_feed=3)
            briefing = build_daily_briefing(arts)
            doc = create_and_open_news_document(briefing, open_in_editor=False)
            return f"Prepared news briefing ({len(arts)} stories) -> {doc.get('filename', 'done')}."
        return f"Executed {act}"

    def _sync_systemd_timer(self, job: AutomationJob) -> None:
        """Create a lightweight systemd --user .timer + .service for daily/weekly/once persistence."""
        try:
            self.systemd_user_dir.mkdir(parents=True, exist_ok=True)
            base_name = f"apex-cron-{job.job_id}"
            svc_path = self.systemd_user_dir / f"{base_name}.service"
            tmr_path = self.systemd_user_dir / f"{base_name}.timer"
            py = str((BASE_DIR / ".venv" / "bin" / "python").resolve())
            if not Path(py).exists():
                py = sys.executable

            svc_content = (
                "[Unit]\n"
                f"Description=APEX Scheduled Job: {job.name}\n\n"
                "[Service]\n"
                "Type=oneshot\n"
                f"WorkingDirectory={BASE_DIR.resolve()}\n"
                f"ExecStart={py} {(BASE_DIR / 'main.py').resolve()} --run-job {job.job_id}\n"
            )
            on_cal = self._systemd_on_calendar(job.schedule_type, job.schedule_spec)
            if not on_cal:
                return
            tmr_content = (
                "[Unit]\n"
                f"Description=APEX Timer: {job.name}\n\n"
                "[Timer]\n"
                f"OnCalendar={on_cal}\n"
                "Persistent=true\n\n"
                "[Install]\n"
                "WantedBy=timers.target\n"
            )
            svc_path.write_text(svc_content, encoding="utf-8")
            tmr_path.write_text(tmr_content, encoding="utf-8")
            if shutil.which("systemctl"):
                subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=4, check=False)
                subprocess.run(["systemctl", "--user", "enable", "--now", f"{base_name}.timer"], capture_output=True, timeout=4, check=False)
        except Exception as exc:
            logger.debug("systemd timer sync skipped: %s", exc)

    def _remove_systemd_timer(self, job_id: str) -> None:
        base_name = f"apex-cron-{job_id}"
        try:
            if shutil.which("systemctl"):
                subprocess.run(["systemctl", "--user", "disable", "--now", f"{base_name}.timer"], capture_output=True, timeout=4, check=False)
            for ext in (".timer", ".service"):
                p = self.systemd_user_dir / f"{base_name}{ext}"
                if p.is_file():
                    p.unlink()
        except Exception:
            pass

    @staticmethod
    def _systemd_on_calendar(schedule_type: str, spec: str) -> str:
        st = schedule_type.strip().lower()
        if st == "daily":
            hh, mm = _parse_hhmm(spec)
            return f"*-*-* {hh:02d}:{mm:02d}:00"
        if st == "weekly":
            day_part, time_part = (spec.split("@", 1) if "@" in spec else ("mon", spec))
            hh, mm = _parse_hhmm(time_part)
            day_abbr = day_part.strip()[:3].title()
            return f"{day_abbr} *-*-* {hh:02d}:{mm:02d}:00"
        return ""

    @staticmethod
    def _row_to_job(row: Any) -> AutomationJob:
        try:
            payload = json.loads(row["action_payload"] or "{}")
        except Exception:
            payload = {}
        return AutomationJob(
            job_id=row["job_id"],
            name=row["name"],
            schedule_type=row["schedule_type"],
            schedule_spec=row["schedule_spec"],
            action_type=row["action_type"],
            action_payload=payload,
            enabled=bool(row["enabled"]),
            last_run_at=row["last_run_at"] or "",
            next_run_at=row["next_run_at"] or "",
            run_count=int(row["run_count"] or 0),
            systemd_unit=row["systemd_unit"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
