"""Keyboard automation and Wayland-compatible screenshot capture."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from app.config import TEMP_DIR
from desktop._x11 import ensure_x11_env
from memory.database import DatabaseManager


def type_text(text: str, interval: float = 0.01) -> dict[str, Any]:
    ensure_x11_env()
    import pyautogui

    pyautogui.FAILSAFE = True
    clean = text[:2000]
    pyautogui.write(clean, interval=max(0.0, min(0.1, interval)))
    return {"typed": True, "length": len(clean)}


def press_hotkey(keys: list[str]) -> dict[str, Any]:
    ensure_x11_env()
    import pyautogui

    pyautogui.FAILSAFE = True
    clean_keys = [str(k).strip().lower() for k in keys if str(k).strip()][:5]
    if not clean_keys:
        return {"pressed": False, "error": "No keys provided"}
    # Map 'super' to macOS 'command' or Windows/Linux 'winleft'
    super_key = "command" if sys.platform == "darwin" else "winleft"
    mapped = [super_key if k in ("super", "meta", "win") else k for k in clean_keys]
    if len(mapped) == 1:
        pyautogui.press(mapped[0])
    else:
        pyautogui.hotkey(*mapped)
    return {"pressed": True, "keys": clean_keys}


def _capture_via_portal(target: Path, timeout_sec: float = 8.0) -> bool:
    """Attempt authorized Wayland screenshot capture via org.freedesktop.portal.Screenshot."""
    py = "/usr/bin/python3" if shutil.which("/usr/bin/python3") else shutil.which("python3")
    if not py:
        return False
    script = """
import json, os, shutil, sys, urllib.parse
import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib

dest = sys.argv[1]
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
loop = GLib.MainLoop()
res_holder = {'ok': False}
token = f'apexshot_{os.getpid()}'
sender = bus.get_unique_name().lstrip(':').replace('.', '_')
req_path = f'/org/freedesktop/portal/desktop/request/{sender}/{token}'

def on_resp(conn, sender_name, obj_path, iface, sig, params):
    code, results = params.unpack()
    if code == 0 and 'uri' in results:
        uri = results['uri']
        parsed = urllib.parse.urlparse(uri)
        src = urllib.parse.unquote(parsed.path)
        if os.path.isfile(src):
            shutil.copy2(src, dest)
            res_holder['ok'] = True
    loop.quit()

sub_id = bus.signal_subscribe('org.freedesktop.portal.Desktop', 'org.freedesktop.portal.Request', 'Response', req_path, None, Gio.DBusSignalFlags.NO_MATCH_RULE, on_resp)
GLib.timeout_add_seconds(6, lambda: (loop.quit(), False)[1])
bus.call_sync('org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop', 'org.freedesktop.portal.Screenshot', 'Screenshot', GLib.Variant('(sa{sv})', ('', {'handle_token': GLib.Variant('s', token), 'interactive': GLib.Variant('b', False)})), None, Gio.DBusCallFlags.NONE, 5000, None)
loop.run()
bus.signal_unsubscribe(sub_id)
print('OK' if res_holder['ok'] else 'FAIL')
"""
    try:
        proc = subprocess.run([py, "-c", script, str(target)], capture_output=True, text=True, timeout=timeout_sec, check=False)
        return proc.returncode == 0 and "OK" in proc.stdout and target.is_file()
    except Exception:
        return False


def take_screenshot(
    db: DatabaseManager | None = None,
    conversation_id: int | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Capture a screenshot into temp/screenshots and track it for midnight cleanup if linked to chat."""
    target_dir = output_dir or (TEMP_DIR / "screenshots")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"apex_shot_{int(time.time() * 1000)}.png"

    captured = False
    method = ""

    # 1. Qt primary screen grab (works cleanly inside Qt GUI sessions)
    try:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if app is not None and app.primaryScreen() is not None:
            pix = app.primaryScreen().grabWindow(0)
            if not pix.isNull() and pix.save(str(target), "PNG"):
                captured = True
                method = "qt_screen"
    except Exception:
        pass

    # 2. Wayland grim / gnome-screenshot / scrot CLI tools
    if not captured and shutil.which("grim"):
        proc = subprocess.run(["grim", str(target)], capture_output=True, timeout=5, check=False)
        if proc.returncode == 0 and target.is_file():
            captured = True
            method = "grim"

    if not captured and shutil.which("gnome-screenshot"):
        proc = subprocess.run(["gnome-screenshot", "-f", str(target)], capture_output=True, timeout=6, check=False)
        if proc.returncode == 0 and target.is_file():
            captured = True
            method = "gnome-screenshot"

    # 3. XDG Desktop Portal Screenshot (official Wayland GNOME screenshot API)
    if not captured and _capture_via_portal(target):
        captured = True
        method = "xdg_portal"

    # 4. PyAutoGUI / XWayland fallback
    last_err = ""
    if not captured:
        try:
            ensure_x11_env()
            import pyautogui

            img = pyautogui.screenshot()
            img.save(str(target))
            captured = target.is_file()
            method = "pyautogui"
        except Exception as exc:
            last_err = str(exc)

    if not captured:
        return {
            "captured": False,
            "error": (
                f"Screenshot capture was not authorized or no screenshot backend succeeded ({last_err or 'Wayland portal denied'}). "
                "You can also attach/upload a screenshot image directly in APEX."
            ),
        }

    if db is not None:
        with db._lock:
            conn = db.connect()
            conn.execute(
                """
                INSERT INTO attachments (conversation_id, message_id, file_path, kind, local_date, created_at)
                VALUES (?, NULL, ?, 'screenshot', ?, ?)
                """,
                (conversation_id, str(target), db.today_local(), db.now_iso()),
            )
            conn.commit()

    return {"captured": True, "path": str(target), "method": method}
