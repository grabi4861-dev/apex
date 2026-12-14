"""Safe URL navigation, search, tab management, form fill, and gated downloads."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

from app.config import TEMP_DIR
from browser.automation import BrowserController


def validate_public_url(url: str) -> str:
    """Ensure URL uses http/https and never local file://, data:, or javascript: schemes."""
    raw = url.strip()
    if not raw:
        raise ValueError("URL cannot be empty.")
    lower = raw.lower()
    if lower.startswith(("javascript:", "data:", "vbscript:", "file:", "about:")):
        raise ValueError(f"Blocked unsafe or unsupported URL scheme: {raw.split(':', 1)[0]}")
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported or unsafe URL scheme: {parsed.scheme}")
    return raw


def open_url(controller: BrowserController, url: str, headless: bool = False, persistent: bool = True) -> dict[str, Any]:
    safe_url = validate_public_url(url)

    def _nav(_ctx_pair):
        page = controller.get_active_page()
        page.goto(safe_url, wait_until="domcontentloaded", timeout=25000)
        return {"url": page.url, "title": page.title()}

    return controller.run_in_session(_nav, launch_if_closed=True, headless=headless, persistent=persistent)


def search_web(controller: BrowserController, query: str, headless: bool = False) -> dict[str, Any]:
    q = query.strip()
    if not q:
        raise ValueError("Search query cannot be empty.")
    search_url = f"https://duckduckgo.com/?q={quote_plus(q)}"
    return open_url(controller, search_url, headless=headless)


def search_google(controller: BrowserController, query: str, headless: bool = False) -> dict[str, Any]:
    q = query.strip()
    if not q:
        raise ValueError("Search query cannot be empty.")
    search_url = f"https://www.google.com/search?q={quote_plus(q)}"
    return open_url(controller, search_url, headless=headless)


def open_search_result(controller: BrowserController, ordinal: int = 1) -> dict[str, Any]:
    """Open the Nth (1-based) organic search result on the active Google/DuckDuckGo results page."""
    if not controller.is_open():
        return {"opened": False, "error": "No browser search page is currently open."}
    idx = max(1, int(ordinal)) - 1

    def _pick(_ctx_pair):
        page = controller.get_active_page()
        hrefs: list[dict[str, str]] = page.evaluate(
            """() => {
                const links = [];
                const seen = new Set();
                for (const a of document.querySelectorAll('a[href]')) {
                    const h = a.href || '';
                    const t = (a.innerText || '').trim();
                    if (!h.startsWith('http') || !t || t.length < 6) continue;
                    if (h.includes('google.com/') || h.includes('accounts.google.') || h.includes('duckduckgo.com/')) continue;
                    if (seen.has(h)) continue;
                    seen.add(h);
                    links.push({url: h, title: t});
                    if (links.length >= 15) break;
                }
                return links;
            }"""
        )
        if not hrefs:
            return {"opened": False, "error": "No organic search result links found on the active page."}
        if idx >= len(hrefs):
            return {"opened": False, "error": f"Requested result #{idx + 1}, but only {len(hrefs)} results were found."}
        target = hrefs[idx]
        safe = validate_public_url(target["url"])
        page.goto(safe, wait_until="domcontentloaded", timeout=25000)
        return {"opened": True, "index": idx + 1, "url": page.url, "title": page.title()}

    return controller.run_in_session(_pick, launch_if_closed=False)


def list_tabs(controller: BrowserController) -> list[dict[str, Any]]:
    if not controller.is_open():
        return []

    def _tabs(_ctx_pair):
        out = []
        for idx, page in enumerate(controller._pages):
            out.append({"index": idx, "url": page.url, "title": page.title(), "active": idx == controller._active_index})
        return out

    return controller.run_in_session(_tabs, launch_if_closed=False)


def new_tab(controller: BrowserController, url: str | None = None) -> dict[str, Any]:
    safe_url = validate_public_url(url) if url else None

    def _new(ctx_pair):
        context, _ctrl = ctx_pair
        page = context.new_page()
        controller._pages.append(page)
        controller._active_index = len(controller._pages) - 1
        if safe_url:
            page.goto(safe_url, wait_until="domcontentloaded", timeout=25000)
        return {"index": controller._active_index, "url": page.url, "title": page.title()}

    return controller.run_in_session(_new, launch_if_closed=True)


def switch_tab(controller: BrowserController, index: int) -> dict[str, Any]:
    def _sw(_ctx_pair):
        if index < 0 or index >= len(controller._pages):
            raise IndexError(f"Tab index {index} out of range.")
        controller._active_index = index
        page = controller._pages[index]
        page.bring_to_front()
        return {"index": index, "url": page.url, "title": page.title()}

    return controller.run_in_session(_sw, launch_if_closed=False)


def close_tab(controller: BrowserController, index: int | None = None) -> dict[str, Any]:
    if not controller.is_open():
        return {"closed": False, "open": False, "message": "No APEX-managed browser session is currently open."}

    def _close(_ctx_pair):
        if not controller._pages:
            return {"closed": False}
        target = controller._active_index if index is None else index
        if target < 0 or target >= len(controller._pages):
            raise IndexError(f"Tab index {target} out of range.")
        page = controller._pages.pop(target)
        page.close()
        if controller._pages:
            controller._active_index = min(controller._active_index, len(controller._pages) - 1)
        return {"closed": True, "remaining_tabs": len(controller._pages)}

    return controller.run_in_session(_close, launch_if_closed=False)


def fill_and_submit_form(
    controller: BrowserController,
    fields: dict[str, str],
    submit_selector: str | None = None,
) -> dict[str, Any]:
    """Fill form CSS selectors and optionally submit (Level 2 confirmation gated by ToolRouter)."""
    def _fill(_ctx_pair):
        page = controller.get_active_page()
        filled = []
        for selector, value in fields.items():
            page.fill(selector, value, timeout=8000)
            filled.append(selector)
        submitted = False
        if submit_selector:
            page.click(submit_selector, timeout=8000)
            submitted = True
        return {"filled": filled, "submitted": submitted, "url": page.url}

    return controller.run_in_session(_fill, launch_if_closed=False)


def download_from_selector(
    controller: BrowserController,
    click_selector: str,
    dest_dir: Path | None = None,
) -> dict[str, Any]:
    """Trigger and save a download from an active page selector (Level 2 confirmation gated)."""
    target_dir = dest_dir or (TEMP_DIR / "downloads")
    target_dir.mkdir(parents=True, exist_ok=True)

    def _dl(_ctx_pair):
        page = controller.get_active_page()
        with page.expect_download(timeout=20000) as dl_info:
            page.click(click_selector, timeout=8000)
        dl = dl_info.value
        dest = target_dir / dl.suggested_filename
        dl.save_as(str(dest))
        return {"downloaded": True, "path": str(dest), "filename": dl.suggested_filename}

    return controller.run_in_session(_dl, launch_if_closed=False)


def click_page_element(controller: BrowserController, target: str) -> dict[str, Any]:
    """Click a visible link, button, or element by visible text, aria-label, or CSS selector."""
    q = target.strip()
    if not q:
        raise ValueError("Click target cannot be empty.")

    def _click(_ctx_pair):
        page = controller.get_active_page()
        strategies = [
            ("text", lambda: page.get_by_text(q, exact=False).first),
            ("button_role", lambda: page.get_by_role("button", name=q).first),
            ("link_role", lambda: page.get_by_role("link", name=q).first),
            ("css", lambda: page.locator(q).first),
        ]
        last_err = ""
        for strategy, loc_fn in strategies:
            try:
                loc = loc_fn()
                if loc.count() > 0:
                    loc.click(timeout=5000)
                    return {"clicked": True, "strategy": strategy, "target": q, "url": page.url, "title": page.title()}
            except Exception as exc:
                last_err = str(exc)
        return {"clicked": False, "error": f"Could not find clickable element '{q}': {last_err}"}

    return controller.run_in_session(_click, launch_if_closed=False)


def scroll_browser_page(controller: BrowserController, direction: str = "down", pixels: int = 500) -> dict[str, Any]:
    """Scroll the active webpage up, down, top, or bottom."""
    d = direction.strip().lower()
    amt = max(100, min(3000, abs(int(pixels))))

    def _scroll(_ctx_pair):
        page = controller.get_active_page()
        if d == "top":
            page.evaluate("window.scrollTo(0, 0)")
        elif d == "bottom":
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        elif d == "up":
            page.evaluate(f"window.scrollBy(0, -{amt})")
        else:
            page.evaluate(f"window.scrollBy(0, {amt})")
        return {"scrolled": True, "direction": d, "url": page.url}

    return controller.run_in_session(_scroll, launch_if_closed=False)


def navigate_history(controller: BrowserController, action: str = "back") -> dict[str, Any]:
    """Navigate back or forward in browser tab history."""
    act = action.strip().lower()

    def _nav(_ctx_pair):
        page = controller.get_active_page()
        if act == "forward":
            page.go_forward(wait_until="domcontentloaded", timeout=15000)
        elif act == "reload":
            page.reload(wait_until="domcontentloaded", timeout=15000)
        else:
            page.go_back(wait_until="domcontentloaded", timeout=15000)
        return {"navigated": act, "url": page.url, "title": page.title()}

    return controller.run_in_session(_nav, launch_if_closed=False)
