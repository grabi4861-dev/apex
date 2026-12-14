"""Live article content extraction, Chrome-profile-preserving opening, and story tracking."""

from __future__ import annotations

import html
import ipaddress
import logging
import re
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import quote_plus, urlparse

import httpx

from browser.chrome_profiles import open_chrome_profile
from browser.navigation import validate_public_url
from news.collector import NewsArticle

logger = logging.getLogger("apex.news.research")

_ORDINAL_WORDS: dict[str, int] = {
    "first": 1, "1st": 1, "one": 1, "1": 1,
    "second": 2, "2nd": 2, "two": 2, "2": 2,
    "third": 3, "3rd": 3, "three": 3, "3": 3,
    "fourth": 4, "4th": 4, "four": 4, "4": 4,
    "fifth": 5, "5th": 5, "five": 5, "5": 5,
    "sixth": 6, "6th": 6, "six": 6, "6": 6,
    "seventh": 7, "7th": 7, "seven": 7, "7": 7,
    "eighth": 8, "8th": 8, "eight": 8, "8": 8,
    "ninth": 9, "9th": 9, "nine": 9, "9": 9,
    "tenth": 10, "10th": 10, "ten": 10, "10": 10,
}


def _is_public_hostname(url: str) -> tuple[bool, str]:
    """Verify URL resolves only to public non-loopback/non-private IP addresses (SSRF guard)."""
    safe_url = validate_public_url(url)
    host = (urlparse(safe_url).hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "::1"):
        return False, "Blocked local/loopback host."
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip_str = info[4][0].split("%")[0]
            ip_obj = ipaddress.ip_address(ip_str)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved or ip_obj.is_multicast:
                return False, f"Blocked non-public IP target ({ip_obj})."
    except socket.gaierror:
        return True, safe_url
    return True, safe_url


@dataclass
class ArticleContentResult:
    url: str
    final_url: str
    accessible: bool
    status_code: int
    title: str = ""
    published: str = ""
    description: str = ""
    text: str = ""
    supporting_links: list[str] = field(default_factory=list)
    error: str = ""


def _extract_readable_html(raw_html: str) -> tuple[str, str, str, str, list[str]]:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    title = html.unescape(" ".join((title_m.group(1) if title_m else "").split()))

    desc_m = re.search(
        r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\'](.*?)["\']',
        raw_html,
        re.IGNORECASE | re.DOTALL,
    )
    desc = html.unescape(" ".join((desc_m.group(1) if desc_m else "").split()))

    pub_m = re.search(
        r'<meta[^>]+(?:name|property)=["\'](?:article:published_time|pubdate|publish-date|date)["\'][^>]+content=["\'](.*?)["\']',
        raw_html,
        re.IGNORECASE | re.DOTALL,
    )
    pub = html.unescape((pub_m.group(1) if pub_m else "").strip())

    # Remove script/style/noscript/svg/nav/footer blocks before extracting paragraph text
    cleaned = re.sub(
        r"<(script|style|noscript|svg|nav|footer|aside|header)[^>]*>.*?</\1>",
        " ",
        raw_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    paras = re.findall(r"<(?:p|h1|h2|h3|li)[^>]*>(.*?)</(?:p|h1|h2|h3|li)>", cleaned, re.IGNORECASE | re.DOTALL)
    blocks: list[str] = []
    for p in paras:
        txt = html.unescape(re.sub(r"<[^>]+>", " ", p))
        txt = " ".join(txt.split())
        if len(txt) >= 35:
            blocks.append(txt)
    body_text = "\n\n".join(blocks)[:8000]

    # Collect external reference links inside article body
    hrefs = re.findall(r'href=["\'](https?://[^"\'>\s]+)["\']', cleaned, re.IGNORECASE)
    unique_links: list[str] = []
    for h in hrefs:
        if h not in unique_links and not any(skip in h.lower() for skip in ("doubleclick", "facebook.com/sharer", "twitter.com/intent", "fonts.googleapis")):
            unique_links.append(h)
        if len(unique_links) >= 6:
            break

    return title, desc, pub, body_text, unique_links


def fetch_article_content(url: str, timeout_sec: float = 10.0) -> ArticleContentResult:
    """Fetch and extract accessible article text safely, never pretending to read blocked/paywalled pages."""
    try:
        ok, safe_or_err = _is_public_hostname(url)
    except ValueError as exc:
        return ArticleContentResult(url=url, final_url=url, accessible=False, status_code=0, error=str(exc))

    if not ok:
        return ArticleContentResult(url=url, final_url=url, accessible=False, status_code=0, error=safe_or_err)

    safe_url = safe_or_err
    try:
        with httpx.Client(
            timeout=timeout_sec,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        ) as client:
            resp = client.get(safe_url)
            final_url = str(resp.url)
            if resp.status_code in (401, 403, 404, 429, 451) or resp.status_code >= 500:
                return ArticleContentResult(
                    url=safe_url,
                    final_url=final_url,
                    accessible=False,
                    status_code=resp.status_code,
                    error=f"Publisher returned HTTP {resp.status_code}; full article text could not be retrieved.",
                )
            content_type = resp.headers.get("content-type", "").lower()
            if "html" not in content_type and "text" not in content_type:
                return ArticleContentResult(
                    url=safe_url,
                    final_url=final_url,
                    accessible=False,
                    status_code=resp.status_code,
                    error=f"Unsupported content type: {content_type}",
                )
            title, desc, pub, body_text, links = _extract_readable_html(resp.text)
            if len(body_text.strip()) < 120:
                return ArticleContentResult(
                    url=safe_url,
                    final_url=final_url,
                    accessible=False,
                    status_code=resp.status_code,
                    title=title,
                    description=desc,
                    published=pub,
                    supporting_links=links,
                    error="Article body is JS-gated, paywalled, or too short to extract reliably.",
                )
            return ArticleContentResult(
                url=safe_url,
                final_url=final_url,
                accessible=True,
                status_code=resp.status_code,
                title=title,
                published=pub,
                description=desc,
                text=body_text,
                supporting_links=links,
            )
    except Exception as exc:
        return ArticleContentResult(
            url=safe_url,
            final_url=safe_url,
            accessible=False,
            status_code=0,
            error=f"Could not retrieve article ({type(exc).__name__}): {exc}",
        )


def open_url_in_configured_browser(
    url: str,
    profile_query: str = "",
    chrome_aliases: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Open a validated public URL in Chrome preserving the intended profile, falling back to xdg-open."""
    safe_url = validate_public_url(url)
    chrome_res = open_chrome_profile(profile_query=profile_query, url=safe_url, aliases=chrome_aliases)
    if chrome_res.get("opened"):
        return {
            "opened": True,
            "method": "google_chrome",
            "url": safe_url,
            "profile": chrome_res.get("profile"),
            "verified": chrome_res.get("verified", True),
        }

    # If profile_query was ambiguous or Chrome unavailable, try default profile or xdg-open cleanly
    if profile_query:
        fallback_chrome = open_chrome_profile(profile_query="", url=safe_url, aliases=chrome_aliases)
        if fallback_chrome.get("opened"):
            return {
                "opened": True,
                "method": "google_chrome_default",
                "url": safe_url,
                "profile": fallback_chrome.get("profile"),
                "verified": fallback_chrome.get("verified", True),
            }

    if shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", safe_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"opened": True, "method": "xdg-open", "url": safe_url, "verified": True}
    return {"opened": False, "url": safe_url, "error": chrome_res.get("error") or "No browser launcher available."}


def open_google_search_for_headline(
    headline: str,
    profile_query: str = "",
    chrome_aliases: dict[str, str] | None = None,
) -> dict[str, Any]:
    q = " ".join(headline.strip().split())
    if not q:
        return {"opened": False, "error": "Headline is empty."}
    search_url = f"https://www.google.com/search?q={quote_plus(q)}"
    return open_url_in_configured_browser(search_url, profile_query=profile_query, chrome_aliases=chrome_aliases)


class NewsSessionTracker:
    """Tracks the most recently presented news stories so follow-ups like 'the third story' resolve deterministically."""

    def __init__(self) -> None:
        self.stories: list[NewsArticle] = []
        self.current_index: int = 0
        self.last_briefing_text: str = ""
        self.last_document_path: str = ""

    def update(self, stories: list[NewsArticle], briefing_text: str = "") -> None:
        self.stories = list(stories)
        self.current_index = 0
        if briefing_text:
            self.last_briefing_text = briefing_text

    def resolve_story(self, reference: str = "") -> Optional[NewsArticle]:
        if not self.stories:
            return None
        ref = " ".join((reference or "").strip().lower().split())
        if not ref or ref in ("this", "current", "that", "it", "same"):
            idx = max(0, min(self.current_index, len(self.stories) - 1))
            return self.stories[idx]
        if ref in ("next",):
            self.current_index = min(len(self.stories) - 1, self.current_index + 1)
            return self.stories[self.current_index]
        if ref in ("last", "latest"):
            self.current_index = 0 if ref == "latest" else len(self.stories) - 1
            return self.stories[self.current_index]

        # Numeric or ordinal matching ("3", "third", "story 3", "third news story")
        for token, num in _ORDINAL_WORDS.items():
            if re.search(rf"\b{re.escape(token)}\b", ref):
                idx = num - 1
                if 0 <= idx < len(self.stories):
                    self.current_index = idx
                    return self.stories[idx]
        m = re.search(r"\b(\d+)\b", ref)
        if m:
            idx = int(m.group(1)) - 1
            if 0 <= idx < len(self.stories):
                self.current_index = idx
                return self.stories[idx]

        # Headline / source / category keyword match
        for idx, art in enumerate(self.stories):
            hay = f"{art.title} {art.source_name} {art.category}".lower()
            if ref in hay or all(w in hay for w in ref.split()[:3] if len(w) >= 3):
                self.current_index = idx
                return art

        return self.stories[max(0, min(self.current_index, len(self.stories) - 1))]
