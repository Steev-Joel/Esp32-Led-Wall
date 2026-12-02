import math
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config import (
    ColorOrder,
    DEFAULT_GPIO,
    FlipMode,
    LayoutMode,
    LedConfig,
    LedType,
    MAX_VIDEO_SECONDS,
    ResizeMode,
    StartCorner,
    clamp_fps,
    compute_max_fps,
    validate_gpio,
)
from ..video_proc import VideoInfo, inspect_video


class InputsPage(QWidget):
    proceed_requested = pyqtSignal(object, object)  # (LedConfig, VideoInfo)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._video_info: Optional[VideoInfo] = None
        self._video_error: str = "Select an input video (< 60 s)."
        self._build_ui()
        self._connect_signals()
        self._refresh_validation()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        columns = QHBoxLayout()
        left_col = QVBoxLayout()
        right_col = QVBoxLayout()
        columns.addLayout(left_col, 1)
        columns.addLayout(right_col, 1)
        root.addLayout(columns)

        # Panel & Wiring group
        panel_group = QGroupBox("LED Panel & Wiring")
        panel_form = QFormLayout(panel_group)

        self.led_type_combo = QComboBox()
        self.led_type_combo.addItem("WS2812B", LedType.WS2812B)
        self.led_type_combo.addItem("WS2811", LedType.WS2811)
        panel_form.addRow("LED Type:", self.led_type_combo)

        size_row = QHBoxLayout()
        self.width_spin = QSpinBox()
        self.width_spin.setRange(1, 65535)
        self.width_spin.setValue(16)
        self.height_spin = QSpinBox()
        self.height_spin.setRange(1, 65535)
        self.height_spin.setValue(16)
        size_row.addWidget(QLabel("W:"))
        size_row.addWidget(self.width_spin)
        size_row.addWidget(QLabel("H:"))
        size_row.addWidget(self.height_spin)
        panel_form.addRow("Dimensions:", size_row)

        self.layout_combo = QComboBox()
        self.layout_combo.addItem("Serpentine", LayoutMode.SERPENTINE)
        self.layout_combo.addItem("Progressive", LayoutMode.PROGRESSIVE)
        panel_form.addRow("Layout:", self.layout_combo)

        self.start_corner_combo = QComboBox()
        self.start_corner_combo.addItem("Top-Left", StartCorner.TOP_LEFT)
        self.start_corner_combo.addItem("Top-Right", StartCorner.TOP_RIGHT)
        self.start_corner_combo.addItem("Bottom-Left", StartCorner.BOTTOM_LEFT)
        self.start_corner_combo.addItem("Bottom-Right", StartCorner.BOTTOM_RIGHT)
        panel_form.addRow("Start Corner:", self.start_corner_combo)

        self.rotate_combo = QComboBox()
        for deg in (0, 90, 180, 270):
            self.rotate_combo.addItem(f"{deg}°", deg)
        panel_form.addRow("Rotate:", self.rotate_combo)

        self.flip_combo = QComboBox()
        self.flip_combo.addItem("None", FlipMode.NONE)
        self.flip_combo.addItem("Horizontal", FlipMode.HORIZONTAL)
        self.flip_combo.addItem("Vertical", FlipMode.VERTICAL)
        self.flip_combo.addItem("Both", FlipMode.BOTH)
        panel_form.addRow("Flip:", self.flip_combo)

        self.color_order_combo = QComboBox()
        self.color_order_combo.addItem("GRB", ColorOrder.GRB)
        self.color_order_combo.addItem("RGB", ColorOrder.RGB)
        self.color_order_combo.addItem("BRG", ColorOrder.BRG)
        panel_form.addRow("Color Order:", self.color_order_combo)

        self.gpio_spin = QSpinBox()
        self.gpio_spin.setRange(0, 39)
        self.gpio_spin.setValue(DEFAULT_GPIO)
        panel_form.addRow("ESP32 GPIO:", self.gpio_spin)

        self.gpio_status_label = QLabel()
        self.gpio_status_label.setWordWrap(True)
        panel_form.addRow("", self.gpio_status_label)

        left_col.addWidget(panel_group)

        # Processing & Timing group
        proc_group = QGroupBox("Timing & Image Processing")
        proc_form = QFormLayout(proc_group)

        fps_row = QHBoxLayout()
        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(1, 255)
        self.fps_spin.setValue(30)
        self.max_fps_label = QLabel()
        fps_row.addWidget(self.fps_spin)
        fps_row.addWidget(self.max_fps_label, 1)
        proc_form.addRow("Target FPS:", fps_row)

        self.resize_combo = QComboBox()
        self.resize_combo.addItem("Fit (letterbox)", ResizeMode.FIT)
        self.resize_combo.addItem("Fill (crop)", ResizeMode.FILL)
        self.resize_combo.addItem("Stretch", ResizeMode.STRETCH)
        proc_form.addRow("Resize Mode:", self.resize_combo)

        bright_row = QHBoxLayout()
        self.brightness_slider = QSlider(Qt.Horizontal)
        self.brightness_slider.setRange(0, 255)
        self.brightness_slider.setValue(255)
        self.brightness_spin = QSpinBox()
        self.brightness_spin.setRange(0, 255)
        self.brightness_spin.setValue(255)
        bright_row.addWidget(self.brightness_slider, 1)
        bright_row.addWidget(self.brightness_spin)
        proc_form.addRow("Brightness:", bright_row)

        self.gamma_check = QCheckBox("Enable Gamma Correction (2.2)")
        self.gamma_check.setChecked(True)
        proc_form.addRow("", self.gamma_check)

        self.loop_check = QCheckBox("Loop Playback")
        self.loop_check.setChecked(True)
        proc_form.addRow("", self.loop_check)

        right_col.addWidget(proc_group)

        # Power Supply group
        psu_group = QGroupBox("Power Supply & LED Load")
        psu_form = QFormLayout(psu_group)

        self.psu_volts_spin = QDoubleSpinBox()
        self.psu_volts_spin.setRange(1.0, 48.0)
        self.psu_volts_spin.setDecimals(1)
        self.psu_volts_spin.setValue(5.0)
        self.psu_volts_spin.setSuffix(" V")
        psu_form.addRow("PSU Voltage:", self.psu_volts_spin)

        self.psu_amps_spin = QDoubleSpinBox()
        self.psu_amps_spin.setRange(0.1, 500.0)
        self.psu_amps_spin.setDecimals(1)
        self.psu_amps_spin.setValue(10.0)
        self.psu_amps_spin.setSuffix(" A")
        psu_form.addRow("PSU Current:", self.psu_amps_spin)

        self.ma_per_pixel_spin = QDoubleSpinBox()
        self.ma_per_pixel_spin.setRange(1.0, 500.0)
        self.ma_per_pixel_spin.setDecimals(1)
        self.ma_per_pixel_spin.setValue(60.0)
        self.ma_per_pixel_spin.setSuffix(" mA")
        psu_form.addRow("mA per Pixel:", self.ma_per_pixel_spin)

        right_col.addWidget(psu_group)
        right_col.addStretch(1)

        # Input Video group
        video_group = QGroupBox(f"Input Video (< {MAX_VIDEO_SECONDS:.0f} s)")
        video_layout = QVBoxLayout(video_group)

        file_row = QHBoxLayout()
        self.video_path_edit = QLineEdit()
        self.video_path_edit.setReadOnly(True)
        self.video_path_edit.setPlaceholderText("Choose a video file...")
        self.browse_btn = QPushButton("Browse...")
        file_row.addWidget(self.video_path_edit, 1)
        file_row.addWidget(self.browse_btn)
        video_layout.addLayout(file_row)

        self.video_status_label = QLabel()
        self.video_status_label.setWordWrap(True)
        video_layout.addWidget(self.video_status_label)

        root.addWidget(video_group)

        # Footer action
        footer = QHBoxLayout()
        footer.addStretch(1)
        self.next_btn = QPushButton("Next: Power Calculation →")
        self.next_btn.setMinimumHeight(34)
        footer.addWidget(self.next_btn)
        root.addLayout(footer)

    def _connect_signals(self) -> None:
        self.width_spin.valueChanged.connect(self._on_dimensions_or_fps_changed)
        self.height_spin.valueChanged.connect(self._on_dimensions_or_fps_changed)
        self.fps_spin.valueChanged.connect(self._on_dimensions_or_fps_changed)
        self.gpio_spin.valueChanged.connect(self._refresh_validation)

        self.brightness_slider.valueChanged.connect(self.brightness_spin.setValue)
        self.brightness_spin.valueChanged.connect(self.brightness_slider.setValue)

        self.browse_btn.clicked.connect(self._browse_video)
        self.next_btn.clicked.connect(self._on_next_clicked)

    def _on_dimensions_or_fps_changed(self) -> None:
        w = self.width_spin.value()
        h = self.height_spin.value()
        raw_max = compute_max_fps(w, h)
        max_int = min(255, int(math.floor(raw_max)))
        if max_int >= 1:
            self.fps_spin.blockSignals(True)
            self.fps_spin.setMaximum(max_int)
            if self.fps_spin.value() > max_int:
                self.fps_spin.setValue(max_int)
            self.fps_spin.blockSignals(False)
        self._refresh_validation()

    def _browse_video(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Input Video",
            "",
            "Video Files (*.mp4 *.avi *.mov *.mkv *.webm *.gif *.m4v);;All Files (*)",
        )
        if not path_str:
            return
        self.load_video(Path(path_str))

    def load_video(self, path: Path) -> None:
        self.video_path_edit.setText(str(path))
        try:
            info = inspect_video(path)
        except Exception as exc:
            self._video_info = None
            self._video_error = f"Failed to read video: {exc}"
            self._refresh_validation()
            return

        if not info.is_within_limit:
            self._video_info = None
            self._video_error = (
                f"Video is {info.duration_sec:.2f} s; must be strictly < {MAX_VIDEO_SECONDS:.0f} s."
            )
        else:
            self._video_info = info
            self._video_error = ""
        self._refresh_validation()

    def _refresh_validation(self) -> None:
        w = self.width_spin.value()
        h = self.height_spin.value()
        raw_max = compute_max_fps(w, h)
        max_int = min(255, int(math.floor(raw_max)))
        clamped = clamp_fps(self.fps_spin.value(), w, h)
        fps_ok = raw_max >= 1.0

        if fps_ok:
            self.max_fps_label.setText(
                f"Max FPS: {raw_max:.1f} Hz (clamped to {clamped}, {w*h} LEDs)"
            )
            self.max_fps_label.setStyleSheet("color: #444;")
        else:
            self.max_fps_label.setText(
                f"Max FPS: {raw_max:.2f} Hz (< 1 FPS for {w*h} LEDs; reduce LED count)"
            )
            self.max_fps_label.setStyleSheet("color: #b00020; font-weight: bold;")

        gpio_ok, gpio_err, gpio_warn = validate_gpio(self.gpio_spin.value())
        if not gpio_ok:
            self.gpio_status_label.setText(gpio_err)
            self.gpio_status_label.setStyleSheet("color: #b00020; font-weight: bold;")
        elif gpio_warn:
            self.gpio_status_label.setText(f"Warning: {gpio_warn}")
            self.gpio_status_label.setStyleSheet("color: #b26a00;")
        else:
            self.gpio_status_label.setText("GPIO valid (default 18; 6-11 and 34-39 blocked).")
            self.gpio_status_label.setStyleSheet("color: #2e7d32;")

        if self._video_info is not None:
            v = self._video_info
            self.video_status_label.setText(
                f"Valid: {v.width}×{v.height}, {v.fps:.2f} fps, "
                f"{v.frame_count} frames, {v.duration_sec:.2f} s"
            )
            self.video_status_label.setStyleSheet("color: #2e7d32;")
        else:
            self.video_status_label.setText(self._video_error)
            self.video_status_label.setStyleSheet("color: #b00020;")

        self.next_btn.setEnabled(gpio_ok and fps_ok and self._video_info is not None)

    def build_config(self) -> LedConfig:
        w = self.width_spin.value()
        h = self.height_spin.value()
        return LedConfig(
            led_type=self.led_type_combo.currentData(),
            width=w,
            height=h,
            layout=self.layout_combo.currentData(),
            start_corner=self.start_corner_combo.currentData(),
            rotate=int(self.rotate_combo.currentData()),
            flip=self.flip_combo.currentData(),
            color_order=self.color_order_combo.currentData(),
            gpio=self.gpio_spin.value(),
            target_fps=clamp_fps(self.fps_spin.value(), w, h),
            resize_mode=self.resize_combo.currentData(),
            brightness=self.brightness_spin.value(),
            gamma_enabled=self.gamma_check.isChecked(),
            loop=self.loop_check.isChecked(),
            psu_volts=self.psu_volts_spin.value(),
            psu_amps=self.psu_amps_spin.value(),
            ma_per_pixel=self.ma_per_pixel_spin.value(),
        )

    def _on_next_clicked(self) -> None:
        if self._video_info is None:
            return
        self.proceed_requested.emit(self.build_config(), self._video_info)
