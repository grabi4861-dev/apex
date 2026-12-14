"""Structured voice pipeline event diagnostics and status tracking."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger("apex.voice.diagnostics")


@dataclass(frozen=True)
class VoiceDiagnosticEvent:
    timestamp: str
    event: str
    detail: str
    level: str = "INFO"


class VoiceDiagnosticsRecorder:
    """Thread-safe ring buffer and logger for structured voice pipeline milestones."""

    def __init__(self, max_events: int = 120) -> None:
        self._events: deque[VoiceDiagnosticEvent] = deque(maxlen=max_events)
        self._lock = threading.Lock()
        self.last_error: str = ""
        self.last_transcript: str = ""
        self.last_executed_command: str = ""
        self.last_stage: str = "SLEEPING"
        self.last_command_ms: float = 0.0
        self.last_timings: dict[str, float] = {}
        self.on_event: Optional[Callable[[VoiceDiagnosticEvent], None]] = None

    def record_timings(self, timings: dict[str, float]) -> None:
        with self._lock:
            self.last_timings = dict(timings)
            if "total_ms" in timings:
                self.last_command_ms = float(timings["total_ms"])
        summary = " ".join(f"{k}={v:.1f}ms" for k, v in timings.items())
        self.record("TIMING", summary)

    def record(self, event: str, detail: str = "", level: str = "INFO") -> VoiceDiagnosticEvent:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        entry = VoiceDiagnosticEvent(timestamp=ts, event=event, detail=detail, level=level)
        with self._lock:
            self._events.appendleft(entry)
            if level in ("ERROR", "WARNING") and detail:
                self.last_error = f"[{ts}] {event}: {detail}"
            if event == "SPEECH_TRANSCRIBED" and detail:
                self.last_transcript = detail
            elif event in ("ACTION_SELECTED", "ACTION_EXECUTED") and detail:
                self.last_executed_command = detail
            elif event == "STAGE_CHANGED" and detail:
                self.last_stage = detail

        msg = f"{event}" + (f" | {detail}" if detail else "")
        if level == "ERROR":
            logger.error(msg)
        elif level == "WARNING":
            logger.warning(msg)
        else:
            logger.info(msg)

        if self.on_event:
            try:
                self.on_event(entry)
            except Exception:
                pass
        return entry

    def clear_error(self) -> None:
        with self._lock:
            self.last_error = ""

    def recent_events(self, limit: int = 40) -> list[VoiceDiagnosticEvent]:
        with self._lock:
            return list(self._events)[:limit]
