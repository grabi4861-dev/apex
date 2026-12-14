"""Voice playback interruption (barge-in) controller."""

from __future__ import annotations

import threading


class VoiceInterruptController:
    """Thread-safe signal for stopping active TTS playback or voice capture."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._speaking = threading.Event()

    def mark_speaking(self, active: bool) -> None:
        if active:
            self._stop_event.clear()
            self._speaking.set()
        else:
            self._speaking.clear()

    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def request_interrupt(self) -> None:
        """Immediately signal active speech output to stop."""
        self._stop_event.set()

    def clear(self) -> None:
        self._stop_event.clear()

    def should_stop(self) -> bool:
        return self._stop_event.is_set()
