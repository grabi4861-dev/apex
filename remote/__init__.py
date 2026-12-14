"""APEX Phone-to-Laptop Secure Remote Communication Package."""

from remote.auth import PairedDevice, PairingSession, RemoteAuthManager, get_or_create_laptop_id, render_qr_png_bytes
from remote.command_guard import RemoteCommandExecutor
from remote.relay import ApexRelayClient, get_relay_status
from remote.server import ApexRemoteServer, DISCOVERY_UDP_PORT
from remote.tls import build_server_ssl_context, detect_lan_ip, ensure_tls_identity

__all__ = [
    "ApexRelayClient",
    "ApexRemoteServer",
    "DISCOVERY_UDP_PORT",
    "PairedDevice",
    "PairingSession",
    "RemoteAuthManager",
    "RemoteCommandExecutor",
    "build_server_ssl_context",
    "detect_lan_ip",
    "ensure_tls_identity",
    "get_or_create_laptop_id",
    "get_relay_status",
    "render_qr_png_bytes",
]
