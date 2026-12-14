"""End-to-end acceptance tests for repaired QR pairing, WSS Relay, and Live Laptop Camera streaming."""

from __future__ import annotations

import asyncio
import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.config import ApexSettings
from core.ai_provider import AIProvider, ProviderMessage, ProviderResponse, ToolDefinition
from core.conversation import ConversationService
from desktop.camera_stream import discover_capture_cameras
from memory.database import DatabaseManager
from remote.relay_server import ApexRelayServer
from remote.server import ApexRemoteServer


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


def test_async_qr_pairing_approval_decline_replay_expiry_and_revoke(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "pair.db", timezone_name="Asia/Kolkata")
    db.initialize()
    svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
    from system.health_monitor import LaptopHealthMonitorService

    hm = LaptopHealthMonitorService(db=db, timezone_name="Asia/Kolkata")
    server = ApexRemoteServer(
        service=svc,
        health_monitor=hm,
        https_port=0,
        wss_port=0,
        tls_dir=tmp_path / "tls",
    )
    pending_seen: list[dict] = []
    server.auth.set_on_pending_callback(pending_seen.append)
    info = server.start()
    base = f"https://127.0.0.1:{info['https_port']}"

    try:
        # 1. Invalid token fails cleanly
        st, bad = _https_json(
            f"{base}/api/v1/pair",
            method="POST",
            body={"pair_token": "wrong", "async_approval": True},
        )
        assert st == 401 and bad["ok"] is False

        # 2. Valid QR -> pending approval -> approve on laptop -> poll receives auth_token
        meta, png = server.generate_qr_pairing(ttl_seconds=60)
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        payload = meta["payload"]
        assert payload["v"] == 2
        assert isinstance(payload["hosts"], list) and len(payload["hosts"]) >= 1

        st, req_res = _https_json(
            f"{base}/api/v1/pair",
            method="POST",
            body={
                "pair_token": payload["pair_token"],
                "device_name": "Pixel 9 Pro",
                "device_model": "Pixel 9 Pro",
                "async_approval": True,
            },
        )
        assert st == 200 and req_res["status"] == "pending_approval"
        req_id = req_res["request_id"]
        poll_sec = req_res["poll_secret"]
        assert len(pending_seen) == 1

        # Reused QR token immediately fails (replay protection)
        st_rep, rep = _https_json(
            f"{base}/api/v1/pair",
            method="POST",
            body={"pair_token": payload["pair_token"], "async_approval": True},
        )
        assert st_rep == 401 and rep["ok"] is False

        # Poll before decision -> pending
        st_p1, p1 = _https_json(f"{base}/api/v1/pair/status?request_id={req_id}&poll_secret={poll_sec}")
        assert st_p1 == 200 and p1["status"] == "pending_approval"

        # Approve on laptop
        app_res = server.auth.approve_pending_request(req_id)
        assert app_res["ok"] is True

        st_p2, p2 = _https_json(f"{base}/api/v1/pair/status?request_id={req_id}&poll_secret={poll_sec}")
        assert st_p2 == 200 and p2["status"] == "approved"
        dev_id = p2["device_id"]
        token = p2["auth_token"]

        # Authenticated status works
        st_ok, status_body = _https_json(
            f"{base}/api/v1/status",
            headers={"Authorization": f"Bearer {token}", "X-Device-ID": dev_id},
        )
        assert st_ok == 200 and status_body["ok"] is True

        # Revocation invalidates token immediately
        assert server.revoke_device(dev_id) is True
        st_rev, _ = _https_json(
            f"{base}/api/v1/status",
            headers={"Authorization": f"Bearer {token}", "X-Device-ID": dev_id},
        )
        assert st_rev == 401

        # 3. Declined request
        meta2, _ = server.generate_qr_pairing(ttl_seconds=60)
        st2, req2 = _https_json(
            f"{base}/api/v1/pair",
            method="POST",
            body={
                "short_code": meta2["short_code"],
                "device_name": "Unknown Phone",
                "async_approval": True,
            },
        )
        assert st2 == 200
        server.auth.decline_pending_request(req2["request_id"])
        _, dec_poll = _https_json(
            f"{base}/api/v1/pair/status?request_id={req2['request_id']}&poll_secret={req2['poll_secret']}"
        )
        assert dec_poll["status"] == "declined" and dec_poll["ok"] is False

        # 4. Expired session
        meta3, _ = server.generate_qr_pairing(ttl_seconds=30)
        server.auth._active_pair.expires_at_mono = time.monotonic() - 1.0  # type: ignore[union-attr]
        st_exp, exp_res = _https_json(
            f"{base}/api/v1/pair",
            method="POST",
            body={"pair_token": meta3["payload"]["pair_token"], "async_approval": True},
        )
        assert st_exp == 401 and "expired" in exp_res["error"].lower()
    finally:
        server.stop()
        db.close()


def test_off_lan_wss_relay_end_to_end(tmp_path: Path) -> None:
    """Verify full cross-network pairing, REST RPC, and WebSocket command execution over ApexRelayServer."""
    from websockets.asyncio.client import connect as ws_connect

    async def _run() -> None:
        relay = ApexRelayServer(host="127.0.0.1", port=0)
        relay_port = await relay.start()
        relay_url = f"ws://127.0.0.1:{relay_port}"

        db = DatabaseManager(tmp_path / "relay.db", timezone_name="Asia/Kolkata")
        db.initialize()
        svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
        from system.health_monitor import LaptopHealthMonitorService

        hm = LaptopHealthMonitorService(db=db, timezone_name="Asia/Kolkata")
        server = ApexRemoteServer(
            service=svc,
            health_monitor=hm,
            https_port=0,
            wss_port=0,
            tls_dir=tmp_path / "tls",
            relay_url=relay_url,
            allow_localhost_relay_ws=True,
        )
        server.start()
        try:
            # Wait for laptop relay client to connect
            for _ in range(30):
                if server.relay_client and server.relay_client.connected:
                    break
                await asyncio.sleep(0.1)
            assert server.relay_client and server.relay_client.connected

            meta, _ = server.generate_qr_pairing(ttl_seconds=60)
            pair_tok = meta["payload"]["pair_token"]
            laptop_id = meta["payload"]["laptop_id"]

            async with ws_connect(relay_url, proxy=None) as mob_ws:
                # 1. Pair over relay RPC
                await mob_ws.send(json.dumps({
                    "type": "relay_rpc",
                    "request_id": "r1",
                    "laptop_id": laptop_id,
                    "method": "POST",
                    "path": "/api/v1/pair",
                    "body": {"pair_token": pair_tok, "device_name": "Relay Pixel"},
                }))
                rpc1 = json.loads(await asyncio.wait_for(mob_ws.recv(), timeout=5.0))
                assert rpc1["status"] == 200 and rpc1["body"]["ok"] is True
                dev_id = rpc1["body"]["device_id"]
                tok = rpc1["body"]["auth_token"]

                # 2. Fetch status over relay RPC
                await mob_ws.send(json.dumps({
                    "type": "relay_rpc",
                    "request_id": "r2",
                    "laptop_id": laptop_id,
                    "method": "GET",
                    "path": "/api/v1/status",
                    "headers": {"Authorization": f"Bearer {tok}", "X-Device-ID": dev_id},
                }))
                rpc2 = json.loads(await asyncio.wait_for(mob_ws.recv(), timeout=5.0))
                assert rpc2["status"] == 200 and rpc2["body"]["laptop_id"] == laptop_id

                # 3. Open persistent mobile WS tunnel over relay and run a command
                await mob_ws.send(json.dumps({
                    "type": "mobile_ws_open",
                    "laptop_id": laptop_id,
                    "device_id": dev_id,
                    "auth_token": tok,
                }))
                conn_ev = json.loads(await asyncio.wait_for(mob_ws.recv(), timeout=5.0))
                assert conn_ev["type"] == "connected" and conn_ev["transport"] == "wss_relay"

                await mob_ws.send(json.dumps({"type": "ping"}))
                pong = json.loads(await asyncio.wait_for(mob_ws.recv(), timeout=5.0))
                assert pong["type"] == "pong"
        finally:
            server.stop()
            await relay.stop()
            db.close()

    asyncio.run(_run())


def test_live_camera_authorization_stream_and_webrtc(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "cam.db", timezone_name="Asia/Kolkata")
    db.initialize()
    svc = ConversationService(settings=ApexSettings(GEMINI_API_KEY=None), db=db, provider=_StubProvider())
    from system.health_monitor import LaptopHealthMonitorService

    hm = LaptopHealthMonitorService(db=db, timezone_name="Asia/Kolkata")
    server = ApexRemoteServer(
        service=svc,
        health_monitor=hm,
        https_port=0,
        wss_port=0,
        tls_dir=tmp_path / "tls",
    )
    indicators: list[tuple[bool, str]] = []
    server.camera_stream.on_indicator_changed = lambda active, msg: indicators.append((active, msg))
    server.start()

    try:
        cams = discover_capture_cameras()
        # 1. Authorization denial must block camera start
        server.camera_stream.set_authorize_callback(lambda _req: False)
        denied = server.camera_stream.start_wss_stream(
            device_id="dev_cam_1",
            device_name="Test Phone",
            emit_frame=lambda _f: True,
        )
        assert denied["ok"] is False

        if not cams:
            return

        # 2. Approved live stream captures real frames from hardware camera and releases cleanly
        server.camera_stream.set_authorize_callback(lambda _req: True)
        frames: list[dict] = []
        frame_ev = threading.Event()

        def _on_frame(payload: dict) -> bool:
            if payload.get("type") == "camera_frame":
                frames.append(payload)
                if len(frames) >= 2:
                    frame_ev.set()
            return True

        started = server.camera_stream.start_wss_stream(
            device_id="dev_cam_1",
            device_name="Test Phone",
            emit_frame=_on_frame,
            quality="low",
        )
        assert started["ok"] is True
        assert frame_ev.wait(timeout=6.0), "Expected real live frames from /dev/video0"
        assert len(frames) >= 2
        assert frames[0]["width"] > 0 and len(frames[0]["image_base64"]) > 100
        assert any(active for active, _ in indicators)

        stop_res = server.camera_stream.stop_stream(device_id="dev_cam_1")
        assert stop_res["stopped"] is True
        assert indicators[-1][0] is False

        # 3. Verify real aiortc WebRTC SDP offer/answer negotiation with live camera track
        async def _check_webrtc() -> None:
            from aiortc import RTCPeerConnection

            pc_client = RTCPeerConnection()
            pc_client.addTransceiver("video", direction="recvonly")
            offer = await pc_client.createOffer()
            await pc_client.setLocalDescription(offer)

            ans = await server.camera_stream.handle_webrtc_offer(
                device_id="dev_cam_1",
                device_name="Test Phone",
                sdp=pc_client.localDescription.sdp,
                sdp_type=pc_client.localDescription.type,
                quality="low",
            )
            assert ans["ok"] is True
            assert ans["type"] == "answer"
            assert "m=video" in ans["sdp"]
            assert len(ans["ice_servers"]) >= 1
            await pc_client.close()
            server.camera_stream.stop_stream(device_id="dev_cam_1", reason="WebRTC test done")

        asyncio.run(_check_webrtc())
    finally:
        server.stop()
        db.close()
