"""Phase 2 tests for microphone privacy gating, wake word, STT/TTS interfaces, interrupt, and Voice UI."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.config import ApexSettings
from app.lifecycle import detect_environment
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from memory.database import DatabaseManager
from voice.microphone import MicrophoneStream, compute_rms, list_input_devices
from voice.pipeline import VoiceAssistantService
from voice.speech_to_text import SpeechToTextEngine, TranscriptionResult
from voice.text_to_speech import TextToSpeechEngine
from voice.voice_interrupt import VoiceInterruptController
from voice.wakeword import WakeWordDetector


class _StubProvider(AIProvider):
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
        return ProviderResponse(text="Hello LinuxSujith, voice pipeline verified.", model_used="stub-1", provider_name="Stub")


def test_microphone_privacy_and_rms() -> None:
    mic = MicrophoneStream()
    assert mic.permission_granted is False
    # Must refuse capture before permission is granted
    audio = mic.record_utterance(max_seconds=0.2)
    assert audio.size == 0

    silence = np.zeros(1280, dtype=np.float32)
    assert compute_rms(silence) == 0.0
    tone = np.full(1280, 0.5, dtype=np.float32)
    assert abs(compute_rms(tone) - 0.5) < 1e-5
    # Device listing returns a list without crashing even if PortAudio is missing
    assert isinstance(list_input_devices(), list)


def test_wake_word_transcript_matching_and_frame() -> None:
    det = WakeWordDetector(wake_word="APEX")
    assert det.matches_transcript("Hey APEX what is the time") is True
    assert det.matches_transcript("ಅಪೆಕ್ಸ್") is True
    assert det.matches_transcript("hello world") is False
    score = det.process_frame(np.full(1280, 0.05, dtype=np.float32))
    assert 0.0 < score <= 1.0


def test_voice_interrupt_and_tts_cleaning() -> None:
    ctrl = VoiceInterruptController()
    assert ctrl.is_speaking() is False
    ctrl.mark_speaking(True)
    assert ctrl.is_speaking() is True
    assert ctrl.should_stop() is False
    ctrl.request_interrupt()
    assert ctrl.should_stop() is True
    ctrl.mark_speaking(False)
    assert ctrl.is_speaking() is False

    cleaned = TextToSpeechEngine._clean_for_speech("**Hello** `LinuxSujith`! Check [docs](https://example.com).")
    assert cleaned == "Hello LinuxSujith! Check docs."


def test_voice_pipeline_end_to_end_with_mocks(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "voice_pipe.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
        mic = MicrophoneStream()
        mic.set_permission(True)

        class _FakeSTT(SpeechToTextEngine):
            def transcribe(self, audio: np.ndarray, sample_rate: int = 16000, language=None) -> TranscriptionResult:
                return TranscriptionResult(text="Hello APEX", language="en", language_probability=0.99, duration_sec=0.8)

        spoken: list[str] = []

        class _FakeTTS(TextToSpeechEngine):
            def speak(self, text: str) -> bool:
                spoken.append(text)
                return True

        va = VoiceAssistantService(
            conversation_service=svc,
            mic=mic,
            stt=_FakeSTT(),
            tts=_FakeTTS(),
        )
        u_txt, a_txt = va._handle_audio_command(np.full(1600, 0.2, dtype=np.float32))
        assert u_txt == "Hello APEX"
        assert "voice pipeline verified" in a_txt
        assert len(spoken) == 1
        assert va.active_conversation_id is not None
        msgs = svc.conversations.get_messages(va.active_conversation_id)
        assert len(msgs) == 2
        assert msgs[0].is_voice is True
        assert msgs[0].voice_transcript == "Hello APEX"
    finally:
        db.close()


def test_cockpit_includes_voice_settings_page(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ui.cockpit import ApexCockpitWindow

    app = QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "ui_voice.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        settings = ApexSettings(GEMINI_API_KEY=None)
        svc = ConversationService(settings=settings, db=db, provider=_StubProvider())
        win = ApexCockpitWindow(settings=settings, env_report=detect_environment(settings), service=svc)
        assert win.stack.count() >= 5
        assert win.stack.indexOf(win.voice_screen) >= 0
        assert win.voice_screen.perm_cb.isChecked() is False
        win.close()
    finally:
        db.close()
        app.processEvents()
