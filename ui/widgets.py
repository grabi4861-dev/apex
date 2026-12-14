"""Custom reusable PySide6 widgets for the APEX Precision Titanium Workstation."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget

from ui.theme import COLORS


class ApexLogoWidget(QLabel):
    """Displays the official uploaded APEX emblem crisply inside a rounded titanium frame."""

    def __init__(self, logo_path: Path, size: int = 44, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if logo_path.is_file():
            pix = QPixmap(str(logo_path))
            if not pix.isNull():
                scaled = pix.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                rounded = QPixmap(size, size)
                rounded.fill(Qt.GlobalColor.transparent)
                p = QPainter(rounded)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                clip = QPainterPath()
                clip.addRoundedRect(0, 0, size, size, max(6.0, size * 0.22), max(6.0, size * 0.22))
                p.setClipPath(clip)
                x_off = (size - scaled.width()) // 2
                y_off = (size - scaled.height()) // 2
                p.drawPixmap(x_off, y_off, scaled)
                p.end()
                self.setPixmap(rounded)
                return
        self.setText("A")
        self.setStyleSheet(
            f"color: {COLORS['red_neon']}; font-weight: 800; font-size: {max(14, size // 2)}px;"
        )


class StatusBadge(QFrame):
    """Compact telemetry status pill."""

    def __init__(self, label: str = "ONLINE", color: str = COLORS["green_online"], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; border: 1px solid {COLORS['border']}; border-radius: 11px; }}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(6)

        self._dot = QLabel()
        self._dot.setFixedSize(8, 8)
        self._text = QLabel(label)
        self._text.setStyleSheet(f"font-size: 11px; font-weight: 700; letter-spacing: 0.8px; color: {COLORS['silver_bright']};")

        layout.addWidget(self._dot)
        layout.addWidget(self._text)
        self.set_status(label, color)

    def set_status(self, label: str, color: str) -> None:
        self._text.setText(label.upper())
        self._dot.setStyleSheet(f"background-color: {color}; border-radius: 4px;")


class WaveformWidget(QWidget):
    """Precision Teal & Champagne Gold animated voice/neural activity waveform."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(46)
        self.setMaximumHeight(64)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._phase = 0.0
        self._active = False
        self._bars = 32

        self._timer = QTimer(self)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self._tick)

    def set_active(self, active: bool) -> None:
        self._active = active
        if active and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if self._active and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._phase += 0.28 if self._active else 0.06
        if self._phase > math.tau * 10:
            self._phase = 0.0
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        mid_y = h / 2.0

        painter.setPen(QPen(QColor("#232934"), 1))
        painter.drawLine(0, int(mid_y), w, int(mid_y))

        step = max(8.0, w / (self._bars + 1))
        bar_w = max(3.0, step * 0.45)

        grad = QLinearGradient(0, 0, w, 0)
        if self._active:
            grad.setColorAt(0.0, QColor("#9AA3B2"))
            grad.setColorAt(0.45, QColor("#14B8A6"))
            grad.setColorAt(0.7, QColor("#D4A853"))
            grad.setColorAt(1.0, QColor("#9AA3B2"))
        else:
            grad.setColorAt(0.0, QColor("#353F50"))
            grad.setColorAt(0.5, QColor("#0D9488"))
            grad.setColorAt(1.0, QColor("#353F50"))

        painter.setBrush(grad)
        painter.setPen(Qt.PenStyle.NoPen)

        for i in range(self._bars):
            x = step * (i + 1) - bar_w / 2.0
            norm = i / max(1, self._bars - 1)
            envelope = math.sin(norm * math.pi)
            wave = abs(math.sin(self._phase + i * 0.42))
            amp = (0.15 + 0.80 * wave * envelope) if self._active else (0.10 + 0.22 * wave * envelope)
            bar_h = max(4.0, h * 0.78 * amp)
            y = mid_y - bar_h / 2.0
            painter.drawRoundedRect(int(x), int(y), int(bar_w), int(bar_h), 2, 2)
