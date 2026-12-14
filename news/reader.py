"""Interactive TTS news briefing reader supporting pause, resume, skip/next, and stop."""

from __future__ import annotations

import logging
import re
import threading
from typing import Callable, Optional

from news.collector import NewsArticle
from voice.text_to_speech import TextToSpeechEngine

logger = logging.getLogger("apex.news.reader")

_URL_RE = re.compile(r"https?://\S+")


def format_story_for_speech(story: NewsArticle, index: int, total: int, include_url: bool = False) -> str:
    """Format a news story cleanly for natural spoken playback without long URLs."""
    title = _URL_RE.sub("", story.title).strip()
    summary = _URL_RE.sub("", story.summary).strip()
    why = _URL_RE.sub("", story.why_it_matters).strip() if story.why_it_matters else ""
    parts = [
        f"Story {index} of {total}, from {story.source_name}.",
        title,
    ]
    if summary:
        parts.append(summary)
    if why:
        parts.append(f"Why this matters: {why}")
    if include_url and story.link:
        parts.append(f"Source link: {story.link}")
    return " ".join(parts)


class NewsSpeechReader:
    """Manages sequential TTS playback of news stories with pause, resume, next, and stop controls."""

    def __init__(self, tts: Optional[TextToSpeechEngine] = None) -> None:
        self.tts = tts or TextToSpeechEngine()
        self._stories: list[NewsArticle] = []
        self._index: int = 0
        self._state: str = "IDLE"  # IDLE | READING | PAUSED | COMPLETED | STOPPED
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()  # set when NOT paused
        self._pause_event.set()
        self._skip_requested = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self.on_story_changed: Optional[Callable[[int, NewsArticle], None]] = None
        self.on_state_changed: Optional[Callable[[str], None]] = None

    @property
    def state(self) -> str:
        return self._state

    @property
    def current_index(self) -> int:
        return self._index

    def current_story(self) -> Optional[NewsArticle]:
        if 0 <= self._index < len(self._stories):
            return self._stories[self._index]
        return None

    def status(self) -> dict[str, object]:
        cur = self.current_story()
        return {
            "state": self._state,
            "index": self._index + 1 if cur else 0,
            "total": len(self._stories),
            "current_title": cur.title if cur else "",
            "current_source": cur.source_name if cur else "",
        }

    def _set_state(self, state: str) -> None:
        self._state = state
        if self.on_state_changed:
            try:
                self.on_state_changed(state)
            except Exception:
                pass

    def start(self, stories: list[NewsArticle], include_urls: bool = False) -> dict[str, object]:
        self.stop()
        if not stories:
            return {"ok": False, "error": "No news stories available to read."}
        with self._lock:
            self._stories = list(stories)
            self._index = 0
            self._stop_event.clear()
            self._skip_requested.clear()
            self._pause_event.set()
            self._set_state("READING")
            self._thread = threading.Thread(
                target=self._run,
                args=(include_urls,),
                name="ApexNewsReader",
                daemon=True,
            )
            self._thread.start()
        return {"ok": True, "state": "READING", "total": len(self._stories)}

    def pause(self) -> dict[str, object]:
        if self._state != "READING":
            return {"ok": False, "state": self._state, "message": "News reader is not currently reading."}
        self._pause_event.clear()
        self.tts.interrupt.request_interrupt()
        self._set_state("PAUSED")
        return {"ok": True, "state": "PAUSED", **self.status()}

    def resume(self) -> dict[str, object]:
        if self._state != "PAUSED":
            return {"ok": False, "state": self._state, "message": "News reader is not paused."}
        self._pause_event.set()
        self._set_state("READING")
        return {"ok": True, "state": "READING", **self.status()}

    def next_story(self) -> dict[str, object]:
        if not self._stories:
            return {"ok": False, "error": "No news briefing is active."}
        self._skip_requested.set()
        self.tts.interrupt.request_interrupt()
        self._pause_event.set()
        return {"ok": True, "action": "next", **self.status()}

    def stop(self) -> dict[str, object]:
        self._stop_event.set()
        self._pause_event.set()
        self.tts.interrupt.request_interrupt()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        if self._state == "READING" or self._state == "PAUSED":
            self._set_state("STOPPED")
        return {"ok": True, "state": self._state}

    def _run(self, include_urls: bool) -> None:
        total = len(self._stories)
        try:
            while not self._stop_event.is_set() and self._index < total:
                self._pause_event.wait(timeout=0.5)
                if self._stop_event.is_set():
                    break
                if not self._pause_event.is_set():
                    continue

                self._skip_requested.clear()
                story = self._stories[self._index]
                if self.on_story_changed:
                    try:
                        self.on_story_changed(self._index, story)
                    except Exception:
                        pass

                spoken = format_story_for_speech(story, self._index + 1, total, include_url=include_urls)
                self.tts.speak(spoken)

                if self._stop_event.is_set():
                    break
                if not self._pause_event.is_set() and not self._skip_requested.is_set():
                    # Paused mid-story; wait until resumed and advance or replay cleanly
                    while not self._pause_event.is_set() and not self._stop_event.is_set():
                        self._stop_event.wait(0.2)
                    if self._stop_event.is_set():
                        break
                    if not self._skip_requested.is_set():
                        continue

                self._index += 1

            if not self._stop_event.is_set():
                self._set_state("COMPLETED")
        except Exception as exc:
            logger.warning("NewsSpeechReader stopped with error: %s", exc)
            self._set_state("STOPPED")
