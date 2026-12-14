"""Live multi-source news collector with priority categorization, timestamp parsing, and deduplication."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Iterable
from urllib.parse import quote_plus, urlparse
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger("apex.news.collector")

IST = ZoneInfo("Asia/Kolkata")

PRIORITY_SECTIONS: tuple[tuple[int, str, str], ...] = (
    (1, "cybersecurity", "SECTION 1 — CYBERSECURITY AND CYBERCRIME"),
    (2, "ai", "SECTION 2 — ARTIFICIAL INTELLIGENCE"),
    (3, "data_tech", "SECTION 3 — DATA AND TECHNOLOGY"),
    (4, "mystery", "SECTION 4 — MYSTERY AND INVESTIGATIONS"),
    (5, "karnataka", "SECTION 5 — KARNATAKA"),
)

SECTION_KEY_BY_LABEL: dict[str, str] = {
    "cybersecurity": "cybersecurity",
    "cyber": "cybersecurity",
    "cybercrime": "cybersecurity",
    "security": "cybersecurity",
    "data security": "cybersecurity",
    "anonymous": "cybersecurity",
    "ai": "ai",
    "artificial intelligence": "ai",
    "data_tech": "data_tech",
    "data and technology": "data_tech",
    "technology": "data_tech",
    "tech": "data_tech",
    "linux": "data_tech",
    "mystery": "mystery",
    "mysteries": "mystery",
    "investigations": "mystery",
    "illuminati": "mystery",
    "karnataka": "karnataka",
    "bengaluru": "karnataka",
    "mysuru": "karnataka",
    "chamarajanagar": "karnataka",
    "india": "karnataka",
    "international": "karnataka",
}


@dataclass(frozen=True)
class NewsFeedSource:
    name: str
    url: str
    category: str  # Cybersecurity | AI | Technology | Mystery | Karnataka | India | International
    credibility: str
    section_key: str = ""
    priority: int = 5


@dataclass(frozen=True)
class NewsArticle:
    title: str
    link: str
    published: str
    summary: str
    source_name: str
    category: str
    credibility: str
    published_iso: str = ""
    published_local: str = ""
    published_ts: float = 0.0
    section_key: str = ""
    priority: int = 5
    status: str = "confirmed"  # confirmed | developing | unverified | historical_fact | theory_or_allegation
    why_it_matters: str = ""
    verified_facts: tuple[str, ...] = field(default_factory=tuple)
    supporting_links: tuple[str, ...] = field(default_factory=tuple)
    source_url: str = ""


DEFAULT_FEEDS: tuple[NewsFeedSource, ...] = (
    # PRIORITY 1 — CYBERSECURITY AND CYBERCRIME
    NewsFeedSource(
        name="CISA Cybersecurity Advisories",
        url="https://www.cisa.gov/cybersecurity-advisories/all.xml",
        category="Cybersecurity",
        credibility="Official Government Advisory",
        section_key="cybersecurity",
        priority=1,
    ),
    NewsFeedSource(
        name="BleepingComputer",
        url="https://www.bleepingcomputer.com/feed/",
        category="Cybersecurity",
        credibility="Established Cybersecurity Publication",
        section_key="cybersecurity",
        priority=1,
    ),
    NewsFeedSource(
        name="The Hacker News",
        url="https://feeds.feedburner.com/TheHackersNews",
        category="Cybersecurity",
        credibility="Established Security Research Publication",
        section_key="cybersecurity",
        priority=1,
    ),
    NewsFeedSource(
        name="Krebs on Security",
        url="https://krebsonsecurity.com/feed/",
        category="Cybersecurity",
        credibility="Investigative Security Journalism",
        section_key="cybersecurity",
        priority=1,
    ),
    NewsFeedSource(
        name="Google News — Cybersecurity & CERT-In",
        url="https://news.google.com/rss/search?q=CERT-In+OR+cybersecurity+OR+ransomware+OR+%22data+breach%22+OR+vulnerability&hl=en-IN&gl=IN&ceid=IN:en",
        category="Cybersecurity",
        credibility="Live News Aggregator (Verify Publisher)",
        section_key="cybersecurity",
        priority=1,
    ),
    # PRIORITY 2 — ARTIFICIAL INTELLIGENCE
    NewsFeedSource(
        name="OpenAI News",
        url="https://openai.com/news/rss.xml",
        category="AI",
        credibility="Official AI Research & Company Announcement",
        section_key="ai",
        priority=2,
    ),
    NewsFeedSource(
        name="Google AI Blog",
        url="https://blog.google/technology/ai/rss/",
        category="AI",
        credibility="Official AI Research & Company Announcement",
        section_key="ai",
        priority=2,
    ),
    NewsFeedSource(
        name="MIT Technology Review — AI",
        url="https://www.technologyreview.com/topic/artificial-intelligence/feed",
        category="AI",
        credibility="Established Science & Tech Publication",
        section_key="ai",
        priority=2,
    ),
    NewsFeedSource(
        name="Google News — Artificial Intelligence",
        url="https://news.google.com/rss/search?q=Gemini+AI+OR+OpenAI+OR+%22AI+model%22+OR+%22AI+agents%22+OR+robotics&hl=en-US&gl=US&ceid=US:en",
        category="AI",
        credibility="Live News Aggregator (Verify Publisher)",
        section_key="ai",
        priority=2,
    ),
    # PRIORITY 3 — DATA AND TECHNOLOGY
    NewsFeedSource(
        name="Ars Technica",
        url="https://feeds.arstechnica.com/arstechnica/index",
        category="Technology",
        credibility="Established Tech Publication",
        section_key="data_tech",
        priority=3,
    ),
    NewsFeedSource(
        name="Phoronix",
        url="https://www.phoronix.com/rss.php",
        category="Technology",
        credibility="Linux & Open-Source Publication",
        section_key="data_tech",
        priority=3,
    ),
    NewsFeedSource(
        name="Google News — Data, Cloud & Linux",
        url="https://news.google.com/rss/search?q=Linux+OR+%22open+source%22+OR+%22data+privacy%22+OR+PostgreSQL+OR+%22cloud+computing%22&hl=en-US&gl=US&ceid=US:en",
        category="Technology",
        credibility="Live News Aggregator (Verify Publisher)",
        section_key="data_tech",
        priority=3,
    ),
    # PRIORITY 4 — MYSTERY, UNSOLVED EVENTS AND INVESTIGATIONS
    NewsFeedSource(
        name="Live Science",
        url="https://www.livescience.com/feeds/all",
        category="Mystery",
        credibility="Established Science & Archaeology Publication",
        section_key="mystery",
        priority=4,
    ),
    NewsFeedSource(
        name="Google News — Archaeology & Unsolved Mysteries",
        url="https://news.google.com/rss/search?q=archaeology+discovery+OR+%22unsolved+mystery%22+OR+%22scientific+discovery%22+OR+%22ancient+discovery%22&hl=en-US&gl=US&ceid=US:en",
        category="Mystery",
        credibility="Live News Aggregator (Fact-Checked Labeling Required)",
        section_key="mystery",
        priority=4,
    ),
    # PRIORITY 5 — KARNATAKA NEWS (+ major India/World context)
    NewsFeedSource(
        name="The Hindu — Karnataka",
        url="https://www.thehindu.com/news/national/karnataka/feeder/default.rss",
        category="Karnataka",
        credibility="Established Regional/National Newspaper",
        section_key="karnataka",
        priority=5,
    ),
    NewsFeedSource(
        name="Google News — Karnataka, Bengaluru, Mysuru & Chamarajanagar",
        url="https://news.google.com/rss/search?q=Karnataka+OR+Bengaluru+OR+Mysuru+OR+Chamarajanagar&hl=en-IN&gl=IN&ceid=IN:en",
        category="Karnataka",
        credibility="Live News Aggregator (Verify Publisher)",
        section_key="karnataka",
        priority=5,
    ),
    NewsFeedSource(
        name="The Hindu — National",
        url="https://www.thehindu.com/news/national/feeder/default.rss",
        category="India",
        credibility="Established National Newspaper",
        section_key="karnataka",
        priority=5,
    ),
    NewsFeedSource(
        name="BBC World News",
        url="https://feeds.bbci.co.uk/news/world/rss.xml",
        category="International",
        credibility="Public Service Broadcaster",
        section_key="karnataka",
        priority=5,
    ),
)


def _strip_html(raw: str) -> str:
    import html

    text = html.unescape(raw or "")
    clean = re.sub(r"<[^>]+>", " ", text)
    return " ".join(clean.split())


def parse_published_datetime(raw: str) -> tuple[str, str, float]:
    """Parse RSS/Atom date strings into (iso_utc, formatted_IST, unix_ts)."""
    val = (raw or "").strip()
    if not val:
        return "", "", 0.0
    dt: datetime | None = None
    try:
        dt = parsedate_to_datetime(val)
    except (TypeError, ValueError, IndexError):
        dt = None
    if dt is None:
        cleaned = val.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(cleaned)
        except ValueError:
            return "", val, 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt_ist = dt.astimezone(IST)
    return (
        dt.astimezone(timezone.utc).isoformat(timespec="seconds"),
        dt_ist.strftime("%Y-%m-%d %I:%M %p IST"),
        dt.timestamp(),
    )


def _infer_section_key(source: NewsFeedSource, title: str, summary: str) -> tuple[str, int]:
    if source.section_key:
        for num, key, _ in PRIORITY_SECTIONS:
            if key == source.section_key:
                return key, num
    cat_key = SECTION_KEY_BY_LABEL.get(source.category.lower(), "")
    if cat_key:
        for num, key, _ in PRIORITY_SECTIONS:
            if key == cat_key:
                return key, num
    text = f"{title} {summary}".lower()
    if any(k in text for k in ("cve-", "ransomware", "malware", "phishing", "cyber", "breach", "hack", "cert-in", "cisa")):
        return "cybersecurity", 1
    if any(k in text for k in ("openai", "gemini", "llm", "artificial intelligence", "ai model", "robotics", "anthropic")):
        return "ai", 2
    if any(k in text for k in ("linux", "database", "postgres", "cloud", "kernel", "open source", "privacy")):
        return "data_tech", 3
    if any(k in text for k in ("karnataka", "bengaluru", "mysuru", "chamarajanagar")):
        return "karnataka", 5
    return "data_tech", 3


def _classify_initial_status(source: NewsFeedSource, title: str, summary: str) -> str:
    combined = f"{title} {summary}".lower()
    if any(tok in combined for tok in ("alleged", "rumor", "rumour", "claim", "conspiracy", "unconfirmed", "speculation", "purported")):
        return "unverified"
    if any(tok in combined for tok in ("developing", "live updates", "ongoing", "investigation underway", "breaking")):
        return "developing"
    if "aggregator" in source.credibility.lower() and source.section_key == "mystery":
        return "developing"
    return "confirmed"


def parse_rss_or_atom(xml_text: str, source: NewsFeedSource, limit: int = 8) -> list[NewsArticle]:
    """Parse RSS 2.0 or Atom XML cleanly without external XML parsers."""
    root = ET.fromstring(xml_text)
    articles: list[NewsArticle] = []

    # RSS 2.0 <channel><item>
    items = root.findall(".//item")
    if items:
        for item in items[:limit]:
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date") or "").strip()
            desc = (item.findtext("description") or "").strip()
            src_el = item.find("source")
            publisher_name = (src_el.text or "").strip() if src_el is not None and src_el.text else ""
            publisher_url = (src_el.attrib.get("url", "") or "").strip() if src_el is not None else ""

            title = _strip_html(raw_title)
            effective_source = source.name
            if publisher_name and "google news" in source.name.lower():
                effective_source = publisher_name
                # Google News RSS often appends " - Publisher" to title; strip duplicate suffix cleanly
                suffix = f" - {publisher_name}"
                if title.endswith(suffix):
                    title = title[: -len(suffix)].strip()

            if title and link:
                pub_iso, pub_local, pub_ts = parse_published_datetime(pub)
                sec_key, prio = _infer_section_key(source, title, desc)
                summary_clean = _strip_html(desc)[:450]
                if not summary_clean or summary_clean == title:
                    summary_clean = f"Reported by {effective_source}."
                supporting = tuple(u for u in (publisher_url,) if u and u != link)
                articles.append(
                    NewsArticle(
                        title=title,
                        link=link,
                        published=pub_local or pub,
                        summary=summary_clean,
                        source_name=effective_source,
                        category=source.category,
                        credibility=source.credibility,
                        published_iso=pub_iso,
                        published_local=pub_local or pub,
                        published_ts=pub_ts,
                        section_key=sec_key,
                        priority=prio,
                        status=_classify_initial_status(source, title, summary_clean),
                        supporting_links=supporting,
                        source_url=publisher_url or link,
                    )
                )
        return articles

    # Atom <entry>
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    entries = root.findall(".//atom:entry", ns) or root.findall(".//entry")
    for entry in entries[:limit]:
        title = _strip_html(entry.findtext("atom:title", namespaces=ns) or entry.findtext("title") or "")
        link_el = entry.find("atom:link", ns) or entry.find("link")
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        pub = (
            entry.findtext("atom:published", namespaces=ns)
            or entry.findtext("atom:updated", namespaces=ns)
            or entry.findtext("published")
            or entry.findtext("updated")
            or ""
        ).strip()
        desc = (
            entry.findtext("atom:summary", namespaces=ns)
            or entry.findtext("atom:content", namespaces=ns)
            or entry.findtext("summary")
            or ""
        ).strip()
        if title and link:
            pub_iso, pub_local, pub_ts = parse_published_datetime(pub)
            sec_key, prio = _infer_section_key(source, title, desc)
            summary_clean = _strip_html(desc)[:450]
            articles.append(
                NewsArticle(
                    title=title,
                    link=link,
                    published=pub_local or pub,
                    summary=summary_clean,
                    source_name=source.name,
                    category=source.category,
                    credibility=source.credibility,
                    published_iso=pub_iso,
                    published_local=pub_local or pub,
                    published_ts=pub_ts,
                    section_key=sec_key,
                    priority=prio,
                    status=_classify_initial_status(source, title, summary_clean),
                    source_url=link,
                )
            )
    return articles


def _title_tokens(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{3,}", title.lower())
    stop = {"the", "and", "for", "with", "from", "that", "this", "into", "over", "after", "new", "says"}
    return {w for w in words if w not in stop}


def deduplicate_articles(articles: Iterable[NewsArticle]) -> list[NewsArticle]:
    """Remove duplicate stories by canonical URL or high headline token overlap."""
    seen_urls: set[str] = set()
    seen_token_sets: list[set[str]] = []
    deduped: list[NewsArticle] = []

    for art in sorted(articles, key=lambda a: a.published_ts, reverse=True):
        parsed = urlparse(art.link)
        norm_url = f"{parsed.netloc.lower()}{parsed.path.rstrip('/')}"
        if norm_url and norm_url in seen_urls:
            continue
        toks = _title_tokens(art.title)
        is_dup = False
        if len(toks) >= 3:
            for prev in seen_token_sets:
                overlap = len(toks & prev) / max(1, min(len(toks), len(prev)))
                if overlap >= 0.72:
                    is_dup = True
                    break
        if is_dup:
            continue
        if norm_url:
            seen_urls.add(norm_url)
        if toks:
            seen_token_sets.append(toks)
        deduped.append(art)
    return deduped


def filter_recent_articles(articles: Iterable[NewsArticle], max_age_days: int = 10) -> list[NewsArticle]:
    """Filter out stale articles older than max_age_days while keeping undated items only if none dated."""
    if max_age_days <= 0:
        return list(articles)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).timestamp()
    out: list[NewsArticle] = []
    for art in articles:
        if art.published_ts == 0.0 or art.published_ts >= cutoff:
            out.append(art)
    return out


def _fetch_single_feed(client: httpx.Client, feed: NewsFeedSource, limit_per_feed: int) -> tuple[list[NewsArticle], str | None]:
    try:
        resp = client.get(feed.url)
        resp.raise_for_status()
        return parse_rss_or_atom(resp.text, feed, limit=limit_per_feed), None
    except Exception as exc:
        logger.debug("Feed fetch failed for %s: %s", feed.name, exc)
        return [], f"{feed.name}: {type(exc).__name__}"


def resolve_section_filter(category: str) -> str:
    low = (category or "").strip().lower()
    if low in ("", "all", "daily", "today"):
        return ""
    return SECTION_KEY_BY_LABEL.get(low, low)


def fetch_news(
    category: str = "All",
    limit_per_feed: int = 5,
    feeds: Iterable[NewsFeedSource] = DEFAULT_FEEDS,
    max_age_days: int = 14,
) -> list[NewsArticle]:
    """Fetch live articles from configured RSS/Atom feeds in parallel, filtered & deduplicated."""
    articles, _errors = fetch_news_with_diagnostics(
        category=category,
        limit_per_feed=limit_per_feed,
        feeds=feeds,
        max_age_days=max_age_days,
    )
    return articles


def fetch_news_with_diagnostics(
    category: str = "All",
    limit_per_feed: int = 5,
    feeds: Iterable[NewsFeedSource] = DEFAULT_FEEDS,
    max_age_days: int = 14,
) -> tuple[list[NewsArticle], list[str]]:
    """Fetch live articles in parallel and also return any feed fetch errors."""
    cat_low = (category or "").strip().lower()
    sec_filter = resolve_section_filter(category)
    feed_list = list(feeds)

    if not sec_filter:
        selected = feed_list
    else:
        selected = [
            f
            for f in feed_list
            if f.category.lower() == cat_low
            or (f.section_key and f.section_key.lower() == sec_filter)
        ]

    results: list[NewsArticle] = []
    errors: list[str] = []
    if not selected:
        return [], []

    with httpx.Client(timeout=8.0, follow_redirects=True, headers={"User-Agent": "APEX-News-Intelligence/1.0"}) as client:
        with ThreadPoolExecutor(max_workers=min(8, len(selected))) as pool:
            futs = [pool.submit(_fetch_single_feed, client, feed, limit_per_feed) for feed in selected]
            for fut in as_completed(futs):
                arts, err = fut.result()
                results.extend(arts)
                if err:
                    errors.append(err)

    recent = filter_recent_articles(results, max_age_days=max_age_days)
    deduped = deduplicate_articles(recent)
    # Prefer direct publisher feeds over Google News redirects when recency is comparable (same day)
    deduped.sort(
        key=lambda a: (
            a.priority,
            1 if "news.google.com" in a.link else 0,
            -a.published_ts,
        )
    )
    return deduped, errors


def search_live_news(
    query: str,
    *,
    region: str = "IN",
    limit: int = 8,
    section_key: str = "",
) -> dict[str, Any]:
    """Run a live news search via Google News RSS + optional Wikipedia factual summary for historical/investigative queries."""
    clean_q = " ".join((query or "").strip().split())
    if not clean_q:
        return {"ok": False, "articles": [], "error": "Search query cannot be empty."}

    hl = "en-IN" if region.upper() == "IN" else "en-US"
    ceid = f"{region.upper()}:en"
    search_url = f"https://news.google.com/rss/search?q={quote_plus(clean_q)}&hl={hl}&gl={region.upper()}&ceid={ceid}"
    src = NewsFeedSource(
        name=f"Google News Search ({clean_q})",
        url=search_url,
        category=section_key or "Search",
        credibility="Live News Search Result (Verify Publisher)",
        section_key=section_key or "cybersecurity",
        priority=1 if section_key == "cybersecurity" else 4,
    )

    articles: list[NewsArticle] = []
    error_msg = ""
    try:
        with httpx.Client(timeout=9.0, follow_redirects=True, headers={"User-Agent": "APEX-News-Intelligence/1.0"}) as client:
            resp = client.get(search_url)
            resp.raise_for_status()
            articles = parse_rss_or_atom(resp.text, src, limit=limit)
    except Exception as exc:
        error_msg = f"Live news search failed: {type(exc).__name__}: {exc}"

    articles = deduplicate_articles(articles)

    # For historical/investigative topics (e.g., Illuminati, Anonymous), also fetch verified encyclopedic background
    wiki_summary: dict[str, str] | None = None
    low = clean_q.lower()
    if any(tok in low for tok in ("illuminati", "anonymous", "secret societ", "mystery", "history", "truth about")):
        wiki_topic = "Illuminati" if "illuminati" in low else ("Anonymous (hacker group)" if "anonymous" in low else clean_q)
        wiki_summary = fetch_wikipedia_summary(wiki_topic)

    return {
        "ok": bool(articles or wiki_summary),
        "query": clean_q,
        "articles": articles[:limit],
        "wikipedia_reference": wiki_summary,
        "error": error_msg if not articles and not wiki_summary else "",
    }


def fetch_wikipedia_summary(topic: str) -> dict[str, str] | None:
    """Fetch verified encyclopedic context from Wikipedia REST API for fact-checking historical claims."""
    clean = "_".join(topic.strip().split())
    if not clean:
        return None
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote_plus(clean, safe='_()')}"
    try:
        with httpx.Client(timeout=6.0, follow_redirects=True, headers={"User-Agent": "APEX-News-Intelligence/1.0"}) as client:
            resp = client.get(url)
            if resp.status_code != 200:
                return None
            data = resp.json()
            extract = str(data.get("extract") or "").strip()
            page_url = str((data.get("content_urls") or {}).get("desktop", {}).get("page") or "")
            title = str(data.get("title") or topic)
            if extract:
                return {"title": title, "summary": extract[:1200], "url": page_url}
    except Exception:
        return None
    return None
