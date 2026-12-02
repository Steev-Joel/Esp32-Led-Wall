from pathlib import Path
from typing import Optional

import numpy as np
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..led_format import LedFileReader
from ..mapping import build_pixel_map, unmap_physical_to_rgb
from .preview_widget import LedMatrixWidget


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes:,} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes:,} B ({num_bytes / 1024.0:.1f} KB)"
    return f"{num_bytes:,} B ({num_bytes / (1024.0 * 1024.0):.2f} MB)"


class PreviewPage(QWidget):
    back_requested = pyqtSignal()
    export_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._reader: Optional[LedFileReader] = None
        self._pixel_map: Optional[np.ndarray] = None
        self._current_idx = 0
        self._playing = False

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        self.meta_label = QLabel()
        self.meta_label.setWordWrap(True)
        root.addWidget(self.meta_label)

        self.matrix_widget = LedMatrixWidget()
        root.addWidget(self.matrix_widget, 1)

        controls = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.play_btn.setMinimumWidth(80)
        self.play_btn.clicked.connect(self.toggle_play)

        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.valueChanged.connect(self._on_seek)

        self.frame_label = QLabel("Frame 0 / 0")
        self.size_label = QLabel("")

        controls.addWidget(self.play_btn)
        controls.addWidget(self.seek_slider, 1)
        controls.addWidget(self.frame_label)
        controls.addWidget(self.size_label)
        root.addLayout(controls)

        footer = QHBoxLayout()
        self.back_btn = QPushButton("← Back to Setup")
        self.back_btn.setMinimumHeight(34)
        self.back_btn.clicked.connect(self._on_back)

        self.export_btn = QPushButton("Export .led →")
        self.export_btn.setMinimumHeight(34)
        self.export_btn.clicked.connect(self._on_export)

        footer.addWidget(self.back_btn)
        footer.addStretch(1)
        footer.addWidget(self.export_btn)
        root.addLayout(footer)

    def load_led_file(
        self,
        path: Path,
        pixel_map: Optional[np.ndarray] = None,
        show_nav_buttons: bool = True,
    ) -> None:
        self.stop()
        if self._reader is not None:
            self._reader.close()
            self._reader = None

        self._reader = LedFileReader(path)
        hdr = self._reader.header

        if pixel_map is not None:
            self._pixel_map = pixel_map
        else:
            self._pixel_map = build_pixel_map(hdr.width, hdr.height, hdr.layout)

        self._current_idx = 0
        self.seek_slider.blockSignals(True)
        self.seek_slider.setRange(0, max(0, hdr.frame_count - 1))
        self.seek_slider.setValue(0)
        self.seek_slider.blockSignals(False)

        self.meta_label.setText(
            f"Read from {path.name}: {hdr.width}×{hdr.height}, {hdr.fps} fps, "
            f"{hdr.frame_count} frames, {hdr.color_order.name}, {hdr.led_type.name}, "
            f"GPIO {hdr.gpio}, {hdr.layout.name.lower()}, "
            f"brightness {hdr.brightness}/255, loop={'on' if hdr.loop else 'off'}"
        )
        self.size_label.setText(f"|  Size: {format_size(self._reader.file_size)}")
        self.back_btn.setVisible(show_nav_buttons)
        self.export_btn.setVisible(show_nav_buttons)

        self._show_frame(0)
        self.start()

    def _show_frame(self, idx: int) -> None:
        if self._reader is None or self._pixel_map is None:
            return
        hdr = self._reader.header
        if hdr.frame_count <= 0:
            return
        idx = max(0, min(idx, hdr.frame_count - 1))
        self._current_idx = idx

        phys = self._reader.read_frame_raw(idx)
        rgb = unmap_physical_to_rgb(
            phys, hdr.width, hdr.height, self._pixel_map, hdr.color_order
        )
        self.matrix_widget.set_frame(rgb)

        self.seek_slider.blockSignals(True)
        self.seek_slider.setValue(idx)
        self.seek_slider.blockSignals(False)

        cur_t = idx / float(max(1, hdr.fps))
        tot_t = hdr.frame_count / float(max(1, hdr.fps))
        self.frame_label.setText(
            f"Frame {idx + 1} / {hdr.frame_count} ({cur_t:.1f}s / {tot_t:.1f}s)"
        )

    def start(self) -> None:
        if self._reader is None or self._reader.header.frame_count <= 1:
            self._playing = False
            self.play_btn.setText("Play")
            return
        interval_ms = max(1, int(round(1000.0 / float(max(1, self._reader.header.fps)))))
        self._timer.start(interval_ms)
        self._playing = True
        self.play_btn.setText("Pause")

    def stop(self) -> None:
        self._timer.stop()
        self._playing = False
        self.play_btn.setText("Play")

    def toggle_play(self) -> None:
        if self._playing:
            self.stop()
        else:
            if (
                self._reader is not None
                and self._current_idx >= self._reader.header.frame_count - 1
            ):
                self._show_frame(0)
            self.start()

    def _on_tick(self) -> None:
        if self._reader is None:
            self.stop()
            return
        hdr = self._reader.header
        next_idx = self._current_idx + 1
        if next_idx >= hdr.frame_count:
            if hdr.loop:
                next_idx = 0
            else:
                self.stop()
                return
        self._show_frame(next_idx)

    def _on_seek(self, value: int) -> None:
        self._show_frame(value)

    def _on_back(self) -> None:
        self.stop()
        self.back_requested.emit()

    def _on_export(self) -> None:
        self.stop()
        self.export_requested.emit()

    def close_reader(self) -> None:
        self.stop()
        if self._reader is not None:
            self._reader.close()
            self._reader = None
