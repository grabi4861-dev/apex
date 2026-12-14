"""Centralized Connection Manager for APEX Desktop.

Unifies local discovery, remote relay connectivity, pairing sessions, authentication,
secure transport, connection health, network-change recovery, device revocation,
and connection diagnostics behind a single coherent manager.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional

from remote.diagnostics import classify_error_message, run_desktop_diagnostics
from remote.network_discovery import NetworkSnapshot, discover_network_snapshot
from remote.server import ApexRemoteServer

logger = logging.getLogger("apex.remote.connection_manager")


class ConnectionManager:
    """Centralized coordinator for all APEX Desktop <-> Mobile pairing and transport state."""

    def __init__(self, server: ApexRemoteServer) -> None:
        self.server = server
        self._lock = threading.RLock()
        self._should_run = False
        self._last_error: str = ""
        self._watchdog_stop = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None
        self.on_state_changed: Optional[Callable[[dict[str, Any]], None]] = None

    @property
    def is_running(self) -> bool:
        return bool(self.server.running)

    def start(self) -> dict[str, Any]:
        with self._lock:
            self._should_run = True
            try:
                info = self.server.start()
                self._last_error = ""
                self._start_watchdog_locked()
                self._notify()
                return info
            except Exception as exc:
                self._last_error = str(exc)
                self.server.last_startup_error = self._last_error
                self._notify()
                raise

    def stop(self) -> None:
        with self._lock:
            self._should_run = False
            self._watchdog_stop.set()
            if self._watchdog_thread and self._watchdog_thread.is_alive():
                self._watchdog_thread.join(timeout=2.0)
            self._watchdog_thread = None
            self.server.stop()
            self._notify()

    def restart(self) -> dict[str, Any]:
        with self._lock:
            self.server.stop()
            return self.start()

    def ensure_running(self) -> dict[str, Any]:
        if self.server.running:
            return self.server.get_connection_info()
        return self.start()

    def start_pairing_session(self, ttl_seconds: int = 180) -> tuple[dict[str, Any], bytes]:
        """Verify server & network readiness, then generate a single-use short-lived QR pairing session."""
        if not self.server.running:
            self.ensure_running()
        return self.server.generate_qr_pairing(ttl_seconds=ttl_seconds, require_running=True)

    def cancel_pairing_session(self) -> dict[str, Any]:
        return self.server.cancel_qr_pairing()

    def approve_pairing(self, request_id: str) -> dict[str, Any]:
        return self.server.auth.approve_pending_request(request_id)

    def decline_pairing(self, request_id: str) -> dict[str, Any]:
        return self.server.auth.decline_pending_request(request_id)

    def revoke_device(self, device_id: str) -> bool:
        return self.server.revoke_device(device_id)

    def revoke_all_devices(self) -> int:
        return self.server.revoke_all_devices()

    def list_devices(self) -> list[Any]:
        return self.server.auth.list_devices()

    def get_pairing_snapshot(self) -> dict[str, Any]:
        return self.server.auth.get_pairing_state_snapshot()

    def get_status(self) -> dict[str, Any]:
        info = self.server.get_connection_info()
        info["last_error"] = self._last_error or self.server.last_startup_error
        return info

    def get_network_snapshot(self) -> NetworkSnapshot:
        return discover_network_snapshot()

    def refresh_network(self) -> dict[str, Any]:
        if hasattr(self.server, "_net_watcher"):
            self.server._net_watcher.check_now()
        if self.server.relay_client is not None and not self.server.relay_client.connected:
            self.server.relay_client.reconnect_now()
        return self.get_status()

    def get_diagnostics(self, probe_relay: bool = False) -> dict[str, Any]:
        return run_desktop_diagnostics(
            server_running=self.server.running,
            https_port=self.server.https_port,
            wss_port=self.server.wss_port,
            discovery_port=self.server.discovery_port,
            relay_url=self.server.relay_url,
            relay_connected=bool(self.server.relay_client and self.server.relay_client.connected),
            port_reassignments=self.server._port_reassignments,
            last_startup_error=self._last_error or self.server.last_startup_error,
            probe_relay=probe_relay,
        )

    def explain_error(self, raw_error: str) -> dict[str, Any]:
        return classify_error_message(raw_error).to_dict()

    def _notify(self) -> None:
        if self.on_state_changed is not None:
            try:
                self.on_state_changed(self.get_status())
            except Exception:
                pass

    def _start_watchdog_locked(self) -> None:
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._watchdog_stop.clear()
        self._watchdog_thread = threading.Thread(target=self._run_watchdog, name="ApexRemoteWatchdog", daemon=True)
        self._watchdog_thread.start()

    def _run_watchdog(self) -> None:
        while not self._watchdog_stop.wait(10.0):
            if not self._should_run:
                break
            try:
                http_dead = self.server._http_thread is None or not self.server._http_thread.is_alive()
                ws_dead = self.server._ws_thread is None or not self.server._ws_thread.is_alive()
                if self.server.running and (http_dead or ws_dead):
                    logger.warning("Remote listener thread stopped unexpectedly; recovering server...")
                    self.server.stop()
                    self.server.start()
                    self._notify()
            except Exception as exc:
                self._last_error = str(exc)
                logger.warning("Remote watchdog recovery attempt failed: %s", exc)
