"""Cross-platform runtime verification tests for Windows, macOS, and Linux."""

from __future__ import annotations

import os
import platform
import time
from pathlib import Path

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
