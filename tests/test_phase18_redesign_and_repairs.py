"""Phase 18 end-to-end tests for QR countdown sync, background voice isolation, native notifications, and website redesign."""

from __future__ import annotations

import hashlib
import json
import os
import ssl
import time
import urllib.request
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.config import ApexSettings
from app.lifecycle import AppLifecycle
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from notifications.desktop_notify import DesktopNotificationDispatcher
from remote.server import ApexRemoteServer
from system.health_monitor import LaptopHealthMonitorService
from ui.cockpit import ApexCockpitWindow
from ui.remote_dialog import RemotePairingDialog
from ui.remote_view import RemoteDevicesScreen
from voice.pipeline import VoiceAssistantService, format_voice_stage

ROOT = Path(__file__).resolve().parents[1]


def _qapp() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


class _DummyProvider(AIProvider):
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
        return ProviderResponse(text="OK", model_used="stub-1", provider_name="Stub")


def _https_get(url: str) -> tuple[int, dict]:
    ctx = ssl._create_unverified_context()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ctx),
    )
    with opener.open(url, timeout=5.0) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_pairing_countdown_sync_cancel_expiry_and_pair_info_endpoint(tmp_path: Path) -> None:
    _qapp()
    lc = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=tmp_path / "pair_sync.db")
    lc.startup()
    try:
        svc = ConversationService(settings=lc.settings, db=lc.db, provider=_DummyProvider())
        hm = LaptopHealthMonitorService(db=lc.db, timezone_name="Asia/Kolkata")
        srv = ApexRemoteServer(
            service=svc,
            health_monitor=hm,
            https_port=0,
            wss_port=0,
            tls_dir=tmp_path / "tls",
        )
        info = srv.start()
        try:
            screen = RemoteDevicesScreen(svc, remote_server=srv)
            dlg = RemotePairingDialog(remote_server=srv)

            # Active session countdown is positive, synced, and never negative
            snap = srv.auth.get_pairing_state_snapshot()
            assert snap["state"] == "waiting_scan"
            assert snap["active_session"]["remaining_seconds"] > 0

            # Manual fallback info endpoint returns real laptop metadata + cert fingerprint
            st, pair_info = _https_get(f"https://127.0.0.1:{info['https_port']}/api/v1/pair/info")
            assert st == 200 and pair_info["ok"] is True
            assert pair_info["cert_sha256"] == info["cert_sha256"]
            assert pair_info["pairing_active"] is True

            # Cancelling stops countdown immediately and invalidates session
            screen._cancel_qr()
            snap_after_cancel = srv.auth.get_pairing_state_snapshot()
            assert snap_after_cancel["state"] == "cancelled"
            assert snap_after_cancel["active_session"] is None
            assert "cancelled" in screen.countdown_lbl.text().lower()
            dlg._sync_countdown()
            assert "cancelled" in dlg.exp_lbl.text().lower()

            # Regenerate & simulate expiry -> countdown clamps to 0 and cleans up session
            screen._generate_qr()
            srv.auth._active_pair.expires_at_mono = time.monotonic() - 1.0  # type: ignore[union-attr]
            screen._tick_countdown()
            assert srv.auth.get_active_pairing_summary() is None
            assert "expired" in screen.countdown_lbl.text().lower()
            dlg.close()
            screen.close()
        finally:
            srv.stop()
    finally:
        lc.shutdown()


def test_cockpit_startup_and_background_voice_isolation(tmp_path: Path) -> None:
    _qapp()
    lc = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY="AIzaSyFakeKey1234567890"), db_path=tmp_path / "cockpit.db")
    lc.startup()
    try:
        svc = ConversationService(settings=lc.settings, db=lc.db, provider=_DummyProvider())
        hm = LaptopHealthMonitorService(db=lc.db, timezone_name="Asia/Kolkata")
        srv = ApexRemoteServer(service=svc, health_monitor=hm, https_port=0, wss_port=0, tls_dir=tmp_path / "tls")
        # Must initialize cleanly without _voice_bridge AttributeError!
        cockpit = ApexCockpitWindow(
            settings=lc.settings,
            env_report=lc.env_report,
            service=svc,
            remote_server=srv,
        )
        assert cockpit.notifications_screen is not None
        assert cockpit._voice_bridge is not None

        # Stopping listening sets state STOPPED (never LISTENING) and releases mic
        cockpit.voice_service.mic.set_permission(True)
        cockpit.set_voice_listening(False)
        assert cockpit.voice_service.is_running() is False
        assert cockpit.voice_service.state == "STOPPED"
        assert format_voice_stage("STOPPED") == "STOPPED"
        assert "Stopped" in cockpit.voice_screen.rec_status_lbl.text()

        # Closing cockpit window without force_quit hides instead of destroying
        cockpit.show()
        cockpit.close()
        assert cockpit.isVisible() is False

        cockpit.force_quit()
    finally:
        lc.shutdown()


def test_desktop_notifications_and_fast_datetime_latency(tmp_path: Path) -> None:
    disp = DesktopNotificationDispatcher(timezone_name="Asia/Kolkata")
    e1 = disp.notify(category="pairing", title="Pairing Request", message="Pixel 9", dedup_key="p1", cooldown_sec=5.0)
    e2 = disp.notify(category="pairing", title="Pairing Request", message="Pixel 9", dedup_key="p1", cooldown_sec=5.0)
    assert e1 is not None
    assert e2 is None  # deduplicated inside cooldown
    assert len(disp.list_history()) == 1

    db = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=tmp_path / "fast_dt.db")
    db.startup()
    try:
        prov = _DummyProvider()
        svc = ConversationService(settings=db.settings, db=db.db, provider=prov)
        t0 = time.perf_counter()
        _conv, _u, _a, reply = svc.send_message("Current time", is_voice=True)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert reply.execution_path == "local_fast"
        assert prov.calls == 0
        assert elapsed_ms < 250.0
    finally:
        db.shutdown()


def test_website_redesign_structure_and_release_checksums() -> None:
    src = ROOT / "website" / "src"
    for rel in (
        "components/ParticleField.tsx",
        "components/ApexRibbonStage3D.tsx",
        "components/CinematicIntro.tsx",
        "components/DownloadCenter.tsx",
        "components/ApexLanding.tsx",
        "components/SiteHeader.tsx",
        "components/SiteFooter.tsx",
        "app/about/page.tsx",
        "app/features/page.tsx",
        "app/how-it-works/page.tsx",
        "app/desktop/page.tsx",
        "app/android/page.tsx",
        "app/security/page.tsx",
        "app/downloads/page.tsx",
        "app/docs/page.tsx",
        "app/faq/page.tsx",
        "app/contact/page.tsx",
        "app/loading.tsx",
        "app/not-found.tsx",
        "app/error.tsx",
    ):
        assert (src / rel).is_file(), f"Missing redesigned file: {rel}"

    releases = json.loads((src / "data" / "releases.json").read_text(encoding="utf-8"))
    deb_path = ROOT / "dist" / "apex-agent_1.0.0_amd64.deb"
    apk_path = ROOT / "dist" / "APEX-Remote-Android.apk"
    assert releases["platforms"]["linux"]["sha256"] == hashlib.sha256(deb_path.read_bytes()).hexdigest()
    assert releases["platforms"]["android"]["sha256"] == hashlib.sha256(apk_path.read_bytes()).hexdigest()
