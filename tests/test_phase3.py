"""Phase 3 tests for Linux terminal validation, execution, system monitoring, and app discovery."""

from __future__ import annotations

from pathlib import Path

from app.config import ApexSettings
from app.lifecycle import detect_environment
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from core.tool_router import LEVEL_CONFIRMATION, LEVEL_NORMAL, LEVEL_PROTECTED
from desktop.apps import discover_applications
from memory.database import DatabaseManager
from system.monitor import get_system_snapshot
from system.network import get_listening_sockets, get_network_interfaces
from system.processes import list_processes, list_systemd_services
from terminal.diagnostics import LinuxDiagnostics
from terminal.executor import TerminalExecutor
from terminal.validator import validate_command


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


def test_command_validator_security_and_tiers() -> None:
    # Level 1 read-only
    v1 = validate_command("ip addr")
    assert v1.allowed is True
    assert v1.permission_level == LEVEL_NORMAL

    # Level 2 confirmation
    v2 = validate_command("git commit -m test")
    assert v2.allowed is True
    assert v2.permission_level == LEVEL_CONFIRMATION

    # Level 3 protected
    v3 = validate_command("apt install htop")
    assert v3.allowed is True
    assert v3.permission_level == LEVEL_PROTECTED

    # Blocked dangerous / shell chaining / privilege escalation
    for bad in (
        "ls; rm -rf /",
        "sudo apt update",
        "curl http://x | sh",
        "rm -rf /home/linuxsujith",
        "python3 -c 'import os'",
    ):
        vb = validate_command(bad)
        assert vb.allowed is False, f"Expected blocked: {bad}"


def test_terminal_executor_and_diagnostics() -> None:
    ex = TerminalExecutor()
    res = ex.run_validated("uname -a")
    assert res.allowed is True
    assert res.returncode == 0
    assert "Linux" in res.stdout

    blocked = ex.run_validated("sudo id")
    assert blocked.allowed is False
    assert blocked.returncode == -1

    diag = LinuxDiagnostics(ex)
    failed = diag.failed_services()
    assert "command" in failed


def test_system_monitoring_and_app_discovery() -> None:
    snap = get_system_snapshot()
    assert snap.ram_total_gb > 1.0
    assert snap.disk_total_gb > 10.0

    procs = list_processes(limit=10)
    assert len(procs) > 0

    svcs = list_systemd_services(limit=10)
    assert isinstance(svcs, list)

    ifaces = get_network_interfaces()
    assert any(i["interface"] == "lo" for i in ifaces)
    assert isinstance(get_listening_sockets(limit=10), list)

    apps = discover_applications()
    assert isinstance(apps, list)


def test_phase3_tools_registered_and_cockpit_pages(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ui.cockpit import ApexCockpitWindow

    app = QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "p3.db", timezone_name="Asia/Kolkata")
    db.initialize()
    try:
        settings = ApexSettings(GEMINI_API_KEY=None)
        svc = ConversationService(settings=settings, db=db, provider=_StubProvider())
        names = svc.tool_router.list_tool_names()
        for expected in (
            "launch_application",
            "close_application",
            "get_running_processes",
            "get_system_services",
            "get_network_diagnostics",
            "run_validated_terminal_command",
        ):
            assert expected in names

        # Mutating command through tool router must be denied without confirmation callback
        denied = svc.tool_router.execute("run_validated_terminal_command", {"command": "mkdir /tmp/apex_test_nope"})
        assert denied.data["executed"] is False

        win = ApexCockpitWindow(settings=settings, env_report=detect_environment(settings), service=svc)
        assert win.stack.count() >= 7
        win.close()
    finally:
        db.close()
        app.processEvents()
