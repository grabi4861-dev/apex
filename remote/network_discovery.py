"""Cross-platform universal network interface discovery, classification, reachability verification, and change monitoring."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import psutil

logger = logging.getLogger("apex.remote.network_discovery")

# Interface name / description tokens for cross-platform classification (no user-specific values)
_LOOPBACK_TOKENS = ("lo", "loopback")
_VIRTUAL_IFACE_TOKENS = (
    "virbr",
    "docker",
    "br-",
    "veth",
    "lxc",
    "lxd",
    "vbox",
    "vmnet",
    "vmware",
    "hyper-v",
    "vethernet",
    "wsl",
    "npcap",
    "teredo",
    "isatap",
    "6to4",
    "awdl",
    "llw",
    "anpi",
    "gif0",
    "stf0",
    "dummy",
    "podman",
    "cni",
    "flannel",
    "kube",
    "tailscale-dummy",
)
_VPN_TOKENS = (
    "tun",
    "tap",
    "wg",
    "wireguard",
    "tailscale",
    "ts0",
    "utun",
    "ppp",
    "openvpn",
    "nordlynx",
    "proton",
    "mullvad",
    "zerotier",
    "zt",
    "cscotun",
    "anyconnect",
    "forti",
    "juniper",
    "ipsec",
    "l2tp",
    "hamachi",
    "radmin",
)
_WIFI_TOKENS = ("wl", "wlan", "wlp", "wi-fi", "wifi", "wireless", "802.11", "airport")
_ETHERNET_TOKENS = ("eth", "enp", "eno", "ens", "em", "ethernet", "gigabit", "realtek", "intel", "usb gbe")

_RESERVED_IPV4_NETS = (
    ipaddress.IPv4Network("192.0.2.0/24"),
    ipaddress.IPv4Network("198.51.100.0/24"),
    ipaddress.IPv4Network("203.0.113.0/24"),
    ipaddress.IPv4Network("198.18.0.0/15"),
)


@dataclass
class NetworkEndpoint:
    ip: str
    family: str  # "ipv4" | "ipv6"
    interface: str
    kind: str  # "wifi" | "ethernet" | "vpn" | "virtual" | "loopback" | "other"
    subnet_cidr: str
    prefix_len: int
    netmask: str
    broadcast: str
    is_up: bool
    is_default_route: bool
    is_private: bool
    reachable_bind: bool
    score: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class NetworkSnapshot:
    os_family: str
    endpoints: list[NetworkEndpoint] = field(default_factory=list)
    lan_ipv4: list[str] = field(default_factory=list)
    lan_ipv6: list[str] = field(default_factory=list)
    vpn_ips: list[str] = field(default_factory=list)
    virtual_ips: list[str] = field(default_factory=list)
    reachable_hosts: list[str] = field(default_factory=list)
    primary_host: str = ""
    default_route_ip: str = ""
    wifi_ssid: str = ""
    fingerprint: str = ""
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "os_family": self.os_family,
            "primary_host": self.primary_host,
            "default_route_ip": self.default_route_ip,
            "wifi_ssid": self.wifi_ssid,
            "lan_ipv4": list(self.lan_ipv4),
            "lan_ipv6": list(self.lan_ipv6),
            "vpn_ips": list(self.vpn_ips),
            "virtual_ips": list(self.virtual_ips),
            "reachable_hosts": list(self.reachable_hosts),
            "fingerprint": self.fingerprint,
            "endpoints": [e.to_dict() for e in self.endpoints],
        }


def _normalize_os_family(os_name: Optional[str] = None) -> str:
    sys_name = (os_name or platform.system() or "").strip().lower()
    if sys_name in ("darwin", "macos") or "mac" in sys_name:
        return "macos"
    if sys_name.startswith("win") or "windows" in sys_name:
        return "windows"
    return "linux"


def _detect_default_route_ips() -> set[str]:
    """Identify local IP(s) used for outbound routing without transmitting any packets."""
    ips: set[str] = set()
    # Probe multiple non-routed / public-DNS targets via UDP connect (no packets sent)
    for fam, targets in (
        (socket.AF_INET, ("1.1.1.1", "8.8.8.8", "9.9.9.9")),
        (socket.AF_INET6, ("2606:4700:4700::1111", "2001:4860:4860::8888")),
    ):
        for target in targets:
            sock = socket.socket(fam, socket.SOCK_DGRAM)
            try:
                sock.settimeout(0.2)
                sock.connect((target, 80))
                local_ip = sock.getsockname()[0]
                if local_ip:
                    ips.add(local_ip.split("%", 1)[0])
                    break
            except OSError:
                continue
            finally:
                sock.close()
    return ips


def _linux_sysfs_iface_kind(iface: str) -> Optional[str]:
    net_dir = Path(f"/sys/class/net/{iface}")
    if not net_dir.exists():
        return None
    if iface == "lo":
        return "loopback"
    if (net_dir / "wireless").exists() or (net_dir / "phy80211").exists():
        return "wifi"
    if (net_dir / "tun_flags").exists():
        return "vpn"
    if (net_dir / "bridge").exists():
        # Software bridges without physical wireless are virtual unless explicitly physical
        return "virtual"
    if (net_dir / "device").exists():
        return "ethernet"
    # Virtual sysfs path check
    try:
        resolved = str(net_dir.resolve())
        if "/devices/virtual/" in resolved:
            low = iface.lower()
            if any(tok in low for tok in _VPN_TOKENS):
                return "vpn"
            return "virtual"
    except OSError:
        pass
    return None


def _linux_wifi_ssid() -> str:
    if shutil.which("nmcli"):
        try:
            proc = subprocess.run(
                ["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if line.startswith("yes:"):
                        return line.split(":", 1)[1].strip()
        except Exception:
            pass
    if shutil.which("iwgetid"):
        try:
            proc = subprocess.run(["iwgetid", "-r"], capture_output=True, text=True, timeout=1.5, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except Exception:
            pass
    return ""


def _macos_port_map() -> dict[str, str]:
    """Map macOS BSD device names (en0, en1...) to hardware port types using networksetup."""
    mapping: dict[str, str] = {}
    if not shutil.which("networksetup"):
        return mapping
    try:
        proc = subprocess.run(
            ["networksetup", "-listallhardwareports"],
            capture_output=True,
            text=True,
            timeout=2.5,
            check=False,
        )
        if proc.returncode != 0:
            return mapping
        cur_port = ""
        for line in proc.stdout.splitlines():
            line = line.strip()
            if line.startswith("Hardware Port:"):
                cur_port = line.split(":", 1)[1].strip().lower()
            elif line.startswith("Device:"):
                dev = line.split(":", 1)[1].strip()
                if "wi-fi" in cur_port or "airport" in cur_port:
                    mapping[dev] = "wifi"
                elif "ethernet" in cur_port or "thunderbolt" in cur_port or "usb" in cur_port:
                    mapping[dev] = "ethernet"
    except Exception:
        pass
    return mapping


def _windows_adapter_metadata() -> dict[str, dict[str, Any]]:
    """Query Windows adapter descriptions and virtual flags via PowerShell Get-NetAdapter when available."""
    meta: dict[str, dict[str, Any]] = {}
    if not shutil.which("powershell"):
        return meta
    try:
        script = (
            "Get-NetAdapter | Select-Object Name,InterfaceDescription,Virtual,MediaType,NdisPhysicalMedium "
            "| ConvertTo-Json -Compress"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=3.5,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return meta
        raw = json.loads(proc.stdout)
        items = raw if isinstance(raw, list) else [raw]
        for item in items:
            name = str(item.get("Name") or "")
            if name:
                meta[name] = item
    except Exception:
        pass
    return meta


def classify_interface(
    iface: str,
    *,
    os_family: str,
    macos_ports: Optional[dict[str, str]] = None,
    win_meta: Optional[dict[str, dict[str, Any]]] = None,
) -> str:
    """Classify an interface into wifi | ethernet | vpn | virtual | loopback | other."""
    low = iface.strip().lower()
    if low == "lo" or low.startswith("lo:") or "loopback" in low:
        return "loopback"

    if os_family == "linux":
        sysfs_kind = _linux_sysfs_iface_kind(iface)
        if sysfs_kind:
            return sysfs_kind

    if os_family == "macos" and macos_ports and iface in macos_ports:
        return macos_ports[iface]

    if os_family == "windows" and win_meta and iface in win_meta:
        info = win_meta[iface]
        desc = str(info.get("InterfaceDescription") or "").lower()
        is_virt = bool(info.get("Virtual", False))
        combined = f"{low} {desc}"
        if any(tok in combined for tok in _VPN_TOKENS):
            return "vpn"
        if is_virt or any(tok in combined for tok in _VIRTUAL_IFACE_TOKENS):
            return "virtual"
        phys = str(info.get("NdisPhysicalMedium") or "").lower()
        media = str(info.get("MediaType") or "").lower()
        if "802.11" in media or "native802_11" in phys or any(tok in combined for tok in _WIFI_TOKENS):
            return "wifi"
        if "802.3" in media or any(tok in combined for tok in _ETHERNET_TOKENS):
            return "ethernet"

    if any(low.startswith(tok) or tok in low for tok in _VPN_TOKENS):
        return "vpn"
    if any(low.startswith(tok) or tok in low for tok in _VIRTUAL_IFACE_TOKENS):
        return "virtual"
    if os_family == "macos" and re.match(r"^bridge\d+$", low):
        return "virtual"
    if any(low.startswith(tok) or tok in low for tok in _WIFI_TOKENS):
        return "wifi"
    if any(low.startswith(tok) or tok in low for tok in _ETHERNET_TOKENS):
        return "ethernet"
    if os_family == "macos" and re.match(r"^en\d+$", low):
        return "ethernet"
    return "other"


def _verify_ip_bindable(ip: str, family: str) -> bool:
    """Verify the OS lets us bind a local socket to this IP before advertising it."""
    fam = socket.AF_INET6 if family == "ipv6" else socket.AF_INET
    sock = socket.socket(fam, socket.SOCK_STREAM)
    try:
        sock.settimeout(0.2)
        sock.bind((ip, 0))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _is_usable_address(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip_obj.is_loopback or ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_link_local:
        return False
    if isinstance(ip_obj, ipaddress.IPv4Address):
        for rnet in _RESERVED_IPV4_NETS:
            if ip_obj in rnet:
                return False
    return True


def _compute_network_info(
    raw_ip: str,
    raw_mask: Optional[str],
    family: str,
) -> tuple[str, int, str, str]:
    """Compute (subnet_cidr, prefix_len, netmask, broadcast) cleanly without hardcoded subnets."""
    if family == "ipv4":
        mask = (raw_mask or "255.255.255.0").strip()
        try:
            iface_net = ipaddress.IPv4Interface(f"{raw_ip}/{mask}")
        except ValueError:
            iface_net = ipaddress.IPv4Interface(f"{raw_ip}/24")
        net = iface_net.network
        return str(net), net.prefixlen, str(iface_net.netmask), str(net.broadcast_address)

    # IPv6
    prefix = 64
    if raw_mask:
        clean_m = raw_mask.strip()
        if clean_m.isdigit():
            prefix = max(1, min(128, int(clean_m)))
        else:
            # Convert IPv6 netmask (e.g. ffff:ffff:ffff:ffff::) to prefix length
            try:
                mask_int = int(ipaddress.IPv6Address(clean_m))
                prefix = bin(mask_int).count("1") or 64
            except ValueError:
                prefix = 64
    try:
        iface_net6 = ipaddress.IPv6Interface(f"{raw_ip}/{prefix}")
        return str(iface_net6.network), iface_net6.network.prefixlen, str(prefix), ""
    except ValueError:
        return f"{raw_ip}/64", 64, "64", ""


def _score_endpoint(
    *,
    kind: str,
    family: str,
    is_up: bool,
    is_default_route: bool,
    reachable_bind: bool,
    is_private: bool,
) -> int:
    if not is_up or kind in ("loopback", "virtual"):
        return -100
    score = 0
    if is_default_route:
        score += 500
    if reachable_bind:
        score += 200
    if kind == "wifi":
        score += 120
    elif kind == "ethernet":
        score += 115
    elif kind == "other":
        score += 60
    elif kind == "vpn":
        score += 40
    if family == "ipv4":
        score += 50
    if is_private:
        score += 20
    return score


def discover_network_snapshot(
    *,
    os_override: Optional[str] = None,
    addrs_override: Optional[dict[str, list[Any]]] = None,
    stats_override: Optional[dict[str, Any]] = None,
    default_route_ips_override: Optional[set[str]] = None,
    verify_bind: bool = True,
) -> NetworkSnapshot:
    """Discover, classify, verify, and prioritize all network interfaces across Linux/macOS/Windows."""
    os_family = _normalize_os_family(os_override)
    addrs_map = addrs_override if addrs_override is not None else psutil.net_if_addrs()
    stats_map = stats_override if stats_override is not None else psutil.net_if_stats()
    default_ips = default_route_ips_override if default_route_ips_override is not None else _detect_default_route_ips()

    macos_ports = _macos_port_map() if (os_family == "macos" and addrs_override is None) else {}
    win_meta = _windows_adapter_metadata() if (os_family == "windows" and addrs_override is None) else {}

    endpoints: list[NetworkEndpoint] = []
    for iface, addr_list in addrs_map.items():
        st = stats_map.get(iface)
        is_up = bool(getattr(st, "isup", True)) if st is not None else True
        kind = classify_interface(iface, os_family=os_family, macos_ports=macos_ports, win_meta=win_meta)

        for addr in addr_list:
            fam_val = getattr(addr, "family", None)
            if fam_val not in (socket.AF_INET, socket.AF_INET6):
                continue
            raw_addr = str(getattr(addr, "address", "") or "").split("%", 1)[0].strip()
            if not raw_addr:
                continue
            family = "ipv4" if fam_val == socket.AF_INET else "ipv6"
            try:
                ip_obj = ipaddress.ip_address(raw_addr)
            except ValueError:
                continue

            if ip_obj.is_loopback:
                kind_eff = "loopback"
            else:
                kind_eff = kind

            usable = _is_usable_address(ip_obj)
            raw_mask = getattr(addr, "netmask", None)
            subnet_cidr, prefix_len, netmask, broadcast = _compute_network_info(raw_addr, raw_mask, family)
            explicit_bcast = str(getattr(addr, "broadcast", "") or "").strip()
            if family == "ipv4" and explicit_bcast and explicit_bcast != "0.0.0.0":
                broadcast = explicit_bcast

            is_def = raw_addr in default_ips
            bind_ok = True
            if verify_bind and usable and is_up and kind_eff not in ("loopback", "virtual") and addrs_override is None:
                bind_ok = _verify_ip_bindable(raw_addr, family)

            score = (
                _score_endpoint(
                    kind=kind_eff,
                    family=family,
                    is_up=is_up,
                    is_default_route=is_def,
                    reachable_bind=bind_ok,
                    is_private=bool(ip_obj.is_private),
                )
                if usable
                else -200
            )

            endpoints.append(
                NetworkEndpoint(
                    ip=raw_addr,
                    family=family,
                    interface=iface,
                    kind=kind_eff,
                    subnet_cidr=subnet_cidr,
                    prefix_len=prefix_len,
                    netmask=netmask,
                    broadcast=broadcast,
                    is_up=is_up,
                    is_default_route=is_def,
                    is_private=bool(ip_obj.is_private),
                    reachable_bind=bind_ok,
                    score=score,
                )
            )

    # Sort descending by score, then deterministic IP order
    endpoints.sort(key=lambda e: (-e.score, e.interface, e.ip))

    lan_ipv4: list[str] = []
    lan_ipv6: list[str] = []
    vpn_ips: list[str] = []
    virtual_ips: list[str] = []

    for ep in endpoints:
        if ep.kind in ("virtual", "loopback"):
            if ep.ip not in virtual_ips and ep.kind == "virtual":
                virtual_ips.append(ep.ip)
            continue
        if not ep.is_up or ep.score <= 0 or not ep.reachable_bind:
            continue
        if ep.kind == "vpn":
            if ep.ip not in vpn_ips:
                vpn_ips.append(ep.ip)
            continue
        if ep.family == "ipv4" and ep.ip not in lan_ipv4:
            lan_ipv4.append(ep.ip)
        elif ep.family == "ipv6" and ep.ip not in lan_ipv6:
            lan_ipv6.append(ep.ip)

    # Advertised reachable hosts: LAN IPv4 -> LAN IPv6 -> VPN (secondary fallback)
    reachable_hosts = list(dict.fromkeys([*lan_ipv4, *lan_ipv6, *vpn_ips]))
    primary_host = reachable_hosts[0] if reachable_hosts else ""
    default_route_ip = next((ep.ip for ep in endpoints if ep.is_default_route and ep.ip in reachable_hosts), primary_host)
    wifi_ssid = _linux_wifi_ssid() if (os_family == "linux" and addrs_override is None) else ""

    fp_raw = json.dumps(
        {
            "hosts": reachable_hosts,
            "default": default_route_ip,
            "ssid": wifi_ssid,
        },
        sort_keys=True,
    )
    fingerprint = hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()[:16]

    return NetworkSnapshot(
        os_family=os_family,
        endpoints=endpoints,
        lan_ipv4=lan_ipv4,
        lan_ipv6=lan_ipv6,
        vpn_ips=vpn_ips,
        virtual_ips=virtual_ips,
        reachable_hosts=reachable_hosts,
        primary_host=primary_host,
        default_route_ip=default_route_ip,
        wifi_ssid=wifi_ssid,
        fingerprint=fingerprint,
    )


def get_lan_broadcast_targets(snapshot: Optional[NetworkSnapshot] = None) -> list[str]:
    """Compute exact directed subnet broadcast IPv4 addresses for active physical LAN interfaces."""
    snap = snapshot or discover_network_snapshot(verify_bind=False)
    targets: list[str] = []
    for ep in snap.endpoints:
        if ep.family == "ipv4" and ep.is_up and ep.kind in ("wifi", "ethernet", "other"):
            if ep.broadcast and ep.broadcast not in targets:
                targets.append(ep.broadcast)
    if "255.255.255.255" not in targets:
        targets.append("255.255.255.255")
    return targets


class NetworkChangeWatcher:
    """Monitors active network interfaces and triggers callbacks when IP, Wi-Fi, or routing changes."""

    def __init__(
        self,
        on_changed: Callable[[NetworkSnapshot, NetworkSnapshot], None],
        interval_sec: float = 4.0,
    ) -> None:
        self._on_changed = on_changed
        self._interval = max(1.0, float(interval_sec))
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_snapshot: Optional[NetworkSnapshot] = None

    @property
    def last_snapshot(self) -> Optional[NetworkSnapshot]:
        return self._last_snapshot

    def start(self, initial_snapshot: Optional[NetworkSnapshot] = None) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._last_snapshot = initial_snapshot or discover_network_snapshot()
        self._thread = threading.Thread(target=self._run, name="ApexNetworkWatcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None

    def check_now(self) -> bool:
        """Run an immediate network check; returns True if network configuration changed."""
        current = discover_network_snapshot()
        prev = self._last_snapshot
        if prev is None or current.fingerprint != prev.fingerprint:
            self._last_snapshot = current
            if prev is not None:
                try:
                    self._on_changed(prev, current)
                except Exception as exc:
                    logger.warning("Network change callback error: %s", exc)
            return True
        return False

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.check_now()
            except Exception as exc:
                logger.debug("Network watcher poll error: %s", exc)
