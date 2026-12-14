"""Phase 19 comprehensive multi-user, multi-network, E2EE relay, and diagnostics tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec

from app.config import ApexSettings
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from memory.database import DatabaseManager
from remote.connection_manager import ConnectionManager
from remote.crypto import (
    decrypt_e2ee_json,
    encrypt_e2ee_json,
    public_key_to_b64,
)
from remote.diagnostics import (
    CODE_AUTH_FAILURE,
    CODE_CAMERA_PERMISSION_DENIED,
    CODE_EXPIRED_PAIRING_SESSION,
    CODE_FIREWALL_BLOCKING,
    CODE_INCORRECT_NETWORK_ADDRESS,
    CODE_INTERNET_UNAVAILABLE,
    CODE_INVALID_PAIRING_TOKEN,
    CODE_LAPTOP_SERVICE_UNAVAILABLE,
    CODE_PORT_CONFLICT,
    CODE_RELAY_UNAVAILABLE,
    CODE_UNSUPPORTED_NETWORK_CONFIG,
    classify_error_message,
    run_desktop_diagnostics,
)
from remote.mdns import build_mdns_response, parse_mdns_queries
from remote.network_discovery import (
    discover_network_snapshot,
    get_lan_broadcast_targets,
)
from remote.relay_server import ApexRelayServer
from remote.server import ApexRemoteServer
from remote.tls import ensure_tls_identity_bundle
from system.health_monitor import LaptopHealthMonitorService


class _StubProvider(AIProvider):
    @property
    def name(self) -> str:
        return "Stub"

    @property
    def model_name(self) -> str:
        return "stub-1"

    def is_configured(self) -> bool:
        return True

    def generate(
        self,
        system_prompt: str,
        messages: list[ProviderMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.7,
    ) -> ProviderResponse:
        return ProviderResponse(text="OK", model_used="stub-1", provider_name="Stub")


@dataclass
class _FakeAddr:
    family: int
    address: str
    netmask: str = "255.255.255.0"
    broadcast: str = ""


@dataclass
class _FakeStat:
    isup: bool = True
    speed: int = 1000


def _https_json(
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    ctx = ssl._create_unverified_context()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ctx),
    )
    try:
        with opener.open(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def _make_server(tmp_path: Path, name: str, **kwargs) -> tuple[DatabaseManager, ApexRemoteServer]:
    db = DatabaseManager(tmp_path / f"{name}.db", timezone_name="UTC")
    db.initialize()
    svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
    hm = LaptopHealthMonitorService(db=db, timezone_name="UTC")
    srv = ApexRemoteServer(
        service=svc,
        health_monitor=hm,
        tls_dir=tmp_path / f"{name}_tls",
        enable_mdns=False,
        enable_network_watcher=False,
        **kwargs,
    )
    return db, srv


def test_cross_platform_network_discovery_excludes_virtual_adapters_and_orders_subnets() -> None:
    # 1. Linux (Ubuntu/Debian/Kali) with physical Wi-Fi + Ethernet + VirtualBox + Docker + LXC + Tailscale VPN + IPv6
    linux_addrs = {
        "lo": [_FakeAddr(socket.AF_INET, "127.0.0.1", "255.0.0.0")],
        "virbr0": [_FakeAddr(socket.AF_INET, "192.168.122.1", "255.255.255.0")],
        "docker0": [_FakeAddr(socket.AF_INET, "172.17.0.1", "255.255.0.0")],
        "br-9ab12c": [_FakeAddr(socket.AF_INET, "172.19.0.1", "255.255.0.0")],
        "lxcbr0": [_FakeAddr(socket.AF_INET, "10.0.3.1", "255.255.255.0")],
        "vboxnet0": [_FakeAddr(socket.AF_INET, "192.168.56.1", "255.255.255.0")],
        "tailscale0": [_FakeAddr(socket.AF_INET, "100.88.12.5", "255.192.0.0")],
        "wlp0s20f3": [
            _FakeAddr(socket.AF_INET, "10.42.0.15", "255.255.255.0"),
            _FakeAddr(socket.AF_INET6, "fd12:3456:789a::15", "64"),
            _FakeAddr(socket.AF_INET6, "fe80::1234", "64"),
        ],
        "enp2s0": [_FakeAddr(socket.AF_INET, "172.20.10.4", "255.255.255.240")],
    }
    linux_stats = {k: _FakeStat(isup=True) for k in linux_addrs}
    snap_lin = discover_network_snapshot(
        os_override="Linux",
        addrs_override=linux_addrs,
        stats_override=linux_stats,
        default_route_ips_override={"10.42.0.15"},
        verify_bind=False,
    )
    assert snap_lin.primary_host == "10.42.0.15"
    assert "10.42.0.15" in snap_lin.lan_ipv4
    assert "172.20.10.4" in snap_lin.lan_ipv4
    assert "fd12:3456:789a::15" in snap_lin.lan_ipv6
    assert "fe80::1234" not in snap_lin.lan_ipv6
    assert "100.88.12.5" in snap_lin.vpn_ips
    for bad in ("127.0.0.1", "192.168.122.1", "172.17.0.1", "172.19.0.1", "10.0.3.1", "192.168.56.1"):
        assert bad not in snap_lin.reachable_hosts
    bcasts = get_lan_broadcast_targets(snap_lin)
    assert "10.42.0.255" in bcasts and "172.20.10.15" in bcasts

    # 2. Windows 10/11 with Hyper-V, WSL, VMware, WireGuard, and Wi-Fi
    win_addrs = {
        "Loopback Pseudo-Interface 1": [_FakeAddr(socket.AF_INET, "127.0.0.1", "255.0.0.0")],
        "vEthernet (WSL)": [_FakeAddr(socket.AF_INET, "172.28.160.1", "255.255.240.0")],
        "vEthernet (Default Switch)": [_FakeAddr(socket.AF_INET, "172.25.80.1", "255.255.240.0")],
        "VMware Network Adapter VMnet8": [_FakeAddr(socket.AF_INET, "192.168.211.1", "255.255.255.0")],
        "WireGuard Tunnel": [_FakeAddr(socket.AF_INET, "10.66.66.2", "255.255.255.0")],
        "Wi-Fi": [_FakeAddr(socket.AF_INET, "192.168.88.44", "255.255.255.0")],
    }
    snap_win = discover_network_snapshot(
        os_override="Windows",
        addrs_override=win_addrs,
        stats_override={k: _FakeStat(isup=True) for k in win_addrs},
        default_route_ips_override={"192.168.88.44"},
        verify_bind=False,
    )
    assert snap_win.os_family == "windows"
    assert snap_win.primary_host == "192.168.88.44"
    assert "172.28.160.1" not in snap_win.reachable_hosts
    assert "192.168.211.1" not in snap_win.reachable_hosts
    assert "10.66.66.2" in snap_win.vpn_ips

    # 3. macOS with en0 + awdl0 + bridge0 + utun3
    mac_addrs = {
        "lo0": [_FakeAddr(socket.AF_INET, "127.0.0.1", "255.0.0.0")],
        "awdl0": [_FakeAddr(socket.AF_INET6, "fe80::1", "64")],
        "bridge0": [_FakeAddr(socket.AF_INET, "192.168.2.1", "255.255.255.0")],
        "utun3": [_FakeAddr(socket.AF_INET, "100.100.10.2", "255.255.255.0")],
        "en0": [_FakeAddr(socket.AF_INET, "192.168.50.77", "255.255.255.0")],
    }
    snap_mac = discover_network_snapshot(
        os_override="Darwin",
        addrs_override=mac_addrs,
        stats_override={k: _FakeStat(isup=True) for k in mac_addrs},
        default_route_ips_override={"192.168.50.77"},
        verify_bind=False,
    )
    assert snap_mac.os_family == "macos"
    assert snap_mac.primary_host == "192.168.50.77"
    assert "192.168.2.1" not in snap_mac.reachable_hosts
    assert "100.100.10.2" in snap_mac.vpn_ips


def test_port_conflict_auto_fallback_and_readiness_guard(tmp_path: Path) -> None:
    # Occupy two TCP ports intentionally
    sock1 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock1.bind(("0.0.0.0", 0))
    sock1.listen(1)
    p1 = sock1.getsockname()[1]
    sock2.bind(("0.0.0.0", 0))
    sock2.listen(1)
    p2 = sock2.getsockname()[1]

    db, srv = _make_server(
        tmp_path,
        "port_conflict",
        https_port=p1,
        wss_port=p2,
        discovery_port=0,
        auto_port_fallback=True,
    )
    try:
        # Must refuse to generate QR when require_running=True while stopped
        try:
            srv.generate_qr_pairing(require_running=True)
            raise AssertionError("Expected RuntimeError when server is stopped")
        except RuntimeError:
            pass

        info = srv.start()
        assert info["running"] is True
        assert info["https_port"] != p1
        assert info["wss_port"] != p2
        assert "https" in info["port_reassignments"]
        assert "wss" in info["port_reassignments"]

        st, healthz = _https_json(f"https://127.0.0.1:{info['https_port']}/api/v1/healthz")
        assert st == 200 and healthz["running"] is True

        meta, _png = srv.generate_qr_pairing(require_running=True)
        assert meta["payload"]["https_port"] == info["https_port"]
        assert meta["payload"]["wss_port"] == info["wss_port"]
        assert "auth_token" not in meta["payload"]
    finally:
        srv.stop()
        db.close()
        sock1.close()
        sock2.close()


def test_spki_pinning_survives_network_ip_change_and_server_restart(tmp_path: Path) -> None:
    tls_dir = tmp_path / "tls_persist"
    b1 = ensure_tls_identity_bundle(tls_dir=tls_dir, extra_ips=["192.168.10.20"])
    b2 = ensure_tls_identity_bundle(tls_dir=tls_dir, extra_ips=["10.99.88.77"])
    assert b1.spki_sha256 == b2.spki_sha256
    assert b1.e2ee_public_key_b64 == b2.e2ee_public_key_b64
    assert b1.cert_sha256 != b2.cert_sha256  # SANs updated, leaf cert regenerated, SPKI pin invariant!

    # Pair device -> restart server -> device still authenticates and confirms
    db1, srv1 = _make_server(tmp_path, "persist", https_port=0, wss_port=0, discovery_port=0)
    mgr1 = ConnectionManager(srv1)
    try:
        info1 = mgr1.start()
        meta, _ = mgr1.start_pairing_session(ttl_seconds=60)
        st, pair_res = _https_json(
            f"https://127.0.0.1:{info1['https_port']}/api/v1/pair",
            method="POST",
            body={"pair_token": meta["payload"]["pair_token"], "device_name": "Phone One"},
        )
        assert st == 200 and pair_res["ok"] is True
        dev_id = pair_res["device_id"]
        tok = pair_res["auth_token"]
        assert pair_res["spki_sha256"] == srv1.spki_sha256
    finally:
        mgr1.stop()
        db1.close()

    # Restart server pointing at same DB + TLS dir
    db2 = DatabaseManager(tmp_path / "persist.db", timezone_name="UTC")
    db2.initialize()
    svc2 = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db2, provider=_StubProvider())
    hm2 = LaptopHealthMonitorService(db=db2, timezone_name="UTC")
    srv2 = ApexRemoteServer(
        service=svc2,
        health_monitor=hm2,
        https_port=0,
        wss_port=0,
        discovery_port=0,
        tls_dir=tmp_path / "persist_tls",
        enable_mdns=False,
        enable_network_watcher=False,
    )
    try:
        info2 = srv2.start()
        assert info2["spki_sha256"] == pair_res["spki_sha256"]
        st_conf, conf_body = _https_json(
            f"https://127.0.0.1:{info2['https_port']}/api/v1/pair/confirm",
            method="POST",
            headers={"Authorization": f"Bearer {tok}", "X-Device-ID": dev_id},
            body={},
        )
        assert st_conf == 200 and conf_body["verified"] is True
        assert srv2.auth.is_device_verified(dev_id) is True
    finally:
        srv2.stop()
        db2.close()


def test_multi_user_simultaneous_pairing_and_isolation(tmp_path: Path) -> None:
    """Simulate two users with separate laptops and phones on the same network without cross-interference."""
    db_a, srv_a = _make_server(tmp_path, "user_a", https_port=0, wss_port=0, discovery_port=0)
    db_b, srv_b = _make_server(tmp_path, "user_b", https_port=0, wss_port=0, discovery_port=0)
    try:
        info_a = srv_a.start()
        info_b = srv_b.start()
        assert info_a["laptop_id"] != info_b["laptop_id"]
        assert info_a["spki_sha256"] != info_b["spki_sha256"]

        # Simultaneous pairing sessions on both laptops
        meta_a, _ = srv_a.generate_qr_pairing(require_running=True)
        meta_b, _ = srv_b.generate_qr_pairing(require_running=True)

        # User A's phone pairs with Laptop A; User B's phone pairs with Laptop B
        st_a, res_a = _https_json(
            f"https://127.0.0.1:{info_a['https_port']}/api/v1/pair",
            method="POST",
            body={"pair_token": meta_a["payload"]["pair_token"], "device_name": "Alice Phone"},
        )
        st_b, res_b = _https_json(
            f"https://127.0.0.1:{info_b['https_port']}/api/v1/pair",
            method="POST",
            body={"pair_token": meta_b["payload"]["pair_token"], "device_name": "Bob Phone"},
        )
        assert st_a == 200 and st_b == 200

        # Cross-laptop unauthorized access MUST fail
        st_cross1, _ = _https_json(
            f"https://127.0.0.1:{info_b['https_port']}/api/v1/status",
            headers={"Authorization": f"Bearer {res_a['auth_token']}", "X-Device-ID": res_a["device_id"]},
        )
        st_cross2, _ = _https_json(
            f"https://127.0.0.1:{info_a['https_port']}/api/v1/status",
            headers={"Authorization": f"Bearer {res_b['auth_token']}", "X-Device-ID": res_b["device_id"]},
        )
        assert st_cross1 == 401 and st_cross2 == 401

        # Same-laptop authenticated diagnostics succeed
        st_diag, diag_res = _https_json(
            f"https://127.0.0.1:{info_a['https_port']}/api/v1/diagnostics",
            headers={"Authorization": f"Bearer {res_a['auth_token']}", "X-Device-ID": res_a["device_id"]},
        )
        assert st_diag == 200 and diag_res["diagnostics"]["server_running"] is True
    finally:
        srv_a.stop()
        srv_b.stop()
        db_a.close()
        db_b.close()


def test_e2ee_relay_signed_registration_lookup_and_revocation(tmp_path: Path) -> None:
    """Verify signed relay auth, anti-hijack, off-LAN code lookup, E2EE RPC & WS, and revocation push."""
    from websockets.asyncio.client import connect as ws_connect

    async def _run() -> None:
        relay = ApexRelayServer(host="127.0.0.1", port=0, require_signed_laptops=True)
        relay_port = await relay.start()
        relay_url = f"ws://127.0.0.1:{relay_port}"

        db, srv = _make_server(
            tmp_path,
            "e2ee_relay",
            https_port=0,
            wss_port=0,
            discovery_port=0,
            relay_url=relay_url,
            allow_localhost_relay_ws=True,
        )
        srv.start()
        try:
            for _ in range(40):
                if srv.relay_client and srv.relay_client.connected:
                    break
                await asyncio.sleep(0.05)
            assert srv.relay_client and srv.relay_client.connected

            # 1. Attacker trying to hijack laptop_id with a different key is rejected
            attacker_key = ec.generate_private_key(ec.SECP256R1())
            async with ws_connect(relay_url, proxy=None) as atk_ws:
                await atk_ws.send(json.dumps({
                    "type": "laptop_register",
                    "laptop_id": srv.auth.laptop_id,
                    "public_key_b64": public_key_to_b64(attacker_key.public_key()),
                    "ts": int(time.time()),
                    "nonce": "abc",
                    "signature": "invalid",
                }))
                err_msg = json.loads(await asyncio.wait_for(atk_ws.recv(), timeout=3.0))
                assert err_msg["type"] == "relay_error"

            # 2. Generate QR -> published short-code hash on relay -> phone resolves via pair_lookup
            meta, _ = srv.generate_qr_pairing(ttl_seconds=60, require_running=True)
            short_code = meta["short_code"]
            await asyncio.sleep(0.1)

            phone_e2ee_key = ec.generate_private_key(ec.SECP256R1())
            code_hash = hashlib.sha256(short_code.upper().encode("utf-8")).hexdigest()

            async with ws_connect(relay_url, proxy=None) as mob_ws:
                await mob_ws.send(json.dumps({
                    "type": "pair_lookup",
                    "request_id": "pl1",
                    "short_code_hash": code_hash,
                }))
                lookup = json.loads(await asyncio.wait_for(mob_ws.recv(), timeout=5.0))
                assert lookup["ok"] is True
                assert lookup["laptop_id"] == srv.auth.laptop_id
                laptop_e2ee_pub = lookup["e2ee_pub"]
                assert laptop_e2ee_pub == srv.e2ee_pub_b64

                # 3. Pair using E2EE-encrypted relay_rpc (relay never sees plaintext short_code or auth_token)
                pair_env = encrypt_e2ee_json(
                    {
                        "method": "POST",
                        "path": "/api/v1/pair",
                        "headers": {},
                        "body": {
                            "short_code": short_code,
                            "device_name": "E2EE Pixel",
                            "device_e2ee_pub": public_key_to_b64(phone_e2ee_key.public_key()),
                        },
                    },
                    private_key=phone_e2ee_key,
                    peer_public_b64=laptop_e2ee_pub,
                    aad=f"{srv.auth.laptop_id}:rpc_e2ee_1",
                )
                await mob_ws.send(json.dumps({
                    "type": "relay_rpc",
                    "request_id": "rpc_e2ee_1",
                    "laptop_id": srv.auth.laptop_id,
                    "e2ee": pair_env,
                }))
                rpc_resp = json.loads(await asyncio.wait_for(mob_ws.recv(), timeout=5.0))
                assert "e2ee" in rpc_resp and "body" not in rpc_resp
                dec_pair = decrypt_e2ee_json(rpc_resp["e2ee"], private_key=phone_e2ee_key, expected_peer_pub_b64=laptop_e2ee_pub)
                assert dec_pair["status"] == 200 and dec_pair["body"]["ok"] is True
                dev_id = dec_pair["body"]["device_id"]
                auth_tok = dec_pair["body"]["auth_token"]

                # 4. Open E2EE mobile_ws_open + E2EE ping/pong
                open_env = encrypt_e2ee_json(
                    {"device_id": dev_id, "auth_token": auth_tok},
                    private_key=phone_e2ee_key,
                    peer_public_b64=laptop_e2ee_pub,
                )
                await mob_ws.send(json.dumps({
                    "type": "mobile_ws_open",
                    "laptop_id": srv.auth.laptop_id,
                    "device_id": dev_id,
                    "e2ee": open_env,
                }))
                conn_raw = json.loads(await asyncio.wait_for(mob_ws.recv(), timeout=5.0))
                assert "e2ee" in conn_raw
                conn_ev = decrypt_e2ee_json(conn_raw["e2ee"], private_key=phone_e2ee_key, expected_peer_pub_b64=laptop_e2ee_pub)
                assert conn_ev["type"] == "connected" and conn_ev["e2ee"] is True

                ping_env = encrypt_e2ee_json({"type": "ping"}, private_key=phone_e2ee_key, peer_public_b64=laptop_e2ee_pub)
                await mob_ws.send(json.dumps({"e2ee": ping_env}))
                pong_raw = json.loads(await asyncio.wait_for(mob_ws.recv(), timeout=5.0))
                pong_ev = decrypt_e2ee_json(pong_raw["e2ee"], private_key=phone_e2ee_key, expected_peer_pub_b64=laptop_e2ee_pub)
                assert pong_ev["type"] == "pong"

                # 5. Revoking device on laptop closes relay mobile WS immediately
                assert srv.revoke_device(dev_id) is True
                closed_ok = False
                try:
                    await asyncio.wait_for(mob_ws.recv(), timeout=3.0)
                except Exception:
                    closed_ok = True
                assert closed_ok is True
        finally:
            srv.stop()
            await relay.stop()
            db.close()

    asyncio.run(_run())


def test_diagnostics_engine_and_mdns_packets() -> None:
    empty_snap = discover_network_snapshot(
        os_override="Linux",
        addrs_override={"virbr0": [_FakeAddr(socket.AF_INET, "192.168.122.1")]},
        stats_override={"virbr0": _FakeStat(isup=True)},
        default_route_ips_override=set(),
        verify_bind=False,
    )
    diag = run_desktop_diagnostics(
        server_running=False,
        https_port=8765,
        wss_port=8766,
        discovery_port=8767,
        relay_url="",
        port_reassignments={"https": {"requested": 8765, "assigned": 8766}},
        snapshot=empty_snap,
    )
    codes = {i["code"] for i in diag["issues"]}
    assert CODE_LAPTOP_SERVICE_UNAVAILABLE in codes
    assert CODE_PORT_CONFLICT in codes
    assert CODE_UNSUPPORTED_NETWORK_CONFIG in codes

    samples = [
        ("Pairing session expired.", CODE_EXPIRED_PAIRING_SESSION),
        ("Invalid pairing token.", CODE_INVALID_PAIRING_TOKEN),
        ("Device pairing has been revoked.", CODE_AUTH_FAILURE),
        ("Connection timed out", CODE_FIREWALL_BLOCKING),
        ("Relay unreachable", CODE_RELAY_UNAVAILABLE),
        ("Do not use localhost", CODE_INCORRECT_NETWORK_ADDRESS),
        ("Camera permission denied", CODE_CAMERA_PERMISSION_DENIED),
    ]
    for msg, expected_code in samples:
        assert classify_error_message(msg).code == expected_code

    # mDNS packet build & parse roundtrip
    pkt = build_mdns_response(
        laptop_id="apex-test123",
        laptop_name="Workstation",
        https_port=8765,
        wss_port=8766,
        spki_sha256="abcdef0123456789",
        ips=["192.168.50.10"],
    )
    assert b"_apex-remote" in pkt and b"apex-test123" in pkt
    # Build minimal mDNS query
    q_hdr = b"\x00\x00\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00"
    q_name = b"\x0c_apex-remote\x04_tcp\x05local\x00\x00\x0c\x00\x01"
    parsed = parse_mdns_queries(q_hdr + q_name)
    assert parsed and "_apex-remote._tcp.local." in parsed[0][0]


def test_udp_v2_discovery_filters_by_laptop_id_and_short_code(tmp_path: Path) -> None:
    db, srv = _make_server(tmp_path, "udp_v2", https_port=0, wss_port=0, discovery_port=0)
    info = srv.start()
    try:
        assert info["discovery_port"] > 0
        meta, _ = srv.generate_qr_pairing(require_running=True)
        code_hash = hashlib.sha256(meta["short_code"].upper().encode("utf-8")).hexdigest()

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(2.0)
        try:
            # Matching short_code_hash responds
            sock.sendto(
                json.dumps({"type": "APEX_DISCOVER_V2", "short_code_hash": code_hash}).encode("utf-8"),
                ("127.0.0.1", info["discovery_port"]),
            )
            data, _ = sock.recvfrom(4096)
            obj = json.loads(data.decode("utf-8"))
            assert obj["laptop_id"] == info["laptop_id"]
            assert obj["spki_sha256"] == info["spki_sha256"]
            assert obj["https_port"] == info["https_port"]

            # Mismatched laptop_id does NOT respond
            sock.settimeout(0.4)
            sock.sendto(
                json.dumps({"type": "APEX_DISCOVER_V2", "laptop_id": "apex-other-user"}).encode("utf-8"),
                ("127.0.0.1", info["discovery_port"]),
            )
            try:
                sock.recvfrom(4096)
                raise AssertionError("Should not reply to another laptop_id query")
            except socket.timeout:
                pass
        finally:
            sock.close()
    finally:
        srv.stop()
        db.close()


def test_network_change_watcher_and_connection_manager_recovery(tmp_path: Path) -> None:
    from remote.network_discovery import NetworkSnapshot

    db, srv = _make_server(tmp_path, "net_watch", https_port=0, wss_port=0, discovery_port=0)
    mgr = ConnectionManager(srv)
    events: list[dict] = []
    srv.on_network_changed = events.append
    try:
        mgr.start()
        prev = NetworkSnapshot(os_family="linux", primary_host="192.168.1.10", reachable_hosts=["192.168.1.10"])
        curr = NetworkSnapshot(os_family="linux", primary_host="10.10.20.30", reachable_hosts=["10.10.20.30"], wifi_ssid="Office5G")
        srv._on_network_changed(prev, curr)
        assert len(events) == 1
        assert srv.spki_sha256 == events[0]["spki_sha256"]
    finally:
        mgr.stop()
        db.close()
