"""Registered Quick-Macro Deck store and safe executor (no arbitrary hidden shell commands)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from core.conversation import ConversationService
from core.tool_router import LEVEL_CONFIRMATION, LEVEL_NORMAL, LEVEL_PROTECTED
from memory.database import DatabaseManager

ALLOWED_MACRO_KINDS = frozenset({"app", "folder", "browser", "system", "news", "power", "vision"})

BUILTIN_MACROS: tuple[dict[str, Any], ...] = (
    {"macro_id": "m_open_chrome", "title": "Open Chrome", "category": "apps", "action_kind": "app", "action_target": "Google Chrome", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 1},
    {"macro_id": "m_open_antigravity", "title": "Open Antigravity", "category": "apps", "action_kind": "app", "action_target": "Antigravity", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 2},
    {"macro_id": "m_open_terminal", "title": "Open Terminal", "category": "apps", "action_kind": "app", "action_target": "Terminal", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 3},
    {"macro_id": "m_open_files", "title": "Open Files", "category": "apps", "action_kind": "app", "action_target": "Files", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 4},
    {"macro_id": "m_open_downloads", "title": "Open Downloads", "category": "folders", "action_kind": "folder", "action_target": "Downloads", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 5},
    {"macro_id": "m_open_youtube", "title": "Open YouTube", "category": "web", "action_kind": "browser", "action_target": "youtube", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 6},
    {"macro_id": "m_open_gmail", "title": "Open Gmail", "category": "web", "action_kind": "browser", "action_target": "gmail", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 7},
    {"macro_id": "m_lock_laptop", "title": "Lock Laptop", "category": "power", "action_kind": "power", "action_target": "lock", "permission_level": LEVEL_CONFIRMATION, "requires_confirmation": True, "sort_order": 8},
    {"macro_id": "m_system_info", "title": "Show System Information", "category": "system", "action_kind": "system", "action_target": "all", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 9},
    {"macro_id": "m_check_battery", "title": "Check Battery", "category": "system", "action_kind": "system", "action_target": "battery", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 10},
    {"macro_id": "m_create_news", "title": "Create Today's News", "category": "news", "action_kind": "news", "action_target": "create_today", "permission_level": LEVEL_NORMAL, "requires_confirmation": False, "sort_order": 11},
    {"macro_id": "m_shutdown_laptop", "title": "Shut Down Laptop", "category": "power", "action_kind": "power", "action_target": "shutdown", "permission_level": LEVEL_PROTECTED, "requires_confirmation": True, "sort_order": 12},
)


@dataclass(frozen=True)
class QuickMacro:
    macro_id: str
    title: str
    category: str
    action_kind: str
    action_target: str
    permission_level: int
    requires_confirmation: bool
    is_builtin: bool
    sort_order: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "macro_id": self.macro_id,
            "title": self.title,
            "category": self.category,
            "action_kind": self.action_kind,
            "action_target": self.action_target,
            "permission_level": self.permission_level,
            "requires_confirmation": self.requires_confirmation,
            "is_builtin": self.is_builtin,
            "sort_order": self.sort_order,
        }


class QuickMacroManager:
    """Persists registered quick macros and runs them strictly through ToolRouter."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self.ensure_builtins()

    def ensure_builtins(self) -> None:
        now = self.db.now_iso()
        with self.db._lock:
            conn = self.db.connect()
            for m in BUILTIN_MACROS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO quick_macros
                    (macro_id, title, category, action_kind, action_target, permission_level, requires_confirmation, is_builtin, sort_order, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        m["macro_id"],
                        m["title"],
                        m["category"],
                        m["action_kind"],
                        m["action_target"],
                        m["permission_level"],
                        1 if m["requires_confirmation"] else 0,
                        m["sort_order"],
                        now,
                    ),
                )
            conn.commit()

    def list_macros(self) -> list[QuickMacro]:
        with self.db._lock:
            conn = self.db.connect()
            rows = conn.execute(
                "SELECT * FROM quick_macros ORDER BY sort_order ASC, created_at ASC"
            ).fetchall()
        return [
            QuickMacro(
                macro_id=r["macro_id"],
                title=r["title"],
                category=r["category"],
                action_kind=r["action_kind"],
                action_target=r["action_target"],
                permission_level=int(r["permission_level"]),
                requires_confirmation=bool(r["requires_confirmation"]),
                is_builtin=bool(r["is_builtin"]),
                sort_order=int(r["sort_order"]),
            )
            for r in rows
        ]

    def create_macro(
        self,
        *,
        title: str,
        action_kind: str,
        action_target: str,
        category: str = "custom",
        requires_confirmation: bool = False,
    ) -> QuickMacro:
        clean_title = " ".join(title.strip().split())[:60]
        kind = action_kind.strip().lower()
        target = action_target.strip()[:120]
        if not clean_title or not target:
            raise ValueError("Macro title and target are required.")
        if kind not in ALLOWED_MACRO_KINDS:
            raise ValueError(f"Unsupported macro action_kind '{action_kind}'.")
        perm = LEVEL_PROTECTED if (kind == "power" and target in ("shutdown", "restart")) else (
            LEVEL_CONFIRMATION if (requires_confirmation or kind in ("power", "vision")) else LEVEL_NORMAL
        )
        mid = f"m_custom_{uuid.uuid4().hex[:10]}"
        now = self.db.now_iso()
        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO quick_macros
                (macro_id, title, category, action_kind, action_target, permission_level, requires_confirmation, is_builtin, sort_order, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, 200, ?)
                """,
                (mid, clean_title, category.strip() or "custom", kind, target, perm, 1 if perm >= LEVEL_CONFIRMATION else 0, now),
            )
            conn.commit()
        return next(m for m in self.list_macros() if m.macro_id == mid)

    def delete_macro(self, macro_id: str) -> bool:
        with self.db._lock:
            conn = self.db.connect()
            cur = conn.execute("DELETE FROM quick_macros WHERE macro_id = ? AND is_builtin = 0", (macro_id,))
            conn.commit()
            return cur.rowcount > 0

    def execute_macro(self, macro_id: str, service: ConversationService) -> dict[str, Any]:
        macro = next((m for m in self.list_macros() if m.macro_id == macro_id), None)
        if macro is None:
            return {"ok": False, "error": "Macro not found."}

        kind = macro.action_kind
        tgt = macro.action_target

        if kind == "app":
            if tgt.lower() == "terminal":
                res = service.tool_router.execute("open_terminal", {})
            else:
                res = service.tool_router.execute("open_application", {"app_name": tgt})
            return {"ok": res.success, "macro": macro.to_dict(), "data": res.data, "error": res.error, "message": f"Launched {tgt}." if res.success else (res.error or f"Failed {tgt}")}

        if kind == "folder":
            res = service.tool_router.execute("open_folder", {"folder": tgt})
            return {"ok": res.success, "macro": macro.to_dict(), "data": res.data, "error": res.error, "message": f"Opened {tgt} folder." if res.success else res.error}

        if kind == "browser":
            if tgt.lower() == "youtube":
                res = service.tool_router.execute("open_youtube", {})
            elif tgt.lower() == "gmail":
                res = service.tool_router.execute("gmail_open_and_inspect", {})
            else:
                res = service.tool_router.execute("browser_open_url", {"url": tgt})
            return {"ok": res.success, "macro": macro.to_dict(), "data": res.data, "error": res.error, "message": f"Opened {macro.title}." if res.success else res.error}

        if kind == "system":
            res = service.tool_router.execute("get_laptop_health_report", {"scope": tgt})
            if not res.success:
                return {"ok": False, "macro": macro.to_dict(), "error": res.error}
            if tgt == "battery":
                bat = res.data.get("battery") or {}
                msg = f"Battery: {bat.get('percent')}% ({bat.get('state')})" if bat.get("available") else str(bat.get("message") or "Battery N/A")
            else:
                cpu = (res.data.get("cpu") or {}).get("percent", "--")
                mem = res.data.get("memory") or {}
                msg = f"CPU {cpu}%, RAM {mem.get('percent')}% ({mem.get('used_gb')}/{mem.get('total_gb')} GB)"
            return {"ok": True, "macro": macro.to_dict(), "data": res.data, "message": msg}

        if kind == "news":
            res = service.tool_router.execute("create_news_document", {"category": "All", "open_in_editor": True})
            return {"ok": res.success and bool(res.data.get("ok")), "macro": macro.to_dict(), "data": res.data, "error": res.error or res.data.get("error"), "message": f"Created {res.data.get('filename', 'news document')}." if res.success else res.error}

        if kind == "power":
            if tgt == "lock":
                res = service.tool_router.execute("lock_screen", {})
                return {"ok": res.success, "macro": macro.to_dict(), "data": res.data, "error": res.error, "message": "Laptop screen locked." if res.success else res.error}
            if tgt == "shutdown":
                res = service.tool_router.execute("shutdown_system", {})
                return {"ok": res.success, "macro": macro.to_dict(), "data": res.data, "error": res.error, "message": str(res.data.get("message") or "Shutdown initiated.") if res.success else res.error}
            if tgt == "restart":
                res = service.tool_router.execute("restart_system", {})
                return {"ok": res.success, "macro": macro.to_dict(), "data": res.data, "error": res.error, "message": str(res.data.get("message") or "Restart initiated.") if res.success else res.error}

        if kind == "vision":
            res = service.tool_router.execute("screen_vision_inspect", {"allow_screenshot": True})
            return {"ok": res.success, "macro": macro.to_dict(), "data": res.data, "error": res.error, "message": "Screen inspected." if res.success else res.error}

        return {"ok": False, "error": f"Unsupported macro kind: {kind}"}
