"""Audit log reader & exporter backed by SQLite audit_logs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from memory.database import DatabaseManager


@dataclass(frozen=True)
class AuditLogEntry:
    id: int
    timestamp: str
    action: str
    permission_level: int
    status: str
    details: dict[str, Any]


class AuditLogStore:
    """Reads security audit events written by ToolRouter and security modules."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def log(self, action: str, permission_level: int, status: str, details: dict[str, Any] | None = None) -> None:
        payload = json.dumps(details or {}, ensure_ascii=False)
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO audit_logs (timestamp, action, permission_level, status, details_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (self.db.now_iso(), action, int(permission_level), status, payload),
            )
            conn.commit()

    def list_recent(self, limit: int = 100) -> list[AuditLogEntry]:
        with self.db._lock:
            conn = self.db.connect()
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
                (max(1, min(500, limit)),),
            ).fetchall()
        out: list[AuditLogEntry] = []
        for r in rows:
            try:
                details = json.loads(r["details_json"] or "{}")
            except json.JSONDecodeError:
                details = {}
            out.append(
                AuditLogEntry(
                    id=int(r["id"]),
                    timestamp=str(r["timestamp"]),
                    action=str(r["action"]),
                    permission_level=int(r["permission_level"]),
                    status=str(r["status"]),
                    details=details,
                )
            )
        return out
