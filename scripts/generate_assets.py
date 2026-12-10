"""Generate the application/tray icon assets (run with uv)."""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QPainter,
    QPen,
    QPolygonF,
)

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "assets" / "icons"


def render_icon(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    scale = size / 64.0
    painter.scale(scale, scale)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#1d4ed8"))
    painter.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)

    painter.setBrush(QColor("#f8fafc"))
    painter.drawRoundedRect(QRectF(14, 24, 10, 16), 2.5, 2.5)
    cone = QPolygonF(
        [
            QPointF(22, 24),
            QPointF(34, 14),
            QPointF(34, 50),
            QPointF(22, 40),
        ]
    )
    painter.drawPolygon(cone)

    pen = QPen(QColor("#93c5fd"), 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(QRectF(34, 22, 14, 20), -55 * 16, 110 * 16)
    painter.drawArc(QRectF(36, 15, 22, 34), -55 * 16, 110 * 16)
    painter.end()
    return image


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data.data())


def write_ico(path: Path, image: QImage) -> None:
    payload = png_bytes(image)
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(payload), 22)
    path.write_bytes(header + entry + payload)


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication([])
    assert app is not None
    ICONS.mkdir(parents=True, exist_ok=True)

    icon_256 = render_icon(256)
    icon_64 = render_icon(64)
    write_ico(ICONS / "app.ico", icon_256)
    icon_64.save(str(ICONS / "tray.png"), "PNG")
    print(f"Wrote {ICONS / 'app.ico'}")
    print(f"Wrote {ICONS / 'tray.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
