"""SQLite database manager for APEX with strict separation between daily history and persistent memory."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- Daily Conversation History (Subject to Asia/Kolkata midnight auto-deletion when enabled)
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'companion',
    is_pinned INTEGER NOT NULL DEFAULT 0,
    is_archived INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    local_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'companion',
    is_voice INTEGER NOT NULL DEFAULT 0,
    voice_transcript TEXT NOT NULL DEFAULT '',
    local_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER,
    message_id INTEGER,
    file_path TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'temp',
    local_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE,
    FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
);

-- Persistent Personal Memory (NEVER auto-deleted at midnight)
CREATE TABLE IF NOT EXISTS personal_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_key TEXT NOT NULL UNIQUE,
    mem_value TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'preference',
    approved_by_user INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Security Audit Logs
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    permission_level INTEGER NOT NULL,
    status TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}'
);

-- Persistent App State (e.g., last_cleanup_date, auto_cleanup_enabled)
CREATE TABLE IF NOT EXISTS app_state (
    state_key TEXT PRIMARY KEY,
    state_value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Paired Android Remote Devices (stores SHA-256 token hash only, never plaintext token)
CREATE TABLE IF NOT EXISTS paired_devices (
    device_id TEXT PRIMARY KEY,
    device_name TEXT NOT NULL,
    device_model TEXT NOT NULL DEFAULT '',
    token_hash TEXT NOT NULL,
    session_expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);

-- Laptop Health Alert Queue & History (persists pending alerts when phone is offline)
CREATE TABLE IF NOT EXISTS health_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    metric_value TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    delivered_devices_json TEXT NOT NULL DEFAULT '[]'
);

-- Remote Command Idempotency & Audit Trail
CREATE TABLE IF NOT EXISTS remote_commands (
    command_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    command_text TEXT NOT NULL,
    status TEXT NOT NULL,
    result_text TEXT NOT NULL DEFAULT '',
    error_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Proactive Automation Jobs & Triggers (persist across restarts)
CREATE TABLE IF NOT EXISTS automation_jobs (
    job_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    schedule_type TEXT NOT NULL,      -- daily | weekly | once | interval | battery_low | storage_low | temp_high | network_up
    schedule_spec TEXT NOT NULL,      -- e.g., '07:00', 'mon@09:00', '60m', '20', ISO timestamp
    action_type TEXT NOT NULL,        -- prepare_news | system_summary | security_check | break_reminder | notification | safe_tool
    action_payload TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT NOT NULL DEFAULT '',
    next_run_at TEXT NOT NULL DEFAULT '',
    run_count INTEGER NOT NULL DEFAULT 0,
    systemd_unit TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automation_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    job_name TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    duration_ms REAL NOT NULL DEFAULT 0.0,
    executed_at TEXT NOT NULL
);

-- Customizable Quick-Macro Deck (registered actions only)
CREATE TABLE IF NOT EXISTS quick_macros (
    macro_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    action_kind TEXT NOT NULL,        -- app | folder | browser | command | power | system | news | vision
    action_target TEXT NOT NULL,
    permission_level INTEGER NOT NULL DEFAULT 1,
    requires_confirmation INTEGER NOT NULL DEFAULT 0,
    is_builtin INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 100,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_conversations_updated ON conversations(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_conversations_local_date ON conversations(local_date);
CREATE INDEX IF NOT EXISTS idx_messages_conv_id ON messages(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_messages_local_date ON messages(local_date);
CREATE INDEX IF NOT EXISTS idx_health_alerts_created ON health_alerts(id DESC);
CREATE INDEX IF NOT EXISTS idx_remote_commands_updated ON remote_commands(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_automation_runs_time ON automation_runs(id DESC);
"""


class DatabaseManager:
    """Thread-safe SQLite manager with timezone-aware timestamps."""

    def __init__(self, db_path: Path, timezone_name: str = "Asia/Kolkata") -> None:
        self.db_path = Path(db_path)
        self.timezone = ZoneInfo(timezone_name)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    def now_iso(self) -> str:
        """Return current timestamp in configured local timezone (ISO-8601)."""
        return datetime.now(self.timezone).isoformat(timespec="seconds")

    def today_local(self) -> str:
        """Return current YYYY-MM-DD date in configured local timezone."""
        return datetime.now(self.timezone).date().isoformat()

    def connect(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
                self._conn = sqlite3.connect(
                    str(self.db_path),
                    check_same_thread=False,
                    timeout=15.0,
                )
                self._conn.row_factory = sqlite3.Row
                self._conn.execute("PRAGMA foreign_keys = ON;")
            return self._conn

    def initialize(self) -> None:
        """Create tables and indexes if they do not exist."""
        with self._lock:
            conn = self.connect()
            conn.executescript(SCHEMA_SQL)
            conn.commit()

    def get_state(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            conn = self.connect()
            row = conn.execute(
                "SELECT state_value FROM app_state WHERE state_key = ?",
                (key,),
            ).fetchone()
            return row["state_value"] if row else default

    def set_state(self, key: str, value: str) -> None:
        with self._lock:
            conn = self.connect()
            conn.execute(
                """
                INSERT INTO app_state (state_key, state_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(state_key) DO UPDATE SET
                    state_value = excluded.state_value,
                    updated_at = excluded.updated_at
                """,
                (key, value, self.now_iso()),
            )
            conn.commit()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
