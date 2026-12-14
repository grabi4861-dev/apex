"""APEX News Intelligence package."""

from news.collector import (
    DEFAULT_FEEDS,
    PRIORITY_SECTIONS,
    NewsArticle,
    NewsFeedSource,
    fetch_news,
    fetch_news_with_diagnostics,
    fetch_wikipedia_summary,
    parse_rss_or_atom,
    search_live_news,
)
from news.documents import create_and_open_news_document, detect_installed_document_editor, get_news_documents_dir
from news.reader import NewsSpeechReader, format_story_for_speech
from news.research import (
    NewsSessionTracker,
    fetch_article_content,
    open_google_search_for_headline,
    open_url_in_configured_browser,
)
from news.summarizer import (
    BriefingSection,
    NewsBriefing,
    build_daily_briefing,
    explain_story,
    format_briefing_markdown,
    format_briefing_text,
    format_news_digest,
    research_topic_with_factcheck,
    summarize_articles_with_ai,
)

__all__ = [
    "BriefingSection",
    "DEFAULT_FEEDS",
    "NewsArticle",
    "NewsBriefing",
    "NewsFeedSource",
    "NewsSessionTracker",
    "NewsSpeechReader",
    "PRIORITY_SECTIONS",
    "build_daily_briefing",
    "create_and_open_news_document",
    "detect_installed_document_editor",
    "explain_story",
    "fetch_article_content",
    "fetch_news",
    "fetch_news_with_diagnostics",
    "fetch_wikipedia_summary",
    "format_briefing_markdown",
    "format_briefing_text",
    "format_news_digest",
    "format_story_for_speech",
    "get_news_documents_dir",
    "open_google_search_for_headline",
    "open_url_in_configured_browser",
    "parse_rss_or_atom",
    "research_topic_with_factcheck",
    "search_live_news",
    "summarize_articles_with_ai",
]
