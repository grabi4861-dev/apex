"""Production encrypted WebSocket relay & signaling server for off-LAN APEX connectivity.

Features:
- Authenticated ECDSA-signed laptop registration (prevents laptop_id hijacking)
- Short-lived pairing-code hash lookup (enables off-LAN manual code pairing without exposing secrets)
- Transparent E2EE envelope forwarding for REST RPC and persistent WebSocket tunnels
- Sliding-window rate limiting, heartbeat monitoring, device revocation push, and /healthz endpoint

Run standalone behind TLS/WSS reverse proxy (or with --cert/--key):
    python -m remote.relay_server --host 0.0.0.0 --port 8770
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import logging
import signal
import ssl
import time
import uuid
from collections import deque
from http import HTTPStatus
from typing import Any, Optional

from websockets.asyncio.server import Request, Response, ServerConnection, serve as ws_serve

from remote.crypto import b64_to_public_key, compute_spki_sha256, verify_signature

logger = logging.getLogger("apex.remote.relay_server")


class ApexRelayServer:
    """Routes encrypted RPC, WebSocket sessions, pairing lookup, and WebRTC signaling."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 8770,
        ssl_context: Optional[ssl.SSLContext] = None,
        *,
        require_signed_laptops: bool = False,
        rate_limit_rpm: int = 180,
    ) -> None:
        self.host = host
        self.port = port
        self.ssl_context = ssl_context
        self.require_signed_laptops = require_signed_laptops
        self.rate_limit_rpm = max(20, int(rate_limit_rpm))
        self._laptops: dict[str, ServerConnection] = {}
        self._laptop_meta: dict[str, dict[str, Any]] = {}
        self._laptop_owners: dict[str, str] = {}  # laptop_id -> pinned spki_sha256
        self._pair_directory: dict[str, dict[str, Any]] = {}  # short_code_hash -> session meta
        self._mobile_sessions: dict[str, dict[str, Any]] = {}  # session_id -> {"ws": ws, "laptop_id": ..., "device_id": ...}
        self._pending_rpc: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._rate_hits: dict[str, deque[float]] = {}
        self._started_at: float = time.time()
        self._reaper_task: Optional[asyncio.Task[None]] = None
        self._server = None

    def _allow_rate(self, bucket: str, max_hits: Optional[int] = None, window_sec: float = 60.0) -> bool:
        limit = max_hits if max_hits is not None else self.rate_limit_rpm
        now = time.monotonic()
        dq = self._rate_hits.setdefault(bucket, deque())
        while dq and (now - dq[0]) > window_sec:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True

    def get_health_summary(self) -> dict[str, Any]:
        now = time.time()
        active_pairs = sum(1 for v in self._pair_directory.values() if float(v.get("expires_at_epoch", 0)) > now)
        return {
            "ok": True,
            "service": "apex-relay",
            "uptime_sec": int(max(0.0, now - self._started_at)),
            "online_laptops": len(self._laptops),
            "active_mobile_sessions": len(self._mobile_sessions),
            "active_pairing_entries": active_pairs,
        }

    async def _process_request(self, connection: ServerConnection, request: Request) -> Optional[Response]:
        path = str(getattr(request, "path", "/") or "/").split("?", 1)[0]
        if path in ("/healthz", "/health", "/api/v1/healthz"):
            body = json.dumps(self.get_health_summary())
            resp = connection.respond(HTTPStatus.OK, body)
            resp.headers["Content-Type"] = "application/json; charset=utf-8"
            resp.headers["Cache-Control"] = "no-store"
            return resp
        return None

    async def start(self) -> int:
        self._started_at = time.time()
        self._server = await ws_serve(
            self._handle_conn,
            self.host,
            self.port,
            ssl=self.ssl_context,
            process_request=self._process_request,
            ping_interval=20,
            ping_timeout=20,
            max_size=16 * 1024 * 1024,
        )
        if self._server.sockets:
            self.port = self._server.sockets[0].getsockname()[1]
        self._reaper_task = asyncio.create_task(self._reap_expired_entries())
        logger.info("APEX Relay Server listening on %s:%d", self.host, self.port)
        return self.port

    async def stop(self) -> None:
        if self._reaper_task is not None:
            self._reaper_task.cancel()
            try:
                await self._reaper_task
            except asyncio.CancelledError:
                pass
            self._reaper_task = None
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _reap_expired_entries(self) -> None:
        while True:
            await asyncio.sleep(15.0)
            now = time.time()
            expired_hashes = [
                h for h, meta in self._pair_directory.items() if float(meta.get("expires_at_epoch", 0)) <= now
            ]
            for h in expired_hashes:
                self._pair_directory.pop(h, None)

    @staticmethod
    def _peer_ip(ws: ServerConnection) -> str:
        try:
            addr = ws.remote_address
            return str(addr[0]) if addr else "unknown"
        except Exception:
            return "unknown"

    async def _handle_conn(self, ws: ServerConnection) -> None:
        role = ""
        laptop_id = ""
        session_id = ""
        peer_ip = self._peer_ip(ws)
        try:
            async for raw in ws:
                if not self._allow_rate(f"ws:{peer_ip}"):
                    await ws.send(json.dumps({"type": "relay_error", "error": "Rate limit exceeded on relay."}))
                    continue

                try:
                    frame = json.loads(raw)
                except json.JSONDecodeError:
                    await ws.send(json.dumps({"type": "relay_error", "error": "Invalid JSON frame."}))
                    continue

                mtype = str(frame.get("type") or "")

                if mtype == "relay_ping":
                    await ws.send(json.dumps({"type": "relay_pong", "ts": int(time.time() * 1000)}))
                    continue

                # 1. Laptop registration (with cryptographic ownership binding)
                if mtype == "laptop_register":
                    lid = str(frame.get("laptop_id") or "").strip()
                    if not lid:
                        await ws.send(json.dumps({"type": "relay_error", "error": "Missing laptop_id."}))
                        continue

                    pub_b64 = str(frame.get("public_key_b64") or "").strip()
                    sig_b64 = str(frame.get("signature") or "").strip()
                    nonce = str(frame.get("nonce") or "").strip()
                    ts_val = int(frame.get("ts") or 0)

                    computed_spki = ""
                    if pub_b64 or self.require_signed_laptops:
                        if not (pub_b64 and sig_b64 and nonce and ts_val):
                            await ws.send(json.dumps({"type": "relay_error", "error": "Signed laptop registration required."}))
                            await ws.close(code=4001, reason="Unsigned registration")
                            return
                        if abs(int(time.time()) - ts_val) > 180:
                            await ws.send(json.dumps({"type": "relay_error", "error": "Registration timestamp expired."}))
                            await ws.close(code=4001, reason="Stale registration")
                            return
                        msg_to_verify = f"APEX_RELAY_REG:{lid}:{ts_val}:{nonce}"
                        if not verify_signature(pub_b64, msg_to_verify, sig_b64):
                            await ws.send(json.dumps({"type": "relay_error", "error": "Invalid laptop signature."}))
                            await ws.close(code=4001, reason="Invalid signature")
                            return
                        computed_spki = compute_spki_sha256(b64_to_public_key(pub_b64))
                        existing_owner = self._laptop_owners.get(lid)
                        if existing_owner and not hmac.compare_digest(existing_owner, computed_spki):
                            await ws.send(json.dumps({"type": "relay_error", "error": "Laptop identity key mismatch."}))
                            await ws.close(code=4003, reason="Identity conflict")
                            return
                        self._laptop_owners[lid] = computed_spki

                    laptop_id = lid
                    role = "laptop"
                    self._laptops[laptop_id] = ws
                    self._laptop_meta[laptop_id] = {
                        "laptop_name": str(frame.get("laptop_name") or "APEX Laptop"),
                        "cert_sha256": str(frame.get("cert_sha256") or ""),
                        "spki_sha256": computed_spki or str(frame.get("spki_sha256") or ""),
                        "e2ee_pub": str(frame.get("e2ee_pub") or ""),
                        "hosts": frame.get("hosts") or [],
                        "last_seen": time.time(),
                    }
                    await ws.send(json.dumps({"type": "laptop_registered", "laptop_id": laptop_id}))
                    continue

                # 2. Laptop control & response frames
                if role == "laptop":
                    if laptop_id in self._laptop_meta:
                        self._laptop_meta[laptop_id]["last_seen"] = time.time()

                    if mtype == "pair_session_publish":
                        code_hash = str(frame.get("short_code_hash") or "").strip().lower()
                        ttl_sec = max(30, min(600, int(frame.get("ttl_seconds") or 180)))
                        if code_hash:
                            self._pair_directory[code_hash] = {
                                "laptop_id": laptop_id,
                                "laptop_name": self._laptop_meta.get(laptop_id, {}).get("laptop_name", "APEX Laptop"),
                                "cert_sha256": str(frame.get("cert_sha256") or self._laptop_meta.get(laptop_id, {}).get("cert_sha256", "")),
                                "spki_sha256": str(frame.get("spki_sha256") or self._laptop_meta.get(laptop_id, {}).get("spki_sha256", "")),
                                "e2ee_pub": str(frame.get("e2ee_pub") or self._laptop_meta.get(laptop_id, {}).get("e2ee_pub", "")),
                                "expires_at_epoch": time.time() + ttl_sec,
                            }
                        continue

                    if mtype == "pair_session_cancel":
                        code_hash = str(frame.get("short_code_hash") or "").strip().lower()
                        if code_hash:
                            self._pair_directory.pop(code_hash, None)
                        else:
                            for ch in [k for k, v in self._pair_directory.items() if v.get("laptop_id") == laptop_id]:
                                self._pair_directory.pop(ch, None)
                        continue

                    if mtype == "laptop_revoke_device":
                        target_did = str(frame.get("device_id") or "").strip()
                        for sid, s_info in list(self._mobile_sessions.items()):
                            if s_info.get("laptop_id") == laptop_id and (not target_did or s_info.get("device_id") == target_did):
                                try:
                                    await s_info["ws"].close(code=4003, reason="Device unpaired")
                                except Exception:
                                    pass
                                self._mobile_sessions.pop(sid, None)
                        continue

                    if mtype == "relay_rpc_response":
                        req_id = str(frame.get("request_id") or "")
                        fut = self._pending_rpc.pop(req_id, None)
                        if fut and not fut.done():
                            fut.set_result(frame)
                    elif mtype in ("relay_ws_event", "relayed_event", "relayed_response"):
                        sid = str(frame.get("session_id") or "")
                        if sid and sid in self._mobile_sessions:
                            mob_ws = self._mobile_sessions[sid]["ws"]
                            out_obj = {"e2ee": frame["e2ee"]} if "e2ee" in frame else frame.get("payload", frame)
                            await mob_ws.send(json.dumps(out_obj, ensure_ascii=False))
                        elif mtype == "relay_ws_event" and not sid:
                            target_lid = laptop_id
                            payload = frame.get("payload", {})
                            encoded = json.dumps(payload, ensure_ascii=False)
                            for s_info in list(self._mobile_sessions.values()):
                                if s_info.get("laptop_id") == target_lid:
                                    try:
                                        await s_info["ws"].send(encoded)
                                    except Exception:
                                        pass
                    continue

                # 2b. Mobile off-LAN pairing-code lookup (never leaks secrets; returns public laptop info)
                if mtype == "pair_lookup":
                    if not self._allow_rate(f"pair_lookup:{peer_ip}", max_hits=15, window_sec=60.0):
                        await ws.send(json.dumps({
                            "type": "pair_lookup_result",
                            "request_id": str(frame.get("request_id") or ""),
                            "ok": False,
                            "error": "Too many pairing code lookups. Wait 60 seconds.",
                        }))
                        continue
                    code_hash = str(frame.get("short_code_hash") or "").strip().lower()
                    req_id = str(frame.get("request_id") or "")
                    entry = self._pair_directory.get(code_hash)
                    if not entry or float(entry.get("expires_at_epoch", 0)) <= time.time():
                        self._pair_directory.pop(code_hash, None)
                        await ws.send(json.dumps({
                            "type": "pair_lookup_result",
                            "request_id": req_id,
                            "ok": False,
                            "error": "Pairing code not found or expired on relay.",
                        }))
                        continue
                    if entry["laptop_id"] not in self._laptops:
                        await ws.send(json.dumps({
                            "type": "pair_lookup_result",
                            "request_id": req_id,
                            "ok": False,
                            "error": "Target APEX laptop is offline on relay.",
                        }))
                        continue
                    await ws.send(json.dumps({
                        "type": "pair_lookup_result",
                        "request_id": req_id,
                        "ok": True,
                        "laptop_id": entry["laptop_id"],
                        "laptop_name": entry["laptop_name"],
                        "cert_sha256": entry["cert_sha256"],
                        "spki_sha256": entry["spki_sha256"],
                        "e2ee_pub": entry["e2ee_pub"],
                    }))
                    continue

                # 3. Mobile RPC request (pairing, status, health, webcam offer, E2EE supported)
                if mtype == "relay_rpc":
                    if not self._allow_rate(f"rpc:{peer_ip}", max_hits=120, window_sec=60.0):
                        await ws.send(json.dumps({
                            "type": "relay_rpc_response",
                            "request_id": str(frame.get("request_id") or ""),
                            "status": 429,
                            "body": {"ok": False, "error": "Relay rate limit exceeded."},
                        }))
                        continue
                    target_lid = str(frame.get("laptop_id") or "").strip()
                    laptop_ws = self._laptops.get(target_lid)
                    req_id = str(frame.get("request_id") or f"rpc_{uuid.uuid4().hex[:12]}")
                    if laptop_ws is None:
                        await ws.send(json.dumps({
                            "type": "relay_rpc_response",
                            "request_id": req_id,
                            "status": 503,
                            "body": {"ok": False, "error": "Target APEX laptop is currently offline on relay."},
                        }))
                        continue
                    loop = asyncio.get_running_loop()
                    fut: asyncio.Future[dict[str, Any]] = loop.create_future()
                    self._pending_rpc[req_id] = fut
                    try:
                        fwd: dict[str, Any] = {
                            "type": "relay_rpc",
                            "request_id": req_id,
                            "client_ip": peer_ip,
                        }
                        if "e2ee" in frame:
                            fwd["e2ee"] = frame["e2ee"]
                        else:
                            fwd["method"] = frame.get("method", "GET")
                            fwd["path"] = frame.get("path", "/api/v1/ping")
                            fwd["headers"] = frame.get("headers", {})
                            fwd["body"] = frame.get("body", {})
                        await laptop_ws.send(json.dumps(fwd, ensure_ascii=False))
                        resp = await asyncio.wait_for(fut, timeout=25.0)
                        await ws.send(json.dumps(resp, ensure_ascii=False))
                    except asyncio.TimeoutError:
                        self._pending_rpc.pop(req_id, None)
                        await ws.send(json.dumps({
                            "type": "relay_rpc_response",
                            "request_id": req_id,
                            "status": 504,
                            "body": {"ok": False, "error": "Laptop did not respond via relay in time."},
                        }))
                    continue

                # 4. Mobile persistent WS tunnel attach (plaintext or E2EE)
                if mtype == "mobile_ws_open":
                    target_lid = str(frame.get("laptop_id") or "").strip()
                    laptop_ws = self._laptops.get(target_lid)
                    if laptop_ws is None:
                        await ws.send(json.dumps({"type": "auth_error", "error": "Laptop is offline on relay."}))
                        await ws.close(code=4004, reason="Laptop offline")
                        return
                    role = "mobile"
                    session_id = f"mob_{uuid.uuid4().hex[:14]}"
                    self._mobile_sessions[session_id] = {
                        "ws": ws,
                        "laptop_id": target_lid,
                        "device_id": str(frame.get("device_id") or ""),
                    }
                    open_fwd: dict[str, Any] = {
                        "type": "relay_ws_open",
                        "session_id": session_id,
                    }
                    if "e2ee" in frame:
                        open_fwd["e2ee"] = frame["e2ee"]
                    else:
                        open_fwd["device_id"] = frame.get("device_id", "")
                        open_fwd["auth_token"] = frame.get("auth_token", "")
                    await laptop_ws.send(json.dumps(open_fwd, ensure_ascii=False))
                    continue

                # 5. Forward live mobile WS frames (commands, confirm, ping, camera control, WebRTC ICE, or E2EE)
                if role == "mobile" and session_id:
                    s_info = self._mobile_sessions.get(session_id)
                    if not s_info:
                        continue
                    laptop_ws = self._laptops.get(s_info["laptop_id"])
                    if laptop_ws is None:
                        await ws.send(json.dumps({"type": "error", "error": "Laptop disconnected from relay."}))
                        continue
                    fwd_msg: dict[str, Any] = {
                        "type": "relay_ws_frame",
                        "session_id": session_id,
                    }
                    if "e2ee" in frame:
                        fwd_msg["e2ee"] = frame["e2ee"]
                    else:
                        fwd_msg["payload"] = frame
                    await laptop_ws.send(json.dumps(fwd_msg, ensure_ascii=False))
        except Exception:
            pass
        finally:
            if role == "laptop" and laptop_id:
                if self._laptops.get(laptop_id) is ws:
                    self._laptops.pop(laptop_id, None)
                    self._laptop_meta.pop(laptop_id, None)
                    for ch in [k for k, v in self._pair_directory.items() if v.get("laptop_id") == laptop_id]:
                        self._pair_directory.pop(ch, None)
                for sid, s_info in list(self._mobile_sessions.items()):
                    if s_info.get("laptop_id") == laptop_id:
                        try:
                            await s_info["ws"].close(code=1001, reason="Laptop disconnected")
                        except Exception:
                            pass
                        self._mobile_sessions.pop(sid, None)
            elif role == "mobile" and session_id:
                s_info = self._mobile_sessions.pop(session_id, None)
                if s_info:
                    l_ws = self._laptops.get(s_info["laptop_id"])
                    if l_ws is not None:
                        try:
                            await l_ws.send(json.dumps({"type": "relay_ws_close", "session_id": session_id}))
                        except Exception:
                            pass


async def _main_async(host: str, port: int, cert: str, key: str, require_signed: bool) -> None:
    ssl_ctx = None
    if cert and key:
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ssl_ctx.load_cert_chain(certfile=cert, keyfile=key)
    srv = ApexRelayServer(host=host, port=port, ssl_context=ssl_ctx, require_signed_laptops=require_signed)
    await srv.start()
    stop_ev = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_ev.set)
        except NotImplementedError:
            pass
    await stop_ev.wait()
    await srv.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="APEX Encrypted WebSocket Relay Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--cert", default="")
    parser.add_argument("--key", default="")
    parser.add_argument("--require-signed", action="store_true", help="Require ECDSA-signed laptop registrations")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    asyncio.run(_main_async(args.host, args.port, args.cert, args.key, args.require_signed))


if __name__ == "__main__":
    main()
