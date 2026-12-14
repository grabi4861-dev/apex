"""AI Conversation screen with async Gemini execution, mode switching, and sidebar."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from core.conversation import ConversationService
from core.intent import ModePreference
from ui.theme import COLORS
from ui.widgets import StatusBadge, WaveformWidget
from voice.pipeline import VoiceAssistantService


class _ChatWorker(QObject):
    finished = Signal(object)  # tuple(conv, user_msg, assistant_msg, reply)
    failed = Signal(str)

    def __init__(
        self,
        service: ConversationService,
        user_text: str,
        conversation_id: Optional[int],
        mode_override: ModePreference,
        image_paths: list[str] | None = None,
    ) -> None:
        super().__init__()
        self.service = service
        self.user_text = user_text
        self.conversation_id = conversation_id
        self.mode_override = mode_override
        self.image_paths = list(image_paths or [])
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:
        try:
            result = self.service.send_message(
                user_text=self.user_text,
                conversation_id=self.conversation_id,
                mode_override=self.mode_override,
                cancel_check=self.is_cancelled,
                image_paths=self.image_paths or None,
            )
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class ChatScreen(QWidget):
    """Main AI Conversation workspace with quick history sidebar, live Gemini chat, and voice PTT."""

    processing_changed = Signal(bool)
    conversations_changed = Signal()

    def __init__(
        self,
        service: ConversationService,
        voice_service: Optional[VoiceAssistantService] = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.voice = voice_service
        self.current_conversation_id: Optional[int] = None
        self._worker_thread: Optional[QThread] = None
        self._worker: Optional[_ChatWorker] = None
        self._voice_thread: Optional[QThread] = None
        self._speak_replies = False
        self._attached_images: list[str] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        # Left quick conversation sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Card")
        sidebar.setFixedWidth(250)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(12, 12, 12, 12)
        sb_layout.setSpacing(8)

        sb_hdr = QHBoxLayout()
        sb_title = QLabel("SESSIONS")
        sb_title.setObjectName("SectionHeading")
        new_btn = QPushButton("+ New")
        new_btn.setObjectName("PrimaryButton")
        new_btn.clicked.connect(self.start_new_conversation)
        sb_hdr.addWidget(sb_title)
        sb_hdr.addStretch()
        sb_hdr.addWidget(new_btn)
        sb_layout.addLayout(sb_hdr)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search today's chats...")
        self.search_input.textChanged.connect(self.refresh_sidebar)
        sb_layout.addWidget(self.search_input)

        self.conv_list = QListWidget()
        self.conv_list.itemClicked.connect(self._on_sidebar_clicked)
        sb_layout.addWidget(self.conv_list, 1)
        root.addWidget(sidebar)

        # Right conversation panel
        chat_col = QVBoxLayout()
        chat_col.setSpacing(10)

        # Header bar
        hdr_card = QFrame()
        hdr_card.setObjectName("Card")
        hdr_layout = QHBoxLayout(hdr_card)
        hdr_layout.setContentsMargins(14, 10, 14, 10)
        hdr_layout.setSpacing(10)

        self.conv_title_lbl = QLabel("New Conversation")
        self.conv_title_lbl.setObjectName("SectionHeading")
        hdr_layout.addWidget(self.conv_title_lbl, 1)

        self.mode_badge = StatusBadge("AUTO MODE", COLORS["silver_mid"])
        hdr_layout.addWidget(self.mode_badge)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Mode: Auto", "auto")
        self.mode_combo.addItem("Companion Mode", "companion")
        self.mode_combo.addItem("Operator Mode", "operator")
        hdr_layout.addWidget(self.mode_combo)
        chat_col.addWidget(hdr_card)

        # Transcript view
        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(False)
        self.transcript.setStyleSheet(
            "QTextBrowser { background-color: #0E1015; border: 1px solid #242833; border-radius: 10px; padding: 14px; }"
        )
        chat_col.addWidget(self.transcript, 1)

        # Compact waveform
        self.waveform = WaveformWidget()
        self.waveform.setMaximumHeight(42)
        chat_col.addWidget(self.waveform)

        # Input bar
        input_card = QFrame()
        input_card.setObjectName("Card")
        in_layout = QHBoxLayout(input_card)
        in_layout.setContentsMargins(10, 10, 10, 10)
        in_layout.setSpacing(8)

        self.mic_btn = QPushButton("Mic Talk")
        self.mic_btn.setObjectName("SecondaryButton")
        self.mic_btn.setToolTip("Speak a command to APEX (requires mic permission in Voice Settings)")
        self.mic_btn.clicked.connect(self.trigger_voice_turn)

        self.attach_btn = QPushButton("Attach Image")
        self.attach_btn.setObjectName("SecondaryButton")
        self.attach_btn.setToolTip("Attach a screenshot or image for APEX Vision inspection")
        self.attach_btn.clicked.connect(self._attach_image)

        self.tts_toggle_btn = QPushButton("Voice Reply: OFF")
        self.tts_toggle_btn.setObjectName("SecondaryButton")
        self.tts_toggle_btn.setCheckable(True)
        self.tts_toggle_btn.toggled.connect(self._toggle_voice_reply)

        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("Talk to APEX in English or ಕನ್ನಡ...")
        self.prompt_input.returnPressed.connect(self.send_current_prompt)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("PrimaryButton")
        self.send_btn.clicked.connect(self.send_current_prompt)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_generation)

        in_layout.addWidget(self.mic_btn)
        in_layout.addWidget(self.attach_btn)
        in_layout.addWidget(self.tts_toggle_btn)
        in_layout.addWidget(self.prompt_input, 1)
        in_layout.addWidget(self.send_btn)
        in_layout.addWidget(self.stop_btn)
        chat_col.addWidget(input_card)

        root.addLayout(chat_col, 1)
        self.refresh_sidebar()
        self._render_empty_welcome()

    def refresh_sidebar(self) -> None:
        query = self.search_input.text().strip()
        convs = self.service.conversations.list_conversations(
            include_archived=False,
            search_query=query,
            limit=100,
        )
        self.conv_list.blockSignals(True)
        self.conv_list.clear()
        for conv in convs:
            prefix = "★ " if conv.is_pinned else ""
            item = QListWidgetItem(f"{prefix}{conv.title}")
            item.setData(Qt.ItemDataRole.UserRole, conv.id)
            self.conv_list.addItem(item)
            if conv.id == self.current_conversation_id:
                self.conv_list.setCurrentItem(item)
        self.conv_list.blockSignals(False)

    def _on_sidebar_clicked(self, item: QListWidgetItem) -> None:
        conv_id = int(item.data(Qt.ItemDataRole.UserRole))
        self.load_conversation(conv_id)

    def start_new_conversation(self) -> None:
        self.current_conversation_id = None
        self.conv_title_lbl.setText("New Conversation")
        self.conv_list.clearSelection()
        self._render_empty_welcome()
        self.prompt_input.setFocus()

    def load_conversation(self, conversation_id: int) -> None:
        conv = self.service.conversations.get_conversation(conversation_id)
        if not conv:
            return
        self.current_conversation_id = conv.id
        self.conv_title_lbl.setText(conv.title)
        msgs = self.service.conversations.get_messages(conv.id, limit=300)
        self._render_messages(msgs)
        self.refresh_sidebar()

    def _render_empty_welcome(self) -> None:
        self.transcript.setHtml(
            """
            <div style="color:#9AA3B5; padding:12px; line-height:1.6;">
              <div style="color:#14B8A6; font-weight:700; letter-spacing:1.2px; margin-bottom:6px;">
                APEX CORE READY
              </div>
              <div>Hi LinuxSujith — I'm APEX, your Autonomous Personal Executive.
              Ask me anything in <b>English</b> or <b>ಕನ್ನಡ</b>, or switch between
              <b>Companion</b> and <b>Operator</b> modes anytime.</div>
            </div>
            """
        )

    def _render_messages(self, msgs) -> None:
        if not msgs:
            self._render_empty_welcome()
            return
        blocks: list[str] = []
        for m in msgs:
            is_user = m.role == "user"
            sender = "LINUXSUJITH" if is_user else f"APEX · {m.mode.upper()}"
            accent = "#A8B0C0" if is_user else "#14B8A6"
            bg = "#141821" if is_user else "#191216"
            border = "#2A303E" if is_user else "#4B161E"
            safe_text = html.escape(m.content).replace("\n", "<br>")
            blocks.append(
                f"""
                <div style="background:{bg}; border:1px solid {border}; border-radius:8px; padding:10px 12px; margin-bottom:10px;">
                  <div style="color:{accent}; font-size:11px; font-weight:700; letter-spacing:0.8px; margin-bottom:4px;">
                    {sender} <span style="color:#6F7787; font-weight:400;">· {html.escape(m.created_at)}</span>
                  </div>
                  <div style="color:#E2E6EE; line-height:1.55;">{safe_text}</div>
                </div>
                """
            )
        self.transcript.setHtml("".join(blocks))
        sb = self.transcript.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _attach_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Attach Screenshot or Image",
            str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if path:
            self._attached_images.append(path)
            self.attach_btn.setText(f"Image ({len(self._attached_images)})")

    def send_current_prompt(self) -> None:
        text = self.prompt_input.text().strip()
        attached = list(self._attached_images)
        if (not text and not attached) or self._worker_thread is not None:
            return
        if not text and attached:
            text = "Look at this attached image and describe what is shown."

        self.prompt_input.clear()
        self._attached_images.clear()
        self.attach_btn.setText("Attach Image")
        self._set_busy(True)

        # Optimistic render before thread finishes
        if self.current_conversation_id is not None:
            msgs = self.service.conversations.get_messages(self.current_conversation_id, limit=300)
        else:
            msgs = []
        existing_html = self.transcript.toHtml() if msgs else ""
        safe_user = html.escape(text).replace("\n", "<br>")
        pending_html = (
            existing_html
            + f"""
            <div style="background:#141821; border:1px solid #2A303E; border-radius:8px; padding:10px 12px; margin-bottom:10px;">
              <div style="color:#A8B0C0; font-size:11px; font-weight:700; margin-bottom:4px;">LINUXSUJITH</div>
              <div style="color:#E2E6EE;">{safe_user}</div>
            </div>
            <div style="color:#14B8A6; font-size:12px; padding:6px 4px;">APEX is thinking...</div>
            """
        )
        self.transcript.setHtml(pending_html)
        self.transcript.verticalScrollBar().setValue(self.transcript.verticalScrollBar().maximum())

        mode_pref: ModePreference = self.mode_combo.currentData()
        self._worker_thread = QThread(self)
        self._worker = _ChatWorker(
            service=self.service,
            user_text=text,
            conversation_id=self.current_conversation_id,
            mode_override=mode_pref,
            image_paths=attached,
        )
        self._worker.moveToThread(self._worker_thread)
        self._worker_thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_chat_finished)
        self._worker.failed.connect(self._on_chat_failed)
        self._worker.finished.connect(self._worker_thread.quit)
        self._worker.failed.connect(self._worker_thread.quit)
        self._worker_thread.finished.connect(self._cleanup_worker)
        self._worker_thread.start()

    def stop_generation(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
        if self.voice is not None:
            self.voice.tts.stop()
        self.stop_btn.setEnabled(False)

    def _toggle_voice_reply(self, checked: bool) -> None:
        self._speak_replies = checked
        self.tts_toggle_btn.setText("Voice Reply: ON" if checked else "Voice Reply: OFF")
        if not checked and self.voice is not None:
            self.voice.tts.stop()

    def trigger_voice_turn(self) -> None:
        if self.voice is None or self._voice_thread is not None or self._worker_thread is not None:
            return
        if not self.voice.mic.permission_granted:
            self.transcript.append(
                '<div style="color:#F59E0B; padding:6px;">Grant microphone permission in Voice Settings first.</div>'
            )
            return
        self.voice.active_conversation_id = self.current_conversation_id
        self._set_busy(True)

        class _VoiceTurnWorker(QObject):
            finished = Signal(str, str)
            failed = Signal(str)

            def __init__(self, voice_svc: VoiceAssistantService) -> None:
                super().__init__()
                self._vs = voice_svc

            def run(self) -> None:
                try:
                    u_txt, a_txt = self._vs.process_push_to_talk_once()
                    self.finished.emit(u_txt, a_txt)
                except Exception as exc:
                    self.failed.emit(str(exc))

        self._voice_thread = QThread(self)
        self._v_worker = _VoiceTurnWorker(self.voice)
        self._v_worker.moveToThread(self._voice_thread)
        self._voice_thread.started.connect(self._v_worker.run)
        self._v_worker.finished.connect(self._on_voice_turn_done)
        self._v_worker.failed.connect(self._on_chat_failed)
        self._v_worker.finished.connect(self._voice_thread.quit)
        self._v_worker.failed.connect(self._voice_thread.quit)
        self._voice_thread.finished.connect(self._cleanup_voice_worker)
        self._voice_thread.start()

    def _on_voice_turn_done(self, _u_txt: str, _a_txt: str) -> None:
        if self.voice and self.voice.active_conversation_id:
            self.load_conversation(self.voice.active_conversation_id)
            self.conversations_changed.emit()

    def _cleanup_voice_worker(self) -> None:
        self._set_busy(False)
        if hasattr(self, "_v_worker") and self._v_worker is not None:
            self._v_worker.deleteLater()
            self._v_worker = None
        if self._voice_thread is not None:
            self._voice_thread.deleteLater()
            self._voice_thread = None

    def _set_busy(self, busy: bool) -> None:
        self.send_btn.setEnabled(not busy)
        self.mic_btn.setEnabled(not busy)
        self.prompt_input.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        self.waveform.set_active(busy)
        self.processing_changed.emit(busy)

    def _on_chat_finished(self, result: object) -> None:
        conv, _u, _a, reply = result  # type: ignore[misc]
        self.current_conversation_id = conv.id
        self.conv_title_lbl.setText(conv.title)
        self.mode_badge.set_status(
            f"{reply.mode.upper()} MODE",
            COLORS["red_glow"] if reply.mode == "operator" else COLORS["green_online"],
        )
        msgs = self.service.conversations.get_messages(conv.id, limit=300)
        self._render_messages(msgs)
        self.refresh_sidebar()
        self.conversations_changed.emit()
        if self._speak_replies and self.voice is not None and reply.text:
            import threading

            threading.Thread(
                target=self.voice.tts.speak,
                args=(reply.text,),
                daemon=True,
            ).start()

    def _on_chat_failed(self, err: str) -> None:
        safe = html.escape(err)
        self.transcript.append(
            f'<div style="color:#FF5C66; padding:8px;">Error: {safe}</div>'
        )

    def _cleanup_worker(self) -> None:
        self._set_busy(False)
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        if self._worker_thread is not None:
            self._worker_thread.deleteLater()
            self._worker_thread = None
