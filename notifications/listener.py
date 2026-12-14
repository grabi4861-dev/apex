"""Privacy-aware Linux D-Bus desktop notification reader."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Optional

from memory.database import DatabaseManager

logger = logging.getLogger("apex.notifications.listener")


@dataclass(frozen=True)
class DesktopNotification:
    app_name: str
    summary: str
    body: str
    received_at: str


class NotificationListener:
    """Monitors org.freedesktop.Notifications via dbus-monitor when enabled by user."""

    def __init__(self, db: DatabaseManager | None = None, max_items: int = 50) -> None:
        self.db = db
        self._items: deque[DesktopNotification] = deque(maxlen=max_items)
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.enabled = False
        self.redact_body = True

        if self.db is not None:
            self.enabled = self.db.get_state("notifications_enabled") == "true"
            redact_val = self.db.get_state("notifications_redact_body")
            self.redact_body = True if redact_val is None else (redact_val == "true")

    def set_privacy(self, enabled: bool, redact_body: bool) -> None:
        self.enabled = enabled
        self.redact_body = redact_body
        if self.db is not None:
            self.db.set_state("notifications_enabled", "true" if enabled else "false")
            self.db.set_state("notifications_redact_body", "true" if redact_body else "false")
        if enabled:
            self.start()
        else:
            self.stop()

    def record_notification(self, app_name: str, summary: str, body: str) -> None:
        if not self.enabled:
            return
        safe_body = "[REDACTED BY PRIVACY SETTING]" if self.redact_body else body[:300]
        entry = DesktopNotification(
            app_name=app_name[:80],
            summary=summary[:160],
            body=safe_body,
            received_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        )
        with self._lock:
            self._items.appendleft(entry)

    def list_notifications(self) -> list[DesktopNotification]:
        with self._lock:
            return list(self._items)

    def start(self) -> bool:
        if not self.enabled:
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        if not shutil.which("dbus-monitor"):
            logger.info("dbus-monitor unavailable; notification stream passive.")
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._watch_loop, name="ApexNotifyWatch", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _watch_loop(self) -> None:
        try:
            self._proc = subprocess.Popen(
                [
                    "dbus-monitor",
                    "--session",
                    "interface='org.freedesktop.Notifications',member='Notify'",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            assert self._proc.stdout is not None
            strings: list[str] = []
            collecting = False
            for line in self._proc.stdout:
                if self._stop.is_set():
                    break
                stripped = line.strip()
                if "member=Notify" in stripped:
                    collecting = True
                    strings = []
                    continue
                if collecting and stripped.startswith("string "):
                    val = stripped.split("string ", 1)[1].strip().strip('"')
                    strings.append(val)
                    if len(strings) >= 4:
                        self.record_notification(strings[0], strings[2], strings[3])
                        collecting = False
        except Exception as exc:
            logger.debug("Notification monitor exited: %s", exc)
