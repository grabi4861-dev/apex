"""Tests for APEX News Intelligence, Document Creation, Health Monitor, and Secure Phone Remote."""

from __future__ import annotations

import asyncio
import json
import os
import ssl
import time
from pathlib import Path

import httpx
import pytest
from websockets.asyncio.client import connect as ws_connect

from app.config import ApexSettings
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from memory.database import DatabaseManager
from news.collector import NewsArticle, NewsFeedSource, deduplicate_articles, parse_rss_or_atom
from news.documents import create_and_open_news_document
from news.reader import NewsSpeechReader, format_story_for_speech
from news.research import NewsSessionTracker, fetch_article_content
from news.summarizer import (
    BriefingSection,
    NewsBriefing,
    build_daily_briefing,
    format_briefing_markdown,
    format_briefing_text,
)
from remote.server import ApexRemoteServer
from system.health_monitor import (
    LaptopHealthMonitorService,
    collect_full_health_report,
    read_battery_health,
    read_storage_health,
    read_thermal_sensors,
)


class _StubProvider(AIProvider):
    @property
    def name(self) -> str:
        return "Stub"

    @property
    def model_name(self) -> str:
        return "stub"

    def is_configured(self) -> bool:
        return False

    def generate(
        self,
        system_prompt: str,
        messages: list[ProviderMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.7,
    ) -> ProviderResponse:
        return ProviderResponse(text="ok", model_used="stub", provider_name="Stub")


def test_news_dedup_priority_and_markdown_doc(tmp_path: Path) -> None:
    src1 = NewsFeedSource("BleepingComputer", "https://example.com/1", "Cybersecurity", "Established", "cybersecurity", 1)
    xml = """<?xml version="1.0"?><rss version="2.0"><channel>
      <item><title>Critical Linux Kernel Vulnerability Patched</title><link>https://example.com/a1</link><pubDate>Sat, 12 Dec 2026 12:00:00 GMT</pubDate><description>Security patch released.</description></item>
      <item><title>Critical Linux Kernel Vulnerability Patched</title><link>https://example.com/a1/</link><pubDate>Sat, 12 Dec 2026 12:00:00 GMT</pubDate><description>Duplicate story.</description></item>
    </channel></rss>"""
    parsed = parse_rss_or_atom(xml, src1, limit=5)
    deduped = deduplicate_articles(parsed)
    assert len(deduped) == 1
    assert deduped[0].section_key == "cybersecurity"
    assert "IST" in deduped[0].published_local

    art2 = NewsArticle(
        title="Bengaluru Metro Phase Update",
        link="https://example.com/ka1",
        published="2026-12-13 07:00 AM IST",
        published_local="2026-12-13 07:00 AM IST",
        summary="New commuter update in Bengaluru.",
        source_name="The Hindu",
        category="Karnataka",
        credibility="Established",
        section_key="karnataka",
        priority=5,
        status="confirmed",
        why_it_matters="Affects Bengaluru commuters.",
    )
    briefing = NewsBriefing(
        date_str="2026-12-13",
        time_str="08:00 AM",
        timezone_name="Asia/Kolkata",
        sections=[
            BriefingSection(1, "cybersecurity", "SECTION 1 — CYBERSECURITY AND CYBERCRIME", [deduped[0]]),
            BriefingSection(5, "karnataka", "SECTION 5 — KARNATAKA", [art2]),
        ],
        all_stories=[deduped[0], art2],
        online=True,
    )
    text_out = format_briefing_text(briefing)
    assert "APEX DAILY INTELLIGENCE BRIEFING" in text_out
    assert "SECTION 1 — CYBERSECURITY AND CYBERCRIME" in text_out
    assert "SECTION 5 — KARNATAKA" in text_out

    md_out = format_briefing_markdown(briefing)
    assert "## Research Sources" in md_out
    assert "https://example.com/a1" in md_out

    doc_res = create_and_open_news_document(briefing, output_dir=tmp_path, open_in_editor=False)
    assert doc_res["ok"] is True
    assert doc_res["created"] is True
    created_file = Path(doc_res["path"])
    assert created_file.is_file()
    assert created_file.name == "APEX_News_2026-12-13.md"
    assert "## Research Sources" in created_file.read_text(encoding="utf-8")

    # Story session tracking & TTS speech formatting
    tracker = NewsSessionTracker()
    tracker.update(briefing.all_stories, briefing_text=text_out)
    assert tracker.resolve_story("second").title == "Bengaluru Metro Phase Update"
    assert tracker.resolve_story("1").title == "Critical Linux Kernel Vulnerability Patched"

    speech = format_story_for_speech(art2, 2, 2, include_url=False)
    assert "https://" not in speech
    assert "Bengaluru Metro Phase Update" in speech


def test_ssrf_guard_and_offline_briefing_honesty(monkeypatch) -> None:
    res_local = fetch_article_content("http://127.0.0.1:8080/secret")
    assert res_local.accessible is False
    assert "Blocked" in res_local.error

    monkeypatch.setattr("news.summarizer.fetch_news_with_diagnostics", lambda **_kw: ([], ["offline"]))
    offline = build_daily_briefing(provider=None)
    assert offline.online is False
    assert "could not be verified" in format_briefing_text(offline).lower()


def test_news_speech_reader_controls() -> None:
    class _FakeTTS:
        def __init__(self):
            class _Int:
                def request_interrupt(self):
                    pass

            self.interrupt = _Int()
            self.spoken: list[str] = []

        def speak(self, text: str) -> bool:
            self.spoken.append(text)
            time.sleep(0.05)
            return True

    art = NewsArticle("Headline One", "https://example.com/1", "today", "Summary text.", "Src", "AI", "Official")
    reader = NewsSpeechReader(tts=_FakeTTS())
    res = reader.start([art])
    assert res["ok"] is True
    assert reader.pause()["ok"] is True
    assert reader.state == "PAUSED"
    assert reader.resume()["ok"] is True
    assert reader.stop()["ok"] is True


def test_laptop_health_monitor_and_alerts(tmp_path: Path) -> None:
    report = collect_full_health_report()
    assert "cpu" in report and "memory" in report and "storage" in report
    bat = read_battery_health()
    assert "available" in bat
    therm = read_thermal_sensors()
    assert "available" in therm
    disks = read_storage_health()
    assert len(disks) >= 1

    db = DatabaseManager(tmp_path / "health.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        mon = LaptopHealthMonitorService(db=db, timezone_name="Asia/Kolkata")
        mon.update_preferences({
            "battery_low_percent": 30,
            "temp_warning_c": 70.0,
            "storage_low_gb": 50.0,
            "memory_high_percent": 80.0,
        })
        fake_report = {
            "cpu": {"percent": 20.0},
            "memory": {"percent": 85.0, "used_gb": 6.8, "total_gb": 8.0},
            "battery": {"available": True, "power_plugged": False, "percent": 15.0},
            "temperature": {"available": True, "max_cpu_c": 82.0},
            "storage": [{"mountpoint": "/", "free_gb": 5.0, "percent_used": 95.0}],
            "heavy_processes": [{"name": "python3", "memory_mb": 450}],
        }
        alerts = mon.evaluate_once(report_override=fake_report)
        cats = {a.category for a in alerts}
        assert {"battery", "temperature", "storage", "memory"}.issubset(cats)

        # Dedup prevents immediate repeat spam
        alerts_repeat = mon.evaluate_once(report_override=fake_report)
        assert len(alerts_repeat) == 0

        # Pending queue per device + ack
        pending = mon.get_pending_alerts_for_device("dev_test1")
        assert len(pending) >= 4
        acked = mon.mark_alerts_delivered("dev_test1", [a["alert_id"] for a in pending])
        assert acked == len(pending)
        assert mon.get_pending_alerts_for_device("dev_test1") == []
    finally:
        db.close()


def test_remote_tls_pairing_commands_confirm_and_unpair(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "remote.db", timezone_name="Asia/Kolkata")
    db.initialize()
    settings = ApexSettings(GEMINI_API_KEY=None)
    svc = ConversationService(settings=settings, db=db, provider=_StubProvider())
    server = ApexRemoteServer(
        service=svc,
        health_monitor=svc.health_monitor,
        https_port=0,
        wss_port=0,
        bind_host="127.0.0.1",
        tls_dir=tmp_path / "tls",
    )
    info = server.start()
    try:
        assert info["running"] is True
        assert (os.stat(server.key_path).st_mode & 0o777) == 0o600

        pair_meta, png = server.generate_qr_pairing(ttl_seconds=120)
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        payload = pair_meta["payload"]

        # Unauthenticated request rejected
        ssl_ctx = ssl.create_default_context(cafile=str(server.cert_path))
        ssl_ctx.check_hostname = False
        base_url = f"https://127.0.0.1:{info['https_port']}"
        with httpx.Client(verify=ssl_ctx, timeout=5.0, trust_env=False) as client:
            r_unauth = client.get(f"{base_url}/api/v1/health")
            assert r_unauth.status_code == 401

            # Complete QR pairing
            r_pair = client.post(
                f"{base_url}/api/v1/pair",
                json={"pair_token": payload["pair_token"], "device_name": "Pixel Test", "device_model": "Pixel"},
            )
            assert r_pair.status_code == 200
            pair_data = r_pair.json()
            assert pair_data["ok"] is True
            dev_id = pair_data["device_id"]
            token = pair_data["auth_token"]

            # Replay same pair_token must fail
            r_replay = client.post(
                f"{base_url}/api/v1/pair",
                json={"pair_token": payload["pair_token"], "device_name": "Evil Phone"},
            )
            assert r_replay.status_code == 401

            # Verify plaintext token is NOT stored in DB
            row = db.connect().execute("SELECT token_hash FROM paired_devices WHERE device_id = ?", (dev_id,)).fetchone()
            assert row["token_hash"] != token

            headers = {"Authorization": f"Bearer {token}", "X-Device-ID": dev_id}

            # Blocked raw shell pattern
            r_blocked = client.post(
                f"{base_url}/api/v1/command",
                headers=headers,
                json={"command_id": "cmd_bad1", "text": "rm -rf /"},
            )
            assert r_blocked.json()["status"] == "denied"

            # Verify command history, FCM status, alert read/clear endpoints
            r_cmds = client.get(f"{base_url}/api/v1/commands", headers=headers)
            assert r_cmds.status_code == 200 and r_cmds.json()["ok"] is True
            assert any(c["command_id"] == "cmd_bad1" for c in r_cmds.json()["commands"])

            r_fcm = client.get(f"{base_url}/api/v1/fcm/status", headers=headers)
            assert r_fcm.status_code == 200 and r_fcm.json()["ok"] is True

            # Trigger health alert while phone is disconnected, then verify WSS delivers it on connect
            test_alert = svc.health_monitor.create_test_alert("Battery at 14% test")

            async def _ws_flow() -> None:
                ws_url = f"wss://127.0.0.1:{info['wss_port']}/"
                async with ws_connect(ws_url, ssl=ssl_ctx, additional_headers=headers, proxy=None) as ws:
                    msg1 = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                    assert msg1["type"] == "connected"
                    msg2 = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                    assert msg2["type"] == "pending_alerts"
                    assert any(a["alert_id"] == test_alert.alert_id for a in msg2["alerts"])

                    # Ping/pong heartbeat
                    await ws.send(json.dumps({"type": "ping"}))
                    pong = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                    assert pong["type"] == "pong"

            asyncio.run(_ws_flow())

            # Mark read & clear alert
            r_mr = client.post(f"{base_url}/api/v1/alerts/mark_read", headers=headers, json={"alert_ids": [test_alert.alert_id]})
            assert r_mr.json()["marked_read"] >= 1
            r_clr = client.post(f"{base_url}/api/v1/alerts/clear", headers=headers, json={"alert_ids": [test_alert.alert_id]})
            assert r_clr.json()["cleared"] >= 1

            # Short-code pairing flow
            sc_meta, _ = server.generate_qr_pairing(ttl_seconds=120)
            r_sc = client.post(
                f"{base_url}/api/v1/pair",
                json={"short_code": sc_meta["short_code"], "device_name": "Code Phone"},
            )
            assert r_sc.status_code == 200 and r_sc.json()["ok"] is True

            # Unpair immediately revokes device
            r_unpair = client.post(f"{base_url}/api/v1/unpair", headers=headers, json={})
            assert r_unpair.json()["unpaired"] is True

            r_after = client.get(f"{base_url}/api/v1/health", headers=headers)
            assert r_after.status_code == 401
    finally:
        server.stop()
        db.close()
