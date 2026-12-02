from typing import Optional

import numpy as np
from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QBrush, QColor, QPainter, QPaintEvent, QPen
from PyQt5.QtWidgets import QSizePolicy, QWidget


class LedMatrixWidget(QWidget):
    """Renders an RGB frame (H, W, 3) as round LED pixels on a dark matrix."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._frame: Optional[np.ndarray] = None
        self.setMinimumSize(320, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_frame(self, rgb_frame: Optional[np.ndarray]) -> None:
        self._frame = rgb_frame
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(14, 16, 20))

        if self._frame is None or self._frame.size == 0:
            painter.setPen(QColor(160, 165, 175))
            painter.drawText(self.rect(), Qt.AlignCenter, "No frame loaded")
            return

        h, w, _ = self._frame.shape
        if w <= 0 or h <= 0:
            return

        pad = 12.0
        avail_w = max(1.0, self.width() - 2.0 * pad)
        avail_h = max(1.0, self.height() - 2.0 * pad)
        cell = min(avail_w / float(w), avail_h / float(h))
        grid_w = cell * w
        grid_h = cell * h
        origin_x = (self.width() - grid_w) * 0.5
        origin_y = (self.height() - grid_h) * 0.5

        painter.setBrush(QColor(22, 24, 30))
        painter.setPen(QPen(QColor(42, 46, 56), 1.0))
        painter.drawRoundedRect(
            QRectF(origin_x - 4, origin_y - 4, grid_w + 8, grid_h + 8), 6.0, 6.0
        )

        radius = max(1.0, cell * 0.38)
        diameter = radius * 2.0
        painter.setPen(Qt.NoPen)

        frame = self._frame
        for y in range(h):
            cy = origin_y + (y + 0.5) * cell
            row = frame[y]
            for x in range(w):
                r = int(row[x, 0])
                g = int(row[x, 1])
                b = int(row[x, 2])
                cx = origin_x + (x + 0.5) * cell

                # Unlit LED body floor so dark LEDs remain visible as physical diodes.
                dr = max(18, r)
                dg = max(18, g)
                db = max(22, b)

                if r + g + b > 180 and cell >= 8.0:
                    glow_r = radius * 1.25
                    painter.setBrush(QBrush(QColor(r, g, b, 55)))
                    painter.drawEllipse(
                        QRectF(cx - glow_r, cy - glow_r, glow_r * 2.0, glow_r * 2.0)
                    )

                painter.setBrush(QBrush(QColor(dr, dg, db)))
                painter.drawEllipse(QRectF(cx - radius, cy - radius, diameter, diameter))
