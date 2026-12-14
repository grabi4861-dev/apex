"""Conversation History management screen."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.conversation import ConversationService


class HistoryScreen(QWidget):
    """Full conversation history manager: search, open, rename, pin, archive, export, delete."""

    open_conversation_requested = Signal(int)
    history_mutated = Signal()

    def __init__(self, service: ConversationService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        hdr = QFrame()
        hdr.setObjectName("Card")
        hdr_layout = QHBoxLayout(hdr)
        hdr_layout.setContentsMargins(14, 12, 14, 12)
        title = QLabel("CONVERSATION HISTORY")
        title.setObjectName("SectionHeading")
        self.include_archived_cb = QCheckBox("Show Archived")
        self.include_archived_cb.toggled.connect(self.refresh)
        hdr_layout.addWidget(title)
        hdr_layout.addStretch()
        hdr_layout.addWidget(self.include_archived_cb)
        root.addWidget(hdr)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search conversation titles, summaries, and messages...")
        self.search_input.textChanged.connect(self.refresh)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self.refresh)
        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(refresh_btn)
        root.addLayout(search_row)

        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self._open_selected)
        root.addWidget(self.list_widget, 1)

        actions = QHBoxLayout()
        open_btn = QPushButton("Continue Chat")
        open_btn.setObjectName("PrimaryButton")
        open_btn.clicked.connect(self._open_selected)

        rename_btn = QPushButton("Rename")
        rename_btn.setObjectName("SecondaryButton")
        rename_btn.clicked.connect(self._rename_selected)

        pin_btn = QPushButton("Toggle Pin")
        pin_btn.setObjectName("SecondaryButton")
        pin_btn.clicked.connect(self._toggle_pin)

        archive_btn = QPushButton("Toggle Archive")
        archive_btn.setObjectName("SecondaryButton")
        archive_btn.clicked.connect(self._toggle_archive)

        export_btn = QPushButton("Export Markdown")
        export_btn.setObjectName("SecondaryButton")
        export_btn.clicked.connect(self._export_selected)

        delete_btn = QPushButton("Delete")
        delete_btn.setObjectName("DangerButton")
        delete_btn.clicked.connect(self._delete_selected)

        for b in (open_btn, rename_btn, pin_btn, archive_btn, export_btn, delete_btn):
            actions.addWidget(b)
        actions.addStretch()
        root.addLayout(actions)

        self.refresh()

    def _selected_id(self) -> int | None:
        item = self.list_widget.currentItem()
        if not item:
            return None
        return int(item.data(Qt.ItemDataRole.UserRole))

    def refresh(self) -> None:
        convs = self.service.conversations.list_conversations(
            include_archived=self.include_archived_cb.isChecked(),
            search_query=self.search_input.text().strip(),
            limit=300,
        )
        self.list_widget.clear()
        for c in convs:
            flags = []
            if c.is_pinned:
                flags.append("PINNED")
            if c.is_archived:
                flags.append("ARCHIVED")
            flag_str = f" [{' · '.join(flags)}]" if flags else ""
            item = QListWidgetItem(f"{c.title}{flag_str}  —  {c.mode.upper()}  ({c.updated_at})")
            item.setData(Qt.ItemDataRole.UserRole, c.id)
            self.list_widget.addItem(item)

    def _open_selected(self) -> None:
        cid = self._selected_id()
        if cid is not None:
            self.open_conversation_requested.emit(cid)

    def _rename_selected(self) -> None:
        cid = self._selected_id()
        if cid is None:
            return
        conv = self.service.conversations.get_conversation(cid)
        if not conv:
            return
        new_name, ok = QInputDialog.getText(self, "Rename Conversation", "New title:", text=conv.title)
        if ok and new_name.strip():
            self.service.conversations.rename_conversation(cid, new_name.strip())
            self.refresh()
            self.history_mutated.emit()

    def _toggle_pin(self) -> None:
        cid = self._selected_id()
        if cid is None:
            return
        conv = self.service.conversations.get_conversation(cid)
        if conv:
            self.service.conversations.set_pinned(cid, not conv.is_pinned)
            self.refresh()
            self.history_mutated.emit()

    def _toggle_archive(self) -> None:
        cid = self._selected_id()
        if cid is None:
            return
        conv = self.service.conversations.get_conversation(cid)
        if conv:
            self.service.conversations.set_archived(cid, not conv.is_archived)
            self.refresh()
            self.history_mutated.emit()

    def _export_selected(self) -> None:
        cid = self._selected_id()
        if cid is None:
            return
        md = self.service.conversations.export_conversation_markdown(cid)
        if not md:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Conversation",
            f"apex_conversation_{cid}.md",
            "Markdown Files (*.md)",
        )
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(md)

    def _delete_selected(self) -> None:
        cid = self._selected_id()
        if cid is None:
            return
        ans = QMessageBox.question(
            self,
            "Delete Conversation",
            "Permanently delete this conversation and all its messages?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.service.conversations.delete_conversation(cid)
            self.refresh()
            self.history_mutated.emit()
