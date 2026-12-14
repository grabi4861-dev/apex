"""Phase 15 tests: User Gemini API key onboarding, live validation, OS credential storage CRUD, and Android APK download policy."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLineEdit

from app.config import ApexSettings, SecretRedactingFilter, get_settings
from app.lifecycle import AppLifecycle
from core.ai_provider import verify_gemini_api_key
from core.conversation import ConversationService
from security.credentials import OSCredentialStore
from ui.cockpit import ApexCockpitWindow
from ui.onboarding import (
    FirstTimeOnboardingWidget,
    mark_onboarding_completed,
    needs_first_time_onboarding,
)

ROOT = Path(__file__).resolve().parents[1]


def _qapp() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_os_credential_store_crud_and_secret_redaction(tmp_path: Path):
    # 1. Vault persistence & restart restoration via get_settings()
    store = OSCredentialStore(vault_dir=tmp_path / "vault")
    info = store.store_gemini_key("AIzaSyTestFakeKey1234567890ABCDEF")
    assert info.backend_name
    assert store.load_gemini_key() == "AIzaSyTestFakeKey1234567890ABCDEF"

    # Restart simulation: fresh get_settings() restores saved key automatically
    restored = get_settings(credential_store=store)
    assert restored.has_gemini_key()
    assert restored.get_gemini_key() == "AIzaSyTestFakeKey1234567890ABCDEF"

    # Check secret redaction filter masks dynamic keys cleanly
    flt = SecretRedactingFilter()
    flt.add_secret("AIzaSyTestFakeKey1234567890ABCDEF")
    assert "[REDACTED]" in flt._redact("Failed using key AIzaSyTestFakeKey1234567890ABCDEF")
    assert "AIzaSyTestFakeKey" not in flt._redact("AIzaSyTestFakeKey1234567890ABCDEF")

    # Remove key -> persists across future restarts even if .env exists
    store.delete_gemini_key()
    assert store.load_gemini_key() is None
    after_remove = get_settings(credential_store=store)
    assert after_remove.has_gemini_key() is False


def test_real_os_keyring_roundtrip_if_available():
    # Uses isolated test service name so user production key is untouched
    kr_store = OSCredentialStore(
        prefer_os_keyring=True,
        service_name="apex-pytest-ephemeral-service",
    )
    kr_store.store_gemini_key("AIzaSyPytestKeyringProbe987654321")
    try:
        assert kr_store.load_gemini_key() == "AIzaSyPytestKeyringProbe987654321"
        desc = kr_store.describe_backend()
        assert desc.is_os_keyring is True
    finally:
        kr_store.delete_gemini_key()
        kr_store.clear_removed_marker()


def test_onboarding_empty_and_invalid_and_existing_key_skip(tmp_path: Path):
    _qapp()
    store = OSCredentialStore(vault_dir=tmp_path / "vault")
    settings = ApexSettings(GEMINI_API_KEY=None)
    lifecycle = AppLifecycle(settings=settings, db_path=tmp_path / "onboard_key.db")
    lifecycle.startup()
    try:
        service = ConversationService(settings=lifecycle.settings, db=lifecycle.db, credential_store=store)
        assert needs_first_time_onboarding(service, lifecycle.settings) is True

        widget = FirstTimeOnboardingWidget(lifecycle.settings, service)
        assert widget.pages.currentIndex() == 0
        widget.name_input.setText("Sujith")
        widget._on_name_continue()
        assert widget.pages.currentIndex() == 1

        # Password mask & Show/Hide toggle
        assert widget.api_key_input.echoMode() == QLineEdit.EchoMode.Password
        widget.toggle_key_btn.click()
        assert widget.api_key_input.echoMode() == QLineEdit.EchoMode.Normal
        widget.toggle_key_btn.click()
        assert widget.api_key_input.echoMode() == QLineEdit.EchoMode.Password

        # Empty key check
        widget.api_key_input.setText("   ")
        widget.start_gemini_activation()
        assert widget.key_status_lbl.text() == "Invalid API Key."

        # Mocked invalid key in UI activation check
        bad_res = service.verify_and_save_gemini_key("")
        assert bad_res["ok"] is False and bad_res["status"] == "Invalid API Key."

        # Startup skip when valid saved key + onboarding complete exist
        lifecycle.settings.set_gemini_key("AIzaSySavedKeyForCockpitSkipTest12345")
        mark_onboarding_completed(service)
        assert needs_first_time_onboarding(service, lifecycle.settings) is False

        cockpit = ApexCockpitWindow(settings=lifecycle.settings, env_report=lifecycle.env_report, service=service)
        cockpit.show_welcome_experience()
        assert cockpit._root_stack.currentWidget() is cockpit.welcome_widget
        cockpit.force_quit()
    finally:
        lifecycle.shutdown()


def test_live_gemini_invalid_valid_update_and_remove(tmp_path: Path):
    env_key = ApexSettings().get_gemini_key()
    assert env_key, "Configured local Gemini key in .env is required for live verification test"

    # 1. Invalid key must fail against real Gemini API
    inv = verify_gemini_api_key("AIzaSyDefinitelyInvalidApexTestKey000000")
    assert inv["ok"] is False
    assert inv["status"] == "Invalid API Key."

    # 2. Valid key must succeed against real Gemini API & update/remove safely
    store = OSCredentialStore(vault_dir=tmp_path / "live_vault")
    lc = AppLifecycle(settings=ApexSettings(GEMINI_API_KEY=None), db_path=tmp_path / "live.db")
    lc.startup()
    try:
        svc = ConversationService(settings=lc.settings, db=lc.db, credential_store=store)
        res = svc.verify_and_save_gemini_key(env_key, persist=True)
        assert res["ok"] is True
        assert res["status"] == "APEX Activated."
        assert res["model_used"]

        # Real live Gemini response via activated brain
        reply = svc.brain.think("Reply with exactly one word: PONG", mode_override="operator")
        assert not reply.error
        assert "pong" in reply.text.lower()

        # Replacing with an invalid key MUST preserve the existing active working key
        fail_update = svc.verify_and_save_gemini_key("AIzaSyBadReplacementKey000000", persist=True)
        assert fail_update["ok"] is False
        assert svc.settings.get_gemini_key() == env_key
        assert svc.provider.is_configured() is True

        # Removing saved key clears storage & disables cloud provider cleanly
        rem = svc.remove_gemini_key()
        assert rem["ok"] is True
        assert svc.settings.has_gemini_key() is False
        assert svc.provider.is_configured() is False
        assert store.load_gemini_key() is None
    finally:
        lc.shutdown()


def test_website_no_store_wording_and_signed_apk():
    # Confirm zero Google Play Store / Apple App Store references in website source or docs
    forbidden = ("play store", "app store", "google play", "play.google.com", "apps.apple.com")
    for folder in (ROOT / "website" / "src", ROOT / "docs"):
        for file_path in folder.rglob("*"):
            if file_path.is_file() and file_path.suffix in {".ts", ".tsx", ".css", ".json", ".md"}:
                text = file_path.read_text(encoding="utf-8", errors="ignore").lower()
                for term in forbidden:
                    assert term not in text, f"Forbidden store phrase {term!r} found in {file_path}"

    dl_tsx = (ROOT / "website" / "src" / "components" / "DownloadCenter.tsx").read_text(encoding="utf-8")
    for required_label in (
        "Download APEX for Windows",
        "Download APEX for macOS",
        "Download APEX for Linux",
        "Download APEX Android APK",
        "Download APK",
        "Coming Soon",
    ):
        assert required_label in dl_tsx, f"Missing required website download label: {required_label}"

    # Confirm actual signed APK passes apksigner verify
    apk = ROOT / "dist" / "APEX-Remote-Android.apk"
    apksigner = Path.home() / "Android" / "Sdk" / "build-tools" / "35.0.0" / "apksigner"
    assert apk.is_file() and apksigner.is_file()
    out = subprocess.check_output([str(apksigner), "verify", "--print-certs", str(apk)], text=True)
    assert "Signer #1 certificate SHA-256 digest" in out
