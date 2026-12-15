"""Network diagnostics (interfaces, sockets, ping/traceroute) and free Open-Meteo weather."""

from __future__ import annotations

import platform
import shutil
import socket
import subprocess
from typing import Any

import httpx
import psutil

from terminal.executor import TerminalExecutor


def get_network_interfaces() -> list[dict[str, Any]]:
    from remote.network_discovery import _normalize_os_family, classify_interface

    os_fam = _normalize_os_family()
    stats = psutil.net_if_stats()
    addrs = psutil.net_if_addrs()
    items: list[dict[str, Any]] = []
    for iface, addr_list in addrs.items():
        st = stats.get(iface)
        kind = classify_interface(iface, os_family=os_fam)
        ips = [
            {"family": str(a.family.name), "address": a.address, "netmask": a.netmask}
            for a in addr_list
            if a.family in (socket.AF_INET, socket.AF_INET6)
        ]
        items.append(
            {
                "interface": iface,
                "kind": kind,
                "is_up": bool(st.isup) if st else False,
                "speed_mbps": st.speed if st else 0,
                "addresses": ips,
            }
        )
    return items


def get_listening_sockets(limit: int = 50) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        conns = psutil.net_connections(kind="inet")
    except (psutil.AccessDenied, PermissionError):
        return rows
    for c in conns:
        if c.status == "LISTEN" or not c.raddr:
            rows.append(
                {
                    "proto": "TCP" if c.type == socket.SOCK_STREAM else "UDP",
                    "local": f"{c.laddr.ip}:{c.laddr.port}" if c.laddr else "",
                    "status": c.status,
                    "pid": c.pid,
                }
            )
            if len(rows) >= limit:
                break
    return rows


def run_ping(host: str, count: int = 3) -> dict[str, Any]:
    clean_host = "".join(ch for ch in host.strip() if ch.isalnum() or ch in ".-:")
    if not clean_host:
        return {"ok": False, "error": "Invalid host"}
    c = max(1, min(5, int(count)))
    flag = "-n" if platform.system().lower().startswith("win") else "-c"
    res = TerminalExecutor().run_validated(f"ping {flag} {c} {clean_host}", timeout=15)
    return {"ok": res.returncode == 0, "stdout": res.stdout, "stderr": res.stderr}


def fetch_weather_open_meteo(city: str = "Bengaluru") -> dict[str, Any]:
    """Query free non-commercial Open-Meteo geocoding + forecast APIs (no API key required)."""
    clean_city = city.strip() or "Bengaluru"
    with httpx.Client(timeout=10.0) as client:
        geo = client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": clean_city, "count": 1, "language": "en", "format": "json"},
        )
        geo.raise_for_status()
        results = geo.json().get("results") or []
        if not results:
            return {"ok": False, "error": f"Location '{clean_city}' not found."}
        place = results[0]
        fc = client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": place["latitude"],
                "longitude": place["longitude"],
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code",
                "timezone": "auto",
            },
        )
        fc.raise_for_status()
        current = fc.json().get("current") or {}
        return {
            "ok": True,
            "location": f"{place.get('name')}, {place.get('country', '')}".strip(", "),
            "temperature_c": current.get("temperature_2m"),
            "apparent_c": current.get("apparent_temperature"),
            "humidity_percent": current.get("relative_humidity_2m"),
            "wind_kmh": current.get("wind_speed_10m"),
            "weather_code": current.get("weather_code"),
        }


def check_wifi_status() -> dict[str, Any]:
    """Check Wi-Fi connection status across Linux (nmcli), Windows (netsh), and macOS (networksetup)."""
    sys_name = platform.system().lower()
    if sys_name.startswith("win") and shutil.which("netsh"):
        proc = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, timeout=4, check=False)
        if proc.returncode == 0:
            lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
            connected = any("state" in ln.lower() and "connected" in ln.lower() and "disconnected" not in ln.lower() for ln in lines)
            return {"connected": connected, "summary": "; ".join(lines[:4]) or "Wi-Fi checked"}
    if sys_name == "darwin" and shutil.which("networksetup"):
        proc = subprocess.run(["networksetup", "-getairportnetwork", "en0"], capture_output=True, text=True, timeout=4, check=False)
        if proc.returncode == 0:
            out = proc.stdout.strip()
            connected = "not associated" not in out.lower()
            return {"connected": connected, "summary": out}
    if shutil.which("nmcli"):
        proc = subprocess.run(
            ["nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device", "status"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        if proc.returncode == 0:
            wifi_lines = []
            connected = False
            ssid = ""
            for line in proc.stdout.splitlines():
                parts = line.split(":", 2)
                if len(parts) == 3 and parts[0] == "wifi":
                    wifi_lines.append({"state": parts[1], "connection": parts[2]})
                    if parts[1] == "connected":
                        connected = True
                        ssid = parts[2]
            return {"connected": connected, "ssid": ssid, "devices": wifi_lines, "method": "nmcli"}

    ifaces = get_network_interfaces()
    wl = [i for i in ifaces if i["interface"].startswith(("wl", "wlan", "wifi"))]
    connected = any(i["is_up"] and i["addresses"] for i in wl)
    return {"connected": connected, "devices": wl, "method": "psutil"}
