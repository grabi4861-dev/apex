"""Automated Connection Diagnostics Engine for APEX Universal Device Pairing."""

from __future__ import annotations

import logging
import platform
import shutil
import socket
import subprocess
from dataclasses import asdict, dataclass
from typing import Any, Optional
from urllib.parse import urlparse

import psutil

from remote.network_discovery import NetworkSnapshot, discover_network_snapshot

logger = logging.getLogger("apex.remote.diagnostics")


# Standard diagnostic reason codes shared logically across Desktop & Android
CODE_OK = "OK"
CODE_LAPTOP_SERVICE_UNAVAILABLE = "LAPTOP_SERVICE_UNAVAILABLE"
CODE_INCORRECT_NETWORK_ADDRESS = "INCORRECT_NETWORK_ADDRESS"
CODE_FIREWALL_BLOCKING = "FIREWALL_BLOCKING"
CODE_PORT_CONFLICT = "PORT_CONFLICT"
CODE_INVALID_PAIRING_TOKEN = "INVALID_PAIRING_TOKEN"
CODE_EXPIRED_PAIRING_SESSION = "EXPIRED_PAIRING_SESSION"
CODE_AUTH_FAILURE = "AUTHENTICATION_FAILURE"
CODE_RELAY_UNAVAILABLE = "RELAY_UNAVAILABLE"
CODE_INTERNET_UNAVAILABLE = "INTERNET_UNAVAILABLE"
CODE_CAMERA_PERMISSION_DENIED = "CAMERA_PERMISSION_DENIED"
CODE_UNSUPPORTED_NETWORK_CONFIG = "UNSUPPORTED_NETWORK_CONFIG"


@dataclass
class DiagnosticIssue:
    code: str
    severity: str  # "info" | "warning" | "error"
    title: str
    explanation: str
    corrective_action: str
    details: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def inspect_port_occupant(port: int, proto: str = "tcp") -> Optional[dict[str, Any]]:
    """Inspect whether a TCP or UDP port is already bound and identify the owning process if permitted."""
    if port <= 0:
        return None
    kind = "tcp" if proto.lower() == "tcp" else "udp"
    try:
        conns = psutil.net_connections(kind=kind)
    except (psutil.AccessDenied, PermissionError, OSError):
        return None
    for conn in conns:
        if not conn.laddr:
            continue
        if conn.laddr.port != port:
            continue
        if kind == "tcp" and conn.status not in ("LISTEN", ""):
            continue
        pname = ""
        if conn.pid:
            try:
                pname = psutil.Process(conn.pid).name()
            except Exception:
                pname = ""
        return {
            "port": port,
            "proto": kind.upper(),
            "ip": conn.laddr.ip,
            "pid": conn.pid,
            "process": pname,
        }
    return None


def is_port_bindable(host: str, port: int, proto: str = "tcp") -> tuple[bool, Optional[str]]:
    """Test whether (host, port) can be bound right now."""
    sock_type = socket.SOCK_STREAM if proto.lower() == "tcp" else socket.SOCK_DGRAM
    fam = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(fam, sock_type)
    try:
        if proto.lower() == "tcp":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        return True, None
    except OSError as exc:
        return False, str(exc)
    finally:
        sock.close()


def check_firewall_status(https_port: int, wss_port: int, discovery_port: int) -> dict[str, Any]:
    """Inspect OS firewall state (non-blocking, read-only) and provide exact allow commands if active."""
    sys_name = platform.system().lower()
    if sys_name == "linux":
        # Check UFW (Ubuntu / Debian / Kali)
        if shutil.which("ufw"):
            try:
                proc = subprocess.run(["ufw", "status"], capture_output=True, text=True, timeout=2.0, check=False)
                out = (proc.stdout + "\n" + proc.stderr).strip()
                low = out.lower()
                if "status: active" in low:
                    missing = [
                        p
                        for p in (https_port, wss_port, discovery_port)
                        if str(p) not in out
                    ]
                    return {
                        "backend": "ufw",
                        "active": True,
                        "likely_blocking": bool(missing),
                        "missing_ports": missing,
                        "recommendation": (
                            f"Allow APEX Remote ports in UFW: "
                            f"sudo ufw allow {https_port}/tcp && sudo ufw allow {wss_port}/tcp && sudo ufw allow {discovery_port}/udp"
                        )
                        if missing
                        else "UFW active with APEX ports allowed.",
                    }
                if "status: inactive" in low:
                    return {"backend": "ufw", "active": False, "likely_blocking": False, "missing_ports": [], "recommendation": ""}
            except Exception:
                pass
        # Check firewalld
        if shutil.which("firewall-cmd"):
            try:
                st = subprocess.run(["firewall-cmd", "--state"], capture_output=True, text=True, timeout=2.0, check=False)
                if st.returncode == 0 and "running" in st.stdout.lower():
                    lst = subprocess.run(["firewall-cmd", "--list-ports"], capture_output=True, text=True, timeout=2.0, check=False)
                    ports_out = lst.stdout
                    missing = [p for p in (https_port, wss_port, discovery_port) if str(p) not in ports_out]
                    return {
                        "backend": "firewalld",
                        "active": True,
                        "likely_blocking": bool(missing),
                        "missing_ports": missing,
                        "recommendation": (
                            f"Allow ports in firewalld: "
                            f"sudo firewall-cmd --add-port={https_port}/tcp --add-port={wss_port}/tcp --add-port={discovery_port}/udp --permanent && sudo firewall-cmd --reload"
                        )
                        if missing
                        else "firewalld active with APEX ports allowed.",
                    }
            except Exception:
                pass
        return {
            "backend": "linux_netfilter",
            "active": False,
            "likely_blocking": False,
            "missing_ports": [],
            "recommendation": (
                f"If phone cannot reach laptop on same Wi-Fi, ensure TCP {https_port}/{wss_port} and UDP {discovery_port} are allowed."
            ),
        }

    if sys_name == "windows":
        if shutil.which("netsh"):
            try:
                proc = subprocess.run(
                    ["netsh", "advfirewall", "show", "allprofiles", "state"],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
                active = "ON" in proc.stdout.upper()
                return {
                    "backend": "windows_defender_firewall",
                    "active": active,
                    "likely_blocking": active,
                    "missing_ports": [https_port, wss_port, discovery_port] if active else [],
                    "recommendation": (
                        f"If Windows Defender Firewall blocks incoming phone connections, allow TCP {https_port},{wss_port} and UDP {discovery_port} on Private network."
                    ),
                }
            except Exception:
                pass
        return {"backend": "windows_firewall", "active": True, "likely_blocking": False, "missing_ports": [], "recommendation": ""}

    if sys_name == "darwin":
        fw_bin = "/usr/libexec/ApplicationFirewall/socketfilterfw"
        try:
            proc = subprocess.run([fw_bin, "--getglobalstate"], capture_output=True, text=True, timeout=2.5, check=False)
            active = "enabled" in proc.stdout.lower()
            return {
                "backend": "macos_alf",
                "active": active,
                "likely_blocking": active,
                "missing_ports": [],
                "recommendation": "Allow APEX/Python incoming connections in macOS System Settings -> Network -> Firewall." if active else "",
            }
        except Exception:
            pass
    return {"backend": "unknown", "active": False, "likely_blocking": False, "missing_ports": [], "recommendation": ""}


def check_relay_reachability(relay_url: str, timeout_sec: float = 3.0) -> dict[str, Any]:
    """Probe DNS + TCP reachability of a configured WSS relay without keeping a session open."""
    clean = (relay_url or "").strip()
    if not clean:
        return {"configured": False, "reachable": False, "reason": "Relay URL not configured.", "code": CODE_RELAY_UNAVAILABLE}
    parsed = urlparse(clean)
    host = parsed.hostname
    if not host:
        return {"configured": False, "reachable": False, "reason": "Invalid relay URL.", "code": CODE_RELAY_UNAVAILABLE}
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    try:
        socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        return {
            "configured": True,
            "reachable": False,
            "host": host,
            "port": port,
            "code": CODE_INTERNET_UNAVAILABLE,
            "reason": f"Cannot resolve relay host '{host}': {exc}",
        }
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout_sec)
        sock.connect((host, port))
        return {"configured": True, "reachable": True, "host": host, "port": port, "code": CODE_OK, "reason": "Relay TCP reachable."}
    except OSError as exc:
        return {
            "configured": True,
            "reachable": False,
            "host": host,
            "port": port,
            "code": CODE_RELAY_UNAVAILABLE,
            "reason": f"Relay server {host}:{port} unreachable: {exc}",
        }
    finally:
        sock.close()


def classify_error_message(raw_error: str) -> DiagnosticIssue:
    """Map an error message or exception string to a structured diagnostic issue with corrective action."""
    msg = (raw_error or "").strip()
    low = msg.lower()
    if "expired" in low:
        return DiagnosticIssue(
            code=CODE_EXPIRED_PAIRING_SESSION,
            severity="warning",
            title="Pairing Session Expired",
            explanation=msg or "The temporary QR pairing session or approval request has expired.",
            corrective_action="Generate a fresh QR code on your laptop and scan it before the countdown expires.",
            details={},
        )
    if "invalid pairing" in low or "missing pairing token" in low or "not an apex" in low:
        return DiagnosticIssue(
            code=CODE_INVALID_PAIRING_TOKEN,
            severity="warning",
            title="Invalid Pairing Token or Code",
            explanation=msg or "The scanned QR code or entered pairing code does not match an active session.",
            corrective_action="Regenerate a fresh QR code on the laptop and re-scan or re-enter the APX-XXXXXX code.",
            details={},
        )
    if "revoked" in low or "unauthorized" in low or "pin mismatch" in low or "authentication" in low or "declined" in low:
        return DiagnosticIssue(
            code=CODE_AUTH_FAILURE,
            severity="error",
            title="Authentication Failed",
            explanation=msg or "Device credentials were rejected, revoked, or declined.",
            corrective_action="Re-pair this device from Laptop Connection and approve the pairing request on your laptop.",
            details={},
        )
    if "port" in low and ("in use" in low or "conflict" in low or "already" in low):
        return DiagnosticIssue(
            code=CODE_PORT_CONFLICT,
            severity="warning",
            title="Port Conflict Detected",
            explanation=msg,
            corrective_action="APEX automatically selects a free port when configured; restart pairing or regenerate QR.",
            details={},
        )
    if "firewall" in low or "timed out" in low or "timeout" in low or "ehostunreach" in low:
        return DiagnosticIssue(
            code=CODE_FIREWALL_BLOCKING,
            severity="error",
            title="Connection Blocked or Timed Out",
            explanation=msg or "Phone could not reach the laptop pairing endpoint within timeout.",
            corrective_action=(
                "Confirm both devices are on the same Wi-Fi (disable AP/client isolation), allow APEX TCP/UDP ports in your laptop firewall, or configure a WSS Relay for cross-network access."
            ),
            details={},
        )
    if "relay" in low:
        return DiagnosticIssue(
            code=CODE_RELAY_UNAVAILABLE,
            severity="warning",
            title="Remote Relay Unavailable",
            explanation=msg or "Could not reach the configured APEX WSS relay server.",
            corrective_action="Verify APEX_RELAY_URL (wss://...) and internet connectivity, or pair on the same local Wi-Fi.",
            details={},
        )
    if "localhost" in low or "127.0.0.1" in low or "virtual" in low:
        return DiagnosticIssue(
            code=CODE_INCORRECT_NETWORK_ADDRESS,
            severity="error",
            title="Incorrect or Unreachable Network Address",
            explanation=msg,
            corrective_action="Connect your laptop to Wi-Fi or Ethernet and regenerate the QR code so a reachable LAN IP is advertised.",
            details={},
        )
    if "camera" in low or "permission" in low:
        return DiagnosticIssue(
            code=CODE_CAMERA_PERMISSION_DENIED,
            severity="warning",
            title="Camera Permission Required",
            explanation=msg,
            corrective_action="Grant Camera permission in Android Settings or tap 'Enter Code / JSON' for manual pairing.",
            details={},
        )
    return DiagnosticIssue(
        code=CODE_LAPTOP_SERVICE_UNAVAILABLE,
        severity="error",
        title="Laptop Service Unavailable",
        explanation=msg or "APEX Remote pairing service is currently unreachable.",
        corrective_action="Ensure APEX Desktop is running on your laptop and check the Connection Diagnostics panel.",
        details={},
    )


def run_desktop_diagnostics(
    *,
    server_running: bool,
    https_port: int,
    wss_port: int,
    discovery_port: int,
    relay_url: str = "",
    relay_connected: bool = False,
    port_reassignments: Optional[dict[str, Any]] = None,
    last_startup_error: str = "",
    snapshot: Optional[NetworkSnapshot] = None,
    probe_relay: bool = False,
) -> dict[str, Any]:
    """Run comprehensive server, network, port, firewall, and relay diagnostics."""
    snap = snapshot or discover_network_snapshot()
    issues: list[DiagnosticIssue] = []

    if not server_running:
        issues.append(
            DiagnosticIssue(
                code=CODE_LAPTOP_SERVICE_UNAVAILABLE,
                severity="error",
                title="Laptop Pairing Service Offline",
                explanation=last_startup_error or "APEX Remote TLS server is not currently running.",
                corrective_action="Start or restart the APEX Remote service from Devices & Camera or restart APEX.",
                details={"last_startup_error": last_startup_error},
            )
        )

    if port_reassignments:
        issues.append(
            DiagnosticIssue(
                code=CODE_PORT_CONFLICT,
                severity="info",
                title="Port Conflict Automatically Resolved",
                explanation=f"Default port was occupied; APEX automatically bound fallback port(s): {port_reassignments}.",
                corrective_action="Generate a fresh QR code so phones receive the active port.",
                details=dict(port_reassignments),
            )
        )

    if not snap.reachable_hosts:
        if snap.virtual_ips:
            issues.append(
                DiagnosticIssue(
                    code=CODE_UNSUPPORTED_NETWORK_CONFIG,
                    severity="error",
                    title="Only Virtual Network Adapters Detected",
                    explanation=(
                        f"Only virtual interfaces ({', '.join(snap.virtual_ips)}) were found; no active Wi-Fi or Ethernet LAN IP is available."
                    ),
                    corrective_action="Connect your laptop to a Wi-Fi or Ethernet network (or configure a WSS relay) and refresh.",
                    details={"virtual_ips": snap.virtual_ips},
                )
            )
        else:
            issues.append(
                DiagnosticIssue(
                    code=CODE_INTERNET_UNAVAILABLE,
                    severity="error",
                    title="No Active Network Connection",
                    explanation="No active non-loopback network interface with a reachable IP was detected on this laptop.",
                    corrective_action="Connect your laptop to Wi-Fi or Ethernet before generating a pairing QR code.",
                    details={},
                )
            )

    fw = check_firewall_status(https_port, wss_port, discovery_port)
    if fw.get("likely_blocking"):
        issues.append(
            DiagnosticIssue(
                code=CODE_FIREWALL_BLOCKING,
                severity="warning",
                title="Firewall May Block Local Pairing",
                explanation=f"{fw['backend']} is active and may block ports {fw.get('missing_ports')}.",
                corrective_action=str(fw.get("recommendation") or ""),
                details=fw,
            )
        )

    relay_diag: dict[str, Any] = {"configured": bool((relay_url or "").strip()), "connected": relay_connected}
    if relay_url:
        if not relay_connected:
            if probe_relay:
                relay_diag = check_relay_reachability(relay_url)
            else:
                relay_diag = {
                    "configured": True,
                    "connected": False,
                    "code": CODE_RELAY_UNAVAILABLE,
                    "reason": "Configured relay is not yet connected.",
                }
            if not relay_diag.get("reachable", relay_connected):
                issues.append(
                    DiagnosticIssue(
                        code=str(relay_diag.get("code") or CODE_RELAY_UNAVAILABLE),
                        severity="warning",
                        title="Remote Relay Not Connected",
                        explanation=str(relay_diag.get("reason") or "Relay connection is currently offline."),
                        corrective_action="Check APEX_RELAY_URL and internet access for off-LAN connections; local Wi-Fi pairing still works.",
                        details=relay_diag,
                    )
                )

    healthy = server_running and (bool(snap.reachable_hosts) or relay_connected)
    return {
        "healthy": healthy,
        "server_running": server_running,
        "os_family": snap.os_family,
        "primary_host": snap.primary_host,
        "reachable_hosts": snap.reachable_hosts,
        "lan_ipv4": snap.lan_ipv4,
        "lan_ipv6": snap.lan_ipv6,
        "vpn_ips": snap.vpn_ips,
        "virtual_ips_excluded": snap.virtual_ips,
        "wifi_ssid": snap.wifi_ssid,
        "https_port": https_port,
        "wss_port": wss_port,
        "discovery_port": discovery_port,
        "firewall": fw,
        "relay": relay_diag,
        "issues": [i.to_dict() for i in issues],
        "summary": (
            "Ready for pairing"
            if healthy and not any(i.severity == "error" for i in issues)
            else (issues[0].explanation if issues else "Diagnostics check completed.")
        ),
    }
