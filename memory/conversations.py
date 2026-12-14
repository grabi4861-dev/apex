"""Conversation and message persistence in SQLite."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

from memory.database import DatabaseManager


@dataclass
class ConversationRecord:
    id: int
    title: str
    mode: str
    is_pinned: bool
    is_archived: bool
    summary: str
    local_date: str
    created_at: str
    updated_at: str


@dataclass
class MessageRecord:
    id: int
    conversation_id: int
    role: str
    content: str
    mode: str
    is_voice: bool
    voice_transcript: str
    local_date: str
    created_at: str
    metadata: dict[str, Any]


class ConversationStore:
    """CRUD operations for daily conversations, messages, search, and export."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create_conversation(self, title: str = "New Conversation", mode: str = "companion") -> ConversationRecord:
        now = self.db.now_iso()
        local_date = self.db.today_local()
        with self.db._lock:
            conn = self.db.connect()
            cur = conn.execute(
                """
                INSERT INTO conversations (title, mode, is_pinned, is_archived, summary, local_date, created_at, updated_at)
                VALUES (?, ?, 0, 0, '', ?, ?, ?)
                """,
                (title.strip() or "New Conversation", mode, local_date, now, now),
            )
            conn.commit()
            conv_id = int(cur.lastrowid)
        return self.get_conversation(conv_id)  # type: ignore[return-value]

    def get_conversation(self, conversation_id: int) -> Optional[ConversationRecord]:
        with self.db._lock:
            conn = self.db.connect()
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            return self._row_to_conv(row) if row else None

    def list_conversations(
        self,
        include_archived: bool = False,
        search_query: str = "",
        limit: int = 100,
    ) -> list[ConversationRecord]:
        query = search_query.strip()
        with self.db._lock:
            conn = self.db.connect()
            if query:
                like = f"%{query}%"
                sql = """
                    SELECT DISTINCT c.*
                    FROM conversations c
                    LEFT JOIN messages m ON m.conversation_id = c.id
                    WHERE (? = 1 OR c.is_archived = 0)
                      AND (c.title LIKE ? OR c.summary LIKE ? OR m.content LIKE ?)
                    ORDER BY c.is_pinned DESC, c.updated_at DESC
                    LIMIT ?
                """
                rows = conn.execute(
                    sql,
                    (1 if include_archived else 0, like, like, like, limit),
                ).fetchall()
            else:
                sql = """
                    SELECT * FROM conversations
                    WHERE (? = 1 OR is_archived = 0)
                    ORDER BY is_pinned DESC, updated_at DESC
                    LIMIT ?
                """
                rows = conn.execute(
                    sql,
                    (1 if include_archived else 0, limit),
                ).fetchall()
            return [self._row_to_conv(r) for r in rows]

    def rename_conversation(self, conversation_id: int, new_title: str) -> None:
        clean = new_title.strip()
        if not clean:
            return
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (clean, self.db.now_iso(), conversation_id),
            )
            conn.commit()

    def set_pinned(self, conversation_id: int, pinned: bool) -> None:
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                "UPDATE conversations SET is_pinned = ?, updated_at = ? WHERE id = ?",
                (1 if pinned else 0, self.db.now_iso(), conversation_id),
            )
            conn.commit()

    def set_archived(self, conversation_id: int, archived: bool) -> None:
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                "UPDATE conversations SET is_archived = ?, updated_at = ? WHERE id = ?",
                (1 if archived else 0, self.db.now_iso(), conversation_id),
            )
            conn.commit()

    def update_summary(self, conversation_id: int, summary: str) -> None:
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                "UPDATE conversations SET summary = ?, updated_at = ? WHERE id = ?",
                (summary.strip(), self.db.now_iso(), conversation_id),
            )
            conn.commit()

    def delete_conversation(self, conversation_id: int) -> bool:
        with self.db._lock:
            conn = self.db.connect()
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            conn.commit()
            return cur.rowcount > 0

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        mode: str = "companion",
        is_voice: bool = False,
        voice_transcript: str = "",
        metadata: Optional[dict[str, Any]] = None,
    ) -> MessageRecord:
        now = self.db.now_iso()
        local_date = self.db.today_local()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self.db._lock:
            conn = self.db.connect()
            cur = conn.execute(
                """
                INSERT INTO messages (
                    conversation_id, role, content, mode, is_voice,
                    voice_transcript, local_date, created_at, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    role,
                    content,
                    mode,
                    1 if is_voice else 0,
                    voice_transcript,
                    local_date,
                    now,
                    meta_json,
                ),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ?, mode = ? WHERE id = ?",
                (now, mode, conversation_id),
            )
            conn.commit()
            msg_id = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
        return self._row_to_msg(row)

    def get_messages(self, conversation_id: int, limit: int = 200) -> list[MessageRecord]:
        with self.db._lock:
            conn = self.db.connect()
            rows = conn.execute(
                """
                SELECT * FROM messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (conversation_id, limit),
            ).fetchall()
            return [self._row_to_msg(r) for r in rows]

    def export_conversation_markdown(self, conversation_id: int) -> str:
        conv = self.get_conversation(conversation_id)
        if not conv:
            return ""
        msgs = self.get_messages(conversation_id, limit=2000)
        lines = [
            f"# {conv.title}",
            f"- Mode: {conv.mode}",
            f"- Created: {conv.created_at}",
            f"- Updated: {conv.updated_at}",
            "",
        ]
        if conv.summary:
            lines.extend(["## Summary", conv.summary, ""])
        lines.append("## Transcript")
        for m in msgs:
            speaker = "LinuxSujith" if m.role == "user" else "APEX"
            voice_tag = " [voice]" if m.is_voice else ""
            lines.append(f"### {speaker}{voice_tag} ({m.created_at})")
            lines.append(m.content)
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _row_to_conv(row: Any) -> ConversationRecord:
        return ConversationRecord(
            id=int(row["id"]),
            title=str(row["title"]),
            mode=str(row["mode"]),
            is_pinned=bool(row["is_pinned"]),
            is_archived=bool(row["is_archived"]),
            summary=str(row["summary"] or ""),
            local_date=str(row["local_date"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _row_to_msg(row: Any) -> MessageRecord:
        try:
            meta = json.loads(row["metadata_json"] or "{}")
        except json.JSONDecodeError:
            meta = {}
        return MessageRecord(
            id=int(row["id"]),
            conversation_id=int(row["conversation_id"]),
            role=str(row["role"]),
            content=str(row["content"]),
            mode=str(row["mode"]),
            is_voice=bool(row["is_voice"]),
            voice_transcript=str(row["voice_transcript"] or ""),
            local_date=str(row["local_date"]),
            created_at=str(row["created_at"]),
            metadata=meta,
        )
