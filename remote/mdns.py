"""Lightweight zero-dependency mDNS/DNS-SD responder for _apex-remote._tcp.local. LAN discovery."""

from __future__ import annotations

import ipaddress
import logging
import socket
import struct
import threading
from typing import Callable, Optional

logger = logging.getLogger("apex.remote.mdns")

MDNS_ADDR = "224.0.0.251"
MDNS_PORT = 5353
SERVICE_TYPE = "_apex-remote._tcp.local."

_TYPE_A = 1
_TYPE_PTR = 12
_TYPE_TXT = 16
_TYPE_AAAA = 28
_TYPE_SRV = 33
_TYPE_ANY = 255
_CLASS_IN = 1


def _encode_dns_name(name: str) -> bytes:
    parts = [p for p in name.strip(".").split(".") if p]
    out = bytearray()
    for part in parts:
        raw = part.encode("utf-8")[:63]
        out.append(len(raw))
        out.extend(raw)
    out.append(0)
    return bytes(out)


def _decode_dns_name(pkt: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    jumped = False
    orig_next = offset
    seen_offsets: set[int] = set()
    while offset < len(pkt):
        if offset in seen_offsets:
            break
        seen_offsets.add(offset)
        length = pkt[offset]
        if length == 0:
            if not jumped:
                orig_next = offset + 1
            break
        if (length & 0xC0) == 0xC0:
            if offset + 1 >= len(pkt):
                break
            ptr = ((length & 0x3F) << 8) | pkt[offset + 1]
            if not jumped:
                orig_next = offset + 2
            jumped = True
            offset = ptr
            continue
        offset += 1
        if offset + length > len(pkt):
            break
        labels.append(pkt[offset : offset + length].decode("utf-8", errors="ignore"))
        offset += length
        if not jumped:
            orig_next = offset
    return ".".join(labels) + ("." if labels else ""), orig_next


def _encode_txt_record(entries: dict[str, str]) -> bytes:
    out = bytearray()
    for k, v in entries.items():
        item = f"{k}={v}".encode("utf-8")[:255]
        out.append(len(item))
        out.extend(item)
    return bytes(out)


def build_mdns_response(
    *,
    laptop_id: str,
    laptop_name: str,
    https_port: int,
    wss_port: int,
    spki_sha256: str,
    ips: list[str],
    ttl: int = 120,
) -> bytes:
    """Build a valid DNS-SD mDNS response packet advertising _apex-remote._tcp.local."""
    safe_inst = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in laptop_id)[:48] or "apex-laptop"
    instance_fqdn = f"{safe_inst}.{SERVICE_TYPE}"
    host_fqdn = f"{safe_inst}.local."

    txt_data = _encode_txt_record({
        "app": "APEX_REMOTE",
        "laptop_id": laptop_id,
        "name": laptop_name[:40],
        "https": str(https_port),
        "wss": str(wss_port),
        "pin": spki_sha256[:16],
    })

    records: list[bytes] = []

    def _rr(name: str, rtype: int, rdata: bytes, rclass: int = _CLASS_IN) -> bytes:
        return (
            _encode_dns_name(name)
            + struct.pack("!HHIH", rtype, rclass, ttl, len(rdata))
            + rdata
        )

    # PTR: _apex-remote._tcp.local. -> <instance>._apex-remote._tcp.local.
    records.append(_rr(SERVICE_TYPE, _TYPE_PTR, _encode_dns_name(instance_fqdn)))
    # SRV: <instance> -> <host>.local.:https_port
    srv_rdata = struct.pack("!HHH", 0, 0, https_port) + _encode_dns_name(host_fqdn)
    records.append(_rr(instance_fqdn, _TYPE_SRV, srv_rdata, _CLASS_IN | 0x8000))
    # TXT: <instance>
    records.append(_rr(instance_fqdn, _TYPE_TXT, txt_data, _CLASS_IN | 0x8000))
    # A / AAAA: <host>.local. -> active LAN IPs
    for raw_ip in ips:
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
            if isinstance(ip_obj, ipaddress.IPv4Address):
                records.append(_rr(host_fqdn, _TYPE_A, ip_obj.packed, _CLASS_IN | 0x8000))
            elif isinstance(ip_obj, ipaddress.IPv6Address):
                records.append(_rr(host_fqdn, _TYPE_AAAA, ip_obj.packed, _CLASS_IN | 0x8000))
        except ValueError:
            continue

    header = struct.pack("!HHHHHH", 0, 0x8400, 0, len(records), 0, 0)
    return header + b"".join(records)


def parse_mdns_queries(pkt: bytes) -> list[tuple[str, int]]:
    """Extract (qname, qtype) pairs from an incoming mDNS query packet."""
    if len(pkt) < 12:
        return []
    _txid, flags, qdcount, _an, _ns, _ar = struct.unpack("!HHHHHH", pkt[:12])
    if flags & 0x8000:  # Ignore responses
        return []
    offset = 12
    out: list[tuple[str, int]] = []
    for _ in range(min(qdcount, 16)):
        qname, offset = _decode_dns_name(pkt, offset)
        if offset + 4 > len(pkt):
            break
        qtype, _qclass = struct.unpack("!HH", pkt[offset : offset + 4])
        offset += 4
        out.append((qname.lower(), qtype))
    return out


class ApexMdnsAdvertiser:
    """Listens on mDNS multicast (224.0.0.251:5353) and answers _apex-remote._tcp.local. queries."""

    def __init__(self, metadata_provider: Callable[[], dict]) -> None:
        self._provider = metadata_provider
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sock: Optional[socket.socket] = None
        self.active = False

    def start(self) -> bool:
        if self._thread and self._thread.is_alive():
            return self.active
        self._stop.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", MDNS_PORT))
            mreq = struct.pack("4s4s", socket.inet_aton(MDNS_ADDR), socket.inet_aton("0.0.0.0"))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
            sock.settimeout(1.0)
            self._sock = sock
            self.active = True
            self._thread = threading.Thread(target=self._run, name="ApexMdnsResponder", daemon=True)
            self._thread.start()
            self.announce()
            return True
        except OSError as exc:
            logger.debug("mDNS responder unavailable on port 5353 (%s); UDP discovery remains active.", exc)
            try:
                sock.close()
            except OSError:
                pass
            self._sock = None
            self.active = False
            return False

    def announce(self) -> None:
        if not self.active or self._sock is None:
            return
        try:
            meta = self._provider()
            ips = meta.get("hosts") or []
            if not ips:
                return
            pkt = build_mdns_response(
                laptop_id=str(meta.get("laptop_id") or ""),
                laptop_name=str(meta.get("laptop_name") or "APEX"),
                https_port=int(meta.get("https_port") or 8765),
                wss_port=int(meta.get("wss_port") or 8766),
                spki_sha256=str(meta.get("spki_sha256") or meta.get("cert_sha256") or ""),
                ips=[str(i) for i in ips],
            )
            self._sock.sendto(pkt, (MDNS_ADDR, MDNS_PORT))
        except Exception:
            pass

    def stop(self) -> None:
        self._stop.set()
        self.active = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set() and self._sock is not None:
            try:
                data, addr = self._sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            queries = parse_mdns_queries(data)
            if not queries:
                continue
            for qname, qtype in queries:
                if SERVICE_TYPE in qname or "_services._dns-sd._udp.local." in qname:
                    try:
                        meta = self._provider()
                        ips = meta.get("hosts") or []
                        if not ips:
                            continue
                        pkt = build_mdns_response(
                            laptop_id=str(meta.get("laptop_id") or ""),
                            laptop_name=str(meta.get("laptop_name") or "APEX"),
                            https_port=int(meta.get("https_port") or 8765),
                            wss_port=int(meta.get("wss_port") or 8766),
                            spki_sha256=str(meta.get("spki_sha256") or meta.get("cert_sha256") or ""),
                            ips=[str(i) for i in ips],
                        )
                        self._sock.sendto(pkt, (MDNS_ADDR, MDNS_PORT))
                        if addr[1] != MDNS_PORT:
                            self._sock.sendto(pkt, addr)
                    except Exception:
                        pass
                    break
