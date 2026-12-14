"""Quick Macros Deck cockpit screen for one-click & customizable registered actions."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.conversation import ConversationService
from remote.macros import QuickMacroManager


class _MacroWorker(QObject):
    done = Signal(object)

    def __init__(self, fn) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn())
        except Exception as exc:
            self.done.emit({"ok": False, "error": str(exc)})


class QuickMacrosScreen(QWidget):
    """Desktop Quick-Macro Deck with the 12 built-in macros and custom registered macro builder."""

    def __init__(self, service: ConversationService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.manager = QuickMacroManager(service.db)
        self._thread: QThread | None = None
        self._worker: _MacroWorker | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        container = QWidget()
        scroll.setWidget(container)
        root = QVBoxLayout(container)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        hdr_card = QFrame()
        hdr_card.setObjectName("Card")
        h_layout = QVBoxLayout(hdr_card)
        h_layout.setContentsMargins(16, 14, 16, 14)
        h_layout.setSpacing(6)
        hdr = QLabel("QUICK-MACRO DECK (REGISTERED & PERMISSION-GATED ACTIONS)")
        hdr.setObjectName("SectionHeading")
        self.status_lbl = QLabel("Tap any macro to execute safely through APEX ToolRouter.")
        self.status_lbl.setObjectName("MutedLabel")
        self.status_lbl.setWordWrap(True)
        h_layout.addWidget(hdr)
        h_layout.addWidget(self.status_lbl)
        root.addWidget(hdr_card)

        # Macro Grid
        self.grid_frame = QFrame()
        self.grid_frame.setObjectName("Card")
        self.grid_layout = QGridLayout(self.grid_frame)
        self.grid_layout.setContentsMargins(16, 16, 16, 16)
        self.grid_layout.setSpacing(10)
        root.addWidget(self.grid_frame)

        # Custom Macro Builder
        add_card = QFrame()
        add_card.setObjectName("Card")
        a_layout = QVBoxLayout(add_card)
        a_layout.setContentsMargins(16, 14, 16, 14)
        a_layout.setSpacing(8)
        a_layout.addWidget(QLabel("ADD CUSTOM REGISTERED MACRO"))

        row = QHBoxLayout()
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("Macro title (e.g., Open VS Code)")
        self.kind_combo = QComboBox()
        for label, val in (
            ("Application", "app"),
            ("Folder", "folder"),
            ("Browser URL", "browser"),
            ("System Health", "system"),
            ("News", "news"),
        ):
            self.kind_combo.addItem(label, val)
        self.target_input = QLineEdit()
        self.target_input.setPlaceholderText("Target (e.g., VS Code, Documents, https://...)")
        self.confirm_cb = QCheckBox("Require Confirmation")
        add_btn = QPushButton("Add Macro")
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self._create_macro)

        row.addWidget(self.title_input, 1)
        row.addWidget(self.kind_combo)
        row.addWidget(self.target_input, 1)
        row.addWidget(self.confirm_cb)
        row.addWidget(add_btn)
        a_layout.addLayout(row)
        root.addWidget(add_card)
        root.addStretch()

        self.refresh()

    def refresh(self) -> None:
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        macros = self.manager.list_macros()
        for idx, m in enumerate(macros):
            card = QFrame()
            card.setObjectName("ElevatedCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(6)

            top = QHBoxLayout()
            title = QLabel(m.title)
            title.setStyleSheet("color: #E2E6EE; font-weight: 700; font-size: 13px;")
            badge = QLabel(f"L{m.permission_level}")
            badge.setStyleSheet(
                f"color: {'#FF5C66' if m.requires_confirmation else '#38D996'}; font-size: 10px; font-weight: 700;"
            )
            top.addWidget(title, 1)
            top.addWidget(badge)
            cl.addLayout(top)

            sub = QLabel(f"{m.action_kind}: {m.action_target}")
            sub.setObjectName("MutedLabel")
            cl.addWidget(sub)

            btn_row = QHBoxLayout()
            run_btn = QPushButton("Run")
            run_btn.setObjectName("DangerButton" if m.permission_level >= 3 else "PrimaryButton")
            run_btn.clicked.connect(lambda _=False, macro=m: self._execute(macro))
            btn_row.addWidget(run_btn)
            if not m.is_builtin:
                del_btn = QPushButton("Delete")
                del_btn.setObjectName("SecondaryButton")
                del_btn.clicked.connect(lambda _=False, mid=m.macro_id: self._delete(mid))
                btn_row.addWidget(del_btn)
            cl.addLayout(btn_row)

            self.grid_layout.addWidget(card, idx // 3, idx % 3)

    def _create_macro(self) -> None:
        try:
            self.manager.create_macro(
                title=self.title_input.text().strip(),
                action_kind=str(self.kind_combo.currentData()),
                action_target=self.target_input.text().strip(),
                requires_confirmation=self.confirm_cb.isChecked(),
            )
            self.title_input.clear()
            self.target_input.clear()
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "Quick Macro", str(exc))

    def _delete(self, macro_id: str) -> None:
        self.manager.delete_macro(macro_id)
        self.refresh()

    def _execute(self, macro) -> None:
        if self._thread is not None:
            return
        if macro.requires_confirmation:
            ans = QMessageBox.question(
                self,
                "Confirm Quick Macro",
                f"Execute '{macro.title}' ({macro.action_kind}: {macro.action_target})?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        self.status_lbl.setText(f"Running macro: {macro.title}...")

        def _work():
            with self.service.tool_router.use_confirmation_callback(
                (lambda _a, _l, _d: True) if macro.requires_confirmation else None
            ):
                return self.manager.execute_macro(macro.macro_id, self.service)

        self._thread = QThread(self)
        self._worker = _MacroWorker(_work)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._on_done)
        self._worker.done.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup)
        self._thread.start()

    def _on_done(self, res: object) -> None:
        if isinstance(res, dict):
            msg = res.get("message") or res.get("error") or str(res)
            self.status_lbl.setText(f"{'OK' if res.get('ok') else 'FAILED'}: {msg}")

    def _cleanup(self) -> None:
        if self._worker:
            self._worker.deleteLater()
            self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None
