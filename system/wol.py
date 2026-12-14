"""Wake-on-LAN hardware inspection and Magic Packet sender (honest hardware reporting)."""

from __future__ import annotations

import re
import shutil
import socket
import subprocess
from typing import Any

import psutil


def _parse_ethtool_wol(iface: str) -> dict[str, Any]:
    if not shutil.which("ethtool"):
        return {"supported": False, "enabled": False, "supports_modes": "", "current_mode": "", "note": "ethtool not installed"}
    try:
        proc = subprocess.run(["ethtool", iface], capture_output=True, text=True, timeout=2.0, check=False)
        out = proc.stdout + "\n" + proc.stderr
        sup_m = re.search(r"Supports Wake-on:\s*(\S+)", out)
        cur_m = re.search(r"^\s*Wake-on:\s*(\S+)", out, re.MULTILINE)
        sup_modes = sup_m.group(1).strip() if sup_m else ""
        cur_mode = cur_m.group(1).strip() if cur_m else ""
        supported = "g" in sup_modes.lower()
        enabled = "g" in cur_mode.lower()
        if not sup_modes and not cur_mode:
            note = "Interface driver does not expose Wake-on-LAN via ethtool (or requires BIOS/root support)."
        elif not supported:
            note = f"Hardware/driver reports Supports Wake-on: {sup_modes} (MagicPacket 'g' unsupported)."
        elif not enabled:
            note = f"Supported ({sup_modes}), currently disabled (Wake-on: {cur_mode}). Enable in BIOS/UEFI & NetworkManager."
        else:
            note = "MagicPacket Wake-on-LAN ('g') is enabled on this interface."
        return {
            "supported": supported,
            "enabled": enabled,
            "supports_modes": sup_modes,
            "current_mode": cur_mode,
            "note": note,
        }
    except Exception as exc:
        return {"supported": False, "enabled": False, "supports_modes": "", "current_mode": "", "note": str(exc)}


def get_wol_capabilities() -> dict[str, Any]:
    """Discover physical network interfaces, MAC addresses, broadcast IPs, and real WoL support."""
    _VIRTUAL = ("lo", "virbr", "docker", "br-", "veth", "lxc", "tun", "tap")
    addrs_map = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    interfaces: list[dict[str, Any]] = []

    for iface, addrs in addrs_map.items():
        if iface.lower().startswith(_VIRTUAL):
            continue
        mac = ""
        ipv4 = ""
        broadcast = ""
        for a in addrs:
            if a.family == psutil.AF_LINK and a.address:
                mac = a.address.upper()
            elif a.family == socket.AF_INET and a.address and not a.address.startswith("127."):
                ipv4 = a.address
                broadcast = a.broadcast or "255.255.255.255"
        if not mac or mac == "00:00:00:00:00:00":
            continue
        wol = _parse_ethtool_wol(iface)
        interfaces.append({
            "interface": iface,
            "mac": mac,
            "ipv4": ipv4,
            "broadcast": broadcast or "255.255.255.255",
            "is_up": bool(stats[iface].isup) if iface in stats else False,
            "is_wireless": iface.startswith(("wl", "wlan", "wlp")),
            **wol,
        })

    any_supported = any(i["supported"] for i in interfaces)
    any_enabled = any(i["enabled"] for i in interfaces)
    primary = next((i for i in interfaces if i["is_up"] and i["ipv4"]), interfaces[0] if interfaces else None)

    return {
        "supported": any_supported,
        "enabled": any_enabled,
        "primary": primary,
        "interfaces": interfaces,
        "note": (
            primary["note"] if primary else "No physical network interface with a MAC address was found."
        ),
    }


def build_magic_packet(mac_address: str) -> bytes:
    """Build standard 102-byte Wake-on-LAN Magic Packet."""
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", mac_address)
    if len(cleaned) != 12:
        raise ValueError(f"Invalid MAC address: {mac_address}")
    mac_bytes = bytes.fromhex(cleaned)
    return (b"\xff" * 6) + (mac_bytes * 16)


def send_magic_packet(mac_address: str, broadcast_ip: str = "255.255.255.255", port: int = 9) -> dict[str, Any]:
    """Broadcast a real UDP Wake-on-LAN Magic Packet."""
    packet = build_magic_packet(mac_address)
    target_ip = broadcast_ip.strip() or "255.255.255.255"
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (target_ip, int(port)))
        return {"sent": True, "mac": mac_address.upper(), "broadcast_ip": target_ip, "port": int(port), "bytes": len(packet)}
    finally:
        sock.close()
