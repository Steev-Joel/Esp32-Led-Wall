from typing import Optional

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import LedConfig
from ..power import PowerReport, calculate_power_report


class PowerPage(QWidget):
    back_requested = pyqtSignal()
    accept_requested = pyqtSignal(object, int)  # (LedConfig, effective_brightness)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._config: Optional[LedConfig] = None
        self._sampled_duty: float = 0.35
        self._report: Optional[PowerReport] = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        group = QGroupBox("Power Budget & Auto Brightness Cap")
        form = QFormLayout(group)

        self.panel_label = QLabel()
        self.psu_label = QLabel()
        self.worst_label = QLabel()
        self.typical_label = QLabel()
        self.rec_psu_label = QLabel()
        self.cap_label = QLabel()
        self.eff_brightness_label = QLabel()

        self.auto_cap_check = QCheckBox(
            "Apply auto brightness cap to fit PSU rating with 20% safety margin"
        )
        self.auto_cap_check.setChecked(True)
        self.auto_cap_check.toggled.connect(self._recalculate)

        self.warning_label = QLabel()
        self.warning_label.setWordWrap(True)

        form.addRow("Panel & Brightness:", self.panel_label)
        form.addRow("Configured PSU:", self.psu_label)
        form.addRow("Worst-Case (100% White):", self.worst_label)
        form.addRow("Typical (Sampled Video):", self.typical_label)
        form.addRow("Recommended PSU (+20%):", self.rec_psu_label)
        form.addRow("Safe Brightness Cap:", self.cap_label)
        form.addRow("", self.auto_cap_check)
        form.addRow("Effective Brightness:", self.eff_brightness_label)
        form.addRow("", self.warning_label)

        root.addWidget(group)
        root.addStretch(1)

        footer = QHBoxLayout()
        self.back_btn = QPushButton("← Back")
        self.accept_btn = QPushButton("Accept & Convert →")
        self.accept_btn.setMinimumHeight(34)
        self.back_btn.setMinimumHeight(34)
        self.back_btn.clicked.connect(self.back_requested.emit)
        self.accept_btn.clicked.connect(self._on_accept)
        footer.addWidget(self.back_btn)
        footer.addStretch(1)
        footer.addWidget(self.accept_btn)
        root.addLayout(footer)

    def set_data(self, config: LedConfig, sampled_duty: float) -> None:
        self._config = config
        self._sampled_duty = sampled_duty
        self.auto_cap_check.blockSignals(True)
        self.auto_cap_check.setChecked(True)
        self.auto_cap_check.blockSignals(False)
        self._recalculate()

    def _recalculate(self) -> None:
        if self._config is None:
            return
        rep = calculate_power_report(
            self._config,
            sampled_duty_factor=self._sampled_duty,
            apply_auto_cap=self.auto_cap_check.isChecked(),
        )
        self._report = rep

        self.panel_label.setText(
            f"{rep.led_count} LEDs @ {rep.ma_per_pixel:.1f} mA/pixel, "
            f"requested brightness {rep.user_brightness}/255"
        )
        self.psu_label.setText(
            f"{rep.psu_volts:.1f} V, {rep.psu_amps:.2f} A ({rep.psu_volts * rep.psu_amps:.1f} W)"
        )

        worst_text = f"{rep.worst_case_amps:.2f} A ({rep.worst_case_watts:.1f} W)"
        if rep.was_capped:
            worst_text += f"  [uncapped: {rep.worst_case_amps_uncapped:.2f} A]"
        self.worst_label.setText(worst_text)

        self.typical_label.setText(
            f"{rep.typical_amps:.2f} A ({rep.typical_watts:.1f} W) "
            f"({rep.typical_duty_factor * 100.0:.1f}% avg load)"
        )
        self.rec_psu_label.setText(
            f"{rep.recommended_psu_amps:.2f} A ({rep.recommended_psu_watts:.1f} W)"
        )
        self.cap_label.setText(f"{rep.auto_cap_brightness} / 255")

        if rep.was_capped:
            self.eff_brightness_label.setText(
                f"{rep.effective_brightness} / 255 (auto-capped from {rep.user_brightness})"
            )
        else:
            self.eff_brightness_label.setText(f"{rep.effective_brightness} / 255")

        self.auto_cap_check.setEnabled(rep.auto_cap_brightness < rep.user_brightness)

        if rep.effective_brightness == 0:
            self.warning_label.setText(
                "Error: PSU capacity is too low for even brightness 1 with a 20% margin. "
                "Increase PSU current or reduce LED count."
            )
            self.warning_label.setStyleSheet("color: #b00020; font-weight: bold;")
            self.accept_btn.setEnabled(False)
        elif rep.exceeds_psu_effective:
            self.warning_label.setText(
                f"Warning: Recommended PSU ({rep.recommended_psu_amps:.2f} A) exceeds "
                f"configured PSU ({rep.psu_amps:.2f} A)."
            )
            self.warning_label.setStyleSheet("color: #b26a00; font-weight: bold;")
            self.accept_btn.setEnabled(True)
        elif rep.was_capped:
            self.warning_label.setText(
                f"Brightness auto-capped from {rep.user_brightness} to {rep.effective_brightness} "
                f"to keep worst-case + 20% margin within {rep.psu_amps:.2f} A."
            )
            self.warning_label.setStyleSheet("color: #1565c0;")
            self.accept_btn.setEnabled(True)
        else:
            self.warning_label.setText("Power budget is within configured PSU rating.")
            self.warning_label.setStyleSheet("color: #2e7d32;")
            self.accept_btn.setEnabled(True)

    def _on_accept(self) -> None:
        if self._config is None or self._report is None:
            return
        self.accept_requested.emit(self._config, self._report.effective_brightness)
