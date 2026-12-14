"""Real, verifiable Asia/Kolkata midnight auto-deletion for daily conversation history."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from app.config import TEMP_DIR
from memory.database import DatabaseManager

logger = logging.getLogger("apex.memory.cleanup")


@dataclass(frozen=True)
class CleanupReport:
    ran: bool
    reason: str
    cutoff_date: str
    deleted_conversations: int
    deleted_messages: int
    deleted_attachments: int
    deleted_temp_files: int
    executed_at: str


class DailyCleanupService:
    """Deletes previous days' conversation history & temp files at 12:00 AM Asia/Kolkata.

    NEVER touches personal_memory, app_state, config, assets, models, or user documents.
    """

    def __init__(
        self,
        db: DatabaseManager,
        temp_dir: Path | None = None,
        timezone_name: str = "Asia/Kolkata",
        default_enabled: bool = True,
    ) -> None:
        self.db = db
        self.temp_dir = (temp_dir or TEMP_DIR).resolve()
        self.timezone = ZoneInfo(timezone_name)
        self.default_enabled = default_enabled

    def is_enabled(self) -> bool:
        val = self.db.get_state("auto_cleanup_enabled")
        if val is None:
            return self.default_enabled
        return val.lower() == "true"

    def set_enabled(self, enabled: bool) -> None:
        self.db.set_state("auto_cleanup_enabled", "true" if enabled else "false")

    def run_cleanup(self, now_override: Optional[datetime] = None, force: bool = False) -> CleanupReport:
        """Delete all conversation records, messages, summaries, and temp files older than today_local."""
        now_local = now_override.astimezone(self.timezone) if now_override else datetime.now(self.timezone)
        today_str = now_local.date().isoformat()
        now_iso = now_local.isoformat(timespec="seconds")

        if not force and not self.is_enabled():
            return CleanupReport(
                ran=False,
                reason="disabled",
                cutoff_date=today_str,
                deleted_conversations=0,
                deleted_messages=0,
                deleted_attachments=0,
                deleted_temp_files=0,
                executed_at=now_iso,
            )

        deleted_msgs = 0
        deleted_convs = 0
        deleted_atts = 0
        deleted_files = 0
        attachment_paths: list[Path] = []

        with self.db._lock:
            conn = self.db.connect()
            # 1. Collect temp attachment paths from previous days before deleting DB rows
            att_rows = conn.execute(
                "SELECT file_path FROM attachments WHERE local_date < ?",
                (today_str,),
            ).fetchall()
            for r in att_rows:
                attachment_paths.append(Path(str(r["file_path"])))

            # Also collect attachments linked to conversations from previous days
            att_conv_rows = conn.execute(
                """
                SELECT a.file_path FROM attachments a
                JOIN conversations c ON c.id = a.conversation_id
                WHERE c.local_date < ?
                """,
                (today_str,),
            ).fetchall()
            for r in att_conv_rows:
                attachment_paths.append(Path(str(r["file_path"])))

            # 2. Delete previous days' messages (explicitly + cascade)
            cur_m = conn.execute(
                """
                DELETE FROM messages
                WHERE local_date < ?
                   OR conversation_id IN (SELECT id FROM conversations WHERE local_date < ?)
                """,
                (today_str, today_str),
            )
            deleted_msgs = cur_m.rowcount

            # 3. Delete previous days' attachments rows
            cur_a = conn.execute("DELETE FROM attachments WHERE local_date < ?", (today_str,))
            deleted_atts = cur_a.rowcount

            # 4. Delete previous days' conversations (including summaries)
            cur_c = conn.execute("DELETE FROM conversations WHERE local_date < ?", (today_str,))
            deleted_convs = cur_c.rowcount
            conn.commit()

        # 5. Unlink recorded attachment files ONLY if safely inside self.temp_dir
        seen_paths: set[Path] = set()
        for p in attachment_paths:
            try:
                rp = p.resolve()
                if rp in seen_paths:
                    continue
                seen_paths.add(rp)
                if rp.is_file() and self._is_inside_temp_dir(rp):
                    rp.unlink()
                    deleted_files += 1
            except OSError as exc:
                logger.warning("Could not delete attachment %s: %s", p, exc)

        # 6. Clean orphaned files inside temp_dir created before today_local
        if self.temp_dir.is_dir():
            for item in self.temp_dir.rglob("*"):
                if not item.is_file():
                    continue
                try:
                    mtime_local = datetime.fromtimestamp(item.stat().st_mtime, tz=self.timezone).date().isoformat()
                    if mtime_local < today_str:
                        item.unlink()
                        deleted_files += 1
                except OSError:
                    pass

        self.db.set_state("last_cleanup_date", today_str)
        self.db.set_state("last_cleanup_at", now_iso)
        logger.info(
            "Midnight cleanup complete (cutoff=%s): convs=%d msgs=%d atts=%d files=%d",
            today_str,
            deleted_convs,
            deleted_msgs,
            deleted_atts,
            deleted_files,
        )
        return CleanupReport(
            ran=True,
            reason="ok",
            cutoff_date=today_str,
            deleted_conversations=deleted_convs,
            deleted_messages=deleted_msgs,
            deleted_attachments=deleted_atts,
            deleted_temp_files=deleted_files,
            executed_at=now_iso,
        )

    def run_overdue_on_startup(self, now_override: Optional[datetime] = None) -> CleanupReport:
        """Execute overdue cleanup on startup if computer was off across midnight."""
        now_local = now_override.astimezone(self.timezone) if now_override else datetime.now(self.timezone)
        today_str = now_local.date().isoformat()
        last_date = self.db.get_state("last_cleanup_date")

        if not self.is_enabled():
            return CleanupReport(False, "disabled", today_str, 0, 0, 0, 0, now_local.isoformat(timespec="seconds"))

        # Run if we never cleaned today or if older conversations exist in SQLite
        has_stale = False
        with self.db._lock:
            conn = self.db.connect()
            row = conn.execute(
                "SELECT 1 FROM conversations WHERE local_date < ? LIMIT 1",
                (today_str,),
            ).fetchone()
            msg_row = conn.execute(
                "SELECT 1 FROM messages WHERE local_date < ? LIMIT 1",
                (today_str,),
            ).fetchone()
            has_stale = bool(row or msg_row)

        if last_date != today_str or has_stale:
            return self.run_cleanup(now_override=now_local, force=False)

        return CleanupReport(False, "already_clean_today", today_str, 0, 0, 0, 0, now_local.isoformat(timespec="seconds"))

    def seconds_until_next_midnight(self, now_override: Optional[datetime] = None) -> float:
        now_local = now_override.astimezone(self.timezone) if now_override else datetime.now(self.timezone)
        next_midnight = (now_local + timedelta(days=1)).replace(hour=0, minute=0, second=2, microsecond=0)
        return max(1.0, (next_midnight - now_local).total_seconds())

    def _is_inside_temp_dir(self, path: Path) -> bool:
        try:
            path.relative_to(self.temp_dir)
            return True
        except ValueError:
            return False


class MidnightCleanupScheduler:
    """Background daemon timer firing at 12:00 AM Asia/Kolkata."""

    def __init__(
        self,
        cleanup_service: DailyCleanupService,
        on_cleaned: Optional[Callable[[CleanupReport], None]] = None,
    ) -> None:
        self.service = cleanup_service
        self.on_cleaned = on_cleaned
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="ApexMidnightCleanup", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            wait_sec = self.service.seconds_until_next_midnight()
            # Sleep in chunks or Event.wait so shutdown is instant
            triggered_stop = self._stop_event.wait(timeout=wait_sec)
            if triggered_stop:
                break
            report = self.service.run_cleanup()
            if self.on_cleaned:
                try:
                    self.on_cleaned(report)
                except Exception:
                    pass
