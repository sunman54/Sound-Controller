"""Windows 11 inspired dark QSS theme and programmatic tray icon."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

DARK_STYLESHEET = """
QWidget#FlyoutRoot {
    background-color: #1c1f24;
    border: 1px solid #323741;
    border-radius: 12px;
    color: #f3f4f6;
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
    font-size: 12px;
}

QLabel#HeaderTitle {
    font-size: 14px;
    font-weight: 600;
    color: #ffffff;
}

QLabel#SectionTitle {
    font-size: 11px;
    font-weight: 600;
    color: #9ca3af;
    padding: 4px 2px 2px 2px;
}

QFrame#CardRow {
    background-color: #252930;
    border: 1px solid #313640;
    border-radius: 8px;
}

QFrame#CardRow:hover {
    border-color: #4b5563;
}

QFrame#CardRow[defaultDevice="true"] {
    background-color: #222c3c;
    border: 1px solid #3b82f6;
}

QTabWidget::pane {
    border: none;
    background: transparent;
}

QTabBar::tab {
    background-color: #252930;
    color: #9ca3af;
    border: 1px solid #313640;
    border-radius: 7px;
    padding: 6px 12px;
    margin-right: 6px;
    font-size: 11px;
    font-weight: 600;
}

QTabBar::tab:hover {
    background-color: #2f3540;
    color: #e5e7eb;
}

QTabBar::tab:selected {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
}

QLabel#MainBadge {
    font-size: 10px;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 4px;
    background-color: #1d4ed8;
    color: #ffffff;
}

QLabel#KindBadge {
    font-size: 10px;
    font-weight: 600;
    padding: 1px 6px;
    border-radius: 4px;
    background-color: #374151;
    color: #d1d5db;
}

QLabel#KindBadge[kind="virtual"] {
    background-color: #3b2d54;
    color: #d8b4fe;
}

QLabel#KindBadge[kind="bluetooth"] {
    background-color: #1e3a5f;
    color: #93c5fd;
}

QLabel#KindBadge[kind="physical"] {
    background-color: #1f3a2e;
    color: #86efac;
}

QPushButton {
    background-color: #2f3540;
    border: 1px solid #3f4654;
    border-radius: 6px;
    color: #e5e7eb;
    padding: 4px 8px;
    font-size: 11px;
}

QPushButton:hover {
    background-color: #3a414f;
}

QPushButton:checked {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
}

QPushButton#MuteBtn:checked {
    background-color: #7f1d1d;
    border-color: #ef4444;
    color: #fecaca;
}

QPushButton#IconBtn {
    padding: 3px 6px;
    font-weight: 600;
}

QComboBox {
    background-color: #1f2329;
    border: 1px solid #3c424e;
    border-radius: 6px;
    padding: 3px 8px;
    color: #e5e7eb;
    font-size: 11px;
}

QComboBox:hover {
    border-color: #60a5fa;
}

QComboBox QAbstractItemView {
    background-color: #1f2329;
    border: 1px solid #3c424e;
    color: #e5e7eb;
    selection-background-color: #2563eb;
}

QSlider::groove:horizontal {
    height: 4px;
    background: #374151;
    border-radius: 2px;
}

QSlider::sub-page:horizontal {
    background: #3b82f6;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #ffffff;
    border: 2px solid #3b82f6;
    width: 12px;
    height: 12px;
    margin: -5px 0;
    border-radius: 7px;
}

QScrollArea {
    border: none;
    background: transparent;
}

QScrollBar:vertical {
    width: 6px;
    background: transparent;
}

QScrollBar::handle:vertical {
    background: #4b5563;
    border-radius: 3px;
    min-height: 24px;
}
"""


def create_tray_icon(*, muted: bool = False) -> QIcon:
    """Paint a crisp speaker tray icon using QPainter."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    fg = QColor("#f87171") if muted else QColor("#f3f4f6")
    accent = QColor("#ef4444") if muted else QColor("#60a5fa")

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(fg)
    # Speaker body
    painter.drawRoundedRect(QRectF(10, 22, 12, 20), 3, 3)
    # Speaker cone polygon
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF

    cone = QPolygonF(
        [
            QPointF(20, 22),
            QPointF(34, 12),
            QPointF(34, 52),
            QPointF(20, 42),
        ]
    )
    painter.drawPolygon(cone)

    pen = QPen(accent, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if muted:
        painter.drawLine(QPointF(42, 24), QPointF(54, 40))
        painter.drawLine(QPointF(54, 24), QPointF(42, 40))
    else:
        painter.drawArc(QRectF(34, 20, 14, 24), -55 * 16, 110 * 16)
        painter.drawArc(QRectF(36, 12, 22, 40), -55 * 16, 110 * 16)

    painter.end()
    return QIcon(pixmap)
