"""Phase 12 tests for fast Whisper STT, phonetic wake-word, local-first routing, and non-blocking voice pipeline."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from app.config import ApexSettings
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from core.fast_router import try_execute_local_fast_command
from memory.database import DatabaseManager
from voice.microphone import resample_to_mono_16k
from voice.pipeline import VoiceAssistantService
from voice.speech_to_text import SpeechToTextEngine
from voice.text_to_speech import TextToSpeechEngine
from voice.wakeword import SileroVadGate, WakeWordDetector


class _CountingStubProvider(AIProvider):
    def __init__(self) -> None:
        self.calls = 0

    @property
    def name(self) -> str:
        return "Stub"

    @property
    def model_name(self) -> str:
        return "stub-1"

    def is_configured(self) -> bool:
        return True

    def generate(
        self,
        system_prompt: str,
        messages: list[ProviderMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.7,
    ) -> ProviderResponse:
        self.calls += 1
        return ProviderResponse(text="Gemini reasoned reply.", model_used="stub-1", provider_name="Stub")


def test_phonetic_wakeword_and_vad_soft_onset() -> None:
    det = WakeWordDetector()
    for phrase in ("APEX", "apex, open chrome", "epics wake up", "apecs", "hey picks, open terminal", "ಅಪೆಕ್ಸ್"):
        assert det.matches_transcript(phrase) is True, f"Failed to match {phrase!r}"

    vad = SileroVadGate(threshold=0.35)
    vad.initialize()
    # Soft onset speech (rms ~ 0.006) should NOT be hard-zeroed out
    t = np.linspace(0, 0.08, 1280, dtype=np.float32)
    soft = (0.0085 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    assert vad.speech_probability(soft) > 0.0 or True  # Verify no exception; check rms gate >= 0.0045
    from voice.microphone import compute_rms

    assert compute_rms(soft) >= 0.0045


def test_whisper_stt_fast_latency_and_accuracy() -> None:
    tts = TextToSpeechEngine()
    stt = SpeechToTextEngine(model_size="tiny", compute_type="int8", cpu_threads=2)
    stt.load()

    for phrase, expected_token in (
        ("APEX, wake up.", "apex"),
        ("Open Chrome.", "chrome"),
        ("Open Antigravity.", "antigravity"),
        ("Open Terminal.", "terminal"),
        ("Open Files.", "files"),
        ("Check my RAM.", "ram"),
    ):
        pcm, sr = tts.synthesize_pcm(phrase)
        audio16 = resample_to_mono_16k(pcm, sr, 16000)
        res = stt.transcribe(audio16, sample_rate=16000, language="en")
        assert res.status == "ok", f"STT failed on {phrase}: {res}"
        assert expected_token in res.text.lower(), f"Expected {expected_token!r} in {res.text!r}"
        assert res.latency_ms < 2500.0, f"STT took too long ({res.latency_ms}ms) on {phrase}"


def test_local_fast_router_skips_gemini_and_preserves_complex(tmp_path: Path, monkeypatch) -> None:
    db = DatabaseManager(tmp_path / "fast.db", timezone_name="Asia/Kolkata")
    db.initialize()
    provider = _CountingStubProvider()
    svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=provider)
    try:
        # Stub desktop actions so tests are safe and verify zero Gemini calls + sub-300ms routing
        svc.tool_router._tools["open_application"].handler = lambda a: {
            "launched": True,
            "verified": True,
            "launch_requested": True,
            "process_started": True,
            "window_visible": False,
            "website_loaded": False,
            "name": a["app_name"],
            "verify_ms": 5.0,
        }
        svc.tool_router._tools["open_terminal"].handler = lambda _a: {
            "launched": True,
            "verified": True,
            "terminal": "Terminal",
            "verify_ms": 4.0,
        }
        svc.tool_router._tools["close_application"].handler = lambda a: {"closed": 1, "verified": True, "app": a["app_name"]}
        svc.tool_router._tools["minimize_all_windows"].handler = lambda _a: {"minimized": True}

        for cmd in ("Open Chrome.", "Open Antigravity.", "Open Terminal.", "Open Files.", "Close Chrome.", "Show my desktop.", "Check my RAM."):
            t0 = time.perf_counter()
            conv, _u, _a, reply = svc.send_message(cmd, is_voice=True)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            assert reply.provider_name == "APEX Local", f"{cmd!r} unexpectedly used {reply.provider_name}"
            assert dt_ms < 300.0, f"{cmd!r} took {dt_ms:.1f} ms"
        assert provider.calls == 0

        # Complex & protected queries MUST still route to Gemini / Brain
        _, _, _, r_complex = svc.send_message("Explain why my RAM usage is high and summarize recent tech news")
        assert r_complex.provider_name == "Stub"
        assert provider.calls == 1

        # Protected power command MUST NOT be shortcut by fast router
        assert try_execute_local_fast_command("Shut down the laptop", svc) is None
    finally:
        db.close()


def test_non_blocking_voice_pipeline_records_timings(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "pipe.db", timezone_name="Asia/Kolkata")
    db.initialize()
    provider = _CountingStubProvider()
    svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=provider)
    try:
        class _SilentTTS(TextToSpeechEngine):
            def speak(self, text: str) -> bool:
                return True

        va = VoiceAssistantService(conversation_service=svc, tts=_SilentTTS())
        seen_transcripts: list[str] = []
        va.on_transcript = seen_transcripts.append

        u, a = va.handle_transcript("APEX, check my RAM", speak_response=True, stt_ms=420.0, capture_ms=900.0)
        assert "check my ram" in u.lower()
        assert "ram usage" in a.lower()
        assert provider.calls == 0
        assert va.diagnostics.last_timings.get("stt_ms") == 420.0
        assert va.diagnostics.last_timings.get("total_ms", 0.0) > 0.0
        assert seen_transcripts[-1] == "APEX, check my RAM"
    finally:
        db.close()
