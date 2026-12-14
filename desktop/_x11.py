"""X11/XWayland environment & Mutter Xwaylandauth compatibility helper for PyAutoGUI."""

from __future__ import annotations

import glob
import os
import socket

_PATCHED = False


def ensure_x11_env() -> None:
    """Populate DISPLAY / XAUTHORITY from active XWayland session on Linux only."""
    global _PATCHED
    import platform

    if platform.system().lower() != "linux":
        return
    os.environ.setdefault("DISPLAY", ":0")
    if not os.environ.get("XAUTHORITY") and hasattr(os, "getuid"):
        matches = sorted(glob.glob(f"/run/user/{os.getuid()}/.mutter-Xwaylandauth.*"))
        if matches:
            os.environ["XAUTHORITY"] = matches[0]

    if _PATCHED:
        return
    try:
        from Xlib import error, xauth
        from Xlib.support import unix_connect

        orig_get_auth = unix_connect.new_get_auth

        def _compat_get_auth(sock, dname, host, dno):
            name, data = orig_get_auth(sock, dname, host, dno)
            if name or data:
                return name, data
            # Mutter's .mutter-Xwaylandauth.* stores FamilyLocal entries with empty display number b""
            try:
                au = xauth.Xauthority()
                return au.get_best_auth(xauth.FamilyLocal, socket.gethostname(), "")
            except (error.XNoAuthError, OSError):
                return "", ""

        unix_connect.new_get_auth = _compat_get_auth
        unix_connect.get_auth = _compat_get_auth
        _PATCHED = True
    except Exception:
        pass
