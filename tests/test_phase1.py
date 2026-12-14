"""Phase 1 unit & integration tests for APEX CORE, SQLite storage, security redaction, and UI construction."""

from __future__ import annotations

import logging
from pathlib import Path

from app.config import LOGO_PATH, ApexSettings, SecretRedactingFilter
from app.lifecycle import detect_environment
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolCallRequest, ToolDefinition
from core.brain import ApexBrain
from core.conversation import ConversationService
from core.intent import analyze_intent
from core.tool_router import LEVEL_CONFIRMATION, LEVEL_NORMAL, ToolRouter
from memory.conversations import ConversationStore
from memory.database import DatabaseManager
from memory.preferences import PersonalMemoryStore


class _FakeProvider(AIProvider):
    def __init__(self, responses: list[ProviderResponse]) -> None:
        self._responses = list(responses)
        self.calls = 0

    @property
    def name(self) -> str:
        return "FakeAI"

    @property
    def model_name(self) -> str:
        return "fake-1"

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
        return self._responses.pop(0)


def test_logo_and_environment_detection() -> None:
    report = detect_environment(ApexSettings())
    assert LOGO_PATH.is_file()
    assert report.logo_present is True
    assert report.os_name == "Linux"
    assert report.python_version.startswith("3.12")


def test_secret_redaction_filter() -> None:
    secret = "AQ.TestSecretTokenValue1234567890"
    flt = SecretRedactingFilter(known_secrets=[secret])
    rec = logging.LogRecord("apex", logging.INFO, __file__, 10, f"Using key {secret} now", (), None)
    assert flt.filter(rec) is True
    assert secret not in rec.msg
    assert "[REDACTED]" in rec.msg


def test_intent_classification_companion_vs_operator_and_kannada() -> None:
    casual = analyze_intent("Hey APEX, how is your evening going?")
    assert casual.mode == "companion"

    tech = analyze_intent("Check systemctl status and CPU memory usage on Ubuntu")
    assert tech.mode == "operator"

    kn = analyze_intent("ನಮಸ್ಕಾರ APEX, ಹೇಗಿದ್ದೀಯಾ?")
    assert "Kannada" in kn.language_hint


def test_sqlite_conversations_and_personal_memory(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "apex_test.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        convs = ConversationStore(db)
        prefs = PersonalMemoryStore(db)

        c = convs.create_conversation(title="Evening Chat", mode="companion")
        convs.add_message(c.id, role="user", content="Hello APEX")
        convs.add_message(c.id, role="assistant", content="Hi LinuxSujith!")

        msgs = convs.get_messages(c.id)
        assert len(msgs) == 2
        assert msgs[0].content == "Hello APEX"

        convs.set_pinned(c.id, True)
        listed = convs.list_conversations(search_query="Evening")
        assert len(listed) == 1
        assert listed[0].is_pinned is True

        md = convs.export_conversation_markdown(c.id)
        assert "Hello APEX" in md

        prefs.upsert_memory("preferred_editor", "neovim", category="workflow")
        assert ("preferred_editor", "neovim") in prefs.get_prompt_pairs()
    finally:
        db.close()


def test_tool_router_permission_and_brain_loop(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "apex_brain.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        settings = ApexSettings(GEMINI_API_KEY=None)
        fake = _FakeProvider(
            [
                ProviderResponse(
                    text="",
                    tool_calls=[ToolCallRequest(name="get_current_datetime", arguments={})],
                    model_used="fake-1",
                    provider_name="FakeAI",
                ),
                ProviderResponse(
                    text="It is evening in Asia/Kolkata!",
                    model_used="fake-1",
                    provider_name="FakeAI",
                ),
            ]
        )
        svc = ConversationService(settings=settings, db=db, provider=fake)
        conv, u_msg, a_msg, reply = svc.send_message("What time is it?")
        assert conv.id > 0
        assert u_msg.role == "user"
        assert a_msg.role == "assistant"
        assert "Asia/Kolkata" in reply.text
        assert len(reply.tool_events) == 1
        assert reply.tool_events[0].success is True

        # Level 2 tool must deny when no confirmation callback is attached
        res_denied = svc.tool_router.execute(
            "save_personal_preference",
            {"key": "theme", "value": "dark"},
        )
        assert res_denied.success is False
        assert "confirmation" in (res_denied.error or "").lower()

        # Level 2 tool succeeds when confirmation callback approves
        svc.tool_router.set_confirmation_callback(lambda _n, _l, _a: True)
        res_ok = svc.tool_router.execute(
            "save_personal_preference",
            {"key": "theme", "value": "dark"},
        )
        assert res_ok.success is True
        assert ("theme", "dark") in svc.preferences.get_prompt_pairs()

        # Emergency stop halts even Level 1 tools
        svc.tool_router.emergency_stopped = True
        res_estop = svc.tool_router.execute("get_current_datetime", {})
        assert res_estop.success is False
    finally:
        db.close()


def test_pyside6_cockpit_instantiates_offscreen(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ui.cockpit import ApexCockpitWindow

    app = QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "ui_test.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        settings = ApexSettings(GEMINI_API_KEY=None)
        fake = _FakeProvider([])
        svc = ConversationService(settings=settings, db=db, provider=fake)
        env = detect_environment(settings)
        win = ApexCockpitWindow(settings=settings, env_report=env, service=svc)
        assert win.windowTitle().startswith("APEX")
        assert win.stack.count() >= 4
        win.close()
    finally:
        db.close()
        app.processEvents()
