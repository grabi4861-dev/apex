"""Screen Vision cockpit view with visible capture indicator, immediate stop, and AT-SPI/multimodal grounding."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.conversation import ConversationService


class _VisionWorker(QObject):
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


class ScreenVisionScreen(QWidget):
    """Authorized on-demand Screen Vision inspector (AT-SPI2 first + optional screenshot grounding)."""

    def __init__(self, service: ConversationService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self._thread: QThread | None = None
        self._worker: _VisionWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        # Visible Screen-Capture Indicator Banner
        self.indicator_banner = QFrame()
        self.indicator_banner.setObjectName("Card")
        ind_layout = QHBoxLayout(self.indicator_banner)
        ind_layout.setContentsMargins(16, 12, 16, 12)
        ind_layout.setSpacing(12)

        self.indicator_dot = QLabel("IDLE")
        self.indicator_dot.setStyleSheet(
            "background: #171A21; color: #9AA3B5; border: 1px solid #2D3340; "
            "border-radius: 6px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )
        self.indicator_lbl = QLabel("Screen Vision is idle. No continuous capture or silent monitoring.")
        self.indicator_lbl.setStyleSheet("color: #C4C9D4; font-weight: 600;")
        self.stop_btn = QPushButton("Stop Capture")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_capture)

        ind_layout.addWidget(self.indicator_dot)
        ind_layout.addWidget(self.indicator_lbl, 1)
        ind_layout.addWidget(self.stop_btn)
        root.addWidget(self.indicator_banner)

        # Controls Card
        ctrl = QFrame()
        ctrl.setObjectName("Card")
        c_layout = QVBoxLayout(ctrl)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(10)

        hdr = QLabel("AUTHORIZED SCREEN VISION (ACCESSIBILITY + MULTIMODAL)")
        hdr.setObjectName("SectionHeading")
        c_layout.addWidget(hdr)

        self.allow_shot_cb = QCheckBox(
            "Authorize screenshot visual capture when AT-SPI2 accessibility needs visual grounding"
        )
        self.allow_shot_cb.setChecked(True)
        c_layout.addWidget(self.allow_shot_cb)

        prompt_row = QHBoxLayout()
        self.question_input = QLineEdit()
        self.question_input.setPlaceholderText("Ask about the visible screen (e.g., 'What does this error mean?', 'Where should I click?')...")
        self.question_input.returnPressed.connect(lambda: self._run_vision(self.question_input.text().strip() or "Explain what is currently open on my screen.", force_shot=self.allow_shot_cb.isChecked()))
        ask_btn = QPushButton("Analyze Screen")
        ask_btn.setObjectName("PrimaryButton")
        ask_btn.clicked.connect(lambda: self._run_vision(self.question_input.text().strip() or "Explain what is currently open on my screen.", force_shot=self.allow_shot_cb.isChecked()))
        prompt_row.addWidget(self.question_input, 1)
        prompt_row.addWidget(ask_btn)
        c_layout.addLayout(prompt_row)

        quick_row = QHBoxLayout()
        for label, prompt_txt, need_shot in (
            ("Inspect UI Tree Only", "Explain what is open using desktop accessibility.", False),
            ("Capture & Explain Screen", "Look at my screen and explain what is happening.", True),
            ("Explain Visible Error", "What does this error mean and how do I fix it?", True),
            ("Where Should I Click?", "Find the relevant button or next action on screen.", True),
        ):
            btn = QPushButton(label)
            btn.setObjectName("SecondaryButton")
            btn.clicked.connect(lambda _=False, p=prompt_txt, s=need_shot: self._run_vision(p, force_shot=s))
            quick_row.addWidget(btn)
        quick_row.addStretch()
        c_layout.addLayout(quick_row)
        root.addWidget(ctrl)

        # Output split: screenshot preview + untrusted UI elements & AI explanation
        body = QHBoxLayout()
        body.setSpacing(12)

        shot_card = QFrame()
        shot_card.setObjectName("Card")
        shot_card.setFixedWidth(360)
        s_layout = QVBoxLayout(shot_card)
        s_layout.setContentsMargins(12, 12, 12, 12)
        s_layout.addWidget(QLabel("CAPTURED FRAME (ON-DEMAND ONLY)"))
        self.preview_lbl = QLabel("No screenshot captured yet.")
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setWordWrap(True)
        self.preview_lbl.setMinimumHeight(240)
        self.preview_lbl.setStyleSheet("background: #0B0D11; border: 1px solid #222630; border-radius: 8px; color: #7D8596;")
        s_layout.addWidget(self.preview_lbl, 1)
        body.addWidget(shot_card)

        out_card = QFrame()
        out_card.setObjectName("Card")
        o_layout = QVBoxLayout(out_card)
        o_layout.setContentsMargins(12, 12, 12, 12)
        o_layout.addWidget(QLabel("EXPLANATION & ACCESSIBLE UI ELEMENTS (UNTRUSTED DATA GUARDED)"))
        self.output_box = QPlainTextEdit()
        self.output_box.setReadOnly(True)
        self.output_box.setPlaceholderText("Screen Vision results and UI element breakdown appear here...")
        o_layout.addWidget(self.output_box, 1)
        body.addWidget(out_card, 1)

        root.addLayout(body, 1)

    def set_capture_indicator(self, active: bool, label: str = "") -> None:
        self.stop_btn.setEnabled(active)
        if active:
            self.indicator_dot.setText("CAPTURE ACTIVE")
            self.indicator_dot.setStyleSheet(
                "background: #0D3B36; color: #2DD4BF; border: 1px solid #14B8A6; "
                "border-radius: 6px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
            )
            self.indicator_lbl.setText(label or "Screen Vision capture active...")
        else:
            self.indicator_dot.setText("IDLE")
            self.indicator_dot.setStyleSheet(
                "background: #171A21; color: #9AA3B5; border: 1px solid #2D3340; "
                "border-radius: 6px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
            )
            self.indicator_lbl.setText(label or "Screen Vision is idle. No continuous capture.")

    def _stop_capture(self) -> None:
        if hasattr(self.service, "screen_vision"):
            self.service.screen_vision.stop_capture()

    def _run_vision(self, query: str, force_shot: bool) -> None:
        if self._thread is not None:
            return
        allow_shot = self.allow_shot_cb.isChecked() and force_shot
        self.set_capture_indicator(True, "Capturing authorized desktop state...")
        self.output_box.setPlainText("Inspecting active desktop windows...")

        def _work():
            return self.service.analyze_screen_on_demand(
                query=query,
                allow_screenshot=allow_shot,
                force_screenshot=force_shot and allow_shot,
            )

        self._thread = QThread(self)
        self._worker = _VisionWorker(_work)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.done.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup)
        self._thread.start()

    def _on_done(self, res: object) -> None:
        self.set_capture_indicator(False, "Screen Vision idle")
        if not isinstance(res, dict):
            self.output_box.setPlainText(str(res))
            return
        shot_path = str(res.get("screenshot_path") or "")
        if shot_path and Path(shot_path).is_file():
            pix = QPixmap(shot_path)
            if not pix.isNull():
                self.preview_lbl.setPixmap(
                    pix.scaled(336, 260, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                )
        else:
            self.preview_lbl.setText("AT-SPI2 accessibility inspection used (no screenshot required).")

        parts = []
        if res.get("answer"):
            parts.append(f"APEX Screen Analysis ({res.get('duration_ms', 0)} ms):\n{res['answer']}\n")
        if res.get("wrapped_context"):
            parts.append(str(res["wrapped_context"]))
        if res.get("error"):
            parts.append(f"Error: {res['error']}")
        self.output_box.setPlainText("\n".join(parts))

    def _on_failed(self, err: str) -> None:
        self.set_capture_indicator(False, "Screen Vision idle")
        self.output_box.setPlainText(f"Screen Vision error: {err}")

    def _cleanup(self) -> None:
        if self._worker:
            self._worker.deleteLater()
            self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None
