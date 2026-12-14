"""Linux session and system power management via systemd/logind and GNOME D-Bus."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from desktop.accessibility import lock_screen


def suspend_system() -> dict[str, Any]:
    """Suspend the Linux machine cleanly via systemctl / logind."""
    if shutil.which("systemctl"):
        proc = subprocess.run(["systemctl", "suspend"], capture_output=True, text=True, timeout=6, check=False)
        if proc.returncode == 0:
            return {"accepted": True, "action": "suspend", "method": "systemctl"}
        err = (proc.stderr or proc.stdout).strip()
    else:
        err = "systemctl not available."

    if shutil.which("gdbus"):
        proc = subprocess.run(
            [
                "gdbus", "call", "--system",
                "--dest", "org.freedesktop.login1",
                "--object-path", "/org/freedesktop/login1",
                "--method", "org.freedesktop.login1.Manager.Suspend", "true",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if proc.returncode == 0:
            return {"accepted": True, "action": "suspend", "method": "logind_dbus"}
        err = (proc.stderr or proc.stdout).strip() or err

    return {"accepted": False, "action": "suspend", "error": err or "Suspend request was rejected."}


def restart_system() -> dict[str, Any]:
    """Request an immediate system reboot via logind/systemctl (Level 3 Protected — requires confirmation)."""
    err = ""
    if shutil.which("systemctl"):
        proc = subprocess.run(["systemctl", "reboot"], capture_output=True, text=True, timeout=6, check=False)
        if proc.returncode == 0:
            return {
                "accepted": True,
                "action": "restart",
                "method": "systemctl",
                "message": "System reboot request was accepted by systemd.",
            }
        err = (proc.stderr or proc.stdout).strip()

    if shutil.which("gdbus"):
        proc = subprocess.run(
            [
                "gdbus", "call", "--system",
                "--dest", "org.freedesktop.login1",
                "--object-path", "/org/freedesktop/login1",
                "--method", "org.freedesktop.login1.Manager.Reboot", "true",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if proc.returncode == 0:
            return {
                "accepted": True,
                "action": "restart",
                "method": "logind_dbus",
                "message": "System reboot request was accepted by logind.",
            }
        err = (proc.stderr or proc.stdout).strip() or err

    return {"accepted": False, "action": "restart", "error": err or "System reboot request was rejected."}


def shutdown_system() -> dict[str, Any]:
    """Request system power off via logind/systemctl (Level 3 Protected — requires confirmation)."""
    err = ""
    if shutil.which("systemctl"):
        proc = subprocess.run(["systemctl", "poweroff"], capture_output=True, text=True, timeout=6, check=False)
        if proc.returncode == 0:
            return {
                "accepted": True,
                "action": "shutdown",
                "method": "systemctl",
                "message": "System power-off request was accepted by systemd.",
            }
        err = (proc.stderr or proc.stdout).strip()

    if shutil.which("gdbus"):
        proc = subprocess.run(
            [
                "gdbus", "call", "--system",
                "--dest", "org.freedesktop.login1",
                "--object-path", "/org/freedesktop/login1",
                "--method", "org.freedesktop.login1.Manager.PowerOff", "true",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if proc.returncode == 0:
            return {
                "accepted": True,
                "action": "shutdown",
                "method": "logind_dbus",
                "message": "System power-off request was accepted by logind.",
            }
        err = (proc.stderr or proc.stdout).strip() or err

    return {"accepted": False, "action": "shutdown", "error": err or "System shutdown request was rejected."}


def logout_session() -> dict[str, Any]:
    """Log out of the current desktop session (Level 3 Protected — requires confirmation)."""
    if shutil.which("gnome-session-quit"):
        proc = subprocess.run(
            ["gnome-session-quit", "--logout", "--no-prompt"],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if proc.returncode == 0:
            return {"accepted": True, "action": "logout", "method": "gnome-session-quit"}
    if shutil.which("loginctl"):
        proc = subprocess.run(
            ["loginctl", "terminate-user", ""],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if proc.returncode == 0:
            return {"accepted": True, "action": "logout", "method": "loginctl"}
    return {"accepted": False, "action": "logout", "error": "Could not initiate desktop logout."}


__all__ = [
    "lock_screen",
    "suspend_system",
    "restart_system",
    "shutdown_system",
    "logout_session",
]
