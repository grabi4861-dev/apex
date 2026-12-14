"""Cross-platform native desktop notification dispatcher and history store for APEX."""

from __future__ import annotations

import logging
import platform
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from app.config import ASSETS_DIR, LOGO_PATH

logger = logging.getLogger("apex.notifications.desktop")


@dataclass(frozen=True)
class DesktopAlertEntry:
    alert_id: str
    category: str
    severity: str  # info | warning | critical
    title: str
    message: str
    timestamp: str
    delivered: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DesktopNotificationDispatcher:
    """Dispatches non-blocking native OS notifications on Linux, Windows, and macOS with deduplication."""

    def __init__(self, timezone_name: str = "Asia/Kolkata", max_history: int = 100) -> None:
        self.timezone = ZoneInfo(timezone_name)
        self._lock = threading.Lock()
        self._last_sent: dict[str, float] = {}
        self._history: deque[DesktopAlertEntry] = deque(maxlen=max_history)
        self._tray_fallback: Optional[Callable[[str, str, str], None]] = None
        self.on_entry_added: Optional[Callable[[DesktopAlertEntry], None]] = None
        self.enabled: bool = True

    def set_tray_fallback(self, fn: Optional[Callable[[str, str, str], None]]) -> None:
        self._tray_fallback = fn

    def list_history(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return [e.to_dict() for e in list(self._history)[:max(1, limit)]]

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()

    def notify(
        self,
        *,
        category: str,
        title: str,
        message: str,
        severity: str = "info",
        dedup_key: str = "",
        cooldown_sec: float = 2.0,
    ) -> Optional[DesktopAlertEntry]:
        if not self.enabled:
            return None
        now_m = time.monotonic()
        key = dedup_key or f"{category}:{title}:{message}"
        with self._lock:
            last = self._last_sent.get(key)
            if last is not None and (now_m - last) < cooldown_sec:
                return None
            self._last_sent[key] = now_m

        ts = datetime.now(self.timezone).isoformat(timespec="seconds")
        delivered = self._send_native_sync(title=title, message=message, severity=severity)
        entry = DesktopAlertEntry(
            alert_id=f"dsk_{int(time.time() * 1000)}_{len(self._history)}",
            category=category,
            severity=severity,
            title=title,
            message=message,
            timestamp=ts,
            delivered=delivered,
        )
        with self._lock:
            self._history.appendleft(entry)
        if self.on_entry_added:
            try:
                self.on_entry_added(entry)
            except Exception:
                pass
        return entry

    def notify_async(
        self,
        *,
        category: str,
        title: str,
        message: str,
        severity: str = "info",
        dedup_key: str = "",
        cooldown_sec: float = 2.0,
    ) -> None:
        threading.Thread(
            target=self.notify,
            kwargs={
                "category": category,
                "title": title,
                "message": message,
                "severity": severity,
                "dedup_key": dedup_key,
                "cooldown_sec": cooldown_sec,
            },
            name="ApexDesktopNotify",
            daemon=True,
        ).start()

    def _send_native_sync(self, *, title: str, message: str, severity: str) -> bool:
        sys_name = platform.system().lower()
        sent = False
        try:
            if sys_name == "linux" and shutil.which("notify-send"):
                urgency = "critical" if severity == "critical" else ("normal" if severity == "warning" else "low")
                icon_path = ASSETS_DIR / "apex_icon.png"
                if not icon_path.is_file():
                    icon_path = LOGO_PATH
                cmd = ["notify-send", "-a", "APEX", "-u", urgency]
                if icon_path.is_file():
                    cmd.extend(["-i", str(icon_path)])
                cmd.extend([title, message])
                proc = subprocess.run(cmd, capture_output=True, timeout=3, check=False)
                sent = proc.returncode == 0
            elif sys_name in ("windows", "darwin"):
                from platform_adapters import get_platform_adapter

                res = get_platform_adapter().send_desktop_notification(title, message)
                sent = bool(res.get("sent"))
        except Exception as exc:
            logger.debug("Native OS notification failed: %s", exc)

        if not sent and self._tray_fallback is not None:
            try:
                self._tray_fallback(title, message, severity)
                sent = True
            except Exception:
                pass
        return sent
