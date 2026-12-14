"""Browser Control screen for Playwright automation & untrusted webpage summarization."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from browser.automation import BrowserController
from browser.navigation import (
    close_tab,
    list_tabs,
    new_tab,
    open_search_result,
    open_url,
    search_google,
    search_web,
    switch_tab,
)
from browser.page_reader import read_active_page
from browser.profiles import discover_all_browser_profiles, open_existing_browser_profile


class _BrowserWorker(QObject):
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


class BrowserControlScreen(QWidget):
    """Controls Playwright browser, tabs, page reading, and AI summarization."""

    summarize_requested = Signal(str)

    def __init__(self, browser: BrowserController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.browser = browser
        self._thread: QThread | None = None
        self._worker: _BrowserWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        hdr = QFrame()
        hdr.setObjectName("Card")
        hdr_layout = QVBoxLayout(hdr)
        hdr_layout.setContentsMargins(16, 14, 16, 14)
        hdr_layout.setSpacing(8)

        top_row = QHBoxLayout()
        title = QLabel("PLAYWRIGHT BROWSER AUTOMATION")
        title.setObjectName("SectionHeading")
        self.headless_cb = QCheckBox("Headless")
        launch_btn = QPushButton("Launch Browser")
        launch_btn.setObjectName("PrimaryButton")
        launch_btn.clicked.connect(lambda: self._run_bg(lambda: self.browser.launch(headless=self.headless_cb.isChecked())))
        close_btn = QPushButton("Close Browser")
        close_btn.setObjectName("DangerButton")
        close_btn.clicked.connect(lambda: self._run_bg(self.browser.close))
        top_row.addWidget(title)
        top_row.addStretch()
        top_row.addWidget(self.headless_cb)
        top_row.addWidget(launch_btn)
        top_row.addWidget(close_btn)
        hdr_layout.addLayout(top_row)

        nav_row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Enter URL (https://...) or web search query...")
        self.url_input.returnPressed.connect(self._open_url)
        go_btn = QPushButton("Open URL")
        go_btn.setObjectName("PrimaryButton")
        go_btn.clicked.connect(self._open_url)
        search_btn = QPushButton("Search Google")
        search_btn.setObjectName("SecondaryButton")
        search_btn.clicked.connect(self._search_google)
        res2_btn = QPushButton("Open 2nd Result")
        res2_btn.setObjectName("SecondaryButton")
        res2_btn.clicked.connect(lambda: self._run_bg(lambda: open_search_result(self.browser, ordinal=2)))
        read_btn = QPushButton("Read Active Page")
        read_btn.setObjectName("SecondaryButton")
        read_btn.clicked.connect(self._read_page)
        sum_btn = QPushButton("Summarize with APEX")
        sum_btn.setObjectName("SecondaryButton")
        sum_btn.clicked.connect(self._summarize_page)

        for w in (self.url_input, go_btn, search_btn, res2_btn, read_btn, sum_btn):
            if w is self.url_input:
                nav_row.addWidget(w, 1)
            else:
                nav_row.addWidget(w)
        hdr_layout.addLayout(nav_row)

        # Installed Browsers & Existing Profiles bar
        prof_row = QHBoxLayout()
        prof_row.addWidget(QLabel("Existing Profile:"))
        self.profile_combo = QComboBox()
        open_prof_btn = QPushButton("Open Existing Profile")
        open_prof_btn.setObjectName("SecondaryButton")
        open_prof_btn.clicked.connect(self._open_selected_profile)
        ref_prof_btn = QPushButton("Refresh Profiles")
        ref_prof_btn.setObjectName("SecondaryButton")
        ref_prof_btn.clicked.connect(self.refresh_profiles)
        prof_row.addWidget(self.profile_combo, 1)
        prof_row.addWidget(open_prof_btn)
        prof_row.addWidget(ref_prof_btn)
        hdr_layout.addLayout(prof_row)
        root.addWidget(hdr)

        body = QHBoxLayout()
        body.setSpacing(12)

        # Tabs panel
        tabs_card = QFrame()
        tabs_card.setObjectName("Card")
        tabs_card.setFixedWidth(280)
        t_layout = QVBoxLayout(tabs_card)
        t_layout.setContentsMargins(12, 12, 12, 12)
        t_layout.setSpacing(8)
        t_hdr = QHBoxLayout()
        t_hdr.addWidget(QLabel("OPEN TABS"))
        new_tab_btn = QPushButton("+ Tab")
        new_tab_btn.setObjectName("SecondaryButton")
        new_tab_btn.clicked.connect(lambda: self._run_bg(lambda: new_tab(self.browser)))
        close_tab_btn = QPushButton("Close Tab")
        close_tab_btn.setObjectName("DangerButton")
        close_tab_btn.clicked.connect(lambda: self._run_bg(lambda: close_tab(self.browser)))
        t_hdr.addStretch()
        t_hdr.addWidget(new_tab_btn)
        t_hdr.addWidget(close_tab_btn)
        t_layout.addLayout(t_hdr)

        self.tabs_list = QListWidget()
        self.tabs_list.itemClicked.connect(self._switch_tab)
        t_layout.addWidget(self.tabs_list, 1)
        body.addWidget(tabs_card)

        # Page content viewer
        self.page_output = QPlainTextEdit()
        self.page_output.setReadOnly(True)
        self.page_output.setPlaceholderText("Extracted webpage content (marked untrusted) appears here...")
        body.addWidget(self.page_output, 1)

        root.addLayout(body, 1)
        self.refresh_profiles()

    def refresh_profiles(self) -> None:
        self.profile_combo.clear()
        info = discover_all_browser_profiles()
        for prof in info.get("profiles") or []:
            email = f" · {prof['email']}" if prof.get("email") else ""
            label = f"[{prof['browser'].upper()}] {prof['display_name']} ({prof['profile_id']}){email}"
            self.profile_combo.addItem(label, prof)
        if self.profile_combo.count() == 0:
            self.profile_combo.addItem("No existing browser profiles detected", None)

    def _open_selected_profile(self) -> None:
        prof = self.profile_combo.currentData()
        if not isinstance(prof, dict):
            return
        url = self.url_input.text().strip()
        if url and not url.startswith(("http://", "https://")) and "." not in url:
            url = ""
        self._run_bg(
            lambda: open_existing_browser_profile(
                browser=str(prof.get("browser") or ""),
                profile_query=str(prof.get("profile_id") or prof.get("display_name") or ""),
                url=url,
            )
        )

    def _search_google(self) -> None:
        q = self.url_input.text().strip()
        if q:
            self._run_bg(lambda: search_google(self.browser, q, headless=self.headless_cb.isChecked()))

    def _run_bg(self, fn, on_result=None) -> None:
        if self._thread is not None:
            return
        self._thread = QThread(self)
        self._worker = _BrowserWorker(fn)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(lambda res: self._on_done(res, on_result))
        self._worker.failed.connect(lambda err: self.page_output.setPlainText(f"Browser error: {err}"))
        self._worker.done.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup)
        self._thread.start()

    def _on_done(self, res, cb) -> None:
        if cb:
            cb(res)
        elif isinstance(res, dict):
            self.page_output.setPlainText(str(res))
        self._refresh_tabs()

    def _cleanup(self) -> None:
        if self._worker:
            self._worker.deleteLater()
            self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None

    def _refresh_tabs(self) -> None:
        if not self.browser.is_open():
            self.tabs_list.clear()
            return
        try:
            tabs = list_tabs(self.browser)
            self.tabs_list.clear()
            for t in tabs:
                mark = "▶ " if t["active"] else ""
                item = QListWidgetItem(f"{mark}[{t['index']}] {t['title'] or t['url']}")
                item.setData(Qt.ItemDataRole.UserRole, t["index"])
                self.tabs_list.addItem(item)
        except Exception:
            pass

    def _open_url(self) -> None:
        u = self.url_input.text().strip()
        if u:
            self._run_bg(lambda: open_url(self.browser, u, headless=self.headless_cb.isChecked()))

    def _search_web(self) -> None:
        q = self.url_input.text().strip()
        if q:
            self._run_bg(lambda: search_web(self.browser, q, headless=self.headless_cb.isChecked()))

    def _read_page(self) -> None:
        self._run_bg(
            lambda: read_active_page(self.browser),
            on_result=lambda res: self.page_output.setPlainText(res.get("wrapped_text", "")),
        )

    def _switch_tab(self, item: QListWidgetItem) -> None:
        idx = int(item.data(Qt.ItemDataRole.UserRole))
        self._run_bg(lambda: switch_tab(self.browser, idx))

    def _summarize_page(self) -> None:
        content = self.page_output.toPlainText().strip()
        if not content:
            return
        self.summarize_requested.emit(f"Summarize this webpage accurately:\n\n{content[:6000]}")
