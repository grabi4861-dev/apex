"""HTTPS + WSS TLS remote server, LAN discovery beacon, live camera streaming, and relay dispatcher."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import socket
import ssl
import threading
import time
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

from websockets.asyncio.server import ServerConnection, serve as ws_serve

from core.conversation import ConversationService
from core.tool_router import LEVEL_CONFIRMATION, LEVEL_NORMAL, LEVEL_PROTECTED
from desktop.camera_stream import LiveCameraStreamManager, discover_capture_cameras
from desktop.webcam import WebcamSnapshotManager, list_cameras
from notifications.desktop_notify import DesktopNotificationDispatcher
from remote.auth import RemoteAuthManager, render_qr_png_bytes
from remote.command_guard import RemoteCommandExecutor
from remote.crypto import load_or_create_ec_keypair
from remote.diagnostics import (
    inspect_port_occupant,
    is_port_bindable,
    run_desktop_diagnostics,
)
from remote.fcm import dispatch_fcm_alert, get_fcm_status, register_device_fcm_token
from remote.macros import QuickMacroManager
from remote.mdns import ApexMdnsAdvertiser
from remote.network_discovery import (
    NetworkChangeWatcher,
    NetworkSnapshot,
    discover_network_snapshot,
)
from remote.relay import ApexRelayClient, get_relay_status
from remote.scanner import save_scanned_document
from remote.terminal_bridge import RemoteTerminalBridge
from remote.tls import (
    build_server_ssl_context,
    detect_all_lan_ips,
    detect_lan_ip,
    ensure_tls_identity,
    ensure_tls_identity_bundle,
)
from system.health_monitor import HealthAlert, LaptopHealthMonitorService, collect_full_health_report
from system.wol import get_wol_capabilities

logger = logging.getLogger("apex.remote.server")

DISCOVERY_UDP_PORT = 8767


class _ApexThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that wraps each accepted TCP socket in TLS safely so probes cannot stall accept()."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], RequestHandlerClass: Any, ssl_ctx: ssl.SSLContext) -> None:
        self._apex_ssl_ctx = ssl_ctx
        super().__init__(server_address, RequestHandlerClass)

    def get_request(self) -> tuple[Any, Any]:
        conn, addr = self.socket.accept()
        conn.settimeout(10.0)
        try:
            tls_conn = self._apex_ssl_ctx.wrap_socket(conn, server_side=True)
            tls_conn.settimeout(None)
            return tls_conn, addr
        except Exception:
            try:
                conn.close()
            except OSError:
                pass
            raise

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Suppress noisy tracebacks on client TLS probe disconnects
        return


class ApexRemoteServer:
    """Manages HTTPS REST API + WSS live remote socket + LAN UDP discovery + Relay + Live Camera."""

    def __init__(
        self,
        service: ConversationService,
        health_monitor: LaptopHealthMonitorService,
        *,
        https_port: int = 8765,
        wss_port: int = 8766,
        bind_host: str = "0.0.0.0",
        tls_dir: Any = None,
        session_days: int = 30,
        relay_url: str = "",
        allow_localhost_relay_ws: bool = False,
        discovery_port: int = DISCOVERY_UDP_PORT,
        auto_port_fallback: bool = True,
        enable_mdns: bool = True,
        enable_network_watcher: bool = True,
    ) -> None:
        self.service = service
        self.health_monitor = health_monitor
        self.requested_https_port = https_port
        self.requested_wss_port = wss_port
        self.https_port = https_port
        self.wss_port = wss_port
        self.discovery_port = discovery_port
        self.bind_host = bind_host
        self.tls_dir = tls_dir
        self.auto_port_fallback = auto_port_fallback
        self.enable_mdns = enable_mdns
        self.enable_network_watcher = enable_network_watcher
        self.relay_url = (relay_url or "").strip()
        self.allow_localhost_relay_ws = allow_localhost_relay_ws
        self.desktop_notify = DesktopNotificationDispatcher(timezone_name=service.settings.timezone)
        self.auth = RemoteAuthManager(service.db, timezone_name=service.settings.timezone, session_days=session_days)
        self.executor = RemoteCommandExecutor(service, service.db)
        self.executor.on_command_finished = self._on_remote_command_finished
        self.macros = QuickMacroManager(service.db)
        self.terminal_bridge = RemoteTerminalBridge(service.db)
        self.webcam = getattr(service, "webcam", WebcamSnapshotManager())
        self.camera_stream = LiveCameraStreamManager()
        self.auth.set_on_expired_callback(self._on_pairing_expired)

        self._identity_bundle = ensure_tls_identity_bundle(tls_dir=tls_dir)
        self.cert_path = self._identity_bundle.cert_path
        self.key_path = self._identity_bundle.key_path
        self.cert_sha256 = self._identity_bundle.cert_sha256
        self.spki_sha256 = self._identity_bundle.spki_sha256
        self.e2ee_pub_b64 = self._identity_bundle.e2ee_public_key_b64
        self._identity_key = load_or_create_ec_keypair(self.key_path)
        self._e2ee_key = load_or_create_ec_keypair(self._identity_bundle.e2ee_key_path)
        self.auth.set_crypto_identity(spki_sha256=self.spki_sha256, e2ee_pub_b64=self.e2ee_pub_b64)
        self.ssl_ctx = build_server_ssl_context(self.cert_path, self.key_path)

        self.relay_client = (
            ApexRelayClient(
                relay_url=self.relay_url,
                laptop_id=self.auth.laptop_id,
                laptop_name=self.auth.laptop_name,
                cert_sha256=self.cert_sha256,
                spki_sha256=self.spki_sha256,
                identity_key=self._identity_key,
                e2ee_key=self._e2ee_key,
                auth_verifier=self.auth.authenticate,
                command_dispatcher=lambda did, cid, txt, emit: self.executor.submit_async(
                    device_id=did, command_id=cid, text=txt, emit_event=emit
                ),
                rpc_handler=self.dispatch_rpc,
                ws_frame_handler=self._handle_relay_ws_frame,
                allow_localhost_ws=allow_localhost_relay_ws,
            )
            if self.relay_url
            else None
        )

        self._httpd: Optional[ThreadingHTTPServer] = None
        self._http_thread: Optional[threading.Thread] = None
        self._ws_loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws_thread: Optional[threading.Thread] = None
        self._ws_stop_future: Optional[asyncio.Future[None]] = None
        self._udp_thread: Optional[threading.Thread] = None
        self._udp_sock: Optional[socket.socket] = None
        self._mdns = ApexMdnsAdvertiser(self.get_connection_info)
        self._net_watcher = NetworkChangeWatcher(self._on_network_changed, interval_sec=4.0)
        self._stop_event = threading.Event()
        self._port_reassignments: dict[str, Any] = {}
        self.last_startup_error: str = ""
        self.on_network_changed: Optional[Callable[[dict[str, Any]], None]] = None

        self._ws_lock = threading.Lock()
        self._ws_clients: dict[str, set[ServerConnection]] = {}  # device_id -> active sockets
        self._rate_lock = threading.Lock()
        self._rate_hits: dict[str, deque[float]] = {}
        self.on_device_connection_changed: Optional[Callable[[str, str, bool, str], None]] = None
        self.running = False

        # Hook health monitor alerts to real-time push
        self.health_monitor.on_alert = self.broadcast_health_alert

    def _check_rate_limit(self, bucket: str, max_hits: int = 12, window_sec: float = 60.0) -> bool:
        """Sliding-window rate limiter returning True when request is allowed."""
        now = time.monotonic()
        with self._rate_lock:
            dq = self._rate_hits.setdefault(bucket, deque())
            while dq and (now - dq[0]) > window_sec:
                dq.popleft()
            if len(dq) >= max_hits:
                return False
            dq.append(now)
            return True

    def get_connection_info(self) -> dict[str, Any]:
        snap = discover_network_snapshot(verify_bind=False)
        lan_ips = snap.reachable_hosts or ["127.0.0.1"]
        lan_ip = lan_ips[0]
        relay_st = get_relay_status(self.relay_url, connected=bool(self.relay_client and self.relay_client.connected))
        return {
            "running": self.running,
            "host": lan_ip,
            "hosts": lan_ips,
            "lan_ipv4": snap.lan_ipv4,
            "lan_ipv6": snap.lan_ipv6,
            "vpn_ips": snap.vpn_ips,
            "wifi_ssid": snap.wifi_ssid,
            "https_port": self.https_port,
            "wss_port": self.wss_port,
            "discovery_port": self.discovery_port,
            "port_reassignments": dict(self._port_reassignments),
            "laptop_id": self.auth.laptop_id,
            "laptop_name": self.auth.laptop_name,
            "cert_sha256": self.cert_sha256,
            "spki_sha256": self.spki_sha256,
            "e2ee_pub": self.e2ee_pub_b64,
            "paired_count": len(self.auth.list_devices()),
            "connected_count": sum(len(s) for s in self._ws_clients.values()),
            "camera_active": self.camera_stream.is_active or self.webcam.is_active,
            "mdns_active": self._mdns.active,
            "relay": relay_st,
        }

    def get_diagnostics(self, probe_relay: bool = False) -> dict[str, Any]:
        return run_desktop_diagnostics(
            server_running=self.running,
            https_port=self.https_port,
            wss_port=self.wss_port,
            discovery_port=self.discovery_port,
            relay_url=self.relay_url,
            relay_connected=bool(self.relay_client and self.relay_client.connected),
            port_reassignments=self._port_reassignments,
            last_startup_error=self.last_startup_error,
            probe_relay=probe_relay,
        )

    def generate_qr_pairing(self, ttl_seconds: int = 180, *, require_running: bool = False) -> tuple[dict[str, Any], bytes]:
        if require_running and not self.running:
            diag = self.get_diagnostics()
            raise RuntimeError(diag.get("summary") or "APEX Remote pairing server is not running.")
        snap = discover_network_snapshot(verify_bind=False)
        lan_ips = snap.reachable_hosts or ["127.0.0.1"]
        lan_ip = lan_ips[0]
        if require_running and not snap.reachable_hosts and not (self.relay_client and self.relay_client.connected):
            diag = self.get_diagnostics()
            raise RuntimeError(diag.get("summary") or "No reachable LAN network or connected relay available.")

        ttl = max(30, min(600, int(ttl_seconds)))
        sess = self.auth.create_pairing_session(
            host=lan_ip,
            hosts=lan_ips,
            ipv6_hosts=snap.lan_ipv6,
            https_port=self.https_port,
            wss_port=self.wss_port,
            cert_sha256=self.cert_sha256,
            spki_sha256=self.spki_sha256,
            e2ee_pub=self.e2ee_pub_b64,
            ttl_seconds=ttl,
            relay_url=self.relay_url,
        )
        if self.relay_client is not None and self.relay_client.connected:
            self.relay_client.publish_pairing_session(
                short_code=sess.short_code,
                ttl_seconds=ttl,
                cert_sha256=self.cert_sha256,
                spki_sha256=self.spki_sha256,
            )
        png_bytes = render_qr_png_bytes(sess.payload_json)
        return {
            "payload": sess.payload,
            "payload_json": sess.payload_json,
            "short_code": sess.short_code,
            "expires_at": sess.expires_at_iso,
            "ttl_seconds": ttl,
            "remaining_seconds": ttl,
            "server_epoch_ms": int(time.time() * 1000),
            "server_running": self.running,
        }, png_bytes

    def cancel_qr_pairing(self) -> dict[str, Any]:
        summary = self.auth.get_active_pairing_summary()
        sc = str(summary.get("short_code") or "") if summary else ""
        if self.relay_client is not None:
            self.relay_client.cancel_pairing_session(sc)
        return self.auth.cancel_pairing_session()

    def revoke_device(self, device_id: str) -> bool:
        ok = self.auth.revoke_device(device_id)
        if ok:
            self.camera_stream.stop_stream(device_id=device_id, reason="Device unpaired")
            self.camera_stream.revoke_authorization(device_id)
            self._disconnect_device_sockets(device_id)
            if self.relay_client is not None:
                self.relay_client.notify_device_revoked(device_id)
        return ok

    def revoke_all_devices(self) -> int:
        devices = self.auth.list_devices()
        count = 0
        for d in devices:
            if self.revoke_device(d.device_id):
                count += 1
        return count

    def _disconnect_device_sockets(self, device_id: str) -> None:
        with self._ws_lock:
            sockets = list(self._ws_clients.pop(device_id, set()))
        if self._ws_loop and sockets:
            for ws in sockets:
                asyncio.run_coroutine_threadsafe(ws.close(code=4003, reason="Device unpaired"), self._ws_loop)

    def _on_pairing_expired(self, msg: str) -> None:
        self.desktop_notify.notify_async(
            category="pairing",
            title="APEX Pairing Expired",
            message=msg,
            severity="warning",
            dedup_key="pairing_expired",
        )

    def _on_remote_command_finished(self, cmd_text: str, ok: bool, detail: str) -> None:
        self.desktop_notify.notify_async(
            category="command",
            title="APEX Command Completed" if ok else "APEX Command Failed",
            message=f"{cmd_text[:60]} — {detail[:100]}",
            severity="info" if ok else "warning",
            cooldown_sec=0.5,
        )

    def broadcast_health_alert(self, alert: HealthAlert) -> None:
        """Push a health alert to native desktop notifications, all connected paired phones (LAN + Relay), and optional FCM."""
        self.desktop_notify.notify_async(
            category=alert.category,
            title=alert.title,
            message=alert.message,
            severity=alert.severity,
            dedup_key=f"health:{alert.category}:{alert.severity}",
            cooldown_sec=30.0,
        )
        alert_dict = alert.to_dict()
        payload = {"type": "health_alert", "alert": alert_dict}
        msg = json.dumps(payload, ensure_ascii=False)
        dispatch_fcm_alert(self.service.db, alert_dict, self.auth.laptop_name)
        if self.relay_client is not None and self.relay_client.connected:
            self.relay_client.broadcast_event(payload)
        with self._ws_lock:
            items = [(did, list(conns)) for did, conns in self._ws_clients.items() if conns]
        if not items or self._ws_loop is None:
            return
        for did, conns in items:
            for ws in conns:
                asyncio.run_coroutine_threadsafe(ws.send(msg), self._ws_loop)
            self.health_monitor.mark_alerts_delivered(did, [alert.alert_id])

    def _select_bind_port(self, requested_port: int, proto: str, name: str) -> int:
        """Return requested_port if free, else automatically resolve a conflict cleanly."""
        if requested_port == 0:
            return 0
        ok, err = is_port_bindable(self.bind_host, requested_port, proto)
        if ok:
            return requested_port
        occupant = inspect_port_occupant(requested_port, proto)
        if not self.auto_port_fallback:
            raise OSError(f"{name} port {requested_port} is already in use ({err}). Occupant: {occupant}")
        for candidate in range(requested_port + 1, requested_port + 45):
            ok_cand, _ = is_port_bindable(self.bind_host, candidate, proto)
            if ok_cand:
                self._port_reassignments[name] = {
                    "requested": requested_port,
                    "assigned": candidate,
                    "occupant": occupant,
                }
                logger.warning(
                    "%s port %d occupied (%s); automatically bound fallback port %d",
                    name,
                    requested_port,
                    occupant or err,
                    candidate,
                )
                return candidate
        self._port_reassignments[name] = {"requested": requested_port, "assigned": "ephemeral", "occupant": occupant}
        return 0

    def _verify_startup_readiness(self) -> None:
        """Verify HTTPS & WSS sockets are accepting local connections before advertising."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(2.0)
            sock.connect(("127.0.0.1", self.https_port))
        finally:
            sock.close()

        ws_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            ws_sock.settimeout(2.0)
            ws_sock.connect(("127.0.0.1", self.wss_port))
        finally:
            ws_sock.close()

    def _on_network_changed(self, prev: NetworkSnapshot, current: NetworkSnapshot) -> None:
        """Refresh TLS SANs (preserving constant SPKI pin), re-announce mDNS, and notify clients."""
        logger.info(
            "Network change detected: %s -> %s (ssid=%s)",
            prev.primary_host or "none",
            current.primary_host or "none",
            current.wifi_ssid or "-",
        )
        try:
            bundle = ensure_tls_identity_bundle(tls_dir=self.tls_dir)
            self._identity_bundle = bundle
            self.cert_path = bundle.cert_path
            self.cert_sha256 = bundle.cert_sha256
            self.ssl_ctx.load_cert_chain(certfile=str(self.cert_path), keyfile=str(self.key_path))
        except Exception as exc:
            logger.debug("TLS SAN refresh on network change: %s", exc)

        if self.enable_mdns:
            self._mdns.announce()

        if self.relay_client is not None and not self.relay_client.connected:
            self.relay_client.reconnect_now()

        ev_payload = {
            "type": "network_updated",
            "host": current.primary_host or "127.0.0.1",
            "hosts": current.reachable_hosts,
            "https_port": self.https_port,
            "wss_port": self.wss_port,
            "spki_sha256": self.spki_sha256,
            "cert_sha256": self.cert_sha256,
            "wifi_ssid": current.wifi_ssid,
        }
        msg = json.dumps(ev_payload, ensure_ascii=False)
        with self._ws_lock:
            items = [(did, list(conns)) for did, conns in self._ws_clients.items() if conns]
        if self._ws_loop is not None:
            for _did, conns in items:
                for ws in conns:
                    try:
                        asyncio.run_coroutine_threadsafe(ws.send(msg), self._ws_loop)
                    except Exception:
                        pass
        if self.relay_client is not None and self.relay_client.connected:
            self.relay_client.broadcast_event(ev_payload)
        if self.on_network_changed is not None:
            try:
                self.on_network_changed(self.get_connection_info())
            except Exception:
                pass

    def start(self) -> dict[str, Any]:
        if self.running:
            return self.get_connection_info()
        self._stop_event.clear()
        self._port_reassignments.clear()
        self.last_startup_error = ""

        try:
            chosen_https = self._select_bind_port(self.requested_https_port, "tcp", "https")
            chosen_wss = self._select_bind_port(self.requested_wss_port, "tcp", "wss")
            if chosen_wss != 0 and chosen_wss == chosen_https:
                chosen_wss = self._select_bind_port(chosen_https + 1, "tcp", "wss")
            self.discovery_port = self._select_bind_port(self.discovery_port, "udp", "discovery") if self.discovery_port >= 0 else -1

            handler_cls = self._make_http_handler()
            self._httpd = _ApexThreadingHTTPServer((self.bind_host, chosen_https), handler_cls, self.ssl_ctx)
            self.https_port = self._httpd.server_address[1]
            self._http_thread = threading.Thread(target=self._httpd.serve_forever, name="ApexHttpsRemote", daemon=True)
            self._http_thread.start()

            self.wss_port = chosen_wss
            ws_ready = threading.Event()
            self._ws_thread = threading.Thread(target=self._run_ws_thread, args=(ws_ready,), name="ApexWssRemote", daemon=True)
            self._ws_thread.start()
            ws_ready.wait(timeout=5.0)
            if self.wss_port == 0:
                raise OSError("WSS WebSocket server failed to bind a listening port.")

            self._verify_startup_readiness()

            if self.discovery_port >= 0:
                udp_ready = threading.Event()
                self._udp_thread = threading.Thread(
                    target=self._run_udp_discovery,
                    args=(udp_ready,),
                    name="ApexLanDiscovery",
                    daemon=True,
                )
                self._udp_thread.start()
                udp_ready.wait(timeout=2.0)

            if self.enable_mdns:
                self._mdns.start()

            if self.enable_network_watcher:
                self._net_watcher.start(discover_network_snapshot(verify_bind=False))

            if self.relay_client is not None:
                self.relay_client.start()

            self.running = True
            info = self.get_connection_info()
            self.auth._audit(
                "remote_server_started",
                "ok",
                {
                    "hosts": info["hosts"],
                    "https_port": info["https_port"],
                    "wss_port": info["wss_port"],
                    "port_reassignments": self._port_reassignments,
                },
            )
            logger.info(
                "APEX Remote TLS Server started | host=%s https=%d wss=%d",
                info["host"],
                info["https_port"],
                info["wss_port"],
            )
            return info
        except Exception as exc:
            self.last_startup_error = str(exc)
            self.stop()
            raise

    def stop(self) -> None:
        self._stop_event.set()
        self.running = False
        self.camera_stream.stop_stream(reason="Server shutting down")
        self._net_watcher.stop()
        self._mdns.stop()
        if self.relay_client is not None:
            self.relay_client.stop()
        if self._udp_sock is not None:
            try:
                self._udp_sock.close()
            except OSError:
                pass
            self._udp_sock = None
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        if self._ws_loop is not None and self._ws_stop_future is not None:
            try:
                self._ws_loop.call_soon_threadsafe(
                    lambda: self._ws_stop_future.set_result(None) if self._ws_stop_future and not self._ws_stop_future.done() else None
                )
            except Exception:
                pass
        if self._ws_thread is not None:
            self._ws_thread.join(timeout=3.0)
            self._ws_thread = None
        self.executor.shutdown()

    def _run_ws_thread(self, ready_ev: threading.Event) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._ws_loop = loop

        async def _runner() -> None:
            self._ws_stop_future = loop.create_future()
            async with ws_serve(
                self._handle_ws_client,
                self.bind_host,
                self.wss_port,
                ssl=self.ssl_ctx,
                ping_interval=20,
                ping_timeout=20,
                max_size=16 * 1024 * 1024,
            ) as server:
                if server.sockets:
                    self.wss_port = server.sockets[0].getsockname()[1]
                ready_ev.set()
                await self._ws_stop_future

        try:
            loop.run_until_complete(_runner())
        except Exception as exc:
            logger.warning("WSS loop exited: %s", exc)
            ready_ev.set()
        finally:
            loop.close()
            self._ws_loop = None

    async def _handle_ws_action(
        self,
        *,
        device_id: str,
        device_name: str,
        data: dict[str, Any],
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        mtype = str(data.get("type") or "").lower()
        if mtype == "ping":
            emit({"type": "pong", "ts": self.service.db.now_iso()})
        elif mtype == "command":
            cid = str(data.get("command_id") or "")
            text = str(data.get("text") or "")
            emit({"type": "command_status", "command_id": cid, "status": "received"})
            self.executor.submit_async(device_id=device_id, command_id=cid, text=text, emit_event=emit)
        elif mtype == "confirm_response":
            res = self.executor.resolve_confirmation(
                confirm_id=str(data.get("confirm_id") or ""),
                device_id=device_id,
                approved=bool(data.get("approved", False)),
            )
            emit({"type": "confirm_ack", **res})
        elif mtype == "cancel_command":
            cancelled = self.executor.cancel_command(str(data.get("command_id") or ""), device_id)
            emit({"type": "cancel_ack", "cancelled": cancelled})
        elif mtype == "ack_alerts":
            ids = [str(x) for x in (data.get("alert_ids") or [])]
            cnt = self.health_monitor.mark_alerts_delivered(device_id, ids)
            emit({"type": "alerts_acked", "count": cnt})
        elif mtype == "camera_start":
            quality = str(data.get("quality") or "medium")
            cam_dev = str(data.get("camera_device") or "") or None

            def _send_cam_frame(frame_payload: dict[str, Any]) -> bool:
                try:
                    emit(frame_payload)
                    return True
                except Exception:
                    return False

            res = await asyncio.to_thread(
                self.camera_stream.start_wss_stream,
                device_id=device_id,
                device_name=device_name,
                emit_frame=_send_cam_frame,
                camera_device=cam_dev,
                quality=quality,
            )
            emit({"type": "camera_status", **res})
        elif mtype == "camera_quality":
            ok = self.camera_stream.set_quality(str(data.get("quality") or "medium"))
            emit({"type": "camera_quality_ack", "ok": ok})
        elif mtype == "camera_stop":
            res = await asyncio.to_thread(
                self.camera_stream.stop_stream,
                device_id=device_id,
                reason="Stopped by remote user",
            )
            emit({"type": "camera_stopped", **res})
        elif mtype == "webrtc_offer":
            res = await self.camera_stream.handle_webrtc_offer(
                device_id=device_id,
                device_name=device_name,
                sdp=str(data.get("sdp") or ""),
                sdp_type=str(data.get("sdp_type") or "offer"),
                camera_device=str(data.get("camera_device") or "") or None,
                quality=str(data.get("quality") or "medium"),
            )
            emit({"type": "webrtc_answer", **res})

    async def _handle_relay_ws_frame(
        self,
        device_id: str,
        payload: dict[str, Any],
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        devs = {d.device_id: d.device_name for d in self.auth.list_devices()}
        dname = devs.get(device_id, "Android Remote")
        await self._handle_ws_action(device_id=device_id, device_name=dname, data=payload, emit=emit)

    async def _handle_ws_client(self, ws: ServerConnection) -> None:
        device_id = ""
        try:
            req = ws.request
            headers = req.headers if req else {}
            auth_hdr = headers.get("Authorization", "")
            dev_hdr = headers.get("X-Device-ID", "")
            bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""

            if not (dev_hdr and bearer):
                raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                frame = json.loads(raw)
                if frame.get("type") == "auth":
                    dev_hdr = str(frame.get("device_id") or "")
                    bearer = str(frame.get("auth_token") or "")

            ok, device, err = self.auth.authenticate(dev_hdr, bearer)
            if not ok or device is None:
                await ws.send(json.dumps({"type": "auth_error", "error": err}))
                await ws.close(code=4001, reason="Unauthorized")
                return

            device_id = device.device_id
            device_name = device.device_name
            self.auth.mark_device_verified(device_id)
            with self._ws_lock:
                first_socket = device_id not in self._ws_clients or not self._ws_clients[device_id]
                self._ws_clients.setdefault(device_id, set()).add(ws)

            if first_socket and self.on_device_connection_changed is not None:
                try:
                    self.on_device_connection_changed(device_id, device_name, True, "lan_wss")
                except Exception:
                    pass
            self.desktop_notify.notify_async(
                category="connection",
                title="APEX Remote Connected",
                message=f"{device_name} connected via LAN TLS.",
                severity="info",
                dedup_key=f"conn:{device_id}",
            )

            await ws.send(json.dumps({
                "type": "connected",
                "laptop_id": self.auth.laptop_id,
                "laptop_name": self.auth.laptop_name,
                "device_id": device_id,
                "session_expires_at": device.session_expires_at,
                "transport": "lan_wss",
            }))

            pending = self.health_monitor.get_pending_alerts_for_device(device_id)
            if pending:
                await ws.send(json.dumps({"type": "pending_alerts", "alerts": pending}, ensure_ascii=False))
                self.health_monitor.mark_alerts_delivered(device_id, [a["alert_id"] for a in pending])

            loop = asyncio.get_running_loop()

            def _emit_sync(payload: dict[str, Any]) -> None:
                msg = json.dumps(payload, ensure_ascii=False)
                asyncio.run_coroutine_threadsafe(ws.send(msg), loop)

            async for raw_msg in ws:
                try:
                    data = json.loads(raw_msg)
                except json.JSONDecodeError:
                    await ws.send(json.dumps({"type": "error", "error": "Invalid JSON frame."}))
                    continue
                await self._handle_ws_action(
                    device_id=device_id,
                    device_name=device.device_name,
                    data=data,
                    emit=_emit_sync,
                )
        except Exception:
            pass
        finally:
            if device_id:
                self.camera_stream.stop_stream(device_id=device_id, reason="Client disconnected")
                all_gone = False
                with self._ws_lock:
                    conns = self._ws_clients.get(device_id)
                    if conns:
                        conns.discard(ws)
                        if not conns:
                            self._ws_clients.pop(device_id, None)
                            all_gone = True
                if all_gone and self.on_device_connection_changed is not None:
                    try:
                        self.on_device_connection_changed(device_id, device_name if "device_name" in locals() else "Android Remote", False, "lan_wss")
                    except Exception:
                        pass
                if all_gone:
                    d_lbl = device_name if "device_name" in locals() else "Android Remote"
                    self.desktop_notify.notify_async(
                        category="connection",
                        title="APEX Remote Disconnected",
                        message=f"{d_lbl} disconnected from laptop.",
                        severity="warning",
                        dedup_key=f"disc:{device_id}",
                    )

    def _run_udp_discovery(self, ready_ev: Optional[threading.Event] = None) -> None:
        if self.discovery_port < 0:
            if ready_ev is not None:
                ready_ev.set()
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._udp_sock = sock
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.bind_host, self.discovery_port))
            self.discovery_port = sock.getsockname()[1]
            sock.settimeout(1.0)
            if ready_ev is not None:
                ready_ev.set()
            while not self._stop_event.is_set():
                try:
                    data, addr = sock.recvfrom(1024)
                except socket.timeout:
                    continue
                except OSError:
                    break
                raw_txt = data.decode("utf-8", errors="ignore").strip()
                want_laptop_id = ""
                want_code_hash = ""
                matched = False
                if raw_txt == "APEX_DISCOVER_V1":
                    matched = True
                elif raw_txt.startswith("{"):
                    try:
                        q = json.loads(raw_txt)
                        if q.get("type") == "APEX_DISCOVER_V2":
                            matched = True
                            want_laptop_id = str(q.get("laptop_id") or "").strip()
                            want_code_hash = str(q.get("short_code_hash") or "").strip().lower()
                    except json.JSONDecodeError:
                        matched = False
                if not matched:
                    continue
                if want_laptop_id and want_laptop_id != self.auth.laptop_id:
                    continue
                summary = self.auth.get_active_pairing_summary()
                if want_code_hash:
                    if not summary:
                        continue
                    active_hash = hashlib.sha256(str(summary["short_code"]).upper().encode("utf-8")).hexdigest()
                    if active_hash != want_code_hash:
                        continue

                snap = discover_network_snapshot(verify_bind=False)
                lan_ips = snap.reachable_hosts or ["127.0.0.1"]
                reply = json.dumps({
                    "app": "APEX_REMOTE",
                    "v": 2,
                    "host": lan_ips[0],
                    "hosts": lan_ips,
                    "https_port": self.https_port,
                    "wss_port": self.wss_port,
                    "laptop_id": self.auth.laptop_id,
                    "laptop_name": self.auth.laptop_name,
                    "cert_sha256": self.cert_sha256,
                    "spki_sha256": self.spki_sha256,
                    "e2ee_pub": self.e2ee_pub_b64,
                    "pairing_active": summary is not None,
                    "relay_url": self.relay_url,
                }).encode("utf-8")
                sock.sendto(reply, addr)
        except OSError as exc:
            logger.debug("UDP discovery unavailable: %s", exc)
            if ready_ev is not None:
                ready_ev.set()
        finally:
            try:
                sock.close()
            except OSError:
                pass
            if self._udp_sock is sock:
                self._udp_sock = None

    def dispatch_rpc(
        self,
        method: str,
        raw_path: str,
        headers: dict[str, str],
        body: dict[str, Any],
        client_ip: str = "relay",
    ) -> tuple[int, dict[str, Any]]:
        """Unified REST/RPC router serving both direct LAN HTTPS and off-LAN WSS Relay requests."""
        parsed = urlparse(raw_path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        # Normalize header lookup case-insensitively
        hdr_low = {str(k).lower(): str(v) for k, v in (headers or {}).items()}

        if method == "GET" and path in ("/api/v1/healthz", "/health"):
            return HTTPStatus.OK, {
                "ok": self.running,
                "app": "APEX_REMOTE",
                "running": self.running,
                "laptop_id": self.auth.laptop_id,
                "https_port": self.https_port,
                "wss_port": self.wss_port,
                "spki_sha256": self.spki_sha256,
            }

        if method == "GET" and path == "/api/v1/ping":
            lan_ips = detect_all_lan_ips()
            return HTTPStatus.OK, {
                "ok": True,
                "app": "APEX_REMOTE",
                "laptop_id": self.auth.laptop_id,
                "laptop_name": self.auth.laptop_name,
                "https_port": self.https_port,
                "wss_port": self.wss_port,
                "spki_sha256": self.spki_sha256,
                "hosts": lan_ips,
            }

        if method == "GET" and path == "/api/v1/pair/info":
            if not self._check_rate_limit(f"pair_info:{client_ip}", max_hits=30, window_sec=60.0):
                return HTTPStatus.TOO_MANY_REQUESTS, {"ok": False, "error": "Too many discovery requests."}
            snap = discover_network_snapshot(verify_bind=False)
            lan_ips = snap.reachable_hosts or ["127.0.0.1"]
            summary = self.auth.get_active_pairing_summary()
            return HTTPStatus.OK, {
                "ok": True,
                "app": "APEX_REMOTE",
                "server_running": self.running,
                "laptop_id": self.auth.laptop_id,
                "laptop_name": self.auth.laptop_name,
                "host": lan_ips[0],
                "hosts": lan_ips,
                "ipv6_hosts": snap.lan_ipv6,
                "https_port": self.https_port,
                "wss_port": self.wss_port,
                "discovery_port": self.discovery_port,
                "cert_sha256": self.cert_sha256,
                "spki_sha256": self.spki_sha256,
                "e2ee_pub": self.e2ee_pub_b64,
                "cert_fingerprint_short": self.cert_sha256[:12].upper(),
                "relay_url": self.relay_url,
                "pairing_active": summary is not None,
                "remaining_seconds": summary["remaining_seconds"] if summary else 0,
            }

        if method == "POST" and path == "/api/v1/pair":
            if not self._check_rate_limit(f"pair:{client_ip}", max_hits=12, window_sec=60.0):
                return HTTPStatus.TOO_MANY_REQUESTS, {
                    "ok": False,
                    "error": "Too many pairing attempts. Wait 60 seconds and regenerate QR.",
                }
            dev_e2ee_pub = str(body.get("device_e2ee_pub") or "")
            if bool(body.get("async_approval", False)):
                res = self.auth.start_async_pairing(
                    pair_token=str(body.get("pair_token") or ""),
                    short_code=str(body.get("short_code") or ""),
                    device_name=str(body.get("device_name") or "Android Phone"),
                    device_model=str(body.get("device_model") or ""),
                    device_id=body.get("device_id"),
                    client_ip=client_ip,
                    device_e2ee_pub=dev_e2ee_pub,
                )
            else:
                res = self.auth.complete_pairing(
                    pair_token=str(body.get("pair_token") or ""),
                    short_code=str(body.get("short_code") or ""),
                    device_name=str(body.get("device_name") or "Android Phone"),
                    device_model=str(body.get("device_model") or ""),
                    device_id=body.get("device_id"),
                    device_e2ee_pub=dev_e2ee_pub,
                )
            code = HTTPStatus.OK if res.get("ok") else HTTPStatus.UNAUTHORIZED
            return code, res

        if method == "GET" and path == "/api/v1/pair/status":
            req_id = qs.get("request_id", [""])[0]
            poll_sec = qs.get("poll_secret", [""])[0] or hdr_low.get("x-poll-secret", "")
            res = self.auth.poll_pairing_status(req_id, poll_sec)
            if res.get("status") == "unauthorized":
                return HTTPStatus.UNAUTHORIZED, res
            if res.get("status") == "unknown":
                return HTTPStatus.NOT_FOUND, res
            return HTTPStatus.OK, res

        # Authenticated endpoints
        if not self._check_rate_limit(f"auth_fail:{client_ip}", max_hits=60, window_sec=60.0):
            return HTTPStatus.TOO_MANY_REQUESTS, {"ok": False, "error": "Too many requests. Retry shortly."}
        auth_hdr = hdr_low.get("authorization", "")
        dev_id = hdr_low.get("x-device-id", "")
        bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
        ok, device, err = self.auth.authenticate(dev_id, bearer)
        if not ok or device is None:
            return HTTPStatus.UNAUTHORIZED, {"ok": False, "error": err}

        if method == "GET":
            if path == "/api/v1/diagnostics":
                return HTTPStatus.OK, {"ok": True, "diagnostics": self.get_diagnostics(probe_relay=True)}
            if path == "/api/v1/status":
                return HTTPStatus.OK, {
                    "ok": True,
                    "laptop_id": self.auth.laptop_id,
                    "laptop_name": self.auth.laptop_name,
                    "device_id": device.device_id,
                    "session_expires_at": device.session_expires_at,
                    "wss_port": self.wss_port,
                    "camera_active": self.camera_stream.is_active,
                    "health": self.health_monitor.get_latest_report(),
                }
            if path == "/api/v1/health":
                return HTTPStatus.OK, {"ok": True, "health": collect_full_health_report()}
            if path == "/api/v1/alerts":
                pending_only = qs.get("pending_only", ["0"])[0] == "1"
                alerts = (
                    self.health_monitor.get_pending_alerts_for_device(device.device_id)
                    if pending_only
                    else self.health_monitor.list_alerts(limit=40)
                )
                return HTTPStatus.OK, {"ok": True, "alerts": alerts}
            if path == "/api/v1/settings":
                return HTTPStatus.OK, {"ok": True, "preferences": self.health_monitor.get_preferences().to_dict()}
            if path == "/api/v1/commands":
                return HTTPStatus.OK, {"ok": True, "commands": self.executor.list_recent_commands(limit=50)}
            if path == "/api/v1/fcm/status":
                return HTTPStatus.OK, {"ok": True, **get_fcm_status()}
            if path == "/api/v1/relay/status":
                return HTTPStatus.OK, {
                    "ok": True,
                    **get_relay_status(self.relay_url, connected=bool(self.relay_client and self.relay_client.connected)),
                }
            if path == "/api/v1/macros":
                return HTTPStatus.OK, {"ok": True, "macros": [m.to_dict() for m in self.macros.list_macros()]}
            if path == "/api/v1/terminal/history":
                return HTTPStatus.OK, {"ok": True, "history": self.terminal_bridge.list_history()}
            if path == "/api/v1/webcam/status":
                cam_status = self.camera_stream.get_status()
                return HTTPStatus.OK, {
                    "ok": True,
                    "available": cam_status["available"],
                    "cameras": cam_status["cameras"] or list_cameras(),
                    "active": cam_status["active"] or self.webcam.is_active,
                    "active_session": cam_status["active_session"],
                    "ice_servers": cam_status["ice_servers"],
                    "webrtc_supported": cam_status["webrtc_supported"],
                    "authorized": self.camera_stream.is_device_authorized(device.device_id),
                }
            if path == "/api/v1/power/wol-info":
                return HTTPStatus.OK, {
                    "ok": True,
                    "laptop_id": self.auth.laptop_id,
                    "laptop_name": self.auth.laptop_name,
                    **get_wol_capabilities(),
                }
            if path == "/api/v1/devices":
                return HTTPStatus.OK, {
                    "ok": True,
                    "devices": [
                        {
                            "device_id": d.device_id,
                            "device_name": d.device_name,
                            "device_model": d.device_model,
                            "last_seen_at": d.last_seen_at,
                            "session_expires_at": d.session_expires_at,
                        }
                        for d in self.auth.list_devices()
                    ],
                }
            return HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown endpoint."}

        if method == "POST":
            if path == "/api/v1/pair/confirm":
                self.auth.mark_device_verified(device.device_id)
                self.auth._audit("pairing_verified", "ok", {"device_id": device.device_id})
                return HTTPStatus.OK, {
                    "ok": True,
                    "verified": True,
                    "device_id": device.device_id,
                    "laptop_id": self.auth.laptop_id,
                    "laptop_name": self.auth.laptop_name,
                    "spki_sha256": self.spki_sha256,
                }
            if path == "/api/v1/unpair":
                revoked = self.revoke_device(device.device_id)
                return HTTPStatus.OK, {"ok": revoked, "unpaired": revoked}
            if path == "/api/v1/command":
                res = self.executor.execute_command_sync(
                    device_id=device.device_id,
                    command_id=str(body.get("command_id") or ""),
                    text=str(body.get("text") or ""),
                )
                return HTTPStatus.OK, res
            if path == "/api/v1/confirm":
                res = self.executor.resolve_confirmation(
                    confirm_id=str(body.get("confirm_id") or ""),
                    device_id=device.device_id,
                    approved=bool(body.get("approved", False)),
                )
                return HTTPStatus.OK, res
            if path == "/api/v1/alerts/ack":
                ids = [str(x) for x in (body.get("alert_ids") or [])]
                return HTTPStatus.OK, {"ok": True, "acked": self.health_monitor.mark_alerts_delivered(device.device_id, ids)}
            if path == "/api/v1/alerts/mark_read":
                ids = [str(x) for x in (body.get("alert_ids") or [])] or None
                return HTTPStatus.OK, {"ok": True, "marked_read": self.health_monitor.acknowledge_alerts(ids)}
            if path == "/api/v1/alerts/clear":
                ids = [str(x) for x in (body.get("alert_ids") or [])] or None
                return HTTPStatus.OK, {"ok": True, "cleared": self.health_monitor.clear_alerts(ids)}
            if path == "/api/v1/fcm/register":
                return HTTPStatus.OK, register_device_fcm_token(
                    self.service.db, device.device_id, str(body.get("fcm_token") or "")
                )
            if path == "/api/v1/alerts/test":
                alert = self.health_monitor.create_test_alert(
                    message=str(body.get("message") or "Test laptop health notification from APEX.")
                )
                self.broadcast_health_alert(alert)
                return HTTPStatus.OK, {"ok": True, "alert": alert.to_dict()}
            if path == "/api/v1/settings":
                if body.get("snooze_rest_minutes"):
                    return HTTPStatus.OK, self.health_monitor.snooze_rest_reminder(int(body["snooze_rest_minutes"]))
                prefs = self.health_monitor.update_preferences(body)
                return HTTPStatus.OK, {"ok": True, "preferences": prefs.to_dict()}
            if path == "/api/v1/terminal/exec":
                return HTTPStatus.OK, self.terminal_bridge.execute(
                    device_id=device.device_id,
                    command=str(body.get("command") or ""),
                    cwd=str(body.get("cwd") or ""),
                    confirmed=bool(body.get("confirmed", False)),
                    biometric_verified=bool(body.get("biometric_verified", False)),
                    exec_id=str(body.get("exec_id") or ""),
                )
            if path == "/api/v1/terminal/cancel":
                ok_c = self.terminal_bridge.cancel(str(body.get("exec_id") or ""))
                return HTTPStatus.OK, {"ok": ok_c, "cancelled": ok_c}
            if path == "/api/v1/macros/execute":
                mid = str(body.get("macro_id") or "")
                macro = next((m for m in self.macros.list_macros() if m.macro_id == mid), None)
                if macro is None:
                    return HTTPStatus.NOT_FOUND, {"ok": False, "error": "Macro not found."}
                if macro.requires_confirmation and not bool(body.get("confirmed", False)):
                    return HTTPStatus.OK, {
                        "ok": False,
                        "confirmation_required": True,
                        "macro": macro.to_dict(),
                        "error": f"Confirm macro '{macro.title}' before execution.",
                    }
                confirmed_now = bool(body.get("confirmed", False))
                with self.service.tool_router.use_confirmation_callback(
                    (lambda _a, _l, _d: confirmed_now) if macro.requires_confirmation else None
                ):
                    res = self.macros.execute_macro(mid, self.service)
                return HTTPStatus.OK, res
            if path == "/api/v1/macros/create":
                try:
                    created = self.macros.create_macro(
                        title=str(body.get("title") or ""),
                        action_kind=str(body.get("action_kind") or ""),
                        action_target=str(body.get("action_target") or ""),
                        category=str(body.get("category") or "custom"),
                        requires_confirmation=bool(body.get("requires_confirmation", False)),
                    )
                    return HTTPStatus.OK, {"ok": True, "macro": created.to_dict()}
                except ValueError as exc:
                    return HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)}
            if path == "/api/v1/macros/delete":
                return HTTPStatus.OK, {"ok": self.macros.delete_macro(str(body.get("macro_id") or ""))}
            if path == "/api/v1/scanner/upload":
                res = save_scanned_document(
                    image_base64=str(body.get("image_base64") or ""),
                    filename=str(body.get("filename") or ""),
                    folder=str(body.get("folder") or ""),
                    output_format=str(body.get("format") or "pdf"),
                    ocr_text=str(body.get("ocr_text") or ""),
                )
                self.service.tool_router._audit(
                    "remote_document_scan_saved",
                    LEVEL_NORMAL,
                    "ok" if res.get("ok") else "failed",
                    {"device_id": device.device_id, "path": res.get("path", "")},
                )
                return HTTPStatus.OK, res
            if path == "/api/v1/webcam/authorize":
                res = self.camera_stream.request_authorization(
                    device_id=device.device_id,
                    device_name=device.device_name,
                    camera_device=str(body.get("device") or "") or None,
                )
                self.service.tool_router._audit(
                    "remote_webcam_authorize",
                    LEVEL_CONFIRMATION,
                    "ok" if res.get("ok") else "denied",
                    {"device_id": device.device_id},
                )
                return HTTPStatus.OK, res
            if path == "/api/v1/webcam/stop":
                res = self.camera_stream.stop_stream(device_id=device.device_id, reason="Stopped via remote API")
                return HTTPStatus.OK, res
            if path == "/api/v1/webcam/webrtc/offer":
                if self._ws_loop is None:
                    return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "Async WebRTC loop unavailable."}
                fut = asyncio.run_coroutine_threadsafe(
                    self.camera_stream.handle_webrtc_offer(
                        device_id=device.device_id,
                        device_name=device.device_name,
                        sdp=str(body.get("sdp") or ""),
                        sdp_type=str(body.get("type") or "offer"),
                        camera_device=str(body.get("device") or "") or None,
                        quality=str(body.get("quality") or "medium"),
                    ),
                    self._ws_loop,
                )
                return HTTPStatus.OK, fut.result(timeout=15.0)
            if path == "/api/v1/webcam/snapshot":
                if not bool(body.get("confirmed", False)):
                    return HTTPStatus.OK, {
                        "ok": False,
                        "confirmation_required": True,
                        "error": "Explicit authorization is required to capture a webcam security snapshot.",
                    }
                res = self.webcam.capture_single_snapshot(device=str(body.get("device") or "") or None)
                self.service.tool_router._audit(
                    "remote_webcam_snapshot",
                    LEVEL_CONFIRMATION,
                    "ok" if res.get("ok") else "failed",
                    {"device_id": device.device_id, "ok": res.get("ok")},
                )
                return HTTPStatus.OK, res
            if path == "/api/v1/webcam/cancel":
                self.webcam.cancel()
                self.camera_stream.stop_stream(device_id=device.device_id, reason="Cancelled via remote API")
                return HTTPStatus.OK, {"ok": True, "cancelled": True}
            if path == "/api/v1/power/action":
                act = str(body.get("action") or "").strip().lower()
                target_id = str(body.get("target_laptop_id") or "")
                confirmed_flag = bool(body.get("confirmed", False))
                bio_flag = bool(body.get("biometric_verified", False))
                if target_id and target_id != self.auth.laptop_id:
                    return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Target laptop ID mismatch."}
                if not bio_flag or not confirmed_flag:
                    return HTTPStatus.FORBIDDEN, {
                        "ok": False,
                        "error": "Biometric verification and explicit confirmation are required for remote power actions.",
                    }
                self.service.tool_router._audit(
                    f"remote_power_{act}",
                    LEVEL_PROTECTED,
                    "authorized",
                    {"device_id": device.device_id, "target_laptop": self.auth.laptop_name},
                )
                if act in ("lock", "restart", "shutdown", "suspend"):
                    res = self.service.platform_adapter.power_action(act)
                else:
                    res = {"accepted": False, "error": f"Unknown power action: {act}"}
                return HTTPStatus.OK, {"ok": bool(res.get("accepted") or res.get("locked")), **res}
            if path == "/api/v1/devices/revoke":
                target_dev = str(body.get("device_id") or "")
                if target_dev == "ALL":
                    cnt = self.revoke_all_devices()
                    return HTTPStatus.OK, {"ok": True, "revoked_count": cnt}
                return HTTPStatus.OK, {"ok": self.revoke_device(target_dev)}
            return HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown endpoint."}

        return HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False, "error": "Method not allowed."}

    def _make_http_handler(self):
        server_ref = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
                return

            def _send_json(self, status: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def _read_json_body(self, max_bytes: int = 65536) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0 or length > max_bytes:
                    return {}
                raw = self.rfile.read(length)
                return json.loads(raw.decode("utf-8"))

            def do_GET(self) -> None:  # noqa: N802
                hdrs = {k: v for k, v in self.headers.items()}
                ip = self.client_address[0] if self.client_address else "unknown"
                status, body = server_ref.dispatch_rpc("GET", self.path, hdrs, {}, client_ip=ip)
                self._send_json(status, body)

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                max_len = 24 * 1024 * 1024 if parsed.path == "/api/v1/scanner/upload" else 131072
                try:
                    body = self._read_json_body(max_bytes=max_len)
                except Exception:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body."})
                    return
                hdrs = {k: v for k, v in self.headers.items()}
                ip = self.client_address[0] if self.client_address else "unknown"
                status, resp_body = server_ref.dispatch_rpc("POST", self.path, hdrs, body, client_ip=ip)
                self._send_json(status, resp_body)

        return _Handler
