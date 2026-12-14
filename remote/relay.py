"""Encrypted WebSocket relay bridge for off-LAN APEX Android <-> Laptop connectivity.

Supports:
- ECDSA-signed laptop registration (prevents laptop_id impersonation on shared relays)
- End-to-End Encryption (ECDH P-256 + HKDF-SHA256 + AES-256-GCM) over relay RPC & WS tunnels
- Short-lived pairing-code hash publishing for off-LAN manual code pairing
- Persistent bidirectional WebSocket sessions, revocation push, and reconnection
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import threading
import time
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from cryptography.hazmat.primitives.asymmetric import ec

from remote.crypto import (
    compute_spki_sha256,
    decrypt_e2ee_json,
    encrypt_e2ee_json,
    public_key_to_b64,
    sign_message,
)

logger = logging.getLogger("apex.remote.relay")


def validate_relay_url(raw_url: str, *, allow_localhost_ws: bool = False) -> tuple[bool, str]:
    clean = (raw_url or "").strip()
    if not clean:
        return False, ""
    parsed = urlparse(clean)
    if parsed.scheme == "wss" and parsed.netloc:
        return True, clean
    if allow_localhost_ws and parsed.scheme == "ws" and (parsed.hostname in ("127.0.0.1", "localhost", "::1")):
        return True, clean
    return False, "Relay URL must use wss:// with a valid hostname."


def get_relay_status(relay_url: str, connected: bool = False) -> dict[str, Any]:
    valid, clean = validate_relay_url(relay_url, allow_localhost_ws=True)
    if not clean:
        return {
            "configured": False,
            "connected": False,
            "mode": "local_lan_tls",
            "relay_url": "",
            "note": "Local Wi-Fi pinned TLS active. Set APEX_RELAY_URL (wss://...) for off-LAN remote connectivity.",
        }
    if not valid:
        return {
            "configured": False,
            "connected": False,
            "mode": "invalid_relay_config",
            "relay_url": "",
            "note": clean,
        }
    return {
        "configured": True,
        "connected": connected,
        "mode": "wss_relay" if connected else "wss_relay_connecting",
        "relay_url": clean,
        "note": "Encrypted WSS relay active for off-LAN mobile connectivity." if connected else "Connecting to WSS relay...",
    }


class ApexRelayClient:
    """Maintains an outbound encrypted WSS tunnel from the laptop to an APEX relay server."""

    def __init__(
        self,
        *,
        relay_url: str,
        laptop_id: str,
        laptop_name: str,
        auth_verifier: Callable[[str, str], tuple[bool, Any, str]],
        command_dispatcher: Callable[[str, str, str, Callable[[dict[str, Any]], None]], None],
        rpc_handler: Optional[Callable[..., tuple[int, dict[str, Any]]]] = None,
        ws_frame_handler: Optional[Callable[[str, dict[str, Any], Callable[[dict[str, Any]], None]], Any]] = None,
        cert_sha256: str = "",
        spki_sha256: str = "",
        identity_key: Optional[ec.EllipticCurvePrivateKey] = None,
        e2ee_key: Optional[ec.EllipticCurvePrivateKey] = None,
        allow_localhost_ws: bool = False,
    ) -> None:
        valid, clean = validate_relay_url(relay_url, allow_localhost_ws=allow_localhost_ws)
        self.relay_url = clean if valid else ""
        self.laptop_id = laptop_id
        self.laptop_name = laptop_name
        self.cert_sha256 = cert_sha256
        self.spki_sha256 = spki_sha256
        self.identity_key = identity_key
        self.e2ee_key = e2ee_key
        self.e2ee_pub_b64 = public_key_to_b64(e2ee_key.public_key()) if e2ee_key is not None else ""
        self.auth_verifier = auth_verifier
        self.command_dispatcher = command_dispatcher
        self.rpc_handler = rpc_handler
        self.ws_frame_handler = ws_frame_handler
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws: Any = None
        self._sessions: dict[str, dict[str, str]] = {}  # session_id -> {"device_id": ..., "peer_pub": ...}
        self._pending_pair_pub: Optional[dict[str, Any]] = None
        self.connected = False
        self.last_error: str = ""

    def start(self) -> None:
        if not self.relay_url or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ApexRelayBridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.connected = False
        if self._loop and self._ws:
            try:
                asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None

    def reconnect_now(self) -> None:
        """Force an immediate reconnect (e.g., after laptop switches Wi-Fi network)."""
        if not self.relay_url:
            return
        if self._loop and self._ws:
            try:
                asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
            except Exception:
                pass
        elif not (self._thread and self._thread.is_alive()):
            self.start()

    def _send_async(self, payload: dict[str, Any]) -> bool:
        if not self.connected or self._loop is None or self._ws is None:
            return False
        try:
            msg = json.dumps(payload, ensure_ascii=False)
            asyncio.run_coroutine_threadsafe(self._ws.send(msg), self._loop)
            return True
        except Exception:
            return False

    def publish_pairing_session(self, *, short_code: str, ttl_seconds: int, cert_sha256: str = "", spki_sha256: str = "") -> bool:
        norm = (short_code or "").strip().upper()
        if not norm:
            return False
        code_hash = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        frame = {
            "type": "pair_session_publish",
            "short_code_hash": code_hash,
            "ttl_seconds": ttl_seconds,
            "cert_sha256": cert_sha256 or self.cert_sha256,
            "spki_sha256": spki_sha256 or self.spki_sha256,
            "e2ee_pub": self.e2ee_pub_b64,
        }
        self._pending_pair_pub = frame
        return self._send_async(frame)

    def cancel_pairing_session(self, short_code: str = "") -> bool:
        self._pending_pair_pub = None
        code_hash = hashlib.sha256(short_code.strip().upper().encode("utf-8")).hexdigest() if short_code.strip() else ""
        return self._send_async({"type": "pair_session_cancel", "short_code_hash": code_hash})

    def notify_device_revoked(self, device_id: str) -> bool:
        with_sid = [sid for sid, meta in list(self._sessions.items()) if meta.get("device_id") == device_id]
        for sid in with_sid:
            self._sessions.pop(sid, None)
        return self._send_async({"type": "laptop_revoke_device", "device_id": device_id})

    def broadcast_event(self, payload: dict[str, Any]) -> bool:
        """Push an event (such as a health alert) to all mobile sessions connected via the relay."""
        if not self.connected or self._loop is None or self._ws is None:
            return False
        try:
            # If any E2EE sessions are active, send E2EE-wrapped frames individually; otherwise broadcast plaintext
            sent_any = False
            for sid, meta in list(self._sessions.items()):
                peer_pub = meta.get("peer_pub", "")
                if peer_pub and self.e2ee_key is not None:
                    env = encrypt_e2ee_json(
                        payload,
                        private_key=self.e2ee_key,
                        peer_public_b64=peer_pub,
                        aad=f"{self.laptop_id}:{sid}",
                    )
                    asyncio.run_coroutine_threadsafe(
                        self._ws.send(json.dumps({"type": "relay_ws_event", "session_id": sid, "e2ee": env})),
                        self._loop,
                    )
                    sent_any = True
            if not sent_any:
                msg = json.dumps({"type": "relay_ws_event", "payload": payload}, ensure_ascii=False)
                asyncio.run_coroutine_threadsafe(self._ws.send(msg), self._loop)
            return True
        except Exception:
            return False

    def _build_register_frame(self) -> dict[str, Any]:
        frame: dict[str, Any] = {
            "type": "laptop_register",
            "laptop_id": self.laptop_id,
            "laptop_name": self.laptop_name,
            "cert_sha256": self.cert_sha256,
            "spki_sha256": self.spki_sha256,
            "e2ee_pub": self.e2ee_pub_b64,
        }
        if self.identity_key is not None:
            ts_val = int(time.time())
            nonce = secrets.token_hex(12)
            pub_b64 = public_key_to_b64(self.identity_key.public_key())
            msg = f"APEX_RELAY_REG:{self.laptop_id}:{ts_val}:{nonce}"
            frame.update({
                "public_key_b64": pub_b64,
                "spki_sha256": compute_spki_sha256(self.identity_key.public_key()),
                "ts": ts_val,
                "nonce": nonce,
                "signature": sign_message(self.identity_key, msg),
            })
        return frame

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._loop_forever())
        finally:
            loop.close()
            self._loop = None

    async def _loop_forever(self) -> None:
        from websockets.asyncio.client import connect as ws_connect

        backoff = 1.5
        while not self._stop.is_set():
            try:
                parsed_r = urlparse(self.relay_url)
                ws_kwargs: dict[str, Any] = {
                    "ping_interval": 20,
                    "ping_timeout": 20,
                    "max_size": 16 * 1024 * 1024,
                }
                if parsed_r.hostname in ("127.0.0.1", "localhost", "::1"):
                    ws_kwargs["proxy"] = None
                async with ws_connect(self.relay_url, **ws_kwargs) as ws:
                    self._ws = ws
                    self.connected = True
                    self.last_error = ""
                    backoff = 1.5
                    await ws.send(json.dumps(self._build_register_frame()))
                    if self._pending_pair_pub is not None:
                        await ws.send(json.dumps(self._pending_pair_pub))
                    async for raw in ws:
                        if self._stop.is_set():
                            break
                        try:
                            frame = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        await self._handle_relay_frame(ws, frame)
            except Exception as exc:
                self.connected = False
                self._ws = None
                self._sessions.clear()
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.debug("Relay connection paused (%s); retrying in %.1fs", type(exc).__name__, backoff)
                for _ in range(int(backoff * 2)):
                    if self._stop.is_set():
                        break
                    await asyncio.sleep(0.5)
                backoff = min(30.0, backoff * 1.5)

    async def _handle_relay_frame(self, ws: Any, frame: dict[str, Any]) -> None:
        ftype = str(frame.get("type") or "")
        loop = asyncio.get_running_loop()

        if ftype == "relay_rpc":
            req_id = str(frame.get("request_id") or "")
            client_ip = str(frame.get("client_ip") or "relay")
            peer_pub = ""

            if "e2ee" in frame:
                if self.e2ee_key is None:
                    await ws.send(json.dumps({
                        "type": "relay_rpc_response",
                        "request_id": req_id,
                        "status": 500,
                        "body": {"ok": False, "error": "Laptop E2EE key unavailable."},
                    }))
                    return
                try:
                    env = frame["e2ee"]
                    peer_pub = str(env.get("sender_pub") or "")
                    inner = decrypt_e2ee_json(env, private_key=self.e2ee_key)
                except Exception as exc:
                    await ws.send(json.dumps({
                        "type": "relay_rpc_response",
                        "request_id": req_id,
                        "status": 400,
                        "body": {"ok": False, "error": f"E2EE decryption failed: {exc}"},
                    }))
                    return
                method = str(inner.get("method") or "GET").upper()
                path = str(inner.get("path") or "/api/v1/ping")
                headers = inner.get("headers") or {}
                body = inner.get("body") or {}
            else:
                method = str(frame.get("method") or "GET").upper()
                path = str(frame.get("path") or "/api/v1/ping")
                headers = frame.get("headers") or {}
                body = frame.get("body") or {}

            if self.rpc_handler is None:
                await ws.send(json.dumps({
                    "type": "relay_rpc_response",
                    "request_id": req_id,
                    "status": 501,
                    "body": {"ok": False, "error": "RPC handler not configured."},
                }))
                return

            status, resp_body = await asyncio.to_thread(self.rpc_handler, method, path, headers, body, client_ip)
            if peer_pub and self.e2ee_key is not None:
                enc_resp = encrypt_e2ee_json(
                    {"status": status, "body": resp_body},
                    private_key=self.e2ee_key,
                    peer_public_b64=peer_pub,
                    aad=f"{self.laptop_id}:{req_id}",
                )
                await ws.send(json.dumps({
                    "type": "relay_rpc_response",
                    "request_id": req_id,
                    "e2ee": enc_resp,
                }, ensure_ascii=False))
            else:
                await ws.send(json.dumps({
                    "type": "relay_rpc_response",
                    "request_id": req_id,
                    "status": status,
                    "body": resp_body,
                }, ensure_ascii=False))
            return

        if ftype == "relay_ws_open":
            sid = str(frame.get("session_id") or "")
            peer_pub = ""
            if "e2ee" in frame:
                if self.e2ee_key is None:
                    await ws.send(json.dumps({
                        "type": "relay_ws_event",
                        "session_id": sid,
                        "payload": {"type": "auth_error", "error": "Laptop E2EE key unavailable."},
                    }))
                    return
                try:
                    env = frame["e2ee"]
                    peer_pub = str(env.get("sender_pub") or "")
                    inner = decrypt_e2ee_json(env, private_key=self.e2ee_key)
                except Exception as exc:
                    await ws.send(json.dumps({
                        "type": "relay_ws_event",
                        "session_id": sid,
                        "payload": {"type": "auth_error", "error": f"E2EE open failed: {exc}"},
                    }))
                    return
                dev_id = str(inner.get("device_id") or "")
                bearer = str(inner.get("auth_token") or "")
            else:
                dev_id = str(frame.get("device_id") or "")
                bearer = str(frame.get("auth_token") or "")

            ok, device, err = self.auth_verifier(dev_id, bearer)
            if not ok or device is None:
                await ws.send(json.dumps({
                    "type": "relay_ws_event",
                    "session_id": sid,
                    "payload": {"type": "auth_error", "error": err},
                }))
                return
            self._sessions[sid] = {"device_id": device.device_id, "peer_pub": peer_pub}
            connected_payload = {
                "type": "connected",
                "laptop_id": self.laptop_id,
                "laptop_name": self.laptop_name,
                "device_id": device.device_id,
                "session_expires_at": device.session_expires_at,
                "transport": "wss_relay",
                "e2ee": bool(peer_pub),
            }
            if peer_pub and self.e2ee_key is not None:
                env_out = encrypt_e2ee_json(
                    connected_payload,
                    private_key=self.e2ee_key,
                    peer_public_b64=peer_pub,
                    aad=f"{self.laptop_id}:{sid}",
                )
                await ws.send(json.dumps({"type": "relay_ws_event", "session_id": sid, "e2ee": env_out}))
            else:
                await ws.send(json.dumps({"type": "relay_ws_event", "session_id": sid, "payload": connected_payload}))
            return

        if ftype == "relay_ws_close":
            sid = str(frame.get("session_id") or "")
            self._sessions.pop(sid, None)
            return

        if ftype == "relay_ws_frame":
            sid = str(frame.get("session_id") or "")
            s_meta = self._sessions.get(sid)
            if not s_meta:
                await ws.send(json.dumps({
                    "type": "relay_ws_event",
                    "session_id": sid,
                    "payload": {"type": "auth_error", "error": "Relay session is not authenticated."},
                }))
                return
            dev_id = s_meta["device_id"]
            peer_pub = s_meta.get("peer_pub", "")

            if "e2ee" in frame:
                if self.e2ee_key is None:
                    return
                try:
                    payload = decrypt_e2ee_json(
                        frame["e2ee"],
                        private_key=self.e2ee_key,
                        expected_peer_pub_b64=peer_pub or None,
                    )
                except Exception as exc:
                    err_pl = {"type": "error", "error": f"E2EE frame rejected: {exc}"}
                    if peer_pub:
                        env_err = encrypt_e2ee_json(
                            err_pl,
                            private_key=self.e2ee_key,
                            peer_public_b64=peer_pub,
                            aad=f"{self.laptop_id}:{sid}",
                        )
                        await ws.send(json.dumps({"type": "relay_ws_event", "session_id": sid, "e2ee": env_err}))
                    return
            else:
                payload = frame.get("payload") or {}

            def _emit_to_session(ev_payload: dict[str, Any]) -> None:
                if peer_pub and self.e2ee_key is not None:
                    env_ev = encrypt_e2ee_json(
                        ev_payload,
                        private_key=self.e2ee_key,
                        peer_public_b64=peer_pub,
                        aad=f"{self.laptop_id}:{sid}",
                    )
                    msg = json.dumps({"type": "relay_ws_event", "session_id": sid, "e2ee": env_ev}, ensure_ascii=False)
                else:
                    msg = json.dumps({"type": "relay_ws_event", "session_id": sid, "payload": ev_payload}, ensure_ascii=False)
                asyncio.run_coroutine_threadsafe(ws.send(msg), loop)

            if self.ws_frame_handler is not None:
                await self.ws_frame_handler(dev_id, payload, _emit_to_session)
                return

        if ftype == "relayed_command":
            dev_id = str(frame.get("device_id") or "")
            bearer = str(frame.get("auth_token") or "")
            ok, _dev, err = self.auth_verifier(dev_id, bearer)
            cid = str(frame.get("command_id") or "")
            if not ok:
                await ws.send(json.dumps({
                    "type": "relayed_response",
                    "device_id": dev_id,
                    "command_id": cid,
                    "ok": False,
                    "error": err,
                }))
                return

            def _emit(payload: dict[str, Any]) -> None:
                out = {"type": "relayed_event", "device_id": dev_id, **payload}
                asyncio.run_coroutine_threadsafe(ws.send(json.dumps(out)), loop)

            self.command_dispatcher(dev_id, cid, str(frame.get("text") or ""), _emit)
