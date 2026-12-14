"""Authorized web-app workflows for YouTube, Gmail (multi-account safe), and WhatsApp Web."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus

from browser.automation import BrowserController
from browser.navigation import close_tab, open_url
from browser.page_reader import wrap_untrusted_webpage


def open_youtube(controller: BrowserController, query: str = "", headless: bool = False) -> dict[str, Any]:
    """Navigate to YouTube (or search YouTube) and verify page load."""
    url = (
        f"https://www.youtube.com/results?search_query={quote_plus(query.strip())}"
        if query.strip()
        else "https://www.youtube.com"
    )
    res = open_url(controller, url, headless=headless)
    return {"ok": True, "site": "YouTube", "verified": "youtube" in str(res.get("url", "")).lower(), **res}


def gmail_inspect_and_select(
    controller: BrowserController,
    account_hint: str = "",
    headless: bool = False,
) -> dict[str, Any]:
    """Open Gmail, detect login/account-chooser state, and never silently pick an ambiguous account."""

    def _run(_ctx_pair):
        page = controller.get_active_page()
        page.goto("https://mail.google.com/", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(1500)
        url = page.url or ""
        title = page.title() or ""
        body_text = (page.inner_text("body") or "")[:4000]

        # Check for Google Account Chooser / multiple accounts
        accounts: list[str] = []
        try:
            items = page.locator("[data-identifier], [data-email]").all()
            for it in items:
                val = it.get_attribute("data-identifier") or it.get_attribute("data-email") or ""
                if val and val not in accounts:
                    accounts.append(val)
        except Exception:
            pass

        if accounts:
            hint = account_hint.strip().lower()
            if hint in ("second", "2nd", "2") and len(accounts) >= 2:
                chosen = accounts[1]
                page.locator(f'[data-identifier="{chosen}"], [data-email="{chosen}"]').first.click(timeout=5000)
                page.wait_for_timeout(1500)
                return {
                    "state": "account_selected",
                    "selected_account": chosen,
                    "accounts": accounts,
                    "url": page.url,
                    "title": page.title(),
                }
            if hint:
                matches = [a for a in accounts if hint in a.lower()]
                if len(matches) == 1:
                    chosen = matches[0]
                    page.locator(f'[data-identifier="{chosen}"], [data-email="{chosen}"]').first.click(timeout=5000)
                    page.wait_for_timeout(1500)
                    return {
                        "state": "account_selected",
                        "selected_account": chosen,
                        "accounts": accounts,
                        "url": page.url,
                        "title": page.title(),
                    }
            return {
                "state": "account_selection_required",
                "accounts": accounts,
                "message": "Multiple Google accounts are visible. Please ask the user which account to select.",
                "url": url,
                "title": title,
            }

        if "accounts.google.com" in url:
            return {
                "state": "login_required",
                "message": "Gmail requires manual sign-in. Ask the user to sign in manually in the browser.",
                "url": url,
                "title": title,
            }

        return {
            "state": "signed_in",
            "url": url,
            "title": title,
            "wrapped_preview": wrap_untrusted_webpage(url, title, body_text),
        }

    return controller.run_in_session(_run, launch_if_closed=True, headless=headless, persistent=True)


def whatsapp_control(
    controller: BrowserController,
    action: str,
    contact: str = "",
    message: str = "",
    headless: bool = False,
) -> dict[str, Any]:
    """Authorized WhatsApp Web control: open, QR check, find chat, read untrusted messages, draft, and send."""
    act = action.strip().lower()

    if act == "close":
        try:
            return close_tab(controller)
        except Exception:
            return {"closed": False, "note": "No open browser tab to close."}

    def _wa(_ctx_pair):
        page = controller.get_active_page()
        if "web.whatsapp.com" not in (page.url or ""):
            page.goto("https://web.whatsapp.com/", wait_until="domcontentloaded", timeout=30000)

        # Wait up to 8s for either QR login prompt or authenticated chat list
        qr_visible = False
        chat_list_visible = False
        for _ in range(16):
            try:
                chat_loc = page.locator('#pane-side, [data-testid="chat-list"], [aria-label="Chat list"]')
                if chat_loc.count() > 0 and chat_loc.first.is_visible():
                    chat_list_visible = True
                    break
            except Exception:
                pass
            try:
                qr_loc = page.locator(
                    'canvas, [data-testid="qrcode"], [data-ref], '
                    'div:has-text("Steps to log in"), div:has-text("Log in with phone number")'
                )
                if qr_loc.count() > 0 and qr_loc.first.is_visible():
                    qr_visible = True
                    break
            except Exception:
                pass
            page.wait_for_timeout(500)

        if qr_visible or not chat_list_visible:
            needs_login = qr_visible or ("/login" in (page.url or "").lower())
            return {
                "authenticated": False,
                "qr_required": True if needs_login else False,
                "message": (
                    "WhatsApp Web requires QR login. Please scan the QR code manually in the browser."
                    if needs_login
                    else "WhatsApp Web is loading or requires manual login in the browser."
                ),
                "url": page.url,
                "title": page.title(),
            }

        if act == "open":
            return {
                "authenticated": True,
                "qr_required": False,
                "url": page.url,
                "title": page.title(),
                "message": "WhatsApp Web is open.",
            }

        if act == "find_chat":
            if not contact.strip():
                return {"ok": False, "error": "Contact name is required."}
            search_box = page.locator('[contenteditable="true"][data-tab="3"], div[role="textbox"]').first
            search_box.click(timeout=6000)
            search_box.fill(contact.strip(), timeout=5000)
            page.wait_for_timeout(1200)
            results = page.locator('#pane-side [role="listitem"] span[title]').all()
            names: list[str] = []
            for r in results[:10]:
                t = r.get_attribute("title") or ""
                if t and t not in names:
                    names.append(t)
            exact = [n for n in names if n.lower() == contact.strip().lower()]
            if len(exact) == 1:
                page.locator(f'#pane-side span[title="{exact[0]}"]').first.click(timeout=5000)
                return {"ok": True, "opened_chat": exact[0], "matches": names}
            if len(names) == 1:
                page.locator(f'#pane-side span[title="{names[0]}"]').first.click(timeout=5000)
                return {"ok": True, "opened_chat": names[0], "matches": names}
            if len(names) > 1:
                return {
                    "ok": False,
                    "ambiguous": True,
                    "matches": names,
                    "message": f"Multiple contacts matched '{contact}': {', '.join(names)}. Ask the user which contact to open.",
                }
            return {"ok": False, "matches": [], "error": f"No WhatsApp chat found matching '{contact}'."}

        if act == "read_latest":
            msgs = page.locator('#main div.message-in, #main div.message-out').all()
            tail = msgs[-6:] if msgs else []
            texts: list[str] = []
            for m in tail:
                try:
                    texts.append(m.inner_text(timeout=1500).strip())
                except Exception:
                    pass
            joined = "\n---\n".join(t for t in texts if t)
            return {
                "ok": True,
                "message_count": len(texts),
                "wrapped_messages": wrap_untrusted_webpage(page.url, page.title(), joined),
            }

        if act == "draft_reply":
            if not message.strip():
                return {"ok": False, "error": "Draft message cannot be empty."}
            composer = page.locator('#main footer [contenteditable="true"]').last
            composer.click(timeout=5000)
            composer.fill(message.strip(), timeout=5000)
            return {
                "ok": True,
                "drafted": True,
                "sent": False,
                "draft_text": message.strip(),
                "message": "Reply typed into WhatsApp composer (NOT sent yet). Show this draft to the user and ask for confirmation before sending.",
            }

        if act == "send_reply":
            composer = page.locator('#main footer [contenteditable="true"]').last
            if message.strip():
                composer.click(timeout=5000)
                composer.fill(message.strip(), timeout=5000)
            send_btn = page.locator('#main footer button[aria-label="Send"], #main footer [data-icon="send"]').first
            if send_btn.count() > 0:
                send_btn.click(timeout=5000)
            else:
                composer.press("Enter")
            return {"ok": True, "sent": True, "message": "Confirmed WhatsApp reply sent."}

        return {"ok": False, "error": f"Unknown WhatsApp action: {action}"}

    return controller.run_in_session(_wa, launch_if_closed=True, headless=headless, persistent=True)
