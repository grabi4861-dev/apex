"""Offline Local Brain fallback for deterministic local reasoning when cloud AI is unavailable."""

from __future__ import annotations

import ast
import operator
import re
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from core.tool_router import ToolExecutionResult

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval_math_expr(expr: str) -> Optional[float]:
    try:
        node = ast.parse(expr, mode="eval").body
    except SyntaxError:
        return None

    def _eval(n: ast.AST) -> float:
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _SAFE_OPS:
            return float(_SAFE_OPS[type(n.op)](_eval(n.left), _eval(n.right)))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _SAFE_OPS:
            return float(_SAFE_OPS[type(n.op)](_eval(n.operand)))
        raise ValueError("Unsupported expression")

    try:
        val = _eval(node)
        return val
    except Exception:
        return None


def try_local_offline_answer(user_text: str, service: Any) -> Optional[tuple[str, list[ToolExecutionResult]]]:
    """Handle supported local queries without internet or Gemini API access."""
    clean = " ".join((user_text or "").strip().split())
    if not clean:
        return None
    low = clean.lower().rstrip("?!.")

    # 1. Local Date & Time
    if any(p in low for p in ("what time is it", "current time", "what is the time", "what is today's date", "today's date", "current date", "what day is it")):
        tz_name = getattr(getattr(service, "settings", None), "timezone", "Asia/Kolkata")
        now = datetime.now(ZoneInfo(tz_name))
        res = service.tool_router.execute("get_current_datetime", {})
        return f"It is {now.strftime('%I:%M %p')} on {now.strftime('%A, %d %B %Y')} ({tz_name}).", [res]

    # 2. Full System Health Summary
    if any(p in low for p in ("system status", "system information", "laptop health", "check system", "how is my laptop")):
        res = service.tool_router.execute("get_laptop_health_report", {"scope": "all"})
        if res.success:
            d = res.data or {}
            cpu = (d.get("cpu") or {}).get("percent", "--")
            mem = d.get("memory") or {}
            bat = d.get("battery") or {}
            bat_txt = f", Battery {bat.get('percent')}% ({bat.get('state')})" if bat.get("available") else ""
            return (
                f"Local System Status: CPU {cpu}%, RAM {mem.get('percent')}% "
                f"({mem.get('used_gb')}/{mem.get('total_gb')} GB){bat_txt}."
            ), [res]

    # 3. List Installed Apps / Running Windows
    if any(p in low for p in ("list installed apps", "what apps are installed", "installed applications")):
        res = service.tool_router.execute("list_installed_applications", {"query": ""})
        apps = (res.data or {}).get("applications") or []
        names = [a.get("name", "") for a in apps[:12] if a.get("name")]
        return f"Found {len(apps)} installed applications, including: {', '.join(names)}.", [res]

    if any(p in low for p in ("what windows are open", "list open windows", "running apps", "running applications")):
        res = service.tool_router.execute("list_open_windows", {})
        wins = (res.data or {}).get("windows") or []
        titles = [f"{w.get('app')}: {(w.get('windows') or [''])[0]}" for w in wins[:8]]
        return ("Open windows: " + "; ".join(titles)) if titles else "No accessible desktop windows reported.", [res]

    # 4. Safe Math Calculator ("calculate 25 * 14" or "what is 128 / 4")
    m_math = re.match(r"^(?:calculate|compute|what is|eval)?\s*([0-9+\-*/().%\s]{3,40})$", low)
    if m_math:
        expr = m_math.group(1).strip()
        if any(ch in expr for ch in "+-*/%"):
            val = _eval_math_expr(expr)
            if val is not None:
                pretty = str(int(val)) if val.is_integer() else f"{val:.4g}"
                return f"{expr} = {pretty}", []

    # 5. Local Capability Greeting
    if low in ("hi", "hello", "hey", "who are you", "what can you do offline"):
        return (
            "Hello! APEX Local Brain is active. Even without cloud access, I can open/close apps, "
            "manage windows and folders, check battery/RAM/CPU/storage/temperature, inspect open UI windows, "
            "and run local macros or scheduled reminders."
        ), []

    return None
