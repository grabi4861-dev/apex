"""Hybrid AI Task Router: routes between Local Fast, Screen Vision, Browser, Offline Local, and Cloud Gemini."""

from __future__ import annotations

import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from core.brain import BrainReply
from core.fast_router import try_execute_local_fast_command
from core.intent import ModePreference
from core.local_brain import try_local_offline_answer

logger = logging.getLogger("apex.core.hybrid_router")

_SCREEN_VISION_RE = re.compile(
    r"\b(look at my screen|what is on my screen|explain what is open|what does this error mean|"
    r"explain this screen|explain this window|tell me what is happening in this window|"
    r"find (?:the )?.{1,30} button|where should i click|help me understand this screenshot|inspect (?:my )?screen)\b",
    re.IGNORECASE,
)

_BROWSER_INTENT_RE = re.compile(
    r"\b(chrome profile|work chrome|personal chrome|college profile|existing browser|"
    r"open gmail|open youtube|open whatsapp|search google for|summarize this article|"
    r"find the settings page|second search result|open browser profile)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class HybridRouteRecord:
    timestamp: str
    query_preview: str
    execution_path: str  # local_fast | screen_vision | browser_automation | cloud_gemini | local_offline
    duration_ms: float
    success: bool
    provider: str


class HybridTaskRouter:
    """Classifies tasks, executes local-first, falls back cleanly offline, and records route telemetry."""

    def __init__(self, timezone_name: str = "Asia/Kolkata") -> None:
        self.timezone_name = timezone_name
        self._history: deque[HybridRouteRecord] = deque(maxlen=100)

    def classify_path_hint(self, user_text: str, *, has_images: bool = False) -> str:
        low = " ".join((user_text or "").strip().lower().split())
        if has_images or _SCREEN_VISION_RE.search(low):
            return "screen_vision"
        if _BROWSER_INTENT_RE.search(low):
            return "browser_automation"
        return "cloud_gemini"

    def record(self, query: str, execution_path: str, duration_ms: float, success: bool, provider: str) -> None:
        ts = datetime.now(ZoneInfo(self.timezone_name)).strftime("%H:%M:%S")
        rec = HybridRouteRecord(
            timestamp=ts,
            query_preview=" ".join(query.strip().split())[:72],
            execution_path=execution_path,
            duration_ms=round(duration_ms, 2),
            success=success,
            provider=provider,
        )
        self._history.append(rec)

    def recent_routes(self, limit: int = 20) -> list[dict[str, Any]]:
        items = list(self._history)[-max(1, limit) :]
        return [
            {
                "timestamp": r.timestamp,
                "query": r.query_preview,
                "path": r.execution_path,
                "duration_ms": r.duration_ms,
                "success": r.success,
                "provider": r.provider,
            }
            for r in reversed(items)
        ]

    def route_and_execute(
        self,
        *,
        user_text: str,
        service: Any,
        history: list[Any],
        mode_override: ModePreference = "auto",
        conversation_summary: Optional[str] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        image_paths: Optional[list[str]] = None,
        on_stage: Optional[Callable[[str], None]] = None,
    ) -> BrainReply:
        t0 = time.perf_counter()

        # 1. Local-first deterministic fast router (<300ms, zero Gemini call)
        if not image_paths and mode_override != "companion":
            fast_res = try_execute_local_fast_command(user_text, service, on_stage=on_stage)
            if fast_res is not None:
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                ok = all(ev.success for ev in fast_res.tool_events) if fast_res.tool_events else True
                self.record(user_text, "local_fast", dur_ms, ok, "APEX Local")
                return BrainReply(
                    text=fast_res.response_text,
                    mode="operator",
                    model_used="local-fast-router",
                    provider_name="APEX Local",
                    tool_events=fast_res.tool_events,
                    timings={
                        "intent_ms": fast_res.intent_ms,
                        "execute_ms": fast_res.execute_ms,
                        "verify_ms": fast_res.verify_ms,
                        "total_ms": dur_ms,
                        "execution_path": 0.0,  # numeric dict kept compatible; path recorded below
                    },
                    execution_path="local_fast",
                )

        path_hint = self.classify_path_hint(user_text, has_images=bool(image_paths))

        # 2. If Screen Vision is explicitly requested via command, inspect accessibility tree first
        if path_hint == "screen_vision" and not image_paths and hasattr(service, "handle_screen_vision_query"):
            vision_reply = service.handle_screen_vision_query(
                user_text=user_text,
                history=history,
                mode_override=mode_override,
                cancel_check=cancel_check,
                on_stage=on_stage,
            )
            if vision_reply is not None:
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                vision_reply.timings["total_ms"] = dur_ms
                vision_reply.execution_path = "screen_vision"
                self.record(user_text, "screen_vision", dur_ms, vision_reply.error is None, vision_reply.provider_name)
                return vision_reply

        # 3. Cloud Gemini (or configured Brain provider) when available
        if service.provider.is_configured():
            reply = service.brain.think(
                user_text=user_text,
                history=history,
                mode_override=mode_override,
                conversation_summary=conversation_summary,
                cancel_check=cancel_check,
                image_paths=image_paths,
                on_stage=on_stage,
            )
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            # If cloud failed due to network/key, attempt graceful offline local fallback
            if reply.error and not reply.tool_events:
                offline = try_local_offline_answer(user_text, service)
                if offline is not None:
                    off_text, off_events = offline
                    off_dur = round((time.perf_counter() - t0) * 1000.0, 2)
                    self.record(user_text, "local_offline", off_dur, True, "APEX Local Offline")
                    return BrainReply(
                        text=off_text,
                        mode="operator",
                        model_used="local-offline-brain",
                        provider_name="APEX Local",
                        tool_events=off_events,
                        timings={"total_ms": off_dur},
                        execution_path="local_offline",
                    )

            actual_path = "browser_automation" if (
                path_hint == "browser_automation"
                or any(ev.tool_name.startswith(("open_chrome", "browser_", "gmail_", "open_youtube", "whatsapp_")) for ev in reply.tool_events)
            ) else path_hint
            reply.timings["total_ms"] = dur_ms
            reply.execution_path = actual_path
            self.record(user_text, actual_path, dur_ms, reply.error is None, reply.provider_name)
            return reply

        # 4. Offline Local Brain when Gemini key is missing/unconfigured
        offline = try_local_offline_answer(user_text, service)
        if offline is not None:
            off_text, off_events = offline
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self.record(user_text, "local_offline", dur_ms, True, "APEX Local Offline")
            return BrainReply(
                text=off_text,
                mode="operator",
                model_used="local-offline-brain",
                provider_name="APEX Local",
                tool_events=off_events,
                timings={"total_ms": dur_ms},
                execution_path="local_offline",
            )

        reply = service.brain.think(
            user_text=user_text,
            history=history,
            mode_override=mode_override,
            conversation_summary=conversation_summary,
            cancel_check=cancel_check,
            image_paths=image_paths,
            on_stage=on_stage,
        )
        dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        reply.timings["total_ms"] = dur_ms
        reply.execution_path = path_hint
        self.record(user_text, path_hint, dur_ms, reply.error is None, reply.provider_name)
        return reply
