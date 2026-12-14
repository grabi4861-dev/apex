"""Persistent personal memory (user-approved preferences and facts — immune to daily auto-deletion)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from memory.database import DatabaseManager


@dataclass(frozen=True)
class PersonalMemoryEntry:
    id: int
    key: str
    value: str
    category: str
    approved_by_user: bool
    created_at: str
    updated_at: str


class PersonalMemoryStore:
    """Stores explicitly user-approved preferences that persist across days."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def upsert_memory(
        self,
        key: str,
        value: str,
        category: str = "preference",
        approved_by_user: bool = True,
    ) -> PersonalMemoryEntry:
        clean_key = key.strip().lower().replace(" ", "_")
        clean_val = value.strip()
        if not clean_key or not clean_val:
            raise ValueError("Personal memory key and value must be non-empty.")
        now = self.db.now_iso()
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO personal_memory (mem_key, mem_value, category, approved_by_user, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(mem_key) DO UPDATE SET
                    mem_value = excluded.mem_value,
                    category = excluded.category,
                    approved_by_user = excluded.approved_by_user,
                    updated_at = excluded.updated_at
                """,
                (clean_key, clean_val, category.strip() or "preference", 1 if approved_by_user else 0, now, now),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM personal_memory WHERE mem_key = ?",
                (clean_key,),
            ).fetchone()
        return self._row_to_entry(row)

    def list_memories(self, approved_only: bool = True) -> list[PersonalMemoryEntry]:
        with self.db._lock:
            conn = self.db.connect()
            if approved_only:
                rows = conn.execute(
                    "SELECT * FROM personal_memory WHERE approved_by_user = 1 ORDER BY updated_at DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM personal_memory ORDER BY updated_at DESC"
                ).fetchall()
            return [self._row_to_entry(r) for r in rows]

    def get_prompt_pairs(self) -> list[tuple[str, str]]:
        return [(e.key, e.value) for e in self.list_memories(approved_only=True)]

    def delete_memory(self, mem_key: str) -> bool:
        clean_key = mem_key.strip().lower().replace(" ", "_")
        with self.db._lock:
            conn = self.db.connect()
            cur = conn.execute("DELETE FROM personal_memory WHERE mem_key = ?", (clean_key,))
            conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def _row_to_entry(row: Any) -> PersonalMemoryEntry:
        return PersonalMemoryEntry(
            id=int(row["id"]),
            key=str(row["mem_key"]),
            value=str(row["mem_value"]),
            category=str(row["category"]),
            approved_by_user=bool(row["approved_by_user"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )
