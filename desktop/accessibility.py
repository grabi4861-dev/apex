"""AT-SPI2 semantic desktop inspection, UI element interaction, and D-Bus utilities for Linux."""

from __future__ import annotations

import json
import logging
import platform
import shutil
import subprocess
from typing import Any

logger = logging.getLogger("apex.desktop.accessibility")

_ATSPI_PREAMBLE = """
import json, sys
import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi
"""


def _run_atspi_script(script: str, args: list[str] | None = None, timeout: float = 5.0) -> Any:
    """Run AT-SPI2 inspection/action using system python3 (which provides python3-gi/Atspi)."""
    if platform.system().lower() != "linux":
        return None
    py = "/usr/bin/python3" if shutil.which("/usr/bin/python3") else shutil.which("python3")
    if not py:
        return None
    try:
        proc = subprocess.run(
            [py, "-c", _ATSPI_PREAMBLE + "\n" + script, *(args or [])],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout.strip())
    except Exception as exc:
        logger.debug("AT-SPI script error: %s", exc)
    return None


def get_accessible_windows() -> list[dict[str, Any]]:
    """Inspect active desktop applications, window titles, states, and screen bounds via AT-SPI2."""
    if platform.system().lower() != "linux":
        return []
    script = """
desk = Atspi.get_desktop(0)
out = []
for i in range(desk.get_child_count()):
    app = desk.get_child_at_index(i)
    if not app:
        continue
    wins = []
    details = []
    for j in range(app.get_child_count()):
        ch = app.get_child_at_index(j)
        if not ch:
            continue
        name = ch.get_name() or ''
        if not name:
            continue
        wins.append(name)
        states = [s.value_nick for s in ch.get_state_set().get_states()]
        comp = ch.get_component_iface()
        rect = None
        if comp:
            ext = comp.get_extents(Atspi.CoordType.SCREEN)
            rect = {'x': ext.x, 'y': ext.y, 'w': ext.width, 'h': ext.height}
        details.append({'title': name, 'role': ch.get_role_name(), 'states': states, 'rect': rect})
    out.append({'app': app.get_name() or '', 'pid': app.get_process_id(), 'windows': wins, 'window_details': details})
print(json.dumps(out))
"""
    # Try in-process first if gi is installed in active venv
    try:
        import gi  # type: ignore

        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi  # type: ignore

        desk = Atspi.get_desktop(0)
        out: list[dict[str, Any]] = []
        for i in range(desk.get_child_count()):
            app = desk.get_child_at_index(i)
            if not app:
                continue
            wins: list[str] = []
            details: list[dict[str, Any]] = []
            for j in range(app.get_child_count()):
                ch = app.get_child_at_index(j)
                if not ch:
                    continue
                name = ch.get_name() or ""
                if not name:
                    continue
                wins.append(name)
                states = [s.value_nick for s in ch.get_state_set().get_states()]
                comp = ch.get_component_iface()
                rect = None
                if comp:
                    ext = comp.get_extents(Atspi.CoordType.SCREEN)
                    rect = {"x": ext.x, "y": ext.y, "w": ext.width, "h": ext.height}
                details.append({"title": name, "role": ch.get_role_name(), "states": states, "rect": rect})
            out.append({"app": app.get_name() or "", "pid": app.get_process_id(), "windows": wins, "window_details": details})
        return out
    except Exception:
        pass

    res = _run_atspi_script(script)
    return res if isinstance(res, list) else []


def inspect_ui_tree(app_query: str = "", max_depth: int = 5, max_nodes: int = 100) -> dict[str, Any]:
    """Return semantic UI elements (buttons, text fields, menus, tabs) via AT-SPI2."""
    if platform.system().lower() != "linux":
        return {"ok": False, "count": 0, "elements": [], "note": "AT-SPI2 UI tree is Linux-only."}
    script = """
query = sys.argv[1].strip().lower()
max_depth = int(sys.argv[2])
max_nodes = int(sys.argv[3])
desk = Atspi.get_desktop(0)
nodes = []

def walk(node, app_name, depth):
    if len(nodes) >= max_nodes or depth > max_depth or not node:
        return
    role = node.get_role_name() or ''
    name = node.get_name() or ''
    act = node.get_action_iface()
    acts = []
    if act:
        for k in range(act.get_n_actions()):
            acts.append(act.get_action_name(k))
    ed = node.get_editable_text_iface() is not None
    if name or acts or ed:
        comp = node.get_component_iface()
        rect = None
        if comp:
            ext = comp.get_extents(Atspi.CoordType.SCREEN)
            rect = {'x': ext.x, 'y': ext.y, 'w': ext.width, 'h': ext.height}
        nodes.append({
            'app': app_name,
            'role': role,
            'name': name[:120],
            'actions': acts,
            'editable': ed,
            'rect': rect,
        })
    cnt = min(40, node.get_child_count())
    for idx in range(cnt):
        if len(nodes) >= max_nodes:
            break
        walk(node.get_child_at_index(idx), app_name, depth + 1)

for i in range(desk.get_child_count()):
    app = desk.get_child_at_index(i)
    if not app:
        continue
    aname = app.get_name() or ''
    if query and query not in aname.lower():
        # also check window names
        wmatch = any(query in ((app.get_child_at_index(j).get_name() or '').lower()) for j in range(app.get_child_count()) if app.get_child_at_index(j))
        if not wmatch:
            continue
    walk(app, aname, 0)
print(json.dumps({'ok': True, 'count': len(nodes), 'elements': nodes}))
"""
    res = _run_atspi_script(script, [app_query, str(max_depth), str(max_nodes)], timeout=6.0)
    return res if isinstance(res, dict) else {"ok": False, "count": 0, "elements": []}


def click_ui_element(app_query: str, element_query: str, role_hint: str = "") -> dict[str, Any]:
    """Click/activate a UI element semantically via AT-SPI2 Action, returning rect fallback if needed."""
    script = """
app_q = sys.argv[1].strip().lower()
el_q = sys.argv[2].strip().lower()
role_q = sys.argv[3].strip().lower()
desk = Atspi.get_desktop(0)
found = None

def walk(node, depth):
    global found
    if found or depth > 8 or not node:
        return
    role = (node.get_role_name() or '').lower()
    name = (node.get_name() or '').lower()
    if el_q in name and (not role_q or role_q in role):
        found = node
        return
    for idx in range(min(50, node.get_child_count())):
        walk(node.get_child_at_index(idx), depth + 1)
        if found:
            return

for i in range(desk.get_child_count()):
    app = desk.get_child_at_index(i)
    if not app:
        continue
    aname = (app.get_name() or '').lower()
    if app_q and app_q not in aname:
        wmatch = any(app_q in ((app.get_child_at_index(j).get_name() or '').lower()) for j in range(app.get_child_count()) if app.get_child_at_index(j))
        if not wmatch:
            continue
    walk(app, 0)
    if found:
        break

if not found:
    print(json.dumps({'clicked': False, 'error': 'Element not found in AT-SPI tree.'}))
else:
    act = found.get_action_iface()
    if act and act.get_n_actions() > 0:
        act.do_action(0)
        print(json.dumps({'clicked': True, 'method': 'atspi_action', 'name': found.get_name(), 'role': found.get_role_name()}))
    else:
        comp = found.get_component_iface()
        if comp:
            comp.grab_focus()
            ext = comp.get_extents(Atspi.CoordType.SCREEN)
            print(json.dumps({
                'clicked': False,
                'needs_coord_click': True,
                'x': int(ext.x + ext.width / 2),
                'y': int(ext.y + ext.height / 2),
                'name': found.get_name(),
                'role': found.get_role_name(),
            }))
        else:
            print(json.dumps({'clicked': False, 'error': 'Element exposes neither Action nor Component interface.'}))
"""
    res = _run_atspi_script(script, [app_query, element_query, role_hint], timeout=6.0)
    if not isinstance(res, dict):
        return {"clicked": False, "error": "AT-SPI2 inspection unavailable."}
    if res.get("needs_coord_click") and res.get("x") is not None and res.get("y") is not None:
        try:
            from desktop.mouse import click_mouse

            click_mouse(int(res["x"]), int(res["y"]))
            return {
                "clicked": True,
                "method": "atspi_rect_click",
                "name": res.get("name"),
                "role": res.get("role"),
                "x": res["x"],
                "y": res["y"],
            }
        except Exception as exc:
            return {"clicked": False, "error": f"AT-SPI element found at ({res['x']}, {res['y']}) but click failed: {exc}"}
    return res


def set_ui_text(app_query: str, element_query: str, text: str) -> dict[str, Any]:
    """Set text inside an editable UI element via AT-SPI2 EditableText (or focus + keyboard fallback)."""
    script = """
app_q = sys.argv[1].strip().lower()
el_q = sys.argv[2].strip().lower()
new_txt = sys.argv[3]
desk = Atspi.get_desktop(0)
found = None

def walk(node, depth):
    global found
    if found or depth > 8 or not node:
        return
    name = (node.get_name() or '').lower()
    ed = node.get_editable_text_iface()
    if ed is not None and (not el_q or el_q in name):
        found = node
        return
    for idx in range(min(50, node.get_child_count())):
        walk(node.get_child_at_index(idx), depth + 1)
        if found:
            return

for i in range(desk.get_child_count()):
    app = desk.get_child_at_index(i)
    if not app:
        continue
    if app_q and app_q not in (app.get_name() or '').lower():
        continue
    walk(app, 0)
    if found:
        break

if not found:
    print(json.dumps({'ok': False, 'error': 'Editable element not found.'}))
else:
    ed = found.get_editable_text_iface()
    comp = found.get_component_iface()
    if comp:
        comp.grab_focus()
    ok = ed.set_text_contents(new_txt)
    print(json.dumps({'ok': bool(ok), 'method': 'atspi_editable_text', 'name': found.get_name()}))
"""
    res = _run_atspi_script(script, [app_query, element_query, text], timeout=6.0)
    return res if isinstance(res, dict) else {"ok": False, "error": "AT-SPI2 text entry failed."}


def send_dbus_notification(title: str, body: str) -> bool:
    """Send a standard freedesktop desktop notification via gdbus."""
    if not shutil.which("gdbus"):
        return False
    proc = subprocess.run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.freedesktop.Notifications",
            "--object-path",
            "/org/freedesktop/Notifications",
            "--method",
            "org.freedesktop.Notifications.Notify",
            "APEX",
            "0",
            "",
            title[:120],
            body[:500],
            "[]",
            "{}",
            "5000",
        ],
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    return proc.returncode == 0


def lock_screen() -> dict[str, Any]:
    """Lock the Linux desktop session cleanly via GNOME ScreenSaver D-Bus or loginctl."""
    if shutil.which("gdbus"):
        proc = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.gnome.ScreenSaver",
                "--object-path",
                "/org/gnome/ScreenSaver",
                "--method",
                "org.gnome.ScreenSaver.Lock",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0:
            return {"locked": True, "method": "org.gnome.ScreenSaver"}
    if shutil.which("loginctl"):
        proc = subprocess.run(["loginctl", "lock-session"], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode == 0:
            return {"locked": True, "method": "loginctl"}
    return {"locked": False, "error": "No supported screen lock interface succeeded."}
