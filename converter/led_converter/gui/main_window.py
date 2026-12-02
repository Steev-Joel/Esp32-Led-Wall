from pathlib import Path
import tempfile
from typing import Optional

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QCloseEvent
from PyQt5.QtWidgets import (
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import LedConfig
from ..led_format import LedHeader
from ..mapping import build_pixel_map
from ..video_proc import VideoInfo, sample_video_duty_factor
from .convert_page import ConvertPage
from .export_page import ExportPage
from .inputs_page import InputsPage
from .power_page import PowerPage
from .preview_page import PreviewPage

_STEPS = [
    "1. Panel & Video",
    "2. Power Budget",
    "3. Convert",
    "4. Preview",
    "5. Export",
]


class MainWindow(QMainWindow):
    def __init__(self, preview_file: Optional[Path] = None) -> None:
        super().__init__()
        self.setWindowTitle("ESP32 LED Wall Converter")
        self.resize(900, 680)

        self._temp_dir = tempfile.TemporaryDirectory(prefix="ledwall_")
        self._working_led = Path(self._temp_dir.name) / "video.led"
        self._current_config: Optional[LedConfig] = None
        self._current_video: Optional[VideoInfo] = None
        self._current_pixel_map: Optional[np.ndarray] = None

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        self.step_banner = QLabel()
        self.step_banner.setAlignment(Qt.AlignCenter)
        self.step_banner.setStyleSheet(
            "padding: 6px; background: #f0f2f5; border-radius: 4px; font-weight: bold;"
        )
        layout.addWidget(self.step_banner)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.inputs_page = InputsPage()
        self.power_page = PowerPage()
        self.convert_page = ConvertPage()
        self.preview_page = PreviewPage()
        self.export_page = ExportPage()

        self.stack.addWidget(self.inputs_page)   # 0
        self.stack.addWidget(self.power_page)    # 1
        self.stack.addWidget(self.convert_page)  # 2
        self.stack.addWidget(self.preview_page)  # 3
        self.stack.addWidget(self.export_page)   # 4

        self._connect_signals()

        if preview_file is not None:
            self.step_banner.setText("Previewing standalone .led file")
            self.preview_page.load_led_file(preview_file, show_nav_buttons=False)
            self.stack.setCurrentIndex(3)
        else:
            self._set_step(0)

    def _connect_signals(self) -> None:
        self.inputs_page.proceed_requested.connect(self._on_inputs_proceed)
        self.power_page.back_requested.connect(lambda: self._set_step(0))
        self.power_page.accept_requested.connect(self._on_power_accepted)
        self.convert_page.finished_success.connect(self._on_convert_done)
        self.convert_page.finished_cancelled.connect(lambda: self._set_step(1))
        self.convert_page.finished_error.connect(self._on_convert_error)
        self.preview_page.back_requested.connect(lambda: self._set_step(0))
        self.preview_page.export_requested.connect(self._on_preview_export)
        self.export_page.back_requested.connect(self._on_export_back)
        self.export_page.restart_requested.connect(lambda: self._set_step(0))

    def _set_step(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        parts = [
            f"[{label}]" if i == index else label for i, label in enumerate(_STEPS)
        ]
        self.step_banner.setText("   →   ".join(parts))

    def _on_inputs_proceed(self, config: LedConfig, video_info: VideoInfo) -> None:
        self._current_config = config
        self._current_video = video_info
        duty = sample_video_duty_factor(video_info.path, config)
        self.power_page.set_data(config, duty)
        self._set_step(1)

    def _on_power_accepted(self, config: LedConfig, effective_brightness: int) -> None:
        if self._current_video is None:
            return
        self._current_config = config
        self._current_pixel_map = build_pixel_map(
            width=config.width,
            height=config.height,
            layout=config.layout,
            start_corner=config.start_corner,
            rotate=config.rotate,
            flip=config.flip,
        )
        self._set_step(2)
        self.convert_page.start_conversion(
            video_path=self._current_video.path,
            output_path=self._working_led,
            config=config,
            effective_brightness=effective_brightness,
        )

    def _on_convert_done(self, led_path: Path, header: LedHeader) -> None:
        self.preview_page.load_led_file(
            led_path, pixel_map=self._current_pixel_map, show_nav_buttons=True
        )
        self._set_step(3)

    def _on_convert_error(self, message: str) -> None:
        QMessageBox.critical(self, "Conversion Failed", message)
        self._set_step(1)

    def _on_preview_export(self) -> None:
        self.preview_page.close_reader()
        stem = self._current_video.path.stem if self._current_video else "video"
        self.export_page.set_source(self._working_led, stem)
        self._set_step(4)

    def _on_export_back(self) -> None:
        if self._working_led.exists():
            self.preview_page.load_led_file(
                self._working_led, pixel_map=self._current_pixel_map, show_nav_buttons=True
            )
        self._set_step(3)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.preview_page.close_reader()
        self._temp_dir.cleanup()
        super().closeEvent(event)
