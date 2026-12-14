"""APEX (Autonomous Personal Executive) — Main Entrypoint."""

from __future__ import annotations

import argparse
import json
import signal
import sys

from app.ipc import SingleInstanceServer, send_ipc_command
from app.lifecycle import AppLifecycle
from core.conversation import ConversationService
from services.autostart import get_autostart_status
from services.launcher import install_desktop_launcher


def run_check(lifecycle: AppLifecycle, service: ConversationService) -> int:
    """Run startup diagnostics and verify Gemini API configuration without exposing secrets."""
    report = lifecycle.env_report
    print("APEX Environment Check")
    print(f"  Version: {report.app_version} ({report.apex_env})")
    print(f"  OS: {report.distro} ({report.os_name} {report.os_release} · {report.arch})")
    print(f"  Python: {report.python_version}")
    print(f"  Display Session: {report.display_session}")
    print(f"  Logo Asset: {'FOUND' if report.logo_present else 'MISSING'}")
    print(f"  SQLite DB: {report.db_path}")
    print(f"  Gemini API Key: {'CONFIGURED' if report.gemini_configured else 'MISSING'}")
    print(f"  AI Provider: {service.provider.name} ({service.provider.model_name})")
    if report.capabilities:
        caps = report.capabilities
        print(f"  Browsers: {', '.join(b['name'] for b in caps.available_browsers) or 'none detected'}")
        print(f"  Audio Inputs: {caps.audio_summary.get('input_count', 0)} | Outputs: {caps.audio_summary.get('output_count', 0)}")

    if not report.gemini_configured:
        print("  Gemini Live Probe: SKIPPED (missing key)")
        return 1

    # Verify live API connectivity cleanly without logging or printing credentials
    resp = service.brain.think("Reply with exactly: APEX_ONLINE", mode_override="operator")
    if resp.error:
        print(f"  Gemini Live Probe: FAILED ({resp.error})")
        return 1
    print(f"  Gemini Live Probe: OK ({resp.model_used}) -> {resp.text[:80]}")
    return 0


def run_cli(service: ConversationService) -> int:
    """Interactive terminal chat loop for headless testing."""
    print("APEX CLI Mode (type 'exit' or 'quit' to leave)")
    display_name = (service.db.get_state("user_display_name") or "").strip() or "You"
    conv_id: int | None = None
    while True:
        try:
            user_text = input(f"\n{display_name}> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user_text:
            continue
        if user_text.lower() in {"exit", "quit"}:
            break
        conv, _u, _a, reply = service.send_message(user_text, conversation_id=conv_id)
        conv_id = conv.id
        print(f"\nAPEX [{reply.mode}]> {reply.text}")
    return 0


def run_gui(lifecycle: AppLifecycle, service: ConversationService, background: bool = False) -> int:
    """Launch the PySide6 APEX Cockpit (single-instance enforced via IPC)."""
    # Prevent duplicate APEX instances; if already running, bring existing cockpit forward
    existing = send_ipc_command("PING")
    if existing is not None:
        if not background:
            send_ipc_command("SHOW")
        return 0

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    from app.config import ASSETS_DIR, LOGO_PATH
    from remote.connection_manager import ConnectionManager
    from remote.server import ApexRemoteServer
    from ui.cockpit import ApexCockpitWindow

    app = QApplication(sys.argv)
    app.setApplicationName("APEX")
    app.setOrganizationName("LinuxSujith")
    app.setDesktopFileName("apex")
    app.setQuitOnLastWindowClosed(False)
    icon_file = ASSETS_DIR / "apex_icon.png"
    if not icon_file.is_file():
        icon_file = LOGO_PATH
    if icon_file.is_file():
        app.setWindowIcon(QIcon(str(icon_file)))

    remote_server: ApexRemoteServer | None = None
    conn_manager: ConnectionManager | None = None
    service.health_monitor.start()
    service.scheduler.start()
    if lifecycle.settings.remote_enabled:
        remote_server = ApexRemoteServer(
            service=service,
            health_monitor=service.health_monitor,
            https_port=lifecycle.settings.remote_https_port,
            wss_port=lifecycle.settings.remote_wss_port,
            session_days=lifecycle.settings.remote_session_days,
            relay_url=lifecycle.settings.remote_relay_url,
        )
        conn_manager = ConnectionManager(remote_server)
        try:
            conn_manager.start()
        except OSError as exc:
            lifecycle.logger.warning("Could not bind APEX Remote TLS Server: %s", exc)

    window = ApexCockpitWindow(
        settings=lifecycle.settings,
        env_report=lifecycle.env_report,
        service=service,
        cleanup_service=lifecycle.cleanup_service,
        remote_server=remote_server,
    )
    window._background_mode = background

    # Ensure systemd SIGTERM/SIGINT triggers clean Qt & audio teardown
    sig_timer = QTimer()
    sig_timer.setInterval(250)
    sig_state = {"quit": False}

    def _on_term_signal(_signum, _frame):
        sig_state["quit"] = True

    signal.signal(signal.SIGTERM, _on_term_signal)
    signal.signal(signal.SIGINT, _on_term_signal)
    sig_timer.timeout.connect(lambda: window.tray_manager.quit_cleanly() if sig_state["quit"] else None)
    sig_timer.start()

    def _on_ipc(cmd: str) -> dict[str, object]:
        low = cmd.strip().upper()
        if low == "PING":
            return {"ok": True, "state": window.voice_service.state, "visible": window.isVisible()}
        if low in ("SHOW", "HIDE", "QUIT", "RESTART", "START_LISTENING", "STOP_LISTENING", "RESTART_VOICE", "ENABLE_BACKGROUND", "DISABLE_BACKGROUND"):
            window.emit_ipc_command(low)
            return {"ok": True, "dispatched": low}
        if low == "STATUS":
            return {
                "ok": True,
                "voice_state": window.voice_service.state,
                "listening": window.voice_service.is_running() and not window.voice_service.mic.muted and window.voice_service.mic.permission_granted,
                "service_running": window.voice_service.is_running(),
                "background_listening_enabled": window.is_background_listening_enabled(),
                "muted": window.voice_service.mic.muted,
                "permission_granted": window.voice_service.mic.permission_granted,
                "visible": window.isVisible(),
                "remote": remote_server.get_connection_info() if remote_server else {"running": False},
            }
        return {"ok": False, "error": f"Unknown IPC command: {cmd}"}

    ipc_server = SingleInstanceServer(on_command=_on_ipc)
    if not ipc_server.acquire_and_start():
        if not background:
            send_ipc_command("SHOW")
        return 0

    try:
        # Start wake-word loop automatically ONLY when microphone permission is granted AND background listening is enabled
        bg_pref = service.db.get_state("background_listening_enabled")
        bg_enabled = True if bg_pref is None else (bg_pref == "true")
        if window.voice_service.mic.permission_granted and bg_enabled:
            window.voice_service.start_wake_loop()
        window.voice_screen.sync_from_service()
        window.tray_manager.sync_controls()

        start_hidden = background and (service.db.get_state("start_minimized_to_tray") != "false")
        if not start_hidden or not window.tray_manager.available:
            window.show_welcome_experience()
            window.show()
        return app.exec()
    finally:
        window.voice_service.stop_wake_loop()
        if conn_manager is not None:
            conn_manager.stop()
        elif remote_server is not None:
            remote_server.stop()
        service.scheduler.stop()
        service.health_monitor.stop()
        ipc_server.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="APEX — Autonomous Personal Executive")
    parser.add_argument("--check", action="store_true", help="Verify environment and Gemini API connectivity")
    parser.add_argument("--cli", action="store_true", help="Run in interactive terminal chat mode")
    parser.add_argument("--background", action="store_true", help="Start in background tray + wake-word mode")
    parser.add_argument("--show", action="store_true", help="Show the cockpit of a running APEX instance")
    parser.add_argument("--hide", action="store_true", help="Hide the cockpit of a running APEX instance to tray")
    parser.add_argument("--quit", action="store_true", help="Shut down a running APEX instance cleanly")
    parser.add_argument("--restart", action="store_true", help="Restart a running APEX instance")
    parser.add_argument("--start-listening", action="store_true", help="Start voice wake-word listening on running APEX")
    parser.add_argument("--stop-listening", action="store_true", help="Stop voice listening and release mic on running APEX")
    parser.add_argument("--restart-voice", action="store_true", help="Restart the background voice service")
    parser.add_argument("--status", action="store_true", help="Print running APEX IPC & systemd status")
    parser.add_argument("--install-desktop", action="store_true", help="Install Linux .desktop launcher and icon")
    parser.add_argument("--run-job", default="", help="Execute a scheduled automation job ID once and exit")
    args = parser.parse_args(argv)

    if args.install_desktop:
        res = install_desktop_launcher()
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.run_job:
        lifecycle = AppLifecycle()
        lifecycle.startup()
        service = ConversationService(settings=lifecycle.settings, db=lifecycle.db)
        try:
            res = service.scheduler.run_job_now(args.run_job)
            print(json.dumps(res, indent=2))
            return 0 if res.get("ok") else 1
        finally:
            lifecycle.shutdown()

    if args.show or args.hide or args.quit or args.restart or args.status or args.start_listening or args.stop_listening or args.restart_voice:
        cmd = (
            "SHOW" if args.show else
            "HIDE" if args.hide else
            "QUIT" if args.quit else
            "RESTART" if args.restart else
            "START_LISTENING" if args.start_listening else
            "STOP_LISTENING" if args.stop_listening else
            "RESTART_VOICE" if args.restart_voice else
            "STATUS"
        )
        resp = send_ipc_command(cmd)
        if args.status:
            out = {"ipc": resp, "systemd": get_autostart_status()}
            print(json.dumps(out, indent=2))
            return 0
        if resp is None:
            print("APEX is not currently running.")
            return 1
        print(json.dumps(resp))
        return 0

    # Fast single-instance handoff before initializing heavy DB/UI if GUI launch already running
    if not args.check and not args.cli:
        ping = send_ipc_command("PING")
        if ping is not None:
            if not args.background:
                send_ipc_command("SHOW")
            return 0

    lifecycle = AppLifecycle()
    lifecycle.startup()
    service = ConversationService(settings=lifecycle.settings, db=lifecycle.db)

    try:
        if args.check:
            return run_check(lifecycle, service)
        if args.cli:
            return run_cli(service)
        return run_gui(lifecycle, service, background=args.background)
    finally:
        lifecycle.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
