"""Cross-platform single-instance IPC lock & local socket controller for APEX."""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
from pathlib import Path
from typing import Callable, Optional

if os.name != "nt":
    import fcntl
else:
    import msvcrt

logger = logging.getLogger("apex.app.ipc")


def _runtime_dir() -> Path:
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        p = Path(local_app) / "APEX" / "run"
        p.mkdir(parents=True, exist_ok=True)
        return p
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg:
        p = Path(xdg)
        if p.is_dir():
            return p
    return Path("/tmp")


def _user_suffix() -> str:
    if hasattr(os, "getuid"):
        return str(os.getuid())
    return os.environ.get("USERNAME", "user").replace(" ", "_")


def get_socket_path() -> Path:
    return _runtime_dir() / f"apex-agent-{_user_suffix()}.sock"


def get_lock_path() -> Path:
    return _runtime_dir() / f"apex-agent-{_user_suffix()}.lock"


def get_win_port_path() -> Path:
    return _runtime_dir() / f"apex-agent-{_user_suffix()}.port"


def send_ipc_command(command: str, timeout: float = 2.0) -> dict[str, object] | None:
    """Send a JSON command to a running APEX instance. Returns None if not running."""
    if os.name == "nt":
        port_file = get_win_port_path()
        if not port_file.is_file():
            return None
        try:
            port = int(port_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        target: object = ("127.0.0.1", port)
    else:
        sock_path = get_socket_path()
        if not sock_path.exists():
            return None
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        target = str(sock_path)

    client.settimeout(timeout)
    try:
        client.connect(target)  # type: ignore[arg-type]
        payload = json.dumps({"command": command}).encode("utf-8") + b"\n"
        client.sendall(payload)
        chunks: list[bytes] = []
        while True:
            data = client.recv(4096)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
        raw = b"".join(chunks).decode("utf-8", errors="ignore").strip()
        if not raw:
            return {"ok": True}
        return json.loads(raw)
    except (ConnectionRefusedError, FileNotFoundError, OSError):
        return None
    finally:
        client.close()


class SingleInstanceServer:
    """Guarantees only one active APEX process per user session and handles IPC commands."""

    def __init__(self, on_command: Callable[[str], dict[str, object]]) -> None:
        self._on_command = on_command
        self._lock_fh = None
        self._server_sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.socket_path = get_socket_path()
        self.lock_path = get_lock_path()
        self.port_path = get_win_port_path()

    def acquire_and_start(self) -> bool:
        """Acquire exclusive lock and start IPC server. Returns False if another instance owns it."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_path, "a+", encoding="utf-8")
        try:
            if os.name != "nt":
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except (BlockingIOError, OSError):
            fh.close()
            return False

        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        self._lock_fh = fh

        if os.name == "nt":
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind(("127.0.0.1", 0))
            port = srv.getsockname()[1]
            self.port_path.write_text(str(port), encoding="utf-8")
        else:
            if self.socket_path.exists():
                try:
                    self.socket_path.unlink()
                except OSError:
                    pass
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(self.socket_path))
            try:
                os.chmod(self.socket_path, 0o600)
            except OSError:
                pass

        srv.listen(8)
        srv.settimeout(0.5)
        self._server_sock = srv

        self._stop.clear()
        self._thread = threading.Thread(target=self._serve_loop, name="ApexIpcServer", daemon=True)
        self._thread.start()
        return True

    def _serve_loop(self) -> None:
        assert self._server_sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2.0)
                raw = conn.recv(4096).decode("utf-8", errors="ignore").strip()
                cmd = ""
                if raw:
                    try:
                        cmd = str(json.loads(raw).get("command", "")).strip()
                    except json.JSONDecodeError:
                        cmd = raw
                res = self._on_command(cmd)
                conn.sendall((json.dumps(res, ensure_ascii=False) + "\n").encode("utf-8"))
            except Exception as exc:
                logger.warning("IPC request error: %s", exc)
            finally:
                conn.close()

    def stop(self) -> None:
        self._stop.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
        if os.name == "nt":
            if self.port_path.exists():
                try:
                    self.port_path.unlink()
                except OSError:
                    pass
        elif self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass
        if self._lock_fh is not None:
            try:
                if os.name != "nt":
                    fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_UN)
                else:
                    self._lock_fh.seek(0)
                    msvcrt.locking(self._lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
                self._lock_fh.close()
            except OSError:
                pass
            self._lock_fh = None
            if self.lock_path.exists():
                try:
                    self.lock_path.unlink()
                except OSError:
                    pass
