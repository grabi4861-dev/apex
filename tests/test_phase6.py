"""Phase 6 tests for security posture audit, Nmap validation, RSS/Atom news, notifications, and 12 cockpit pages."""

from __future__ import annotations

from pathlib import Path

from app.config import ApexSettings
from app.lifecycle import detect_environment
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from memory.database import DatabaseManager
from news.collector import NewsFeedSource, parse_rss_or_atom
from notifications.listener import NotificationListener
from security.audit import AuditLogStore
from security.cyber_tools import get_installed_security_tools, run_authorized_nmap_scan, run_local_security_audit
from security.permissions import PERMISSION_TIERS


class _StubProvider(AIProvider):
    @property
    def name(self) -> str:
        return "Stub"

    @property
    def model_name(self) -> str:
        return "stub"

    def is_configured(self) -> bool:
        return True

    def generate(
        self,
        system_prompt: str,
        messages: list[ProviderMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.7,
    ) -> ProviderResponse:
        return ProviderResponse(text="ok", model_used="stub", provider_name="Stub")


def test_security_audit_and_nmap_validation() -> None:
    assert len(PERMISSION_TIERS) == 3
    tools = get_installed_security_tools()
    assert "ss" in tools and "ip" in tools

    audit = run_local_security_audit()
    assert "recommendations" in audit
    assert isinstance(audit["listening_sockets_count"], int)

    bad_scan = run_authorized_nmap_scan("127.0.0.1; rm -rf /")
    assert bad_scan["ok"] is False


def test_rss_and_atom_parser() -> None:
    src = NewsFeedSource(
        name="Test Feed",
        url="https://example.com/rss",
        category="Cybersecurity",
        credibility="Official Advisory",
    )
    rss_xml = """<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <title>Patch Advisory</title>
      <link>https://example.com/advisory</link>
      <pubDate>Sat, 12 Dec 2026 10:00:00 GMT</pubDate>
      <description>&lt;p&gt;Critical update available.&lt;/p&gt;</description>
    </item></channel></rss>"""
    items = parse_rss_or_atom(rss_xml, src, limit=5)
    assert len(items) == 1
    assert items[0].title == "Patch Advisory"
    assert items[0].credibility == "Official Advisory"
    assert "Critical update available." in items[0].summary


def test_notification_privacy_and_audit_log(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "p6.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        notif = NotificationListener(db=db)
        # Disabled by default -> records nothing
        notif.record_notification("Signal", "New Msg", "Secret body")
        assert len(notif.list_notifications()) == 0

        # Enable with body redaction ON
        notif.enabled = True
        notif.redact_body = True
        notif.record_notification("Signal", "New Msg", "Secret body")
        items = notif.list_notifications()
        assert len(items) == 1
        assert items[0].body == "[REDACTED BY PRIVACY SETTING]"

        svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
        svc.tool_router.execute("run_local_security_audit", {})
        audits = AuditLogStore(db).list_recent(limit=10)
        assert any(a.action == "run_local_security_audit" for a in audits)
    finally:
        db.close()


def test_cockpit_has_all_12_screens(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ui.cockpit import ApexCockpitWindow

    app = QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "p6_ui.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        settings = ApexSettings(GEMINI_API_KEY=None)
        svc = ConversationService(settings=settings, db=db, provider=_StubProvider())
        win = ApexCockpitWindow(settings=settings, env_report=detect_environment(settings), service=svc)
        assert win.stack.count() == 12
        win.close()
    finally:
        db.close()
        app.processEvents()
