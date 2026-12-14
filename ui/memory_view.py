"""Memory Management screen: Personal Memory CRUD + Asia/Kolkata Midnight Cleanup."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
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
from memory.cleanup import DailyCleanupService


class MemoryManagementScreen(QWidget):
    """Manages persistent personal memory and verifies daily midnight auto-deletion."""

    def __init__(
        self,
        service: ConversationService,
        cleanup_service: DailyCleanupService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.cleanup_service = cleanup_service

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # Midnight Cleanup Status Card
        clean_card = QFrame()
        clean_card.setObjectName("Card")
        c_layout = QVBoxLayout(clean_card)
        c_layout.setContentsMargins(18, 16, 18, 16)
        c_layout.setSpacing(8)

        c_hdr = QLabel("DAILY CONVERSATION AUTO-DELETION (12:00 AM ASIA/KOLKATA)")
        c_hdr.setObjectName("SectionHeading")
        c_layout.addWidget(c_hdr)

        self.cleanup_cb = QCheckBox("Automatically delete previous day's conversations, transcripts, summaries, and temp files at midnight")
        self.cleanup_cb.setChecked(self.cleanup_service.is_enabled())
        self.cleanup_cb.toggled.connect(self._toggle_cleanup)
        c_layout.addWidget(self.cleanup_cb)

        self.cleanup_status_lbl = QLabel("")
        self.cleanup_status_lbl.setStyleSheet("color: #A8B0C0;")
        c_layout.addWidget(self.cleanup_status_lbl)

        btn_row = QHBoxLayout()
        run_now_btn = QPushButton("Run Overdue Cleanup Now")
        run_now_btn.setObjectName("PrimaryButton")
        run_now_btn.clicked.connect(self._run_cleanup_now)
        refresh_btn = QPushButton("Refresh Status")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(run_now_btn)
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()
        c_layout.addLayout(btn_row)
        root.addWidget(clean_card)

        # Persistent Personal Memory Card
        pm_card = QFrame()
        pm_card.setObjectName("Card")
        p_layout = QVBoxLayout(pm_card)
        p_layout.setContentsMargins(18, 16, 18, 16)
        p_layout.setSpacing(10)

        pm_hdr = QLabel("PERSISTENT PERSONAL MEMORY (NEVER AUTO-DELETED)")
        pm_hdr.setObjectName("SectionHeading")
        p_layout.addWidget(pm_hdr)

        add_row = QHBoxLayout()
        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("Key (e.g. preferred_language)")
        self.val_input = QLineEdit()
        self.val_input.setPlaceholderText("Value (e.g. English and Kannada)")
        self.cat_input = QLineEdit()
        self.cat_input.setPlaceholderText("Category (preference)")
        self.cat_input.setFixedWidth(150)

        save_btn = QPushButton("Save Approved Memory")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._add_memory)
        del_btn = QPushButton("Delete Selected")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete_selected)

        add_row.addWidget(self.key_input, 1)
        add_row.addWidget(self.val_input, 2)
        add_row.addWidget(self.cat_input)
        add_row.addWidget(save_btn)
        add_row.addWidget(del_btn)
        p_layout.addLayout(add_row)

        self.mem_list = QListWidget()
        p_layout.addWidget(self.mem_list, 1)
        root.addWidget(pm_card, 1)

        self.refresh()

    def refresh(self) -> None:
        self.cleanup_cb.blockSignals(True)
        self.cleanup_cb.setChecked(self.cleanup_service.is_enabled())
        self.cleanup_cb.blockSignals(False)

        last_date = self.service.db.get_state("last_cleanup_date", "Never")
        last_at = self.service.db.get_state("last_cleanup_at", "Never")
        convs = self.service.conversations.list_conversations(include_archived=True, limit=500)
        mems = self.service.preferences.list_memories()

        self.cleanup_status_lbl.setText(
            f"Last Cleanup Date: {last_date} ({last_at})  |  "
            f"Active Conversations: {len(convs)}  |  Persistent Memories: {len(mems)}"
        )

        self.mem_list.clear()
        for m in mems:
            item = QListWidgetItem(f"[{m.category}]  {m.key}  =  {m.value}  (updated {m.updated_at})")
            item.setData(Qt.ItemDataRole.UserRole, m.key)
            self.mem_list.addItem(item)

    def _toggle_cleanup(self, checked: bool) -> None:
        self.cleanup_service.set_enabled(checked)
        self.refresh()

    def _run_cleanup_now(self) -> None:
        report = self.cleanup_service.run_cleanup(force=True)
        self.refresh()
        QMessageBox.information(
            self,
            "Cleanup Complete",
            f"Deleted {report.deleted_conversations} old conversations, "
            f"{report.deleted_messages} messages, and {report.deleted_temp_files} temp files.\n"
            "Persistent personal memory and settings were preserved.",
        )

    def _add_memory(self) -> None:
        k = self.key_input.text().strip()
        v = self.val_input.text().strip()
        c = self.cat_input.text().strip() or "preference"
        if not k or not v:
            return
        self.service.preferences.upsert_memory(k, v, category=c, approved_by_user=True)
        self.key_input.clear()
        self.val_input.clear()
        self.cat_input.clear()
        self.refresh()

    def _delete_selected(self) -> None:
        item = self.mem_list.currentItem()
        if not item:
            return
        key = str(item.data(Qt.ItemDataRole.UserRole))
        self.service.preferences.delete_memory(key)
        self.refresh()
