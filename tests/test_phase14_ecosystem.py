"""Phase 14 tests for cross-platform adapters, onboarding, QR pairing approval, and release artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.config import ApexSettings
from app.lifecycle import AppLifecycle
from core.conversation import ConversationService
from platform_adapters import (
    LinuxPlatformAdapter,
    MacOSPlatformAdapter,
    WindowsPlatformAdapter,
    get_platform_adapter,
)
from remote.auth import RemoteAuthManager, render_qr_png_bytes
from ui.onboarding import (
    FirstTimeOnboardingWidget,
    is_onboarding_completed,
    mark_onboarding_completed,
    save_user_display_name,
)

ROOT = Path(__file__).resolve().parents[1]


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_platform_adapters_factory_and_contracts(monkeypatch):
    linux = get_platform_adapter("linux")
    assert isinstance(linux, LinuxPlatformAdapter)
    assert linux.capabilities.os_family == "linux"
    assert linux.capabilities.tested_on_hardware is True
    stats = linux.get_system_health("summary")
    assert isinstance(stats, dict) and stats
    assert isinstance(linux.check_os_permissions(), dict)

    monkeypatch.setattr("platform.system", lambda: "Windows")
    win = get_platform_adapter()
    assert isinstance(win, WindowsPlatformAdapter)
    assert win.capabilities.os_family == "windows"
    assert win.capabilities.tested_on_hardware is False
    assert isinstance(win.list_installed_apps(limit=5), list)
    assert isinstance(win.check_os_permissions(), dict)

    monkeypatch.setattr("platform.system", lambda: "Darwin")
    mac = get_platform_adapter()
    assert isinstance(mac, MacOSPlatformAdapter)
    assert mac.capabilities.os_family == "macos"
    assert mac.capabilities.tested_on_hardware is False
    perms = mac.check_os_permissions()
    assert isinstance(perms, dict) and perms


def test_onboarding_persistence_and_widget(tmp_path):
    _get_qapp()
    db_path = tmp_path / "apex_onboard.db"
    lifecycle = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=db_path)
    lifecycle.startup()
    try:
        service = ConversationService(settings=lifecycle.settings, db=lifecycle.db)
        assert not is_onboarding_completed(service)

        auth = RemoteAuthManager(lifecycle.db)

        class _StubRemoteServer:
            def generate_qr_pairing(self, ttl_seconds: int = 180):
                sess = auth.create_pairing_session(
                    host="192.168.1.50",
                    https_port=8443,
                    wss_port=8444,
                    cert_sha256="AA:BB:CC",
                    ttl_seconds=ttl_seconds,
                )
                return {
                    "short_code": sess.short_code,
                    "payload": sess.payload,
                }, render_qr_png_bytes(sess.payload_json)

            def list_paired_devices(self):
                return auth.list_devices()

            def revoke_device(self, device_id: str):
                return auth.revoke_device(device_id)

        widget = FirstTimeOnboardingWidget(lifecycle.settings, service, _StubRemoteServer())
        assert widget.pages.currentIndex() == 0

        widget.name_input.setText("Sujith")
        widget._on_name_continue()
        assert service.db.get_state("user_display_name") == "Sujith"
        assert "SUJITH" in widget.step2_welcome.text().upper()

        assert widget.pages.currentIndex() == 1  # Gemini API key step

        widget._open_qr_step()
        assert widget.pages.currentIndex() == 2  # Activation & QR pairing step
        assert "APX-" in widget.code_lbl.text()

        old_code = widget.code_lbl.text()
        widget.refresh_qr()
        assert widget.code_lbl.text() != old_code

        mark_onboarding_completed(service)
        assert is_onboarding_completed(service)
        assert save_user_display_name(service, "   Sujith   ") == "Sujith"
    finally:
        lifecycle.shutdown()


def test_qr_pairing_approval_expiration_revocation_and_repairing(tmp_path):
    db_path = tmp_path / "apex_pair.db"
    lifecycle = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=db_path)
    lifecycle.startup()
    try:
        auth = RemoteAuthManager(lifecycle.db)

        # 1. Expiration check & no permanent token inside QR payload
        expired_session = auth.create_pairing_session(
            host="192.168.1.50",
            https_port=8443,
            wss_port=8444,
            cert_sha256="DE:AD:BE:EF",
            ttl_seconds=30,
        )
        qr_payload = json.loads(expired_session.payload_json)
        assert "auth_token" not in qr_payload
        assert qr_payload["pair_token"] == expired_session.pair_token
        expired_session.expires_at_mono = time.monotonic() - 10
        res_exp = auth.complete_pairing(
            pair_token=expired_session.pair_token,
            device_id="phone-1",
            device_name="Pixel Test",
        )
        assert res_exp["ok"] is False
        assert "expired" in res_exp["error"].lower()

        # 2. Explicit laptop rejection
        session = auth.create_pairing_session(
            host="192.168.1.50",
            https_port=8443,
            wss_port=8444,
            cert_sha256="DE:AD:BE:EF",
            ttl_seconds=180,
        )
        auth.set_approval_callback(lambda req: False)
        res_denied = auth.complete_pairing(
            pair_token=session.pair_token,
            device_id="phone-1",
            device_name="Pixel Test",
        )
        assert res_denied["ok"] is False
        assert "declined" in res_denied["error"].lower()

        # 3. Explicit laptop approval -> authenticate -> revoke -> re-pair
        approved_notifications = []
        auth.set_approval_callback(lambda req: req["device_name"] == "Pixel Approved")
        auth.set_on_paired_callback(lambda info: approved_notifications.append(info["device_id"]))

        session2 = auth.create_pairing_session(
            host="192.168.1.50",
            https_port=8443,
            wss_port=8444,
            cert_sha256="DE:AD:BE:EF",
            ttl_seconds=180,
        )
        paired = auth.complete_pairing(
            pair_token=session2.pair_token,
            device_id="phone-approved",
            device_name="Pixel Approved",
            device_model="Pixel 8",
        )
        assert paired["ok"] is True
        assert approved_notifications == ["phone-approved"]

        ok, dev, _ = auth.authenticate("phone-approved", paired["auth_token"])
        assert ok is True and dev is not None

        assert auth.revoke_device("phone-approved")
        ok_after, _, msg_after = auth.authenticate("phone-approved", paired["auth_token"])
        assert ok_after is False and "revoked" in msg_after.lower()

        # Re-pairing issues a new valid token
        session3 = auth.create_pairing_session(
            host="192.168.1.50",
            https_port=8443,
            wss_port=8444,
            cert_sha256="DE:AD:BE:EF",
            ttl_seconds=180,
        )
        repaired = auth.complete_pairing(
            pair_token=session3.pair_token,
            device_id="phone-approved",
            device_name="Pixel Approved",
        )
        assert repaired["ok"] is True
        assert repaired["auth_token"] != paired["auth_token"]
        ok_re, _, _ = auth.authenticate("phone-approved", repaired["auth_token"])
        assert ok_re is True
    finally:
        lifecycle.shutdown()


def test_deb_package_and_website_release_checksums():
    deb = ROOT / "dist" / "apex-agent_1.0.0_amd64.deb"
    apk = ROOT / "dist" / "APEX-Remote-Android.apk"
    sums_file = ROOT / "dist" / "SHA256SUMS.txt"
    releases_json = ROOT / "website" / "src" / "data" / "releases.json"

    assert deb.exists() and deb.stat().st_size > 50_000
    assert apk.exists() and apk.stat().st_size > 1_000_000
    assert sums_file.exists()
    assert releases_json.exists()

    info = subprocess.check_output(["dpkg-deb", "-I", str(deb)], text=True)
    assert "Package: apex-agent" in info
    assert f"Version: {(ROOT / 'VERSION').read_text(encoding='utf-8').strip()}" in info

    contents = subprocess.check_output(["dpkg-deb", "-c", str(deb)], text=True).splitlines()
    assert not any(
        line.endswith("/.env") or "/.venv" in line or "/models/" in line
        for line in contents
    )

    data = json.loads(releases_json.read_text(encoding="utf-8"))
    for key in ("linux", "android"):
        entry = data["platforms"][key]
        assert entry["available"] is True
        target = ROOT / "website" / "public" / entry["downloadPath"].lstrip("/")
        assert target.exists(), f"Missing staged website release binary: {target}"
        actual_bytes = target.stat().st_size
        actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
        assert actual_bytes == entry["sizeBytes"]
        assert actual_sha == entry["sha256"]
        assert actual_sha in sums_file.read_text(encoding="utf-8")

    # Verify Windows and macOS point to permanent GitHub Release binaries with published SHA-256s
    for key in ("windows", "macos"):
        entry = data["platforms"][key]
        assert entry["available"] is True
        assert entry["downloadPath"].startswith("https://github.com/grabi4861-dev/apex/releases/download/")
        assert len(entry["sha256"]) == 64
        assert entry["sha256"] in sums_file.read_text(encoding="utf-8")
