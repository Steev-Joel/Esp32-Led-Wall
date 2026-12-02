from pathlib import Path
import shutil
from typing import Optional

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ExportPage(QWidget):
    back_requested = pyqtSignal()
    restart_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._source_led: Optional[Path] = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        group = QGroupBox("Export .led File")
        form = QFormLayout(group)

        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("Select destination folder (e.g. SD card root)...")
        self.folder_edit.textChanged.connect(self._update_target_preview)
        self.browse_btn = QPushButton("Choose Folder...")
        self.browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(self.browse_btn)
        form.addRow("Destination Folder:", folder_row)

        self.playlist_check = QCheckBox("Export into /videos playlist subfolder (played in name order)")
        self.playlist_check.toggled.connect(self._on_playlist_toggled)
        form.addRow("", self.playlist_check)

        self.filename_edit = QLineEdit("video.led")
        self.filename_edit.setEnabled(False)
        self.filename_edit.textChanged.connect(self._update_target_preview)
        form.addRow("Playlist Filename:", self.filename_edit)

        self.target_path_label = QLabel("Target: (choose a folder)")
        self.target_path_label.setWordWrap(True)
        form.addRow("Output Path:", self.target_path_label)

        self.playlist_list = QListWidget()
        self.playlist_list.setMaximumHeight(120)
        self.playlist_list.setVisible(False)
        form.addRow("Existing /videos/*.led:", self.playlist_list)

        root.addWidget(group)

        self.export_btn = QPushButton("Export File")
        self.export_btn.setMinimumHeight(36)
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._do_export)
        root.addWidget(self.export_btn)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        root.addStretch(1)

        footer = QHBoxLayout()
        self.back_btn = QPushButton("← Back to Preview")
        self.back_btn.setMinimumHeight(34)
        self.back_btn.clicked.connect(self.back_requested.emit)

        self.restart_btn = QPushButton("Convert Another Video")
        self.restart_btn.setMinimumHeight(34)
        self.restart_btn.clicked.connect(self.restart_requested.emit)

        footer.addWidget(self.back_btn)
        footer.addStretch(1)
        footer.addWidget(self.restart_btn)
        root.addLayout(footer)

    def set_source(self, source_led: Path, default_stem: str) -> None:
        self._source_led = source_led
        self.status_label.setText("")
        clean_stem = "".join(
            ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in default_stem
        ).strip("_")
        if not clean_stem:
            clean_stem = "video"
        if self.playlist_check.isChecked():
            self.filename_edit.setText(f"{clean_stem}.led")
        else:
            self.filename_edit.setText("video.led")
        self._update_target_preview()

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Export Folder")
        if folder:
            self.folder_edit.setText(folder)

    def _on_playlist_toggled(self, checked: bool) -> None:
        self.filename_edit.setEnabled(checked)
        if not checked:
            self.filename_edit.setText("video.led")
        self.playlist_list.setVisible(checked)
        self._update_target_preview()

    def _resolved_target(self) -> Optional[Path]:
        folder_text = self.folder_edit.text().strip()
        if not folder_text:
            return None
        base = Path(folder_text)
        if not self.playlist_check.isChecked():
            return base / "video.led"

        name = self.filename_edit.text().strip() or "video.led"
        if not name.lower().endswith(".led"):
            name += ".led"
        return base / "videos" / name

    def _update_target_preview(self) -> None:
        target = self._resolved_target()
        if target is None:
            self.target_path_label.setText("Target: (choose a folder)")
            self.export_btn.setEnabled(False)
            self.playlist_list.clear()
            return

        self.target_path_label.setText(str(target))
        self.export_btn.setEnabled(self._source_led is not None)

        if self.playlist_check.isChecked():
            self.playlist_list.clear()
            videos_dir = target.parent
            if videos_dir.is_dir():
                existing = sorted(p.name for p in videos_dir.glob("*.led"))
                self.playlist_list.addItems(existing if existing else ["(no existing .led files)"])
            else:
                self.playlist_list.addItem("(videos folder will be created)")

    def _do_export(self) -> None:
        if self._source_led is None or not self._source_led.is_file():
            QMessageBox.warning(self, "Export Error", "Converted .led file is missing.")
            return
        target = self._resolved_target()
        if target is None:
            return

        if target.exists():
            reply = QMessageBox.question(
                self,
                "Overwrite File",
                f"{target} already exists. Overwrite it?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self._source_led, target)
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", f"Could not write {target}:\n{exc}")
            return

        self.status_label.setText(f"Exported successfully to {target}")
        self.status_label.setStyleSheet("color: #2e7d32; font-weight: bold;")
        self._update_target_preview()
