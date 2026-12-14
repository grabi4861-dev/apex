"""Controlled tool router with schema validation, permission enforcement, and audit logging."""

from __future__ import annotations

import json
import logging
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Optional

from core.ai_provider import ToolDefinition
from memory.database import DatabaseManager

logger = logging.getLogger("apex.core.tool_router")

# Permission levels matching Section 14 of the specification
LEVEL_NORMAL = 1
LEVEL_CONFIRMATION = 2
LEVEL_PROTECTED = 3


@dataclass
class RegisteredTool:
    definition: ToolDefinition
    handler: Callable[[dict[str, Any]], dict[str, Any]]


@dataclass
class ToolExecutionResult:
    tool_name: str
    success: bool
    permission_level: int
    data: dict[str, Any]
    error: Optional[str] = None


ConfirmationCallback = Callable[[str, int, dict[str, Any]], bool]


class ToolRouter:
    """Validates, authorizes, audits, and executes structured APEX tools."""

    def __init__(
        self,
        db: Optional[DatabaseManager] = None,
        confirmation_callback: Optional[ConfirmationCallback] = None,
    ) -> None:
        self._tools: dict[str, RegisteredTool] = {}
        self._db = db
        self._confirmation_callback = confirmation_callback
        self._thread_local = threading.local()
        self.emergency_stopped = False

    def set_confirmation_callback(self, cb: Optional[ConfirmationCallback]) -> None:
        self._confirmation_callback = cb

    def _active_confirmation_callback(self) -> Optional[ConfirmationCallback]:
        override = getattr(self._thread_local, "confirmation_callback", None)
        return override if override is not None else self._confirmation_callback

    @contextmanager
    def use_confirmation_callback(self, cb: Optional[ConfirmationCallback]) -> Iterator[None]:
        """Temporarily override confirmation handler on the current worker thread (e.g. for remote phone confirmations)."""
        prev = getattr(self._thread_local, "confirmation_callback", None)
        self._thread_local.confirmation_callback = cb
        try:
            yield
        finally:
            self._thread_local.confirmation_callback = prev

    def request_confirmation(self, action: str, level: int, details: dict[str, Any]) -> bool:
        """Explicitly request user confirmation for dynamic-tier operations (Level 2/3)."""
        if self.emergency_stopped:
            self._audit(action, level, "blocked_emergency_stop", details)
            return False
        if level < LEVEL_CONFIRMATION:
            return True
        cb = self._active_confirmation_callback()
        if cb is None:
            self._audit(action, level, "denied_no_confirmation_handler", details)
            return False
        approved = bool(cb(action, level, details))
        self._audit(action, level, "approved_dynamic" if approved else "denied_by_user", details)
        return approved

    def register(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
        handler: Callable[[dict[str, Any]], dict[str, Any]],
        permission_level: int = LEVEL_NORMAL,
    ) -> None:
        if permission_level not in (LEVEL_NORMAL, LEVEL_CONFIRMATION, LEVEL_PROTECTED):
            raise ValueError(f"Invalid permission level: {permission_level}")
        definition = ToolDefinition(
            name=name,
            description=description,
            parameters=parameters,
            permission_level=permission_level,
        )
        self._tools[name] = RegisteredTool(definition=definition, handler=handler)

    def get_definitions(self) -> list[ToolDefinition]:
        return [t.definition for t in self._tools.values()]

    def list_tool_names(self) -> list[str]:
        return sorted(self._tools.keys())

    def execute(self, name: str, arguments: dict[str, Any] | None = None) -> ToolExecutionResult:
        args = dict(arguments or {})

        if self.emergency_stopped:
            self._audit(name, LEVEL_PROTECTED, "blocked_emergency_stop", args)
            return ToolExecutionResult(
                tool_name=name,
                success=False,
                permission_level=LEVEL_PROTECTED,
                data={},
                error="Emergency stop is active. Tool execution is halted.",
            )

        tool = self._tools.get(name)
        if tool is None:
            self._audit(name, LEVEL_PROTECTED, "rejected_unknown_tool", args)
            return ToolExecutionResult(
                tool_name=name,
                success=False,
                permission_level=LEVEL_PROTECTED,
                data={},
                error=f"Tool '{name}' is not registered in the APEX tool router.",
            )

        level = tool.definition.permission_level

        # Enforce required parameters from schema
        required = tool.definition.parameters.get("required", [])
        missing = [req for req in required if req not in args or args[req] is None]
        if missing:
            self._audit(name, level, "rejected_invalid_args", {"missing": missing})
            return ToolExecutionResult(
                tool_name=name,
                success=False,
                permission_level=level,
                data={},
                error=f"Missing required argument(s) for '{name}': {', '.join(missing)}",
            )

        # Level 2 & Level 3 require explicit confirmation
        if level >= LEVEL_CONFIRMATION:
            cb = self._active_confirmation_callback()
            if cb is None:
                self._audit(name, level, "denied_no_confirmation_handler", args)
                return ToolExecutionResult(
                    tool_name=name,
                    success=False,
                    permission_level=level,
                    data={},
                    error=f"Action '{name}' (Permission Level {level}) requires user confirmation, which is currently unavailable.",
                )
            approved = bool(cb(name, level, args))
            if not approved:
                self._audit(name, level, "denied_by_user", args)
                return ToolExecutionResult(
                    tool_name=name,
                    success=False,
                    permission_level=level,
                    data={},
                    error=f"Action '{name}' was declined by the user.",
                )

        try:
            result = tool.handler(args)
            if not isinstance(result, dict):
                result = {"result": result}
            self._audit(name, level, "executed", args)
            return ToolExecutionResult(
                tool_name=name,
                success=True,
                permission_level=level,
                data=result,
            )
        except Exception as exc:
            logger.exception("Tool '%s' raised an exception", name)
            self._audit(name, level, "failed", {"error": str(exc)})
            return ToolExecutionResult(
                tool_name=name,
                success=False,
                permission_level=level,
                data={},
                error=f"Tool '{name}' failed: {exc}",
            )

    def _audit(self, action: str, permission_level: int, status: str, details: dict[str, Any]) -> None:
        if self._db is None:
            return
        try:
            with self._db._lock:
                conn = self._db.connect()
                conn.execute(
                    """
                    INSERT INTO audit_logs (timestamp, action, permission_level, status, details_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        self._db.now_iso(),
                        action,
                        permission_level,
                        status,
                        json.dumps(details, ensure_ascii=False, default=str),
                    ),
                )
                conn.commit()
        except Exception:
            logger.warning("Failed to write audit log for %s", action)
