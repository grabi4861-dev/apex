"""Thread-affine Playwright browser controller using installed Chrome/Firefox securely."""

from __future__ import annotations

import logging
import queue
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger("apex.browser.automation")

APEX_BROWSER_PROFILE_DIR = Path.home() / ".local" / "share" / "apex" / "browser_profile"


@dataclass
class _BrowserTask:
    fn: Callable[[Any], Any]
    done: threading.Event
    result: Any = None
    error: Optional[Exception] = None


class BrowserController:
    """Manages a single thread-affine Playwright browser session without touching private profiles."""

    def __init__(self) -> None:
        self._task_queue: queue.Queue[_BrowserTask | None] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._is_open = False
        self._pages: list[Any] = []
        self._active_index = 0

    def is_open(self) -> bool:
        return self._is_open

    def _detect_browser_binary(self) -> tuple[str, str | None]:
        for binary in ("google-chrome", "chromium", "chromium-browser"):
            path = shutil.which(binary)
            if path:
                return "chromium", path
        ff = shutil.which("firefox")
        if ff:
            return "firefox", ff
        return "chromium", None

    def launch(self, headless: bool = False, persistent: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._is_open:
                return {"launched": True, "already_open": True}
            self._thread = threading.Thread(
                target=self._worker_loop,
                args=(headless, persistent),
                name="ApexPlaywright",
                daemon=True,
            )
            self._thread.start()

        res = self._dispatch(lambda ctx: {"launched": True, "tabs": len(self._pages)})
        return res

    def close(self) -> dict[str, Any]:
        if not self._is_open:
            return {"closed": True, "was_open": False}
        self._task_queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        self._is_open = False
        return {"closed": True}

    def run_in_session(
        self,
        fn: Callable[[Any], Any],
        launch_if_closed: bool = True,
        headless: bool = False,
        persistent: bool = False,
    ) -> Any:
        if not self._is_open:
            if not launch_if_closed:
                raise RuntimeError("Browser is not open.")
            self.launch(headless=headless, persistent=persistent)
        return self._dispatch(fn)

    def _dispatch(self, fn: Callable[[Any], Any]) -> Any:
        task = _BrowserTask(fn=fn, done=threading.Event())
        self._task_queue.put(task)
        task.done.wait(timeout=45.0)
        if not task.done.is_set():
            raise TimeoutError("Browser operation timed out.")
        if task.error is not None:
            raise task.error
        return task.result

    def get_active_page(self) -> Any:
        if not self._pages:
            raise RuntimeError("No active browser tabs.")
        self._active_index = max(0, min(self._active_index, len(self._pages) - 1))
        return self._pages[self._active_index]

    def _worker_loop(self, headless: bool, persistent: bool = False) -> None:
        from playwright.sync_api import sync_playwright

        engine_name, exe_path = self._detect_browser_binary()
        with sync_playwright() as pw:
            launcher = getattr(pw, engine_name)
            launch_kwargs: dict[str, Any] = {"headless": headless}
            if exe_path:
                launch_kwargs["executable_path"] = exe_path

            browser = None
            if persistent:
                # Dedicated APEX-only browser profile so manual QR/sign-ins persist without reading user's private Chrome profile
                APEX_BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
                context = launcher.launch_persistent_context(
                    str(APEX_BROWSER_PROFILE_DIR),
                    accept_downloads=True,
                    **launch_kwargs,
                )
                page = context.pages[0] if context.pages else context.new_page()
            else:
                browser = launcher.launch(**launch_kwargs)
                context = browser.new_context(accept_downloads=True)
                page = context.new_page()

            self._pages = [page]
            self._active_index = 0
            self._is_open = True
            logger.info("Playwright launched (%s, headless=%s, persistent=%s)", engine_name, headless, persistent)

            try:
                while True:
                    task = self._task_queue.get()
                    if task is None:
                        break
                    try:
                        task.result = task.fn((context, self))
                    except Exception as exc:
                        task.error = exc
                    finally:
                        task.done.set()
            finally:
                self._is_open = False
                self._pages.clear()
                try:
                    context.close()
                    if browser is not None:
                        browser.close()
                except Exception:
                    pass
