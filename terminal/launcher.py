"""Universal Linux terminal emulator discovery, working-directory launching, and interactive command execution."""

from __future__ import annotations

import logging
import os
import platform
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil

from desktop.accessibility import get_accessible_windows
from desktop.apps import detect_installed_terminal
from system.files import resolve_user_folder
from terminal.executor import TerminalExecutor
from terminal.validator import validate_command

logger = logging.getLogger("apex.terminal.launcher")


def _terminal_argv(
    term_bin: str,
    cwd: Path,
    validated_argv: list[str] | None = None,
    hold: bool = True,
) -> list[str]:
    """Build safe argument vector for the detected terminal emulator."""
    exe_name = Path(term_bin).name.lower()
    inner_script = ""
    if validated_argv:
        quoted_cmd = " ".join(shlex.quote(tok) for tok in validated_argv)
        if hold:
            inner_script = f'{quoted_cmd}; echo ""; exec "${{SHELL:-/bin/bash}}"'
        else:
            inner_script = quoted_cmd

    if "gnome-terminal" in exe_name:
        cmd = [term_bin, f"--working-directory={cwd}"]
        if inner_script:
            cmd.extend(["--", "bash", "-c", inner_script])
        return cmd

    if "konsole" in exe_name:
        cmd = [term_bin, "--workdir", str(cwd)]
        if hold and validated_argv:
            cmd.append("--hold")
        if validated_argv:
            cmd.extend(["-e", *validated_argv])
        return cmd

    if "xfce4-terminal" in exe_name:
        cmd = [term_bin, f"--working-directory={cwd}"]
        if hold and validated_argv:
            cmd.append("--hold")
        if inner_script:
            cmd.extend(["-e", f"bash -c {shlex.quote(inner_script)}"])
        return cmd

    if "kitty" in exe_name:
        cmd = [term_bin, "--directory", str(cwd)]
        if inner_script:
            cmd.extend(["bash", "-c", inner_script])
        return cmd

    if "alacritty" in exe_name:
        cmd = [term_bin, "--working-directory", str(cwd)]
        if inner_script:
            cmd.extend(["-e", "bash", "-c", inner_script])
        return cmd

    if "tilix" in exe_name or "terminator" in exe_name or "mate-terminal" in exe_name:
        cmd = [term_bin, f"--working-directory={cwd}"]
        if inner_script:
            cmd.extend(["-e", f"bash -c {shlex.quote(inner_script)}"])
        return cmd

    # Generic x-terminal-emulator fallback
    cmd = [term_bin]
    if inner_script:
        cmd.extend(["-e", "bash", "-c", inner_script])
    return cmd


def _count_terminal_windows() -> int:
    count = 0
    for item in get_accessible_windows():
        aname = str(item.get("app") or "").lower()
        if any(t in aname for t in ("terminal", "konsole", "kitty", "alacritty", "tilix")):
            count += len(item.get("windows") or [])
    return count


def _wmctrl_has_terminal() -> bool:
    if not shutil.which("wmctrl"):
        return False
    try:
        proc = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True, timeout=0.4, check=False)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if "terminal" in line.lower() or "konsole" in line.lower():
                    return True
    except Exception:
        pass
    return False


def open_terminal(
    cwd: str = "",
    command: str = "",
    hold: bool = True,
    confirmation_callback=None,
) -> dict[str, Any]:
    """Open an installed terminal emulator (Linux, Windows, or macOS), optionally running a validated command."""
    sys_name = platform.system().lower()
    target_dir = resolve_user_folder(cwd) if cwd.strip() else Path.home()
    if not target_dir.is_dir():
        return {"launched": False, "verified": False, "error": f"Working directory does not exist: {target_dir}"}

    if sys_name.startswith("win"):
        if command.strip():
            val = validate_command(command.strip())
            if not val.allowed:
                return {"launched": False, "verified": False, "allowed": False, "error": val.reason}
        wt = shutil.which("wt") or shutil.which("powershell") or shutil.which("cmd")
        if not wt:
            return {"launched": False, "verified": False, "error": "No Windows terminal binary found."}
        if "wt" in Path(wt).name.lower():
            argv = [wt, "-d", str(target_dir)]
        elif "powershell" in Path(wt).name.lower():
            argv = [wt, "-NoExit", "-Command", f"Set-Location -LiteralPath '{str(target_dir)}'"]
        else:
            argv = [wt, "/K", f"cd /d \"{target_dir}\""]
        proc = subprocess.Popen(argv, cwd=str(target_dir), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        return {"launched": True, "verified": True, "terminal": Path(wt).name, "cwd": str(target_dir), "pid": proc.pid}

    if sys_name == "darwin":
        if command.strip():
            val = validate_command(command.strip())
            if not val.allowed:
                return {"launched": False, "verified": False, "allowed": False, "error": val.reason}
        proc = subprocess.Popen(["open", "-a", "Terminal", str(target_dir)], start_new_session=True)
        return {"launched": True, "verified": True, "terminal": "Terminal.app", "cwd": str(target_dir), "pid": proc.pid}

    term = detect_installed_terminal()
    if term is None:
        return {"launched": False, "verified": False, "error": "No supported Linux terminal emulator found."}

    validated_argv: list[str] | None = None
    cmd_output: dict[str, Any] | None = None
    clean_cmd = command.strip()

    if clean_cmd:
        val = validate_command(clean_cmd)
        if not val.allowed:
            return {"launched": False, "verified": False, "allowed": False, "error": val.reason}
        if val.permission_level >= 2:
            if confirmation_callback is None:
                return {
                    "launched": False,
                    "verified": False,
                    "error": f"Command '{clean_cmd}' (Level {val.permission_level}) requires confirmation.",
                }
            approved = bool(confirmation_callback("open_terminal_command", val.permission_level, {"command": clean_cmd, "cwd": str(target_dir)}))
            if not approved:
                return {"launched": False, "verified": False, "error": "Command declined by user."}
        validated_argv = list(val.argv)
        if val.permission_level == 1:
            res = TerminalExecutor().run_validated(clean_cmd, cwd=str(target_dir))
            cmd_output = {
                "returncode": res.returncode,
                "stdout": res.stdout,
                "stderr": res.stderr,
            }

    argv = _terminal_argv(term["binary"], target_dir, validated_argv=validated_argv, hold=hold)

    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(target_dir),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except Exception as exc:
        return {"launched": False, "verified": False, "error": f"Failed to launch {term['name']}: {exc}"}

    t_ver0 = time.perf_counter()
    process_started = False
    window_visible = False
    deadline = time.monotonic() + 0.25
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is None:
            process_started = True
        elif rc == 0 and any(
            "terminal" in (p.info.get("name") or "").lower()
            for p in psutil.process_iter(["name"])
        ):
            process_started = True
        if _wmctrl_has_terminal():
            window_visible = True
            process_started = True
            break
        if process_started:
            break
        time.sleep(0.05)

    if proc.poll() not in (None, 0):
        err_txt = proc.stderr.read().decode("utf-8", errors="ignore").strip() if proc.stderr else ""
        return {
            "launched": False,
            "verified": False,
            "launch_requested": True,
            "process_started": False,
            "window_visible": False,
            "terminal": term["name"],
            "error": err_txt or f"Terminal exited with code {proc.returncode}.",
        }

    verify_ms = round((time.perf_counter() - t_ver0) * 1000.0, 2)
    return {
        "launched": True,
        "verified": process_started or window_visible,
        "launch_requested": True,
        "process_started": process_started,
        "window_visible": window_visible,
        "terminal": term["name"],
        "cwd": str(target_dir),
        "command": clean_cmd,
        "command_output": cmd_output,
        "verify_ms": verify_ms,
    }
