"""Local TLS certificate generation, persistent SPKI SHA-256 pinning, and universal LAN IP integration."""

from __future__ import annotations

import hashlib
import ipaddress
import os
import socket
import ssl
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from remote.crypto import compute_spki_sha256, load_or_create_ec_keypair, public_key_to_b64
from remote.network_discovery import discover_network_snapshot

DEFAULT_TLS_DIR = Path.home() / ".config" / "apex" / "tls"


@dataclass(frozen=True)
class TlsIdentityBundle:
    cert_path: Path
    key_path: Path
    cert_sha256: str
    spki_sha256: str
    public_key_b64: str
    e2ee_key_path: Path
    e2ee_public_key_b64: str


def detect_all_lan_ips() -> list[str]:
    """Detect all active physical/VPN LAN addresses ordered by priority (never virtual/loopback unless none)."""
    snap = discover_network_snapshot()
    if snap.reachable_hosts:
        return list(snap.reachable_hosts)
    return ["127.0.0.1"]


def detect_lan_ip() -> str:
    """Detect the primary active physical LAN IP address."""
    return detect_all_lan_ips()[0]


def _cert_covers_ips(cert_obj: x509.Certificate, required_ips: list[str]) -> bool:
    try:
        san = cert_obj.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        present = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}
        return all(ip in present for ip in required_ips if ip)
    except Exception:
        return False


def ensure_tls_identity_bundle(
    tls_dir: Path | None = None,
    extra_ips: list[str] | None = None,
) -> TlsIdentityBundle:
    """Ensure local ECDSA TLS cert & persistent identity keys exist with current SANs.

    Crucially, `apex_remote.key` is preserved across certificate SAN updates so `spki_sha256`
    remains invariant whenever the laptop switches Wi-Fi networks or changes IP addresses.
    """
    target_dir = (tls_dir or DEFAULT_TLS_DIR).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target_dir, 0o700)
    except OSError:
        pass

    cert_path = target_dir / "apex_remote.crt"
    key_path = target_dir / "apex_remote.key"
    e2ee_key_path = target_dir / "apex_e2ee.key"

    key = load_or_create_ec_keypair(key_path)
    e2ee_key = load_or_create_ec_keypair(e2ee_key_path)
    spki_sha256 = compute_spki_sha256(key.public_key())
    pub_b64 = public_key_to_b64(key.public_key())
    e2ee_pub_b64 = public_key_to_b64(e2ee_key.public_key())

    snap = discover_network_snapshot(verify_bind=False)
    lan_ips = snap.reachable_hosts or ["127.0.0.1"]
    all_ips = list(dict.fromkeys([*lan_ips, *(extra_ips or [])]))

    if cert_path.is_file():
        try:
            cert_bytes = cert_path.read_bytes()
            cert_obj = x509.load_pem_x509_certificate(cert_bytes)
            now_utc = datetime.now(timezone.utc)
            not_after = cert_obj.not_valid_after_utc
            cert_spki = compute_spki_sha256(cert_obj.public_key())  # type: ignore[arg-type]
            if (
                cert_spki == spki_sha256
                and not_after > (now_utc + timedelta(days=30))
                and _cert_covers_ips(cert_obj, all_ips)
            ):
                der = cert_obj.public_bytes(serialization.Encoding.DER)
                fp = hashlib.sha256(der).hexdigest()
                return TlsIdentityBundle(
                    cert_path=cert_path,
                    key_path=key_path,
                    cert_sha256=fp,
                    spki_sha256=spki_sha256,
                    public_key_b64=pub_b64,
                    e2ee_key_path=e2ee_key_path,
                    e2ee_public_key_b64=e2ee_pub_b64,
                )
        except Exception:
            pass

    hostname = (socket.gethostname() or "apex-laptop").strip() or "apex-laptop"
    cn_prefix = "APEX Remote ("
    max_host_len = 64 - len(cn_prefix) - 1
    cn_host = hostname[:max_host_len]
    common_name = f"{cn_prefix}{cn_host})"
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "APEX"),
    ])

    san_entries: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    if hostname and len(hostname) <= 253 and " " not in hostname:
        try:
            san_entries.insert(1, x509.DNSName(hostname))
        except Exception:
            pass
    for raw_ip in all_ips:
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
            entry = x509.IPAddress(ip_obj)
            if entry not in san_entries:
                san_entries.append(entry)
        except ValueError:
            continue

    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    der = cert.public_bytes(serialization.Encoding.DER)
    fp = hashlib.sha256(der).hexdigest()
    return TlsIdentityBundle(
        cert_path=cert_path,
        key_path=key_path,
        cert_sha256=fp,
        spki_sha256=spki_sha256,
        public_key_b64=pub_b64,
        e2ee_key_path=e2ee_key_path,
        e2ee_public_key_b64=e2ee_pub_b64,
    )


def ensure_tls_identity(tls_dir: Path | None = None, extra_ips: list[str] | None = None) -> tuple[Path, Path, str]:
    """Ensure local self-signed ECDSA TLS certificate & keypair exist with current LAN SANs; return (cert, key, sha256)."""
    bundle = ensure_tls_identity_bundle(tls_dir=tls_dir, extra_ips=extra_ips)
    return bundle.cert_path, bundle.key_path, bundle.cert_sha256


def build_server_ssl_context(cert_path: Path, key_path: Path) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    return ctx
