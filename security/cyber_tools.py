"""Authorized Linux cybersecurity auditing and diagnostic helpers."""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import Any

from system.network import get_listening_sockets
from system.processes import list_processes
from terminal.executor import TerminalExecutor

_VALID_TARGET_RE = re.compile(r"^[A-Za-z0-9.\-:/]{1,128}$")

SECURITY_TOOLS = ("nmap", "wireshark", "tshark", "ip", "ss", "ping", "traceroute", "journalctl", "systemctl", "ufw")


def get_installed_security_tools() -> dict[str, str | None]:
    """Return exact availability of installed networking & security tools."""
    return {tool: shutil.which(tool) for tool in SECURITY_TOOLS}


def run_local_security_audit() -> dict[str, Any]:
    """Perform a read-only local Linux security posture check (Level 1 Normal)."""
    tools = get_installed_security_tools()
    sockets = get_listening_sockets(limit=40)
    procs = list_processes(limit=60)
    suspicious = [p.__dict__ for p in procs if p.suspicious_reason]

    exposed_all_ifaces = [
        s for s in sockets if s["local"].startswith("0.0.0.0:") or s["local"].startswith("[::]:")
    ]

    recommendations: list[str] = []
    if exposed_all_ifaces:
        recommendations.append(
            f"Found {len(exposed_all_ifaces)} socket(s) listening on all interfaces (0.0.0.0 / ::); verify firewall rules."
        )
    if suspicious:
        recommendations.append(
            f"Detected {len(suspicious)} process(es) with anomaly flags (deleted binary or temp path)."
        )
    if not tools.get("ufw"):
        recommendations.append("UFW CLI not detected or requires admin path; verify firewall status.")

    if not recommendations:
        recommendations.append("No immediate local listening or process anomalies detected.")

    return {
        "installed_tools": tools,
        "listening_sockets_count": len(sockets),
        "exposed_wildcard_sockets": exposed_all_ifaces,
        "suspicious_processes": suspicious,
        "recommendations": recommendations,
    }


def run_authorized_nmap_scan(target: str, scan_profile: str = "quick") -> dict[str, Any]:
    """Run a validated, non-privileged Nmap scan on an authorized target (Level 2 Confirmation)."""
    clean_target = target.strip()
    if not clean_target or not _VALID_TARGET_RE.match(clean_target) or clean_target.startswith("-"):
        return {"ok": False, "error": "Invalid scan target format."}
    if not shutil.which("nmap"):
        return {
            "ok": False,
            "error": "nmap is not installed on this system. Install it explicitly with user approval if needed.",
        }

    if scan_profile == "service_version":
        cmd = f"nmap -sT -sV --top-ports 100 {clean_target}"
    else:
        cmd = f"nmap -sT --top-ports 50 {clean_target}"

    res = TerminalExecutor().run_validated(cmd, timeout=60)
    return {
        "ok": res.returncode == 0,
        "command": cmd,
        "stdout": res.stdout,
        "stderr": res.stderr,
    }
