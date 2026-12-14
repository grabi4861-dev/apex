"""Window listing, focusing, minimizing, maximizing, restoring, and switching for Ubuntu GNOME/X11/Wayland."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from desktop.accessibility import click_ui_element, get_accessible_windows


def list_open_windows() -> list[dict[str, Any]]:
    """Return open desktop windows via wmctrl (X11/XWayland) and AT-SPI2."""
    windows: list[dict[str, Any]] = []
    if shutil.which("wmctrl"):
        proc = subprocess.run(["wmctrl", "-lG"], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            for line in proc.stdout.splitlines():
                parts = line.split(None, 7)
                if len(parts) >= 8:
                    windows.append(
                        {
                            "id": parts[0],
                            "workspace": parts[1],
                            "rect": {"x": int(parts[2]), "y": int(parts[3]), "w": int(parts[4]), "h": int(parts[5])},
                            "title": parts[7],
                            "source": "wmctrl",
                        }
                    )
            if windows:
                return windows

    atspi = get_accessible_windows()
    for entry in atspi:
        details = entry.get("window_details") or []
        if details:
            for d in details:
                windows.append(
                    {
                        "app": entry.get("app", ""),
                        "pid": entry.get("pid", 0),
                        "title": d.get("title", ""),
                        "states": d.get("states", []),
                        "rect": d.get("rect"),
                        "source": "atspi",
                    }
                )
        else:
            for w in entry.get("windows", []):
                windows.append({"app": entry.get("app", ""), "pid": entry.get("pid", 0), "title": w, "source": "atspi"})
    return windows


def focus_window(title_query: str) -> dict[str, Any]:
    """Activate/switch to a window matching title_query or app name."""
    q = title_query.strip()
    if not q:
        return {"focused": False, "error": "Window title query cannot be empty."}
    if shutil.which("wmctrl"):
        proc = subprocess.run(["wmctrl", "-a", q], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode == 0:
            return {"focused": True, "method": "wmctrl", "query": q}

    # Check AT-SPI2 windows for match and focus via desktop app launcher or AT-SPI click
    low = q.lower()
    for w in list_open_windows():
        if low in str(w.get("title", "")).lower() or low in str(w.get("app", "")).lower():
            app_name = str(w.get("app") or q)
            # Re-activating via gtk-launch or clicking window element brings window to front on GNOME Wayland
            res = click_ui_element(app_name, str(w.get("title") or ""))
            if res.get("clicked"):
                return {"focused": True, "method": res.get("method"), "title": w.get("title"), "app": app_name}
            rect = w.get("rect")
            if rect and rect.get("w", 0) > 20 and rect.get("h", 0) > 20:
                try:
                    from desktop.mouse import click_mouse

                    click_mouse(int(rect["x"] + min(40, rect["w"] // 2)), int(rect["y"] + 12))
                    return {"focused": True, "method": "titlebar_click", "title": w.get("title"), "app": app_name}
                except Exception:
                    pass
    return {"focused": False, "error": f"Could not focus window matching '{q}'."}


def switch_window(target: str = "") -> dict[str, Any]:
    """Switch to a named window or cycle to the previous window (Alt+Tab)."""
    q = target.strip().lower()
    if q and q not in ("previous", "prev", "last", "previous window", "last window", "back"):
        return focus_window(target)
    try:
        from desktop.keyboard import press_hotkey

        return press_hotkey(["alt", "tab"])
    except Exception as exc:
        return {"switched": False, "error": str(exc)}


def minimize_window(title_query: str = "") -> dict[str, Any]:
    """Minimize the matching or active window."""
    if title_query.strip() and shutil.which("wmctrl"):
        proc = subprocess.run(
            ["wmctrl", "-r", title_query.strip(), "-b", "add,hidden"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0:
            return {"minimized": True, "method": "wmctrl", "query": title_query}

    if title_query.strip():
        focus_window(title_query)
    # Try AT-SPI Minimize button first, else GNOME Super+H shortcut
    if title_query.strip():
        res = click_ui_element(title_query.strip(), "Minimize", role_hint="push button")
        if res.get("clicked"):
            return {"minimized": True, "method": "atspi_minimize_button", "query": title_query}
    try:
        from desktop.keyboard import press_hotkey

        press_hotkey(["super", "h"])
        return {"minimized": True, "method": "hotkey_super_h", "query": title_query or "active"}
    except Exception as exc:
        return {"minimized": False, "error": str(exc)}


def maximize_window(title_query: str = "") -> dict[str, Any]:
    """Maximize the matching or active window."""
    if title_query.strip() and shutil.which("wmctrl"):
        proc = subprocess.run(
            ["wmctrl", "-r", title_query.strip(), "-b", "add,maximized_vert,maximized_horz"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0:
            return {"maximized": True, "method": "wmctrl", "query": title_query}

    if title_query.strip():
        focus_window(title_query)
    try:
        from desktop.keyboard import press_hotkey

        press_hotkey(["super", "up"])
        return {"maximized": True, "method": "hotkey_super_up", "query": title_query or "active"}
    except Exception as exc:
        return {"maximized": False, "error": str(exc)}


def restore_window(title_query: str = "") -> dict[str, Any]:
    """Restore/unmaximize or bring back a minimized window."""
    if title_query.strip() and shutil.which("wmctrl"):
        subprocess.run(
            ["wmctrl", "-r", title_query.strip(), "-b", "remove,hidden,maximized_vert,maximized_horz"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        subprocess.run(["wmctrl", "-a", title_query.strip()], capture_output=True, timeout=3, check=False)
        return {"restored": True, "method": "wmctrl", "query": title_query}

    if title_query.strip():
        from desktop.apps import focus_application

        res = focus_application(title_query.strip())
        if res.get("focused"):
            return {"restored": True, **res}
    try:
        from desktop.keyboard import press_hotkey

        press_hotkey(["super", "down"])
        return {"restored": True, "method": "hotkey_super_down", "query": title_query or "active"}
    except Exception as exc:
        return {"restored": False, "error": str(exc)}


def minimize_all_windows() -> dict[str, Any]:
    """Minimize all open windows / show desktop (GNOME Super+D or wmctrl -k on)."""
    if shutil.which("wmctrl"):
        proc = subprocess.run(["wmctrl", "-k", "on"], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode == 0:
            return {"minimized_all": True, "method": "wmctrl"}
    try:
        from desktop.keyboard import press_hotkey

        press_hotkey(["super", "d"])
        return {"minimized_all": True, "method": "hotkey_super_d"}
    except Exception as exc:
        return {"minimized_all": False, "error": str(exc)}


def move_resize_window(title_query: str, x: int, y: int, width: int, height: int) -> dict[str, Any]:
    """Move and resize a window where supported by wmctrl/XWayland."""
    if shutil.which("wmctrl"):
        proc = subprocess.run(
            ["wmctrl", "-r", title_query.strip(), "-e", f"0,{int(x)},{int(y)},{int(width)},{int(height)}"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0:
            return {"resized": True, "method": "wmctrl", "x": x, "y": y, "width": width, "height": height}
    return {
        "resized": False,
        "error": "Arbitrary window move/resize requires X11/XWayland wmctrl support; native Wayland compositor blocks external window positioning.",
    }


def switch_workspace(workspace_index: int) -> dict[str, Any]:
    """Switch desktop workspace (0-based index) via wmctrl."""
    idx = max(0, int(workspace_index))
    if shutil.which("wmctrl"):
        proc = subprocess.run(["wmctrl", "-s", str(idx)], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode == 0:
            return {"switched": True, "workspace": idx}
    return {"switched": False, "error": "Workspace switching requires wmctrl/X11 session support."}
