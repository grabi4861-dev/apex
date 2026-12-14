"""Phone-to-laptop command security guard, idempotency cache, and remote confirmation bridge."""

from __future__ import annotations

import logging
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Optional

from core.conversation import ConversationService
from core.tool_router import LEVEL_CONFIRMATION, LEVEL_PROTECTED
from memory.database import DatabaseManager

logger = logging.getLogger("apex.remote.command_guard")

# Explicit dangerous raw-shell / destructive patterns blocked from direct phone text
_BLOCKED_RAW_SHELL_RE = re.compile(
    r"(\brm\s+-rf\b|\bmkfs\b|\bdd\s+if=|:\(\)\{\s*:\|\:&\s*\};:|\bsudo\s+su\b|>\s*/dev/sd|\bchmod\s+777\s+/)",
    re.IGNORECASE,
)


@dataclass
class PendingConfirmation:
    confirm_id: str
    device_id: str
    command_id: str
    action: str
    level: int
    details: dict[str, Any]
    event: threading.Event
    approved: bool = False


class RemoteCommandExecutor:
    """Executes authenticated phone commands through APEX Brain & ToolRouter with remote confirmation."""

    def __init__(
        self,
        service: ConversationService,
        db: DatabaseManager,
    ) -> None:
        self.service = service
        self.db = db
        self._lock = threading.RLock()
        self._pending_confirmations: dict[str, PendingConfirmation] = {}
        self._cancel_flags: dict[str, threading.Event] = {}
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ApexRemoteCmd")
        self.on_command_finished: Optional[Callable[[str, bool, str], None]] = None

    def get_command_record(self, command_id: str) -> Optional[dict[str, Any]]:
        with self.db._lock:
            conn = self.db.connect()
            row = conn.execute(
                """
                SELECT command_id, device_id, command_text, status, result_text, error_text, created_at, updated_at
                FROM remote_commands WHERE command_id = ?
                """,
                (command_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_recent_commands(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent remote commands ordered newest-first without sensitive credentials."""
        from datetime import datetime

        with self.db._lock:
            conn = self.db.connect()
            rows = conn.execute(
                """
                SELECT command_id, device_id, command_text, status, result_text, error_text, created_at, updated_at
                FROM remote_commands
                ORDER BY rowid DESC
                LIMIT ?
                """,
                (max(1, min(200, limit)),),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            dur_ms = 0
            try:
                t0 = datetime.fromisoformat(str(r["created_at"]))
                t1 = datetime.fromisoformat(str(r["updated_at"]))
                dur_ms = max(0, int((t1 - t0).total_seconds() * 1000))
            except Exception:
                pass
            out.append({
                "command_id": r["command_id"],
                "device_id": r["device_id"],
                "command_text": r["command_text"],
                "status": r["status"],
                "result_text": r["result_text"] or "",
                "error_text": r["error_text"] or "",
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "duration_ms": dur_ms,
            })
        return out

    def _upsert_command_record(
        self,
        command_id: str,
        device_id: str,
        command_text: str,
        status: str,
        result_text: str = "",
        error_text: str = "",
    ) -> None:
        now_iso = self.db.now_iso()
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO remote_commands
                (command_id, device_id, command_text, status, result_text, error_text, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(command_id) DO UPDATE SET
                    status = excluded.status,
                    result_text = excluded.result_text,
                    error_text = excluded.error_text,
                    updated_at = excluded.updated_at
                """,
                (command_id, device_id, command_text, status, result_text, error_text, now_iso, now_iso),
            )
            conn.commit()

    def cancel_command(self, command_id: str, device_id: str) -> bool:
        with self._lock:
            ev = self._cancel_flags.get(command_id)
            if ev is not None:
                ev.set()
            # Also deny any pending confirmation belonging to this command
            for pc in list(self._pending_confirmations.values()):
                if pc.command_id == command_id and pc.device_id == device_id:
                    pc.approved = False
                    pc.event.set()
            return ev is not None

    def resolve_confirmation(self, confirm_id: str, device_id: str, approved: bool) -> dict[str, Any]:
        with self._lock:
            pc = self._pending_confirmations.get(confirm_id)
            if pc is None:
                return {"ok": False, "error": "Confirmation request not found or already expired."}
            if pc.device_id != device_id:
                return {"ok": False, "error": "Device ID mismatch on confirmation."}
            pc.approved = bool(approved)
            pc.event.set()
            return {"ok": True, "confirm_id": confirm_id, "approved": pc.approved}

    def execute_command_sync(
        self,
        *,
        device_id: str,
        command_id: str,
        text: str,
        emit_event: Optional[Callable[[dict[str, Any]], None]] = None,
        timeout_sec: float = 90.0,
    ) -> dict[str, Any]:
        """Validate, deduplicate, execute through ApexBrain/ToolRouter, and return verified result."""
        cid = (command_id or "").strip() or f"cmd_{uuid.uuid4().hex[:16]}"
        clean_text = " ".join((text or "").strip().split())

        if not clean_text:
            return {"ok": False, "command_id": cid, "status": "failed", "error": "Empty command."}
        if len(clean_text) > 500:
            return {"ok": False, "command_id": cid, "status": "failed", "error": "Command exceeds maximum allowed length."}

        # Duplicate-command protection (idempotent replay)
        existing = self.get_command_record(cid)
        if existing is not None:
            return {
                "ok": existing["status"] == "completed",
                "duplicate": True,
                "command_id": cid,
                "status": existing["status"],
                "response": existing["result_text"],
                "error": existing["error_text"] or None,
            }

        if _BLOCKED_RAW_SHELL_RE.search(clean_text):
            err = "Blocked potentially destructive shell pattern from remote phone command."
            self._upsert_command_record(cid, device_id, clean_text, "denied", error_text=err)
            self.service.tool_router._audit("remote_command_blocked", LEVEL_PROTECTED, "blocked_shell_pattern", {"device_id": device_id, "text": clean_text[:120]})
            return {"ok": False, "command_id": cid, "status": "denied", "error": err}

        if self.service.tool_router.emergency_stopped:
            err = "APEX Emergency Stop is active on the laptop."
            self._upsert_command_record(cid, device_id, clean_text, "denied", error_text=err)
            return {"ok": False, "command_id": cid, "status": "denied", "error": err}

        cancel_ev = threading.Event()
        with self._lock:
            self._cancel_flags[cid] = cancel_ev

        self._upsert_command_record(cid, device_id, clean_text, "executing")
        if emit_event:
            emit_event({"type": "command_status", "command_id": cid, "status": "executing", "message": "Executing on laptop..."})

        def _remote_confirm(action: str, level: int, details: dict[str, Any]) -> bool:
            if emit_event is None:
                # Without a real-time confirmation channel, sensitive Level 2/3 actions cannot be silently approved
                return False
            confirm_id = f"cfm_{uuid.uuid4().hex[:14]}"
            ev = threading.Event()
            pc = PendingConfirmation(
                confirm_id=confirm_id,
                device_id=device_id,
                command_id=cid,
                action=action,
                level=level,
                details=details,
                event=ev,
            )
            with self._lock:
                self._pending_confirmations[confirm_id] = pc
            self._upsert_command_record(cid, device_id, clean_text, "awaiting_confirmation")
            emit_event({
                "type": "confirmation_required",
                "confirm_id": confirm_id,
                "command_id": cid,
                "action": action,
                "level": level,
                "details": details,
                "message": f"Confirm sensitive laptop action: {action}",
            })
            try:
                approved_now = ev.wait(timeout=60.0)
                return bool(approved_now and pc.approved)
            finally:
                with self._lock:
                    self._pending_confirmations.pop(confirm_id, None)

        try:
            with self.service.tool_router.use_confirmation_callback(_remote_confirm):
                _conv, _u, _a, reply = self.service.send_message(
                    user_text=clean_text,
                    is_voice=True,
                    voice_transcript=clean_text,
                    cancel_check=cancel_ev.is_set,
                )

            if reply.error == "cancelled" or cancel_ev.is_set():
                self._upsert_command_record(cid, device_id, clean_text, "cancelled", result_text=reply.text)
                return {
                    "ok": False,
                    "command_id": cid,
                    "status": "cancelled",
                    "response": reply.text,
                    "error": "Command cancelled.",
                }

            tools_summary = [
                {"tool": t.tool_name, "success": t.success, "error": t.error}
                for t in reply.tool_events
            ]
            any_tool_failed = any(not t.success for t in reply.tool_events)
            ok = not bool(reply.error) and not (reply.tool_events and all(not t.success for t in reply.tool_events))
            status = "completed" if ok else "failed"
            err_msg = reply.error or ("; ".join(t.error for t in reply.tool_events if t.error) if any_tool_failed and not ok else "")
            self._upsert_command_record(cid, device_id, clean_text, status, result_text=reply.text, error_text=err_msg)
            if self.on_command_finished is not None:
                try:
                    self.on_command_finished(clean_text, ok, err_msg or reply.text)
                except Exception:
                    pass
            return {
                "ok": ok,
                "command_id": cid,
                "status": status,
                "response": reply.text,
                "tools": tools_summary,
                "error": err_msg or None,
            }
        except Exception as exc:
            logger.exception("Remote command execution failed")
            err = f"Execution error: {exc}"
            self._upsert_command_record(cid, device_id, clean_text, "failed", error_text=err)
            if self.on_command_finished is not None:
                try:
                    self.on_command_finished(clean_text, False, err)
                except Exception:
                    pass
            return {"ok": False, "command_id": cid, "status": "failed", "error": err}
        finally:
            with self._lock:
                self._cancel_flags.pop(cid, None)

    def submit_async(
        self,
        *,
        device_id: str,
        command_id: str,
        text: str,
        emit_event: Callable[[dict[str, Any]], None],
    ) -> None:
        def _worker() -> None:
            res = self.execute_command_sync(
                device_id=device_id,
                command_id=command_id,
                text=text,
                emit_event=emit_event,
            )
            emit_event({"type": "command_result", **res})

        self._pool.submit(_worker)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False)
