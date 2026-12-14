"""Real news document generation in ~/Documents/APEX/News/ and desktop editor launching."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from news.summarizer import NewsBriefing, format_briefing_markdown

logger = logging.getLogger("apex.news.documents")

DEFAULT_NEWS_DOCS_DIR = Path.home() / "Documents" / "APEX" / "News"


def get_news_documents_dir(base_dir: Optional[Path] = None) -> Path:
    target = (base_dir or DEFAULT_NEWS_DOCS_DIR).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    return target


def detect_installed_document_editor() -> tuple[str, list[str]] | None:
    """Prefer LibreOffice Writer when installed, otherwise the laptop's default GUI text editor."""
    if shutil.which("lowriter"):
        return "LibreOffice Writer", ["lowriter"]
    if shutil.which("libreoffice"):
        return "LibreOffice Writer", ["libreoffice", "--writer"]
    for bin_name, label in (
        ("gnome-text-editor", "GNOME Text Editor"),
        ("gedit", "gedit"),
        ("kate", "Kate"),
        ("mousepad", "Mousepad"),
        ("pluma", "Pluma"),
        ("xed", "Xed"),
        ("xdg-open", "System Default Editor"),
    ):
        if shutil.which(bin_name):
            return label, [bin_name]
    return None


def create_and_open_news_document(
    briefing: NewsBriefing,
    *,
    topic_label: str = "",
    output_dir: Optional[Path] = None,
    open_in_editor: bool = True,
) -> dict[str, Any]:
    """Write a complete formatted Markdown news document to disk and open it in the system editor."""
    docs_dir = get_news_documents_dir(output_dir)
    date_part = briefing.date_str or datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d")
    if topic_label.strip():
        slug = re.sub(r"[^A-Za-z0-9]+", "_", topic_label.strip()).strip("_").title()
        filename = f"APEX_{slug}_News_{date_part}.md"
        title = f"APEX {topic_label.strip().upper()} NEWS BRIEFING"
    else:
        filename = f"APEX_News_{date_part}.md"
        title = "APEX DAILY INTELLIGENCE BRIEFING"

    doc_path = docs_dir / filename
    content = format_briefing_markdown(briefing, title_override=title)
    doc_path.write_text(content, encoding="utf-8")

    # Verify file existence and non-empty contents on disk
    if not doc_path.is_file() or doc_path.stat().st_size == 0:
        return {
            "ok": False,
            "created": False,
            "editor_opened": False,
            "path": str(doc_path),
            "error": "News document failed verification on disk.",
        }

    result: dict[str, Any] = {
        "ok": True,
        "created": True,
        "path": str(doc_path),
        "filename": filename,
        "directory": str(docs_dir),
        "size_bytes": doc_path.stat().st_size,
        "story_count": len(briefing.all_stories),
        "editor": None,
        "editor_opened": False,
    }

    if not open_in_editor:
        return result

    detected = detect_installed_document_editor()
    if detected is None:
        result["editor_error"] = "No suitable desktop text editor (LibreOffice Writer, gnome-text-editor, gedit, xdg-open) was found."
        return result

    editor_name, base_cmd = detected
    try:
        proc = subprocess.Popen(
            [*base_cmd, str(doc_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        time.sleep(0.35)
        rc = proc.poll()
        # Note: xdg-open or single-instance GUI apps may exit 0 immediately after handing off to the running editor daemon
        opened_ok = rc is None or rc == 0
        result["editor"] = editor_name
        result["editor_pid"] = proc.pid
        result["editor_opened"] = opened_ok
        if not opened_ok:
            result["editor_error"] = f"{editor_name} exited with code {rc}."
    except Exception as exc:
        result["editor"] = editor_name
        result["editor_opened"] = False
        result["editor_error"] = f"Failed to launch {editor_name}: {exc}"

    return result
