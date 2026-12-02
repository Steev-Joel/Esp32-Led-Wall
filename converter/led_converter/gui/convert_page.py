from pathlib import Path
import threading
from typing import Optional

from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import LedConfig
from ..led_format import LedHeader
from ..video_proc import ConversionCancelled, convert_video


class ConversionWorker(QThread):
    progress = pyqtSignal(int, int)
    completed = pyqtSignal(object)  # LedHeader
    cancelled = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(
        self,
        video_path: Path,
        output_path: Path,
        config: LedConfig,
        effective_brightness: int,
    ) -> None:
        super().__init__()
        self.video_path = video_path
        self.output_path = output_path
        self.config = config
        self.effective_brightness = effective_brightness
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            header = convert_video(
                video_path=self.video_path,
                output_path=self.output_path,
                config=self.config,
                effective_brightness=self.effective_brightness,
                progress_cb=lambda cur, total: self.progress.emit(cur, total),
                cancel_event=self.cancel_event,
            )
            self.completed.emit(header)
        except ConversionCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class ConvertPage(QWidget):
    finished_success = pyqtSignal(object, object)  # (Path, LedHeader)
    finished_cancelled = pyqtSignal()
    finished_error = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._worker: Optional[ConversionWorker] = None
        self._output_path: Optional[Path] = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.addStretch(1)

        self.status_label = QLabel("Preparing conversion...")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.detail_label = QLabel("")

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setMinimumHeight(34)
        self.cancel_btn.clicked.connect(self._on_cancel)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch(1)

        root.addWidget(self.status_label)
        root.addWidget(self.progress_bar)
        root.addWidget(self.detail_label)
        root.addLayout(btn_row)
        root.addStretch(1)

    def start_conversion(
        self,
        video_path: Path,
        output_path: Path,
        config: LedConfig,
        effective_brightness: int,
    ) -> None:
        self._output_path = output_path
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"Converting {video_path.name}...")
        self.detail_label.setText("Starting...")
        self.cancel_btn.setEnabled(True)

        self._worker = ConversionWorker(
            video_path=video_path,
            output_path=output_path,
            config=config,
            effective_brightness=effective_brightness,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.completed.connect(self._on_completed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, current: int, total: int) -> None:
        pct = int(round((current / float(max(1, total))) * 100.0))
        self.progress_bar.setValue(min(100, pct))
        self.detail_label.setText(f"Frame {current} / {total} ({pct}%)")

    def _on_cancel(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self.cancel_btn.setEnabled(False)
            self.status_label.setText("Cancelling...")
            self._worker.cancel()

    def _on_completed(self, header: LedHeader) -> None:
        self.progress_bar.setValue(100)
        if self._output_path is not None:
            self.finished_success.emit(self._output_path, header)

    def _on_cancelled(self) -> None:
        self.finished_cancelled.emit()

    def _on_failed(self, msg: str) -> None:
        self.finished_error.emit(msg)
