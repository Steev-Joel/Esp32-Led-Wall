import math
from pathlib import Path

import numpy as np

from .config import ColorOrder, DEFAULT_GPIO, LayoutMode, LedType
from .led_format import LedFileWriter, LedHeader
from .mapping import build_pixel_map, map_frame_to_physical


def generate_test_8x8(output_path: Path | str = Path("tests/test_8x8.led")) -> Path:
    """Emit spec-compliant 8x8, 10 fps, 30-frame test pattern with red pixel 0 on frame 0."""
    width = 8
    height = 8
    fps = 10
    frame_count = 30
    color_order = ColorOrder.GRB
    layout = LayoutMode.PROGRESSIVE

    pixel_map = build_pixel_map(width=width, height=height, layout=layout)
    header = LedHeader(
        width=width,
        height=height,
        fps=fps,
        frame_count=frame_count,
        color_order=color_order,
        led_type=LedType.WS2812B,
        gpio=DEFAULT_GPIO,
        loop=True,
        brightness=255,
        layout=layout,
    )

    out = Path(output_path)
    xs, ys = np.meshgrid(
        np.arange(width, dtype=np.float32),
        np.arange(height, dtype=np.float32),
    )

    with LedFileWriter(out, header) as writer:
        for t in range(frame_count):
            phase = t / float(frame_count)
            r = 127.5 + 127.5 * np.sin(2.0 * math.pi * (xs / width + phase))
            g = 127.5 + 127.5 * np.sin(2.0 * math.pi * (ys / height + phase + 1.0 / 3.0))
            b = 127.5 + 127.5 * np.sin(
                2.0 * math.pi * ((xs + ys) / (width + height) - phase + 2.0 / 3.0)
            )
            frame_rgb = np.stack([r, g, b], axis=-1).clip(0, 255).astype(np.uint8)
            phys = map_frame_to_physical(frame_rgb, pixel_map, color_order)

            if t == 0:
                # Physical LED index 0 on frame 0 must be red (255, 0, 0) in color_order.
                red_rgb = np.array([[255, 0, 0]], dtype=np.uint8)
                phys[0] = map_frame_to_physical(red_rgb, np.array([0]), color_order)[0]

            writer.write_frame(phys)

    return out
