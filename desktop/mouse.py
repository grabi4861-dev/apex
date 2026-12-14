"""Mouse automation via PyAutoGUI fallback with safety bounds."""

from __future__ import annotations

from typing import Any

from desktop._x11 import ensure_x11_env


def _get_pyautogui():
    ensure_x11_env()
    import pyautogui

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.05
    return pyautogui


def move_mouse(x: int, y: int, duration: float = 0.15) -> dict[str, Any]:
    pg = _get_pyautogui()
    sw, sh = pg.size()
    tx = max(1, min(sw - 2, int(x)))
    ty = max(1, min(sh - 2, int(y)))
    pg.moveTo(tx, ty, duration=max(0.0, min(2.0, duration)))
    return {"moved": True, "x": tx, "y": ty}


def click_mouse(x: int | None = None, y: int | None = None, button: str = "left", clicks: int = 1) -> dict[str, Any]:
    pg = _get_pyautogui()
    btn = button if button in ("left", "right", "middle") else "left"
    cnt = max(1, min(3, int(clicks)))
    if x is not None and y is not None:
        sw, sh = pg.size()
        tx = max(1, min(sw - 2, int(x)))
        ty = max(1, min(sh - 2, int(y)))
        pg.click(x=tx, y=ty, button=btn, clicks=cnt)
        return {"clicked": True, "x": tx, "y": ty, "button": btn, "clicks": cnt}
    pg.click(button=btn, clicks=cnt)
    return {"clicked": True, "button": btn, "clicks": cnt}


def scroll_mouse(amount: int) -> dict[str, Any]:
    pg = _get_pyautogui()
    amt = max(-50, min(50, int(amount)))
    pg.scroll(amt)
    return {"scrolled": True, "amount": amt}
