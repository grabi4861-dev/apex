"""Phase 9 tests for DC-pop filtering, gain normalization, STT states, diagnostics, and single-stream voice pipeline."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.config import ApexSettings
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolCallRequest, ToolDefinition
from core.conversation import ConversationService
from memory.database import DatabaseManager
from voice.diagnostics import VoiceDiagnosticsRecorder
from voice.microphone import (
    DEFAULT_BLOCK_SIZE,
    MicrophoneStream,
    compute_rms,
    list_output_devices,
    normalize_for_asr,
    remove_dc_and_highpass,
)
from voice.pipeline import VoiceAssistantService
from voice.speech_to_text import SpeechToTextEngine, TranscriptionResult
from voice.text_to_speech import TextToSpeechEngine


class _ToolStubProvider(AIProvider):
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
        if self.calls == 1:
            return ProviderResponse(
                text="",
                tool_calls=[ToolCallRequest(name="get_system_health_summary", arguments={})],
                model_used="stub-1",
                provider_name="Stub",
            )
        return ProviderResponse(text="System CPU and RAM look healthy.", model_used="stub-1", provider_name="Stub")


def test_dc_removal_and_gain_normalization() -> None:
    # Simulate Realtek ALC3204 negative DC pop (-0.85 DC + tiny sine wave)
    t = np.linspace(0, 0.2, 3200, dtype=np.float32)
    signal = 0.015 * np.sin(2 * np.pi * 440 * t)
    dc_corrupted = (-0.85 + signal).astype(np.float32)

    cleaned = remove_dc_and_highpass(dc_corrupted)
    assert abs(float(np.mean(cleaned))) < 0.05
    # Pure DC step settles cleanly toward 0
    pure_dc = np.full(3200, -0.8, dtype=np.float32)
    tail_rms = compute_rms(remove_dc_and_highpass(pure_dc)[-1280:])
    assert tail_rms < 0.01

    # Quiet laptop speech gets amplified cleanly; dead silence stays near zero
    norm_speech = normalize_for_asr(signal)
    assert float(np.max(np.abs(norm_speech))) > 0.1
    silence = np.zeros(1280, dtype=np.float32)
    assert compute_rms(normalize_for_asr(silence)) == 0.0


def test_stt_distinguishes_silence_and_lists_outputs() -> None:
    stt = SpeechToTextEngine()
    res = stt.transcribe(np.zeros(1600, dtype=np.float32), sample_rate=16000)
    assert res.status == "silence"
    assert res.text == ""
    assert isinstance(list_output_devices(), list)


def test_diagnostics_and_single_stream_stage_events(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "diag.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_ToolStubProvider())
        mic = MicrophoneStream()
        mic.set_permission(True)
        diag = VoiceDiagnosticsRecorder()

        class _QuietTTS(TextToSpeechEngine):
            def speak(self, text: str) -> bool:
                self.diagnostics.record("TTS_STARTED", f"chars={len(text)}")
                self.diagnostics.record("TTS_PLAYBACK_COMPLETED", "ok")
                return True

        class _FakeSTT(SpeechToTextEngine):
            def transcribe(self, audio: np.ndarray, sample_rate: int = 16000, language=None, use_internal_vad=False):
                return TranscriptionResult(text="APEX", language="en", language_probability=0.99, duration_sec=0.5, status="ok")

        va = VoiceAssistantService(
            conversation_service=svc,
            mic=mic,
            stt=_FakeSTT(),
            tts=_QuietTTS(diagnostics=diag),
            diagnostics=diag,
        )
        stages: list[str] = []
        va.on_state_changed = stages.append

        # Verify action + Gemini + TTS events through handle_transcript
        u, a = va.handle_transcript("Show system information", speak_response=True)
        assert u == "Show system information"
        assert "healthy" in a.lower()
        ev_names = [e.event for e in diag.recent_events(30)]
        for expected in (
            "GEMINI_REQUEST_STARTED",
            "GEMINI_RESPONSE_RECEIVED",
            "ACTION_SELECTED",
            "ACTION_EXECUTED",
            "ACTION_VERIFIED",
            "TTS_STARTED",
            "TTS_PLAYBACK_COMPLETED",
        ):
            assert expected in ev_names, f"Missing diagnostic event: {expected}"
        assert "THINKING" in stages and "EXECUTING_ACTION" in stages and "SPEAKING" in stages
    finally:
        db.close()
