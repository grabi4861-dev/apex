"""Phase 5 tests for Asia/Kolkata midnight auto-deletion, overdue startup cleanup, and memory retrieval."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import LOGO_PATH, ApexSettings
from app.lifecycle import AppLifecycle, detect_environment
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from memory.cleanup import DailyCleanupService
from memory.conversations import ConversationStore
from memory.database import DatabaseManager
from memory.preferences import PersonalMemoryStore
from memory.retrieval import MemoryRetriever


class _SummaryStubProvider(AIProvider):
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
        return ProviderResponse(text="- Discussed Linux setup\n- Verified APEX voice", model_used="stub", provider_name="Stub")


def test_midnight_cleanup_deletes_yesterday_preserves_personal_memory_and_logo(tmp_path: Path) -> None:
    ist = ZoneInfo("Asia/Kolkata")
    now_ist = datetime.now(ist)
    yesterday_str = (now_ist.date() - timedelta(days=1)).isoformat()
    today_str = now_ist.date().isoformat()

    db_path = tmp_path / "cleanup.db"
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    user_doc = tmp_path / "user_important_notes.txt"
    user_doc.write_text("do not delete me", encoding="utf-8")

    db = DatabaseManager(db_path, timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        convs = ConversationStore(db)
        prefs = PersonalMemoryStore(db)

        # Insert yesterday's conversation, message, summary, and temp screenshot
        old_conv = convs.create_conversation(title="Yesterday Chat", mode="companion")
        convs.update_summary(old_conv.id, "Old daily summary")
        convs.add_message(old_conv.id, role="user", content="Yesterday secret msg", is_voice=True, voice_transcript="Yesterday voice")

        old_shot = temp_dir / "old_shot.png"
        old_shot.write_bytes(b"PNG")
        orphan_temp = temp_dir / "orphan_voice.wav"
        orphan_temp.write_bytes(b"RIFF")
        yesterday_ts = (now_ist - timedelta(days=1)).timestamp()
        os.utime(orphan_temp, (yesterday_ts, yesterday_ts))

        with db._lock:
            conn = db.connect()
            conn.execute("UPDATE conversations SET local_date = ? WHERE id = ?", (yesterday_str, old_conv.id))
            conn.execute("UPDATE messages SET local_date = ? WHERE conversation_id = ?", (yesterday_str, old_conv.id))
            conn.execute(
                "INSERT INTO attachments (conversation_id, file_path, kind, local_date, created_at) VALUES (?, ?, 'screenshot', ?, ?)",
                (old_conv.id, str(old_shot), yesterday_str, now_ist.isoformat()),
            )
            conn.commit()

        # Insert today's conversation + persistent personal memory
        today_conv = convs.create_conversation(title="Today Chat", mode="operator")
        convs.add_message(today_conv.id, role="user", content="Today active msg")
        prefs.upsert_memory("favorite_distro", "Ubuntu 24.04", category="system")

        cleanup = DailyCleanupService(db=db, temp_dir=temp_dir, timezone_name="Asia/Kolkata")
        report = cleanup.run_overdue_on_startup(now_override=now_ist)

        assert report.ran is True
        assert report.deleted_conversations == 1
        assert report.deleted_messages == 1
        assert report.deleted_attachments == 1
        assert report.deleted_temp_files == 2

        # Real SQLite deletion verified
        assert convs.get_conversation(old_conv.id) is None
        assert convs.get_conversation(today_conv.id) is not None
        assert not old_shot.exists()
        assert not orphan_temp.exists()

        # Persistent personal memory, user docs, and logo untouched
        assert ("favorite_distro", "Ubuntu 24.04") in prefs.get_prompt_pairs()
        assert user_doc.is_file()
        assert LOGO_PATH.is_file()

        # Running again on the same day sees nothing stale
        report2 = cleanup.run_overdue_on_startup(now_override=now_ist)
        assert report2.ran is False
        assert report2.reason == "already_clean_today"

        # Verify toggle disables cleanup
        cleanup.set_enabled(False)
        assert cleanup.is_enabled() is False
        disabled_report = cleanup.run_cleanup(now_override=now_ist)
        assert disabled_report.ran is False
        assert disabled_report.reason == "disabled"
        assert today_str == cleanup.db.today_local()
    finally:
        db.close()


def test_memory_retriever_and_summary_and_ui_page(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ui.cockpit import ApexCockpitWindow

    app = QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "ret.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        settings = ApexSettings(GEMINI_API_KEY=None)
        svc = ConversationService(settings=settings, db=db, provider=_SummaryStubProvider())
        conv = svc.conversations.create_conversation(title="Linux Setup", mode="operator")
        svc.conversations.add_message(conv.id, "user", "Let us configure Ubuntu")
        svc.preferences.upsert_memory("os", "Ubuntu 24.04")

        ret = MemoryRetriever(svc.conversations, svc.preferences)
        summary = ret.summarize_conversation(conv.id, svc.provider)
        assert "Linux setup" in summary

        found = ret.search_context("Ubuntu")
        assert len(found["matching_conversations"]) == 1
        assert len(found["matching_personal_memory"]) == 1

        win = ApexCockpitWindow(settings=settings, env_report=detect_environment(settings), service=svc)
        assert win.stack.count() >= 9
        win.close()
    finally:
        db.close()
        app.processEvents()
