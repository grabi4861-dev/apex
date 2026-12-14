"""Phase 10 tests verifying Gemini vision/fallback, voice repair, app discovery, Chrome profiles, terminal, and power controls."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import ApexSettings
from browser.chrome_profiles import list_chrome_profiles, resolve_chrome_profile
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from desktop.apps import (
    _match_desktop_app,
    _process_matches_terms,
    _resolve_process_terms,
    close_all_user_applications,
    close_application,
    detect_installed_terminal,
    discover_applications,
    find_application,
)
from memory.database import DatabaseManager
from terminal.launcher import _terminal_argv
from terminal.validator import validate_command
from voice.commands import parse_voice_lifecycle_command
from voice.wakeword import WakeWordDetector


class _StubProvider(AIProvider):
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
        return ProviderResponse(text="Verified.", model_used="stub-1", provider_name="Stub")


def test_required_section_11_tool_registry(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "reg.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
        names = set(svc.tool_router.list_tool_names())
        required_tools = {
            "open_application",
            "find_application",
            "list_installed_applications",
            "list_running_applications",
            "focus_application",
            "close_application",
            "close_all_user_applications",
            "minimize_window",
            "maximize_window",
            "restore_window",
            "switch_window",
            "list_chrome_profiles",
            "open_chrome_profile",
            "focus_chrome_profile",
            "inspect_google_accounts",
            "select_google_account",
            "inspect_screenshot",
            "capture_screenshot",
            "inspect_accessibility_tree",
            "click_element",
            "type_text",
            "press_key",
            "scroll_page",
            "open_terminal",
            "execute_validated_command",
            "inspect_command_output",
            "search_files",
            "open_file",
            "create_folder",
            "move_file",
            "copy_file",
            "system_information",
            "process_information",
            "lock_screen",
            "suspend_system",
            "restart_system",
            "shutdown_system",
            "show_apex_cockpit",
            "hide_apex_cockpit",
        }
        missing = required_tools - names
        assert not missing, f"Missing Section 11 tools: {sorted(missing)}"

        # Power shutdown & restart MUST be Level 3 Protected and blocked without confirmation
        sd_res = svc.tool_router.execute("shutdown_system", {})
        assert sd_res.success is False and sd_res.permission_level == 3
        rs_res = svc.tool_router.execute("restart_system", {})
        assert rs_res.success is False and rs_res.permission_level == 3
    finally:
        db.close()


def test_app_discovery_finds_antigravity_and_terminal() -> None:
    apps = discover_applications()
    assert len(apps) > 0
    ag = find_application("Antigravity")
    assert ag["found"] is True
    assert "antigravity" in ag["best_match"]["exec"].lower()

    ai_ed = find_application("Start my AI editor")
    assert ai_ed["found"] is True

    term = detect_installed_terminal()
    assert term is not None and term["binary"]

    files_app = find_application("Files")
    assert files_app["found"] is True
    assert "waydroid" not in files_app["best_match"]["desktop_id"].lower()

    # Ensure close_application("Files") NEVER matches unrelated processes with '--shared-files' in cmdline
    files_match = _match_desktop_app("files", apps)
    files_terms = _resolve_process_terms("files", files_match)
    assert "files" not in files_terms
    assert _process_matches_terms("chrome", "/opt/google/chrome/chrome", ["/opt/google/chrome/chrome", "--shared-files=v8"], files_terms) is False
    assert _process_matches_terms("nautilus", "/usr/bin/nautilus", ["/usr/bin/nautilus", "/home/user/Downloads"], files_terms) is True

    # Refuses to kill essential desktop processes or APEX
    refuse = close_application("gnome-shell")
    assert refuse["closed"] == 0 and refuse["verified"] is False


def test_chrome_profile_discovery_and_ambiguity(tmp_path: Path) -> None:
    chrome_dir = tmp_path / "chrome"
    for d in ("Default", "Profile 1", "Profile 2", "Profile 3"):
        (chrome_dir / d).mkdir(parents=True)
    local_state = {
        "profile": {
            "last_used": "Profile 1",
            "info_cache": {
                "Default": {"name": "Personal", "gaia_name": "Linux Sujith", "user_name": "personal@example.com"},
                "Profile 1": {"name": "Work", "gaia_name": "Work User", "user_name": "work1@example.com"},
                "Profile 2": {"name": "Work", "gaia_name": "Work Two", "user_name": "work2@example.com"},
                "Profile 3": {"name": "Study", "gaia_name": "Study User", "user_name": "study@example.com"},
            },
        }
    }
    (chrome_dir / "Local State").write_text(json.dumps(local_state), encoding="utf-8")

    profiles = list_chrome_profiles(user_data_dir=chrome_dir)
    assert [p.directory for p in profiles] == ["Default", "Profile 1", "Profile 2", "Profile 3"]

    r_pers = resolve_chrome_profile("personal", user_data_dir=chrome_dir)
    assert r_pers["resolved"] is True and r_pers["profile"]["directory"] == "Default"

    r_work = resolve_chrome_profile("work", user_data_dir=chrome_dir)
    assert r_work["resolved"] is False and r_work["ambiguous"] is True and len(r_work["candidates"]) == 2

    r_second = resolve_chrome_profile("second", user_data_dir=chrome_dir)
    assert r_second["resolved"] is True and r_second["profile"]["directory"] == "Profile 1"

    r_missing = resolve_chrome_profile("gaming", user_data_dir=chrome_dir)
    assert r_missing["resolved"] is False and r_missing["ambiguous"] is True


def test_voice_lifecycle_vs_laptop_power_and_wakeword() -> None:
    # Must NOT confuse laptop power commands with shutting down APEX
    assert parse_voice_lifecycle_command("APEX, shut down the laptop") is None
    assert parse_voice_lifecycle_command("APEX, power off the system") is None
    assert parse_voice_lifecycle_command("APEX, restart the computer") is None
    assert parse_voice_lifecycle_command("APEX, reboot Ubuntu") is None

    # Must still recognize APEX shutdown / close
    assert parse_voice_lifecycle_command("APEX, shut down apex").action == "shutdown_request"
    assert parse_voice_lifecycle_command("APEX, hide yourself").action == "close_window"
    assert parse_voice_lifecycle_command("APEX, show yourself").action == "open_dashboard"
    assert parse_voice_lifecycle_command("APEX, wake up").action == "wake_up"

    det = WakeWordDetector()
    assert det.matches_transcript("APEX, open Chrome") is True
    assert det.matches_transcript("APEXL,") is True
    assert det.matches_transcript("ಅಪೆಕ್ಸ್") is True


def test_terminal_validator_and_argv(tmp_path: Path) -> None:
    assert validate_command("free -h").allowed is True
    assert validate_command("df -h").allowed is True
    assert validate_command("lsb_release -a").allowed is True
    assert validate_command("rm -rf /").allowed is False

    argv = _terminal_argv("/usr/bin/gnome-terminal", tmp_path, validated_argv=["free", "-h"], hold=True)
    assert argv[0] == "/usr/bin/gnome-terminal"
    assert f"--working-directory={tmp_path}" in argv
    assert "free -h" in argv[-1]
