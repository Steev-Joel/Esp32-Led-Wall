import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from led_converter.config import (
    ColorOrder,
    FlipMode,
    LayoutMode,
    LedConfig,
    LedType,
    ResizeMode,
    StartCorner,
    clamp_fps,
    compute_max_fps,
    validate_gpio,
)
from led_converter.led_format import HEADER_SIZE, LedFileReader, LedFileWriter, LedHeader
from led_converter.mapping import (
    build_pixel_map,
    map_frame_to_physical,
    unmap_physical_to_rgb,
)
from led_converter.power import calculate_power_report
from led_converter.test_gen import generate_test_8x8
from led_converter.video_proc import (
    ConversionCancelled,
    convert_video,
    inspect_video,
    resize_frame,
)


def _write_dummy_video(path: Path, width: int, height: int, fps: float, frames: int) -> None:
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError("Failed to create dummy video")
    try:
        for i in range(frames):
            img = np.zeros((height, width, 3), dtype=np.uint8)
            img[:, :, 2] = (i * 20) % 256  # Red in BGR
            img[:, :, 1] = 100
            writer.write(img)
    finally:
        writer.release()


class ConverterTests(unittest.TestCase):
    def test_header_binary_layout(self) -> None:
        hdr = LedHeader(
            width=32,
            height=16,
            fps=25,
            frame_count=120,
            color_order=ColorOrder.BRG,
            led_type=LedType.WS2811,
            gpio=18,
            loop=True,
            brightness=200,
            layout=LayoutMode.SERPENTINE,
        )
        raw = hdr.pack()
        self.assertEqual(len(raw), 32)
        self.assertEqual(raw[0:4], b"LEDV")
        self.assertEqual(raw[4], 1)
        self.assertEqual(struct.unpack_from("<H", raw, 5)[0], 32)
        self.assertEqual(struct.unpack_from("<H", raw, 7)[0], 16)
        self.assertEqual(raw[9], 25)
        self.assertEqual(struct.unpack_from("<I", raw, 10)[0], 120)
        self.assertEqual(raw[14], 2)
        self.assertEqual(raw[15], 1)
        self.assertEqual(raw[16], 18)
        self.assertEqual(raw[17], 1)
        self.assertEqual(raw[18], 200)
        self.assertEqual(raw[19], 1)
        self.assertEqual(raw[20:32], b"\x00" * 12)
        self.assertEqual(LedHeader.unpack(raw), hdr)

    def test_gpio_validation(self) -> None:
        ok, err, warn = validate_gpio(18)
        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertIsNone(warn)

        for bad in [-1, 40, 6, 7, 11, 34, 39]:
            ok, err, _ = validate_gpio(bad)
            self.assertFalse(ok, f"GPIO {bad} should be invalid")
            self.assertTrue(err)

        ok, _, warn = validate_gpio(14)
        self.assertTrue(ok)
        self.assertIsNotNone(warn)

    def test_max_fps_clamp(self) -> None:
        # 16x16 = 256 LEDs -> 1 / (256*30e-6 + 300e-6) = 1 / 0.00798 = 125.31 Hz
        max_fps = compute_max_fps(16, 16)
        self.assertAlmostEqual(max_fps, 1.0 / (256 * 30e-6 + 300e-6), places=6)
        self.assertEqual(clamp_fps(200, 16, 16), 125)
        self.assertEqual(clamp_fps(30, 16, 16), 30)

    def test_mapping_roundtrip_all_variants(self) -> None:
        w, h = 5, 3
        rng = np.random.default_rng(42)
        frame = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
        for layout in LayoutMode:
            for corner in StartCorner:
                for rot in (0, 90, 180, 270):
                    for flip in FlipMode:
                        for order in ColorOrder:
                            perm = build_pixel_map(w, h, layout, corner, rot, flip)
                            self.assertEqual(len(perm), w * h)
                            self.assertEqual(set(perm.tolist()), set(range(w * h)))
                            phys = map_frame_to_physical(frame, perm, order)
                            restored = unmap_physical_to_rgb(phys, w, h, perm, order)
                            np.testing.assert_array_equal(restored, frame)

    def test_power_calculations_and_auto_cap(self) -> None:
        cfg = LedConfig(width=16, height=16, brightness=255, psu_volts=5.0, psu_amps=10.0, ma_per_pixel=60.0)
        # Full white 256*0.06 = 15.36 A; with 20% margin = 18.432 A (> 10 A)
        # Safe amps = 10 / 1.2 = 8.3333 A -> cap = floor(255 * 8.3333 / 15.36) = 138
        rep = calculate_power_report(cfg, sampled_duty_factor=0.5, apply_auto_cap=True)
        self.assertEqual(rep.auto_cap_brightness, 138)
        self.assertTrue(rep.was_capped)
        self.assertEqual(rep.effective_brightness, 138)
        self.assertLessEqual(rep.recommended_psu_amps, 10.0)
        self.assertAlmostEqual(rep.recommended_psu_amps, rep.worst_case_amps * 1.20, places=6)
        self.assertAlmostEqual(rep.typical_amps, rep.worst_case_amps * 0.5, places=6)

    def test_resize_modes(self) -> None:
        src = np.full((20, 40, 3), 200, dtype=np.uint8)
        fit = resize_frame(src, 10, 10, ResizeMode.FIT)
        self.assertEqual(fit.shape, (10, 10, 3))
        self.assertEqual(fit[0, 0].sum(), 0)  # letterbox bar
        self.assertGreater(fit[5, 5].sum(), 0)

        fill = resize_frame(src, 10, 10, ResizeMode.FILL)
        self.assertEqual(fill.shape, (10, 10, 3))
        self.assertGreater(fill[0, 0].sum(), 0)

        stretch = resize_frame(src, 10, 10, ResizeMode.STRETCH)
        self.assertEqual(stretch.shape, (10, 10, 3))

    def test_video_duration_limit_and_conversion_and_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            short_vid = tmp_dir / "short.avi"
            long_vid = tmp_dir / "long.avi"
            out_led = tmp_dir / "video.led"

            _write_dummy_video(short_vid, 32, 24, fps=10.0, frames=20)  # 2.0 s
            _write_dummy_video(long_vid, 16, 16, fps=1.0, frames=60)    # 60.0 s (not < 60s)

            short_info = inspect_video(short_vid)
            self.assertTrue(short_info.is_within_limit)

            long_info = inspect_video(long_vid)
            self.assertFalse(long_info.is_within_limit)

            cfg = LedConfig(width=8, height=6, target_fps=10, brightness=128, gamma_enabled=False)
            hdr = convert_video(short_vid, out_led, cfg)
            self.assertEqual(hdr.frame_count, 20)
            self.assertEqual(out_led.stat().st_size, HEADER_SIZE + 20 * 8 * 6 * 3)

            with LedFileReader(out_led) as reader:
                self.assertEqual(reader.header.width, 8)
                self.assertEqual(reader.header.height, 6)
                self.assertEqual(reader.header.fps, 10)
                self.assertEqual(reader.header.brightness, 128)
                f0 = reader.read_frame_raw(0)
                self.assertEqual(f0.shape, (48, 3))

            cancel_ev = threading.Event()
            cancel_ev.set()
            cancel_led = tmp_dir / "cancelled.led"
            with self.assertRaises(ConversionCancelled):
                convert_video(short_vid, cancel_led, cfg, cancel_event=cancel_ev)
            self.assertFalse(cancel_led.exists())

    def test_generate_test_8x8(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "test_8x8.led"
            generate_test_8x8(out)
            self.assertEqual(out.stat().st_size, HEADER_SIZE + 30 * 8 * 8 * 3)
            with LedFileReader(out) as reader:
                h = reader.header
                self.assertEqual((h.width, h.height, h.fps, h.frame_count), (8, 8, 10, 30))
                f0_raw = reader.read_frame_raw(0)
                # GRB byte order -> red is (0, 255, 0)
                self.assertEqual(tuple(f0_raw[0].tolist()), (0, 255, 0))
                perm = build_pixel_map(h.width, h.height, h.layout)
                f0_rgb = unmap_physical_to_rgb(f0_raw, h.width, h.height, perm, h.color_order)
                self.assertEqual(tuple(f0_rgb[0, 0].tolist()), (255, 0, 0))

    def test_gui_smoke(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        from led_converter.gui import MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_dir = Path(tmp)
                vid = tmp_dir / "clip.avi"
                _write_dummy_video(vid, 16, 16, fps=10.0, frames=10)

                # 1. Inputs + GPIO validation
                win.inputs_page.gpio_spin.setValue(6)
                self.assertFalse(win.inputs_page.next_btn.isEnabled())
                win.inputs_page.gpio_spin.setValue(18)
                win.inputs_page.width_spin.setValue(8)
                win.inputs_page.height_spin.setValue(8)
                win.inputs_page.fps_spin.setValue(10)
                win.inputs_page.load_video(vid)
                self.assertTrue(win.inputs_page.next_btn.isEnabled())

                # 2. Power calculation -> Accept
                cfg = win.inputs_page.build_config()
                info = inspect_video(vid)
                win._on_inputs_proceed(cfg, info)
                self.assertEqual(win.stack.currentIndex(), 1)

                # 3. Convert -> Preview (read back from .led file)
                win.power_page._on_accept()
                self.assertEqual(win.stack.currentIndex(), 2)
                while win.convert_page._worker is not None and win.convert_page._worker.isRunning():
                    app.processEvents()
                app.processEvents()
                self.assertEqual(win.stack.currentIndex(), 3)
                self.assertIn("1,952 B", win.preview_page.size_label.text())
                self.assertIn("Frame 1 / 10", win.preview_page.frame_label.text())
                win.preview_page.seek_slider.setValue(4)
                self.assertIn("Frame 5 / 10", win.preview_page.frame_label.text())
                win.preview_page.matrix_widget.repaint()

                # 4. Export as video.led and as /videos playlist
                win.preview_page._on_export()
                self.assertEqual(win.stack.currentIndex(), 4)
                export_dir = tmp_dir / "sd_card"
                win.export_page.folder_edit.setText(str(export_dir))
                win.export_page._do_export()
                self.assertTrue((export_dir / "video.led").is_file())

                win.export_page.playlist_check.setChecked(True)
                win.export_page.filename_edit.setText("01_clip.led")
                win.export_page._do_export()
                self.assertTrue((export_dir / "videos" / "01_clip.led").is_file())
        finally:
            win.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
