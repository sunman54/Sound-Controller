"""Lightweight QPainter peak-level bar used by device and session cards."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget


class PeakMeter(QWidget):
    """A 6 px high green/yellow/red live level meter with peak hold."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._level = 0.0
        self._peak = 0.0
        self.setFixedHeight(6)
        self.setMinimumWidth(60)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    @property
    def level(self) -> float:
        """Current displayed level (0.0 - 1.0)."""
        return self._level

    def set_level(self, level: float) -> None:
        """Set the current level; a slowly decaying peak-hold marker is kept."""
        clamped = max(0.0, min(1.0, float(level)))
        self._peak = max(clamped, self._peak * 0.985)
        if abs(clamped - self._level) < 0.004 and self._peak <= self._level:
            return
        self._level = clamped
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        bounds = QRectF(0, 0, self.width(), self.height())
        painter.setBrush(QColor("#2b303a"))
        painter.drawRoundedRect(bounds, 3, 3)

        if self._level > 0.001:
            fill = QRectF(0, 0, max(3.0, bounds.width() * self._level), bounds.height())
            gradient = QLinearGradient(0, 0, bounds.width(), 0)
            gradient.setColorAt(0.0, QColor("#22c55e"))
            gradient.setColorAt(0.65, QColor("#eab308"))
            gradient.setColorAt(1.0, QColor("#ef4444"))
            painter.setBrush(gradient)
            painter.drawRoundedRect(fill, 3, 3)

        if self._peak > 0.02:
            x = max(1.0, min(bounds.width() - 2.0, bounds.width() * self._peak))
            painter.setBrush(QColor("#f8fafc"))
            painter.drawRoundedRect(QRectF(x, 0, 2, bounds.height()), 1, 1)
        painter.end()
