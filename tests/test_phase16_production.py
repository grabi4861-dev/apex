"""Phase 16 production verification tests: env profiles, updater, cross-platform capabilities, relay & rate limiting, website redesign."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.config import ApexSettings
from app.lifecycle import AppLifecycle
from app.updater import check_for_updates, compare_versions, parse_semver
from core.conversation import ConversationService
from platform_adapters.capabilities import detect_system_capabilities
from remote.auth import RemoteAuthManager
from remote.relay import get_relay_status, validate_relay_url
from remote.server import ApexRemoteServer
from system.files import _is_protected_path
from system.health_monitor import LaptopHealthMonitorService

ROOT = Path(__file__).resolve().parents[1]


def test_env_profiles_and_crash_hooks(tmp_path: Path):
    dev = ApexSettings(APEX_ENV="dev", GEMINI_API_KEY=None)
    assert dev.apex_env == "development" and dev.is_development()
    stg = ApexSettings(APEX_ENV="stage", GEMINI_API_KEY=None)
    assert stg.apex_env == "staging" and stg.is_staging()
    prd = ApexSettings(APEX_ENV="production", GEMINI_API_KEY=None)
    assert prd.apex_env == "production" and prd.is_production()

    lc = AppLifecycle(settings=prd, db_path=tmp_path / "prod.db")
    rep = lc.startup()
    try:
        assert rep.app_version
        assert rep.apex_env == "production"
        assert rep.capabilities is not None
        assert rep.arch
    finally:
        lc.shutdown()


def test_updater_semver_and_https_validation():
    assert parse_semver("v1.2.3") == (1, 2, 3)
    assert compare_versions("1.0.0", "1.0.1") == -1
    assert compare_versions("1.0.0", "1.0.0") == 0
    assert compare_versions("2.0.0", "1.9.9") == 1

    bad = check_for_updates("http://insecure.example.com/manifest.json")
    assert bad.ok is False
    assert "HTTPS" in bad.error


def test_cross_platform_capabilities_and_protected_paths():
    lin = detect_system_capabilities("linux")
    assert lin.os_family == "linux"
    assert lin.tested_on_hardware is True

    win = detect_system_capabilities("windows")
    assert win.os_family == "windows"
    assert win.tested_on_hardware is False
    assert win.display_session == "win32"

    mac = detect_system_capabilities("darwin")
    assert mac.os_family == "macos"
    assert mac.tested_on_hardware is False
    assert mac.display_session == "cocoa"

    assert _is_protected_path(Path("/"))
    assert _is_protected_path(Path.home())
    assert _is_protected_path(Path("/System"))


def test_relay_validation_and_server_rate_limiting(tmp_path: Path):
    ok_bad, _ = validate_relay_url("http://insecure.local")
    assert ok_bad is False
    ok_good, clean = validate_relay_url("wss://relay.apex.example/ws")
    assert ok_good is True and clean == "wss://relay.apex.example/ws"

    st_off = get_relay_status("")
    assert st_off["configured"] is False and st_off["mode"] == "local_lan_tls"

    st_on = get_relay_status("wss://relay.apex.example/ws", connected=True)
    assert st_on["configured"] is True and st_on["connected"] is True

    lc = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=tmp_path / "srv.db")
    lc.startup()
    try:
        svc = ConversationService(settings=lc.settings, db=lc.db)
        assert "get_platform_capabilities" in svc.tool_router.list_tool_names()
        readiness = svc.get_module_readiness()
        assert any("OS Platform Adapter" in r["module"] for r in readiness)

        hm = LaptopHealthMonitorService(db=lc.db)
        srv = ApexRemoteServer(
            service=svc,
            health_monitor=hm,
            https_port=0,
            wss_port=0,
            tls_dir=tmp_path / "tls",
            relay_url="wss://relay.apex.example/ws",
        )
        meta, _png = srv.generate_qr_pairing()
        assert meta["payload"].get("relay_url") == "wss://relay.apex.example/ws"

        # Rate limiter allows 8 hits and blocks the 9th
        for _ in range(8):
            assert srv._check_rate_limit("pair:127.0.0.1", max_hits=8, window_sec=60.0) is True
        assert srv._check_rate_limit("pair:127.0.0.1", max_hits=8, window_sec=60.0) is False
    finally:
        lc.shutdown()


def test_website_redesign_cinematic_themes_and_12_capabilities():
    src_dir = ROOT / "website" / "src"
    for fp in src_dir.rglob("*"):
        if fp.is_file() and fp.suffix in {".ts", ".tsx", ".css"}:
            txt = fp.read_text(encoding="utf-8")
            assert "#ff2e3b" not in txt.lower(), f"Old red color leaked into {fp}"
            assert "#e50914" not in txt.lower(), f"Old red color leaked into {fp}"
            assert "#050608" not in txt.lower(), f"Old black bg leaked into {fp}"
            assert "#8b5cf6" not in txt.lower(), f"Generic purple gradient leaked into {fp}"

    intro_tsx = (src_dir / "components" / "CinematicIntro.tsx").read_text(encoding="utf-8")
    for phrase in (
        "WELCOME TO THE FUTURE.",
        "YOUR OWN PERSONAL AI EXECUTIVE.",
        "AUTONOMOUS PERSONAL EXECUTIVE",
        "BEYOND COMMAND. BEYOND LIMITS.",
        "Skip Intro",
    ):
        assert phrase in intro_tsx

    caps_tsx = (src_dir / "components" / "CapabilityShowcase.tsx").read_text(encoding="utf-8")
    for cap in (
        "Hybrid Voice Pipeline",
        "Background Wake-Word",
        "Autonomous Reasoning",
        "Screen Vision",
        "Desktop Workstation Control",
        "Browser Profile Intelligence",
        "File & Folder Operations",
        "Live Laptop Camera (WebRTC & WSS)",
        "Android Remote & WSS Relay",
        "BiometricPrompt & Keystore",
        "Automation & News Briefings",
        "Real Hardware Telemetry",
    ):
        assert cap in caps_tsx

    theme_tsx = (src_dir / "components" / "ThemeProvider.tsx").read_text(encoding="utf-8")
    assert '"system"' in theme_tsx and '"dark"' in theme_tsx and '"light"' in theme_tsx
