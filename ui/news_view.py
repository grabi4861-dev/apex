"""News, 5-Priority Intelligence Briefing, Document Export, Article Opener, TTS Reader & Open-Meteo Weather screen."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from news.collector import NewsArticle
from news.documents import create_and_open_news_document
from news.reader import NewsSpeechReader
from news.research import open_google_search_for_headline, open_url_in_configured_browser
from news.summarizer import build_daily_briefing, explain_story
from system.network import fetch_weather_open_meteo


class _FetchWorker(QObject):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn())
        except Exception as exc:
            self.failed.emit(str(exc))


class NewsResearchScreen(QWidget):
    """5-Priority Live News Intelligence, Document Creator, TTS Reader & Open-Meteo Weather."""

    summarize_requested = Signal(str)

    def __init__(self, service=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self._articles: list[NewsArticle] = []
        self._last_briefing = None
        self._thread: QThread | None = None
        self._worker: _FetchWorker | None = None
        self._reader: Optional[NewsSpeechReader] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(10)

        # Weather Strip
        w_card = QFrame()
        w_card.setObjectName("Card")
        w_layout = QHBoxLayout(w_card)
        w_layout.setContentsMargins(14, 10, 14, 10)
        w_layout.addWidget(QLabel("WEATHER (OPEN-METEO):"))
        self.city_input = QLineEdit("Bengaluru")
        self.city_input.setFixedWidth(180)
        w_btn = QPushButton("Check Weather")
        w_btn.setObjectName("SecondaryButton")
        w_btn.clicked.connect(self._fetch_weather)
        self.weather_lbl = QLabel("Click 'Check Weather' for live conditions.")
        self.weather_lbl.setStyleSheet("color: #C4C9D4;")
        w_layout.addWidget(self.city_input)
        w_layout.addWidget(w_btn)
        w_layout.addSpacing(10)
        w_layout.addWidget(self.weather_lbl, 1)
        root.addWidget(w_card)

        # News Controls
        n_card = QFrame()
        n_card.setObjectName("Card")
        n_outer = QVBoxLayout(n_card)
        n_outer.setContentsMargins(14, 10, 14, 10)
        n_outer.setSpacing(8)

        n_row1 = QHBoxLayout()
        n_row1.addWidget(QLabel("PRIORITY NEWS INTELLIGENCE:"))
        self.cat_combo = QComboBox()
        for label, val in (
            ("All (5-Priority Briefing)", "All"),
            ("1. Cybersecurity & Cybercrime", "Cybersecurity"),
            ("2. Artificial Intelligence", "AI"),
            ("3. Data & Technology", "Data and Technology"),
            ("4. Mystery & Investigations", "Mystery"),
            ("5. Karnataka & Major News", "Karnataka"),
        ):
            self.cat_combo.addItem(label, val)

        fetch_btn = QPushButton("Fetch Live Briefing")
        fetch_btn.setObjectName("PrimaryButton")
        fetch_btn.clicked.connect(self._fetch_news)

        doc_btn = QPushButton("Create & Open News Doc")
        doc_btn.setObjectName("SecondaryButton")
        doc_btn.clicked.connect(self._create_and_open_doc)

        sum_btn = QPushButton("Ask APEX to Explain")
        sum_btn.setObjectName("SecondaryButton")
        sum_btn.clicked.connect(self._summarize_selected)

        n_row1.addWidget(self.cat_combo)
        n_row1.addWidget(fetch_btn)
        n_row1.addWidget(doc_btn)
        n_row1.addWidget(sum_btn)
        n_row1.addStretch()
        n_outer.addLayout(n_row1)

        n_row2 = QHBoxLayout()
        open_btn = QPushButton("Open Original Article")
        open_btn.setObjectName("SecondaryButton")
        open_btn.clicked.connect(self._open_original)

        gsearch_btn = QPushButton("Google Search Headline")
        gsearch_btn.setObjectName("SecondaryButton")
        gsearch_btn.clicked.connect(self._google_search_selected)

        explain_live_btn = QPushButton("Retrieve & Fact-Check Article")
        explain_live_btn.setObjectName("SecondaryButton")
        explain_live_btn.clicked.connect(self._explain_live_selected)

        read_btn = QPushButton("Read Aloud")
        read_btn.setObjectName("SecondaryButton")
        read_btn.clicked.connect(self._read_aloud)

        pause_btn = QPushButton("Pause/Resume")
        pause_btn.setObjectName("SecondaryButton")
        pause_btn.clicked.connect(self._toggle_pause_read)

        next_btn = QPushButton("Next Story")
        next_btn.setObjectName("SecondaryButton")
        next_btn.clicked.connect(self._next_read)

        stop_btn = QPushButton("Stop Reading")
        stop_btn.setObjectName("DangerButton")
        stop_btn.clicked.connect(self._stop_read)

        for b in (open_btn, gsearch_btn, explain_live_btn, read_btn, pause_btn, next_btn, stop_btn):
            n_row2.addWidget(b)
        n_row2.addStretch()
        n_outer.addLayout(n_row2)

        root.addWidget(n_card)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.article_list = QListWidget()
        self.article_list.currentRowChanged.connect(self._show_article)
        self.article_detail = QPlainTextEdit()
        self.article_detail.setReadOnly(True)
        self.article_detail.setPlaceholderText("Select a story to inspect verified facts, publication timestamp, source link, and impact...")
        body.addWidget(self.article_list, 1)
        body.addWidget(self.article_detail, 1)
        root.addLayout(body, 1)

    def _run_bg(self, fn, on_done) -> None:
        if self._thread is not None:
            return
        self._thread = QThread(self)
        self._worker = _FetchWorker(fn)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(on_done)
        self._worker.failed.connect(lambda e: self.article_detail.setPlainText(f"Fetch error: {e}"))
        self._worker.done.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup)
        self._thread.start()

    def _cleanup(self) -> None:
        if self._worker:
            self._worker.deleteLater()
            self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None

    def _fetch_weather(self) -> None:
        city = self.city_input.text().strip() or "Bengaluru"
        self.weather_lbl.setText("Loading...")
        self._run_bg(lambda: fetch_weather_open_meteo(city), self._on_weather)

    def _on_weather(self, res: dict) -> None:
        if not res.get("ok"):
            self.weather_lbl.setText(str(res.get("error", "Weather unavailable")))
            return
        self.weather_lbl.setText(
            f"{res['location']}: {res['temperature_c']}°C (feels {res['apparent_c']}°C), "
            f"Humidity {res['humidity_percent']}%, Wind {res['wind_kmh']} km/h"
        )

    def _fetch_news(self) -> None:
        cat = str(self.cat_combo.currentData())
        self.article_detail.setPlainText("Researching live 5-priority news sources...")
        provider = self.service.provider if self.service else None
        self._run_bg(
            lambda: build_daily_briefing(provider=provider, max_per_section=4, category_filter=cat),
            self._on_briefing,
        )

    def _on_briefing(self, briefing) -> None:
        self._last_briefing = briefing
        self._articles = list(briefing.all_stories)
        if self.service is not None:
            self.service.news_session.update(self._articles)
        self.article_list.clear()
        for idx, a in enumerate(self._articles, start=1):
            item = QListWidgetItem(f"{idx}. [P{a.priority}·{a.category}] {a.title}  ({a.source_name})")
            item.setData(Qt.ItemDataRole.UserRole, idx - 1)
            self.article_list.addItem(item)
        if not self._articles:
            self.article_detail.setPlainText(briefing.note or "Current live news could not be verified (check network).")
        else:
            self.article_list.setCurrentRow(0)

    def _selected_article(self) -> Optional[NewsArticle]:
        row = self.article_list.currentRow()
        if 0 <= row < len(self._articles):
            return self._articles[row]
        return self._articles[0] if self._articles else None

    def _show_article(self, row: int) -> None:
        if row < 0 or row >= len(self._articles):
            return
        a = self._articles[row]
        facts = "\n  • ".join(a.verified_facts) if a.verified_facts else "See summary."
        self.article_detail.setPlainText(
            f"Title: {a.title}\n"
            f"Priority Section: {a.priority} ({a.category})\n"
            f"Source: {a.source_name}\n"
            f"Credibility Tier: {a.credibility}\n"
            f"Published: {a.published_local or a.published}\n"
            f"Verification Status: {a.status.upper()}\n"
            f"Original URL: {a.link}\n\n"
            f"Summary:\n{a.summary}\n\n"
            f"Verified Facts:\n  • {facts}\n\n"
            f"Why It Matters:\n{a.why_it_matters}"
        )

    def _create_and_open_doc(self) -> None:
        cat = str(self.cat_combo.currentData())
        topic = "" if cat == "All" else cat
        if self._last_briefing is None or not self._articles:
            provider = self.service.provider if self.service else None
            self.article_detail.setPlainText("Fetching live news and generating document...")

            def _job():
                br = build_daily_briefing(provider=provider, max_per_section=4, category_filter=cat)
                return br, create_and_open_news_document(br, topic_label=topic, open_in_editor=True)

            self._run_bg(_job, self._on_doc_created)
            return

        res = create_and_open_news_document(self._last_briefing, topic_label=topic, open_in_editor=True)
        self._show_doc_result(res)

    def _on_doc_created(self, pair) -> None:
        br, res = pair
        self._on_briefing(br)
        self._show_doc_result(res)

    def _show_doc_result(self, res: dict) -> None:
        if res.get("ok"):
            QMessageBox.information(
                self,
                "News Document Created",
                f"Saved to:\n{res['path']}\n\nEditor ({res.get('editor') or 'default'}): "
                f"{'Opened' if res.get('editor_opened') else res.get('editor_error', 'Not opened')}",
            )
        else:
            QMessageBox.warning(self, "Document Error", str(res.get("error", "Could not create document.")))

    def _open_original(self) -> None:
        art = self._selected_article()
        if art is None:
            return
        prof = self.service.desktop_context.active_chrome_profile_dir if self.service else ""
        res = open_url_in_configured_browser(art.link, profile_query=prof)
        if not res.get("opened"):
            QMessageBox.warning(self, "Browser Error", str(res.get("error", "Could not open URL.")))

    def _google_search_selected(self) -> None:
        art = self._selected_article()
        if art is None:
            return
        prof = self.service.desktop_context.active_chrome_profile_dir if self.service else ""
        open_google_search_for_headline(art.title, profile_query=prof)

    def _explain_live_selected(self) -> None:
        art = self._selected_article()
        if art is None:
            return
        provider = self.service.provider if self.service else None
        self.article_detail.setPlainText("Retrieving live article text and fact-checking...")
        self._run_bg(lambda: explain_story(art, provider=provider), self._on_explained)

    def _on_explained(self, res: dict) -> None:
        self.article_detail.setPlainText(str(res.get("explanation") or "Explanation unavailable."))

    def _get_reader(self) -> NewsSpeechReader:
        if self.service is not None:
            return self.service._get_news_reader()
        if self._reader is None:
            self._reader = NewsSpeechReader()
        return self._reader

    def _read_aloud(self) -> None:
        if not self._articles:
            return
        reader = self._get_reader()
        reader.start(self._articles)

    def _toggle_pause_read(self) -> None:
        reader = self._get_reader()
        if reader.state == "READING":
            reader.pause()
        elif reader.state == "PAUSED":
            reader.resume()

    def _next_read(self) -> None:
        self._get_reader().next_story()

    def _stop_read(self) -> None:
        self._get_reader().stop()

    def _summarize_selected(self) -> None:
        txt = self.article_detail.toPlainText().strip()
        if not txt:
            return
        self.summarize_requested.emit(
            f"Explain this news story clearly in simple English, noting confirmed facts vs uncertainty:\n\n{txt}"
        )
