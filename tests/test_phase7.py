"""Phase 7 integration tests for systemd autostart unit, tray background mode, and full stack."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import ApexSettings
from app.lifecycle import AppLifecycle, detect_environment
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolCallRequest, ToolDefinition
from core.conversation import ConversationService
from memory.database import DatabaseManager
from services.autostart import build_systemd_unit, get_service_file_path


class _IntegrationProvider(AIProvider):
    def __init__(self) -> None:
        self._step = 0

    @property
    def name(self) -> str:
        return "IntegrationStub"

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
        self._step += 1
        if self._step == 1:
            return ProviderResponse(
                text="",
                tool_calls=[ToolCallRequest(name="get_system_health_summary", arguments={})],
                model_used="stub-1",
                provider_name="IntegrationStub",
            )
        return ProviderResponse(
            text="Your Ubuntu system is healthy and responsive, LinuxSujith.",
            model_used="stub-1",
            provider_name="IntegrationStub",
        )


def test_systemd_unit_generation_and_paths(tmp_path: Path) -> None:
    unit = build_systemd_unit(python_exe="/usr/bin/python3", workdir=tmp_path)
    assert "[Unit]" in unit
    assert "[Service]" in unit
    assert "ExecStart=/usr/bin/python3" in unit
    assert "--background" in unit
    assert "Restart=on-failure" in unit
    assert "[Install]" in unit
    assert "WantedBy=graphical-session.target" in unit

    p = get_service_file_path(tmp_path)
    assert p.name == "apex-agent.service"


def test_full_end_to_end_lifecycle_and_cockpit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ui.cockpit import ApexCockpitWindow

    app = QApplication.instance() or QApplication([])
    db_path = tmp_path / "integration.db"
    lifecycle = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=db_path)
    lifecycle.startup()
    try:
        svc = ConversationService(settings=lifecycle.settings, db=lifecycle.db, provider=_IntegrationProvider())
        conv, _u, _a, reply = svc.send_message("Check my system health please")
        assert reply.mode == "operator"
        assert "healthy" in reply.text.lower()
        assert len(reply.tool_events) == 1
        assert reply.tool_events[0].success is True

        # Save approved personal preference
        svc.preferences.upsert_memory("city", "Bengaluru", category="location", approved_by_user=True)

        # Simulate yesterday's stale conversation and verify midnight cleanup preserves personal memory
        yesterday = (datetime.now(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=1)).isoformat()
        old_conv = svc.conversations.create_conversation("Stale Chat")
        with lifecycle.db._lock:
            c = lifecycle.db.connect()
            c.execute("UPDATE conversations SET local_date = ? WHERE id = ?", (yesterday, old_conv.id))
            c.commit()
        report = lifecycle.cleanup_service.run_cleanup(force=True)
        assert report.deleted_conversations == 1
        assert svc.conversations.get_conversation(conv.id) is not None
        assert ("city", "Bengaluru") in svc.preferences.get_prompt_pairs()

        win = ApexCockpitWindow(
            settings=lifecycle.settings,
            env_report=detect_environment(lifecycle.settings),
            service=svc,
            cleanup_service=lifecycle.cleanup_service,
        )
        assert win.stack.count() == 12
        for idx in range(win.stack.count()):
            win.switch_page(idx)
        win.force_quit()
    finally:
        lifecycle.shutdown()
        app.processEvents()
