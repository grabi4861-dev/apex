"""Local-first deterministic intent router for sub-100ms unambiguous desktop & system commands."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core.tool_router import ToolExecutionResult

logger = logging.getLogger("apex.core.fast_router")

_MULTI_STEP_OR_COMPLEX_RE = re.compile(
    r"\b(and\s+then|after\s+that|why|how\s+do|how\s+to|explain|summarize|search\s+for|what\s+is\s+the\s+truth|"
    r"tell\s+me\s+about|write\s+a|compare|delete|remove|shut\s*down|power\s*off|reboot|restart|"
    r"lock|suspend|logout|log\s*out|send|type|click|fill|nmap|audit|scan)\b",
    re.IGNORECASE,
)

_POLITE_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+|please\s+|just\s+|tell\s+me\s+|what\s+is\s+|what's\s+|go\s+ahead\s+and\s+)+",
    re.IGNORECASE,
)
_TRAILING_NOISE_RE = re.compile(
    r"(?:\s+(?:for\s+me|on\s+my\s+laptop|on\s+the\s+laptop|right\s+now|please|now))+$",
    re.IGNORECASE,
)

_OPEN_APP_RE = re.compile(
    r"^(?:open|launch|start|run)\s+(?:my\s+|the\s+)?(.+?)(?:\s+(?:app|application|browser|account|now|please))?[.!?]*$",
    re.IGNORECASE,
)
_CLOSE_APP_RE = re.compile(
    r"^(?:close|quit|exit)\s+(?:my\s+|the\s+)?(.+?)(?:\s+(?:app|application|window|now|please))?[.!?]*$",
    re.IGNORECASE,
)
_VOL_SET_RE = re.compile(r"^(?:set\s+)?(?:the\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*%?$", re.IGNORECASE)

_FOLDER_TARGETS = frozenset({
    "downloads",
    "downloads folder",
    "documents",
    "documents folder",
    "desktop",
    "desktop folder",
    "pictures",
    "music",
    "videos",
})


@dataclass
class FastRouteResult:
    handled: bool
    tool_events: list[ToolExecutionResult] = field(default_factory=list)
    response_text: str = ""
    intent_label: str = ""
    intent_ms: float = 0.0
    execute_ms: float = 0.0
    verify_ms: float = 0.0


def _clean_utterance(text: str) -> str:
    cleaned = " ".join(text.strip().rstrip(".!?").split())
    cleaned = _POLITE_PREFIX_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_NOISE_RE.sub("", cleaned).strip()
    return cleaned


def try_execute_local_fast_command(
    user_text: str,
    service: Any,
    *,
    on_stage: Optional[Callable[[str], None]] = None,
) -> Optional[FastRouteResult]:
    """Match unambiguous local commands deterministically without a Gemini round-trip."""
    t_intent0 = time.perf_counter()
    clean = _clean_utterance(user_text)
    if not clean or len(clean) > 95:
        return None
    low = clean.lower()

    # Never shortcut multi-step, complex reasoning, or protected power/destructive commands
    if _MULTI_STEP_OR_COMPLEX_RE.search(low):
        return None
    if "," in clean and not low.startswith(("apex,", "hey apex,", "ok apex,", "okay apex,")):
        return None

    if on_stage:
        on_stage("UNDERSTANDING")

    tool_name: Optional[str] = None
    tool_args: dict[str, Any] = {}
    intent_label = ""
    spoken_formatter: Optional[Callable[[ToolExecutionResult], str]] = None

    # 1. Window management shortcuts
    if low in ("show desktop", "show my desktop", "minimize all windows", "minimize everything"):
        tool_name = "minimize_all_windows"
        intent_label = "show_desktop"
        spoken_formatter = lambda r: "Showing desktop." if r.success else (r.error or "Could not minimize windows.")
    elif low in ("minimize this window", "minimize window", "minimize active window"):
        tool_name = "minimize_window"
        intent_label = "minimize_window"
        spoken_formatter = lambda r: "Minimized the active window." if r.success else (r.error or "Could not minimize window.")
    elif low in ("maximize this window", "maximize window", "maximize active window"):
        tool_name = "maximize_window"
        intent_label = "maximize_window"
        spoken_formatter = lambda r: "Maximized the active window." if r.success else (r.error or "Could not maximize window.")
    elif low in ("switch window", "next window", "previous window"):
        tool_name = "switch_window"
        intent_label = "switch_window"
        spoken_formatter = lambda r: "Switched window." if r.success else (r.error or "Could not switch window.")

    # 2. Fast local volume control
    elif low in ("mute", "mute volume", "mute audio", "mute sound"):
        tool_name = "control_volume"
        tool_args = {"action": "mute"}
        intent_label = "volume_mute"
        spoken_formatter = lambda r: "Audio muted." if r.success and (r.data or {}).get("ok") else (r.error or "Could not mute audio.")
    elif low in ("unmute", "unmute volume", "unmute audio", "unmute sound"):
        tool_name = "control_volume"
        tool_args = {"action": "unmute"}
        intent_label = "volume_unmute"
        spoken_formatter = lambda r: "Audio unmuted." if r.success and (r.data or {}).get("ok") else (r.error or "Could not unmute audio.")
    elif low in ("volume up", "increase volume", "turn up volume", "louder"):
        tool_name = "control_volume"
        tool_args = {"action": "up"}
        intent_label = "volume_up"
        spoken_formatter = lambda r: "Increased volume." if r.success and (r.data or {}).get("ok") else (r.error or "Could not increase volume.")
    elif low in ("volume down", "decrease volume", "turn down volume", "quieter", "lower volume"):
        tool_name = "control_volume"
        tool_args = {"action": "down"}
        intent_label = "volume_down"
        spoken_formatter = lambda r: "Decreased volume." if r.success and (r.data or {}).get("ok") else (r.error or "Could not decrease volume.")
    elif (m_vol := _VOL_SET_RE.match(low)) is not None:
        pct = max(0, min(150, int(m_vol.group(1))))
        tool_name = "control_volume"
        tool_args = {"action": "set", "percent": pct}
        intent_label = f"volume_set:{pct}"
        spoken_formatter = lambda r, p=pct: f"Volume set to {p}%." if r.success and (r.data or {}).get("ok") else (r.error or "Could not set volume.")

    # 3. Fast local system telemetry (RAM, Storage, Battery, Temperature, CPU, System Info, Time, Wi-Fi)
    elif any(p in low for p in ("check my ram", "check ram", "laptop ram", "memory usage", "check memory", "available ram", "ram available", "how much ram")):
        tool_name = "get_laptop_health_report"
        tool_args = {"scope": "ram"}
        intent_label = "check_ram"
        spoken_formatter = _fmt_ram_reply
    elif any(p in low for p in ("check my storage", "check storage", "check disk", "disk space", "free space", "available storage", "how much storage")):
        tool_name = "get_laptop_health_report"
        tool_args = {"scope": "storage"}
        intent_label = "check_storage"
        spoken_formatter = _fmt_storage_reply
    elif any(p in low for p in ("battery percentage", "check battery", "check my battery", "laptop battery", "battery level", "battery status", "my battery", "my laptop battery")):
        tool_name = "get_laptop_health_report"
        tool_args = {"scope": "battery"}
        intent_label = "check_battery"
        spoken_formatter = _fmt_battery_reply
    elif any(p in low for p in ("laptop temperature", "check temperature", "cpu temperature", "check thermals")):
        tool_name = "get_laptop_health_report"
        tool_args = {"scope": "temperature"}
        intent_label = "check_temperature"
        spoken_formatter = _fmt_temp_reply
    elif any(p in low for p in ("check cpu", "cpu usage", "check my cpu", "processor usage")):
        tool_name = "get_laptop_health_report"
        tool_args = {"scope": "cpu"}
        intent_label = "check_cpu"
        spoken_formatter = _fmt_cpu_reply
    elif low in ("system information", "system info", "laptop status", "system status", "check system"):
        tool_name = "system_information"
        tool_args = {}
        intent_label = "system_information"
        spoken_formatter = _fmt_sys_info_reply
    elif low in ("check wifi", "wifi status", "check wi-fi", "network status", "internet status"):
        tool_name = "check_wifi_status"
        tool_args = {}
        intent_label = "check_wifi"
        spoken_formatter = lambda r: f"Wi-Fi status: {(r.data or {}).get('summary') or (r.data or {}).get('state') or 'Checked'}."
    elif low in ("current time", "tell me the time", "time now", "what is the time", "what is the date", "today's date", "todays date", "current date", "date and time"):
        tool_name = "get_current_datetime"
        tool_args = {}
        intent_label = "datetime"
        spoken_formatter = lambda r: (
            f"It is {(r.data or {}).get('time') or (r.data or {}).get('iso') or 'available'} on {(r.data or {}).get('date', '')}."
            if r.success
            else (r.error or "Could not read date/time.")
        )

    # 4. Quick Camera Status / News Document / Reader shortcuts
    elif low in ("show my laptop camera", "check laptop camera", "laptop camera status", "camera status", "show camera"):
        tool_name = "get_camera_status"
        tool_args = {}
        intent_label = "camera_status"
        spoken_formatter = _fmt_camera_status_reply
    elif low in ("create today's news document", "create todays news document", "create a document with today's news", "save today's news"):
        tool_name = "create_news_document"
        tool_args = {"category": "All", "open_in_editor": True}
        intent_label = "create_news_document"
        spoken_formatter = lambda r: (
            f"Created today's news document and opened it in {r.data.get('editor') or 'your editor'}."
            if r.success and r.data.get("ok")
            else (r.error or r.data.get("error") or "Could not create news document.")
        )
    elif low in ("read today's news", "read today's news for me", "read todays news"):
        tool_name = "read_news_briefing"
        tool_args = {"category": "All"}
        intent_label = "read_news_briefing"
        spoken_formatter = lambda r: (
            f"Reading today's news briefing, starting with {r.data.get('first_story', 'the top story')}."
            if r.success and r.data.get("ok")
            else (r.error or r.data.get("error") or "Could not start news reading.")
        )

    # 5. Fast Web App Launch shortcuts ("Open my Gmail account", "Open YouTube", "Open WhatsApp")
    elif low in ("open gmail", "open my gmail", "open my gmail account", "open gmail account", "gmail", "open email", "open my email", "check my email"):
        tool_name = "gmail_inspect_and_select"
        tool_args = {}
        intent_label = "open_gmail"
        spoken_formatter = lambda r: (
            f"Opened email ({(r.data or {}).get('selected_account') or 'browser'})."
            if r.success and (r.data or {}).get("opened", True)
            else (r.error or "Could not open email.")
        )
    elif low in ("open youtube", "open my youtube", "launch youtube"):
        tool_name = "open_youtube"
        tool_args = {}
        intent_label = "open_youtube"
        spoken_formatter = lambda r: "Opening YouTube." if r.success else (r.error or "Could not open YouTube.")
    elif low in ("open whatsapp", "open my whatsapp", "launch whatsapp"):
        tool_name = "whatsapp_control"
        tool_args = {"action": "open"}
        intent_label = "open_whatsapp"
        spoken_formatter = lambda r: "Opening WhatsApp Web." if r.success else (r.error or "Could not open WhatsApp.")

    # 6. Close specific application ("Close Chrome", "Close the browser", "Close Terminal", etc.)
    elif (m_close := _CLOSE_APP_RE.match(clean)) is not None:
        target = m_close.group(1).strip()
        low_t = target.lower()
        if low_t in ("apex", "yourself", "this", "it"):
            return None
        if low_t in ("chrome", "google chrome", "browser", "web browser"):
            target = "Google Chrome"
        tool_name = "close_application"
        tool_args = {"app_name": target}
        intent_label = f"close_app:{target}"
        spoken_formatter = lambda r, t=target: (
            f"Closed {t}."
            if r.success and r.data.get("closed", 0) > 0
            else (f"{t} is not currently running." if r.success else (r.error or f"Could not close {t}."))
        )

    # 7. Open folder / Chrome profile / installed application
    elif low.startswith(("show my ", "show the ", "open my ")) and any(f in low for f in _FOLDER_TARGETS):
        folder = next(f.replace(" folder", "").title() for f in _FOLDER_TARGETS if f in low)
        tool_name = "open_folder"
        tool_args = {"folder": folder}
        intent_label = f"open_folder:{folder}"
        spoken_formatter = lambda r, fld=folder: f"Opening {fld}." if r.success and r.data.get("opened") else (r.error or f"Could not open {fld}.")
    elif (m_open := _OPEN_APP_RE.match(clean)) is not None:
        target = m_open.group(1).strip()
        low_t = target.lower()
        if low_t in ("downloads", "downloads folder", "documents", "documents folder", "desktop", "desktop folder"):
            fld = low_t.replace(" folder", "").title()
            tool_name = "open_folder"
            tool_args = {"folder": fld}
            intent_label = f"open_folder:{fld}"
            spoken_formatter = lambda r, f=fld: f"Opening {f}." if r.success and r.data.get("opened") else (r.error or f"Could not open {f}.")
        elif "chrome profile" in low_t or low_t in ("personal profile", "work profile", "personal chrome", "work chrome"):
            pq = low_t.replace("chrome profile", "").replace("chrome", "").replace("profile", "").strip()
            tool_name = "open_chrome_profile"
            tool_args = {"profile_query": pq}
            intent_label = f"open_chrome_profile:{pq}"
            spoken_formatter = _fmt_chrome_reply
        elif low_t in ("chrome", "google chrome", "browser", "web browser"):
            os_fam = service.platform_adapter.capabilities.os_family
            app_target = "Browser" if (low_t in ("browser", "web browser") and os_fam != "linux") else "Google Chrome"
            tool_name = "open_application"
            tool_args = {"app_name": app_target}
            intent_label = f"open_app:{app_target}"
            spoken_formatter = lambda r, n=app_target: _fmt_app_launch_reply(n, r)
        elif low_t in ("terminal", "command prompt", "console"):
            tool_name = "open_terminal"
            tool_args = {}
            intent_label = "open_terminal"
            spoken_formatter = lambda r: "Opening Terminal." if r.success and r.data.get("launched") else (r.error or "Could not open Terminal.")
        elif low_t in ("antigravity", "antigravity ide", "ai editor", "files", "file manager", "explorer", "firefox", "calculator", "calc", "settings", "system settings", "vscode", "vs code"):
            canon = {
                "antigravity ide": "Antigravity",
                "ai editor": "Antigravity",
                "file manager": "Files",
                "explorer": "Files",
                "calc": "Calculator",
                "system settings": "Settings",
                "vscode": "VS Code",
                "vs code": "VS Code",
            }.get(low_t, target.title() if low_t in ("antigravity", "files", "firefox", "calculator", "settings") else target)
            tool_name = "open_application"
            tool_args = {"app_name": canon}
            intent_label = f"open_app:{canon}"
            spoken_formatter = lambda r, n=canon: _fmt_app_launch_reply(n, r)
        else:
            os_fam = service.platform_adapter.capabilities.os_family
            if os_fam == "linux":
                from desktop.apps import find_application

                found = find_application(target)
                if not found.get("found"):
                    return None
                best_name = str((found.get("best_match") or {}).get("name") or target)
            else:
                hits = service.platform_adapter.list_installed_apps(query=target, limit=1)
                if not hits:
                    return None
                best_name = str(hits[0].get("name") or target)
            tool_name = "open_application"
            tool_args = {"app_name": best_name}
            intent_label = f"open_app:{best_name}"
            spoken_formatter = lambda r, n=best_name: _fmt_app_launch_reply(n, r)

    if not tool_name:
        return None

    intent_ms = round((time.perf_counter() - t_intent0) * 1000.0, 2)
    if on_stage:
        on_stage("EXECUTING")

    t_exec0 = time.perf_counter()
    res = service.tool_router.execute(tool_name, tool_args)
    exec_ms = round((time.perf_counter() - t_exec0) * 1000.0, 2)

    if on_stage:
        on_stage("VERIFYING")
    verify_ms = float(res.data.get("verify_ms", 0.0)) if isinstance(res.data, dict) else 0.0

    reply_text = spoken_formatter(res) if spoken_formatter else ("Done." if res.success else (res.error or "Failed."))
    logger.info(
        "FastRoute [%s] intent=%.1fms exec=%.1fms ok=%s",
        intent_label,
        intent_ms,
        exec_ms,
        res.success,
    )
    return FastRouteResult(
        handled=True,
        tool_events=[res],
        response_text=reply_text,
        intent_label=intent_label,
        intent_ms=intent_ms,
        execute_ms=exec_ms,
        verify_ms=verify_ms,
    )


def _fmt_app_launch_reply(name: str, r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or f"Could not open {name}."
    d = r.data or {}
    if d.get("ambiguous"):
        cands = [f"{c.get('name')} ({c.get('account_email') or c.get('directory')})" for c in (d.get("candidates") or [])[:4]]
        return f"{d.get('error', 'Multiple profiles matched.')} Available: {', '.join(cands)}"
    if d.get("launched") or d.get("opened"):
        disp = str(d.get("name") or name)
        prof_name = (d.get("profile") or {}).get("name")
        suffix = f" ({prof_name} profile)" if prof_name and name.lower().startswith(("google chrome", "chrome")) else ""
        if d.get("window_visible"):
            return f"Opened {disp}{suffix}."
        return f"Opening {disp}{suffix}."
    return str(d.get("error") or f"Could not launch {name}.")


def _fmt_chrome_reply(r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or "Could not open Chrome profile."
    d = r.data or {}
    if d.get("ambiguous"):
        cands = [f"{c.get('name')} ({c.get('account_email') or c.get('directory')})" for c in (d.get("candidates") or [])[:5]]
        return f"{d.get('error', 'Multiple Chrome profiles matched.')} Available: {', '.join(cands)}"
    if d.get("opened"):
        prof = (d.get("profile") or {}).get("name") or "Chrome"
        return f"Opening Chrome ({prof} profile)."
    return str(d.get("error") or "Could not open Chrome profile.")


def _fmt_ram_reply(r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or "Could not read RAM usage."
    mem = (r.data or {}).get("memory") or {}
    return f"RAM usage is {mem.get('percent')}% ({mem.get('used_gb')} of {mem.get('total_gb')} GB used)."


def _fmt_storage_reply(r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or "Could not read storage usage."
    disks = (r.data or {}).get("storage") or []
    if not disks:
        return "Storage information is unavailable."
    root = disks[0]
    return f"Storage on {root['mountpoint']}: {root['free_gb']} GB free of {root['total_gb']} GB ({root['percent_used']}% used)."


def _fmt_battery_reply(r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or "Could not read battery status."
    bat = (r.data or {}).get("battery") or {}
    if not bat.get("available"):
        return str(bat.get("message") or "Battery information is unavailable on this machine.")
    return f"Battery is at {bat.get('percent')}% ({bat.get('state')})."


def _fmt_temp_reply(r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or "Could not read thermal sensors."
    temp = (r.data or {}).get("temperature") or {}
    if not temp.get("available") or temp.get("max_cpu_c") is None:
        return str(temp.get("message") or "Thermal sensors are unavailable on this machine.")
    return f"Laptop CPU temperature is {temp.get('max_cpu_c')}°C."


def _fmt_cpu_reply(r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or "Could not read CPU usage."
    cpu = (r.data or {}).get("cpu") or {}
    pct = cpu.get("percent", cpu.get("total_percent"))
    cores = cpu.get("logical_cores") or cpu.get("cores") or ""
    suffix = f" across {cores} logical cores" if cores else ""
    return f"CPU usage is {pct}%{suffix}."


def _fmt_sys_info_reply(r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or "Could not read system information."
    d = r.data or {}
    cpu = d.get("cpu_percent", "?")
    ram = d.get("ram_percent", d.get("memory_percent", "?"))
    disk = d.get("disk_percent")
    suffix = f" and storage is {disk}% used" if disk is not None else ""
    return f"System CPU is at {cpu}%, RAM usage is {ram}%{suffix}."


def _fmt_camera_status_reply(r: ToolExecutionResult) -> str:
    if not r.success:
        return r.error or "Could not check laptop cameras."
    d = r.data or {}
    cams = d.get("cameras") or []
    if not cams:
        return "No camera hardware is detected on this laptop."
    names = ", ".join(c.get("name", "Camera") for c in cams[:2])
    return f"Detected camera: {names}. Open Live Laptop Camera in APEX Remote to start an authorized stream."
