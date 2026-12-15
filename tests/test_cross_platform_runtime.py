"""Cross-platform runtime verification tests for Windows, macOS, and Linux."""

from __future__ import annotations

import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.config import ASSETS_DIR, ApexSettings, LOGO_PATH
from app.ipc import SingleInstanceServer, send_ipc_command
from app.lifecycle import AppLifecycle
from core.conversation import ConversationService
from notifications.desktop_notify import DesktopNotificationDispatcher
from platform_adapters import detect_system_capabilities, get_platform_adapter
from system.files import create_folder, search_files
from system.health_monitor import collect_full_health_report
from ui.cockpit import ApexCockpitWindow
from ui.welcome import build_startup_greeting_message, compute_time_greeting


def _qapp() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_platform_adapter_and_capabilities() -> None:
    adapter = get_platform_adapter()
    caps = detect_system_capabilities()
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        assert adapter.capabilities.os_family == "windows"
        assert caps.os_family == "windows"
        assert isinstance(adapter.list_installed_apps(limit=10), list)
    elif sys_name == "darwin":
        assert adapter.capabilities.os_family == "macos"
        assert caps.os_family == "macos"
        assert isinstance(adapter.list_installed_apps(limit=10), list)
    else:
        assert adapter.capabilities.os_family == "linux"
        assert caps.os_family == "linux"
    assert caps.cpu_cores >= 1
    assert caps.ram_total_gb > 0


def test_assets_health_files_and_notifications(tmp_path: Path) -> None:
    assert LOGO_PATH.is_file()
    assert (ASSETS_DIR / "apex_icon.png").is_file()
    assert (ASSETS_DIR / "apex_icon.ico").is_file()

    health = collect_full_health_report(scope="all")
    assert "cpu" in health and "memory" in health and "storage" in health and "battery" in health

    sub = tmp_path / "apex_files_test"
    res = create_folder(str(sub))
    assert res["created"] is True and sub.is_dir()
    sample = sub / "hello.txt"
    sample.write_text("apex", encoding="utf-8")
    matches = search_files(str(sub), "*.txt")
    assert str(sample.resolve()) in matches

    disp = DesktopNotificationDispatcher(timezone_name="Asia/Kolkata")
    assert len(disp.list_history()) == 0


def test_lifecycle_ipc_and_cockpit_boot(tmp_path: Path) -> None:
    _qapp()
    lc = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=tmp_path / "xp.db")
    lc.startup()
    try:
        svc = ConversationService(settings=lc.settings, db=lc.db)
        cockpit = ApexCockpitWindow(
            settings=lc.settings,
            env_report=lc.env_report,
            service=svc,
        )
        assert cockpit.windowTitle().startswith("APEX")
        cockpit.force_quit()
    finally:
        lc.shutdown()


def test_single_instance_ipc_loopback() -> None:
    seen: list[str] = []

    def on_cmd(cmd: str) -> dict[str, object]:
        seen.append(cmd)
        return {"ok": True, "echo": cmd}

    srv = SingleInstanceServer(on_command=on_cmd)
    # Only test when another local APEX desktop instance isn't holding the lock
    if srv.acquire_and_start():
        try:
            time.sleep(0.05)
            pong = send_ipc_command("PING")
            assert pong is not None and pong.get("ok") is True
            assert "PING" in seen
        finally:
            srv.stop()


def test_startup_greeting_time_brackets_and_single_speak(tmp_path: Path) -> None:
    tz = timezone.utc
    assert compute_time_greeting(datetime(2026, 12, 15, 5, 0, tzinfo=tz)) == "GOOD MORNING"
    assert compute_time_greeting(datetime(2026, 12, 15, 11, 59, tzinfo=tz)) == "GOOD MORNING"
    assert compute_time_greeting(datetime(2026, 12, 15, 12, 0, tzinfo=tz)) == "GOOD AFTERNOON"
    assert compute_time_greeting(datetime(2026, 12, 15, 16, 59, tzinfo=tz)) == "GOOD AFTERNOON"
    assert compute_time_greeting(datetime(2026, 12, 15, 17, 0, tzinfo=tz)) == "GOOD EVENING"
    assert compute_time_greeting(datetime(2026, 12, 15, 20, 59, tzinfo=tz)) == "GOOD EVENING"
    assert compute_time_greeting(datetime(2026, 12, 15, 21, 0, tzinfo=tz)) == "GOOD NIGHT"
    assert compute_time_greeting(datetime(2026, 12, 15, 4, 59, tzinfo=tz)) == "GOOD NIGHT"

    _, m_text = build_startup_greeting_message("Sujith", datetime(2026, 12, 15, 8, 30, tzinfo=tz))
    _, a_text = build_startup_greeting_message("Sujith", datetime(2026, 12, 15, 14, 0, tzinfo=tz))
    _, e_text = build_startup_greeting_message("Sujith", datetime(2026, 12, 15, 19, 0, tzinfo=tz))
    _, n_text = build_startup_greeting_message("", datetime(2026, 12, 15, 23, 0, tzinfo=tz))
    assert "Good morning! Welcome back, Sujith." in m_text
    assert "Good afternoon! Welcome back, Sujith." in a_text
    assert "Good evening! Welcome back, Sujith." in e_text
    assert "Good night! Welcome back." in n_text

    _qapp()
    lc = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=tmp_path / "greet.db")
    lc.startup()
    try:
        svc = ConversationService(settings=lc.settings, db=lc.db)
        svc.db.set_state("onboarding_completed", "true")
        svc.db.set_state("user_display_name", "Sujith")
        lc.settings.set_gemini_key("test-dummy-key-for-ui-only")
        cockpit = ApexCockpitWindow(settings=lc.settings, env_report=lc.env_report, service=svc)
        with patch.object(cockpit.voice_service, "speak_startup_greeting", return_value={"ok": True, "spoken": True}) as mock_speak:
            cockpit.show_welcome_experience()
            cockpit.show_welcome_experience()
            time.sleep(0.08)
            assert mock_speak.call_count == 1
        cockpit.force_quit()
    finally:
        lc.shutdown()


def test_tls_identity_handles_long_hostname(tmp_path: Path) -> None:
    from remote.tls import ensure_tls_identity_bundle

    long_host = "MacBook-Pro-with-a-very-long-organizational-domain-name-exceeding-64-chars.local"
    with patch("remote.tls.socket.gethostname", return_value=long_host):
        bundle = ensure_tls_identity_bundle(tls_dir=tmp_path / "tls")
    assert bundle.cert_path.is_file()
    assert len(bundle.cert_sha256) == 64
