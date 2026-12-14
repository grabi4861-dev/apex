"""Phase 8 tests for single-instance IPC, launcher, systemd, voice lifecycle, and universal desktop control."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.config import ApexSettings
from app.ipc import SingleInstanceServer, send_ipc_command
from app.lifecycle import detect_environment
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from desktop.apps import discover_applications, list_installed_applications, list_running_applications
from desktop.windows import list_open_windows
from memory.database import DatabaseManager
from services.autostart import build_systemd_unit, get_autostart_status
from services.launcher import build_desktop_entry, ensure_square_png_icon, install_desktop_launcher
from system.files import find_files_advanced, resolve_user_folder
from system.network import check_wifi_status
from voice.commands import (
    parse_confirmation_reply,
    parse_voice_lifecycle_command,
    strip_wake_prefix,
)
from voice.microphone import MicrophoneStream, build_cli_record_cmd
from voice.pipeline import VoiceAssistantService
from voice.speech_to_text import SpeechToTextEngine, TranscriptionResult
from voice.text_to_speech import TextToSpeechEngine
from voice.wakeword import SileroVadGate, WakeWordDetector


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
        return ProviderResponse(text="Done.", model_used="stub-1", provider_name="Stub")


def test_voice_lifecycle_command_parser_and_confirmation() -> None:
    assert parse_voice_lifecycle_command("APEX").action == "wake_only"
    assert parse_voice_lifecycle_command("Hey APEX").action == "wake_only"
    assert parse_voice_lifecycle_command("APEX, wake up").action == "wake_up"
    assert parse_voice_lifecycle_command("APEX, open dashboard").action == "open_dashboard"
    assert parse_voice_lifecycle_command("APEX, show yourself").action == "open_dashboard"
    assert parse_voice_lifecycle_command("APEX, hide yourself").action == "close_window"
    assert parse_voice_lifecycle_command("APEX, close").action == "close_window"
    assert parse_voice_lifecycle_command("APEX, go to background").action == "close_window"
    assert parse_voice_lifecycle_command("APEX, stop listening").action == "stop_listening"
    assert parse_voice_lifecycle_command("APEX, start listening").action == "start_listening"

    sd = parse_voice_lifecycle_command("APEX, shut down completely")
    assert sd is not None and sd.action == "shutdown_request" and sd.requires_confirmation is True

    rs = parse_voice_lifecycle_command("APEX, restart yourself")
    assert rs is not None and rs.action == "restart_request" and rs.requires_confirmation is True

    had, rem = strip_wake_prefix("APEX, open Chrome")
    assert had is True and rem == "open Chrome"
    assert parse_voice_lifecycle_command("APEX, open Chrome") is None

    assert parse_confirmation_reply("Yes, confirm") is True
    assert parse_confirmation_reply("No, cancel") is False
    assert parse_confirmation_reply("ಹೌದು") is True
    assert parse_confirmation_reply("ಬೇಡ") is False


def test_voice_service_lifecycle_close_wake_and_shutdown_confirmation(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "voice_life.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
        mic = MicrophoneStream()
        mic.set_permission(True)

        class _QuietTTS(TextToSpeechEngine):
            def speak(self, text: str) -> bool:
                return True

        va = VoiceAssistantService(conversation_service=svc, mic=mic, stt=SpeechToTextEngine(), tts=_QuietTTS())
        actions: list[str] = []
        va.on_lifecycle_action = actions.append

        va.handle_transcript("APEX", speak_response=False)
        va.handle_transcript("Open dashboard", speak_response=False)
        va.handle_transcript("Close", speak_response=False)
        va.handle_transcript("APEX, wake up", speak_response=False)
        assert actions == ["wake_only", "open_dashboard", "close_window", "wake_up"]

        # Shutdown must NOT execute until confirmed
        va.handle_transcript("APEX, shut down completely", speak_response=False)
        assert "shutdown_confirmed" not in actions
        va.handle_transcript("No, cancel", speak_response=False)
        assert "shutdown_confirmed" not in actions

        va.handle_transcript("APEX, shut down completely", speak_response=False)
        va.handle_transcript("Yes", speak_response=False)
        assert "shutdown_confirmed" in actions
    finally:
        db.close()


def test_silero_vad_and_device_command_builder() -> None:
    vad = SileroVadGate()
    assert vad.initialize() is True
    prob = vad.speech_probability(np.zeros(1280, dtype=np.float32))
    assert 0.0 <= prob <= 1.0

    det = WakeWordDetector()
    mode = det.initialize()
    assert mode in ("openwakeword_custom", "silero_vad_hybrid", "energy_vad_fallback")
    assert det.matches_transcript("APEX wake up") is True

    cmd = build_cli_record_cmd(16000, "pw:52")
    if cmd and cmd[0] == "pw-record":
        assert "--target" in cmd and "52" in cmd


def test_desktop_launcher_and_systemd_unit(tmp_path: Path) -> None:
    apps_dir = tmp_path / "applications"
    icons_dir = tmp_path / "icons" / "hicolor" / "256x256" / "apps"
    res = install_desktop_launcher(apps_dir=apps_dir, icons_dir=icons_dir)
    assert res["ok"] is True
    assert Path(res["desktop_path"]).is_file()
    assert Path(res["icon_path"]).is_file()
    assert "StartupWMClass=apex" in Path(res["desktop_path"]).read_text(encoding="utf-8")

    unit = build_systemd_unit()
    assert "ExecStart=" in unit and "--background" in unit
    st = get_autostart_status()
    assert "installed" in st and "active" in st


def test_single_instance_ipc_roundtrip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    seen: list[str] = []
    srv = SingleInstanceServer(on_command=lambda cmd: (seen.append(cmd), {"ok": True, "cmd": cmd})[1])
    assert srv.acquire_and_start() is True
    try:
        # Second server must fail to acquire the same lock
        srv2 = SingleInstanceServer(on_command=lambda cmd: {"ok": True})
        assert srv2.acquire_and_start() is False

        resp = send_ipc_command("SHOW")
        assert resp is not None and resp["ok"] is True
        assert seen == ["SHOW"]
    finally:
        srv.stop()


def test_universal_desktop_tools_and_whatsapp_confirmation(tmp_path: Path) -> None:
    assert len(discover_applications()) > 0
    assert isinstance(list_installed_applications("chrome"), list)
    assert isinstance(list_running_applications(), list)
    assert isinstance(list_open_windows(), list)
    assert isinstance(check_wifi_status(), dict)
    assert resolve_user_folder("Downloads") == Path.home() / "Downloads"

    sample = tmp_path / "sample.pdf"
    sample.write_bytes(b"%PDF-1.4")
    found = find_files_advanced(str(tmp_path), extension="pdf", latest_only=True)
    assert len(found) == 1 and found[0]["name"] == "sample.pdf"

    db = DatabaseManager(tmp_path / "tools.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
        names = svc.tool_router.list_tool_names()
        for req in (
            "open_application",
            "focus_application",
            "list_installed_applications",
            "list_running_applications",
            "minimize_window",
            "maximize_window",
            "restore_window",
            "minimize_all_windows",
            "switch_window",
            "inspect_desktop_ui",
            "click_element",
            "lock_screen",
            "check_wifi_status",
            "open_youtube",
            "gmail_inspect_and_select",
            "whatsapp_control",
            "open_folder",
        ):
            assert req in names, f"Missing tool: {req}"

        # WhatsApp send_reply MUST be blocked when no confirmation callback is registered
        res = svc.tool_router.execute(
            "whatsapp_control",
            {"action": "send_reply", "contact": "Test", "message": "Hello"},
        )
        assert res.data.get("sent") is False
    finally:
        db.close()
