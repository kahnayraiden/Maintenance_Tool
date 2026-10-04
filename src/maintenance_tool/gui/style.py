"""Look & feel: a restrained stylesheet, status colours and the application icon (drawn, no image files)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

STATUS_COLORS = {
    "WAITING": ("#eceef2", "#5b6475"),
    "PROCESSING": ("#e5eefb", "#1f5fa8"),
    "SUCCESS": ("#e3f4e8", "#1f7a3d"),
    "FAILED": ("#fde8e7", "#b42318"),
    "SKIPPED": ("#fff3d6", "#8a5a00"),
    "STOPPED": ("#fff3d6", "#8a5a00"),
}

LOG_COLORS = {"DEBUG": "#7a8394", "INFO": "", "WARNING": "#8a5a00", "ERROR": "#b42318", "CRITICAL": "#b42318"}

STYLESHEET = """
QGroupBox { font-weight: 600; border: 1px solid #d5d9e0; border-radius: 6px; margin-top: 10px; padding: 8px 8px 6px 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QPushButton#startButton { background: #1f7a3d; color: white; font-size: 15px; font-weight: 700; padding: 12px; border-radius: 6px; }
QPushButton#startButton:hover { background: #18612f; }
QPushButton#startButton:disabled { background: #9fbfa9; }
QPushButton#stopButton { background: #b42318; color: white; font-weight: 700; padding: 8px; border-radius: 6px; }
QPushButton#stopButton:disabled { background: #e3a9a4; }
QLabel#hint { color: #5b6475; font-size: 11px; }
QLabel#progressTitle { font-size: 14px; font-weight: 600; }
QPlainTextEdit#logView { font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px; }
QTableWidget { gridline-color: #e3e6eb; }
"""


def app_icon() -> QIcon:
    """A simple drawn icon (blue rounded square with a white network glyph)."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(draw_icon(size))
    return icon


def draw_icon(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, s, s), s * 0.2, s * 0.2)
    p.fillPath(path, QColor("#1f5fa8"))
    pen = QPen(QColor("white"), max(1.0, s * 0.07))
    p.setPen(pen)
    top, mid_y, bottom = (s * 0.5, s * 0.25), s * 0.5, s * 0.72
    left, right = (s * 0.25, bottom), (s * 0.75, bottom)
    p.drawLine(int(top[0]), int(top[1]), int(top[0]), int(mid_y))
    p.drawLine(int(left[0]), int(mid_y), int(right[0]), int(mid_y))
    p.drawLine(int(left[0]), int(mid_y), int(left[0]), int(bottom))
    p.drawLine(int(right[0]), int(mid_y), int(right[0]), int(bottom))
    p.setBrush(QColor("white"))
    r = s * 0.1
    for cx, cy in (top, left, right):
        p.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))
    p.end()
    return pixmap


def bold_font(base: QFont, point_delta: int = 0) -> QFont:
    font = QFont(base)
    font.setBold(True)
    if point_delta:
        font.setPointSize(font.pointSize() + point_delta)
    return font
