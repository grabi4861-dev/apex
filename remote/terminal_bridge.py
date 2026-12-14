"""Authenticated Remote Terminal bridge enforcing allowlisted commands, confirmations, and cancel."""

from __future__ import annotations

import os
import shlex
import subprocess
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Optional

from core.tool_router import LEVEL_CONFIRMATION, LEVEL_PROTECTED
from memory.database import DatabaseManager
from security.audit import AuditLogStore
from terminal.validator import validate_command


@dataclass
class _RunningProc:
    exec_id: str
    proc: subprocess.Popen[str]
    cancelled: bool = False


class RemoteTerminalBridge:
    """Safely executes allowlisted terminal commands for authenticated Android remote sessions."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self.audit = AuditLogStore(db)
        self._lock = threading.Lock()
        self._running: dict[str, _RunningProc] = {}
        self._history: deque[dict[str, Any]] = deque(maxlen=30)

    def list_history(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(reversed(self._history))

    def cancel(self, exec_id: str) -> bool:
        with self._lock:
            rp = self._running.get(exec_id)
            if rp is None:
                return False
            rp.cancelled = True
            try:
                rp.proc.terminate()
            except Exception:
                pass
            return True

    def execute(
        self,
        *,
        device_id: str,
        command: str,
        cwd: str = "",
        confirmed: bool = False,
        biometric_verified: bool = False,
        timeout_sec: float = 20.0,
        exec_id: str = "",
    ) -> dict[str, Any]:
        clean = " ".join((command or "").strip().split())
        if not clean:
            return {"ok": False, "error": "Command cannot be empty."}
        if not biometric_verified:
            self.audit.log("remote_terminal_denied", LEVEL_PROTECTED, "missing_biometric", {"device_id": device_id})
            return {"ok": False, "error": "Biometric verification on your Android device is required for Remote Terminal."}

        val = validate_command(clean)
        if not val.allowed:
            self.audit.log("remote_terminal_blocked", LEVEL_PROTECTED, "blocked_by_validator", {"device_id": device_id, "command": clean[:120], "reason": val.reason})
            return {"ok": False, "allowed": False, "error": val.reason}

        if val.permission_level >= LEVEL_CONFIRMATION and not confirmed:
            return {
                "ok": False,
                "allowed": True,
                "confirmation_required": True,
                "permission_level": val.permission_level,
                "reason": val.reason,
                "error": f"Explicit confirmation required: {val.reason}",
            }

        argv = shlex.split(clean)
        exec_dir = os.path.expanduser(cwd.strip()) if cwd.strip() else os.path.expanduser("~")
        if not os.path.isdir(exec_dir):
            exec_dir = os.path.expanduser("~")

        clean_eid = " ".join((exec_id or "").strip().split())
        exec_id = clean_eid[:32] if clean_eid else f"term_{uuid.uuid4().hex[:10]}"
        proc = subprocess.Popen(
            argv,
            cwd=exec_dir,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        rp = _RunningProc(exec_id=exec_id, proc=proc)
        with self._lock:
            self._running[exec_id] = rp

        try:
            stdout, stderr = proc.communicate(timeout=max(2.0, min(60.0, timeout_sec)))
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, stderr = proc.communicate()
            rc = -1
            stderr = (stderr or "") + "\nCommand timed out."
        finally:
            with self._lock:
                self._running.pop(exec_id, None)

        if rp.cancelled:
            status = "cancelled"
        elif rc == 0:
            status = "ok"
        else:
            status = "error"

        entry = {
            "exec_id": exec_id,
            "command": clean,
            "cwd": exec_dir,
            "status": status,
            "returncode": rc,
            "stdout": (stdout or "")[:12000],
            "stderr": (stderr or "")[:4000],
            "timestamp": self.db.now_iso(),
        }
        with self._lock:
            self._history.append(entry)
        self.audit.log("remote_terminal_exec", val.permission_level, status, {"device_id": device_id, "command": clean[:120], "rc": rc})
        return {"ok": status == "ok", "allowed": True, **entry}
