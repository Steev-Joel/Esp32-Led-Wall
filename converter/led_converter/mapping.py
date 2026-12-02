from typing import Dict, Tuple

import numpy as np

from .config import ColorOrder, FlipMode, LayoutMode, StartCorner

_ENCODE_CHANNEL_PERM: Dict[ColorOrder, Tuple[int, int, int]] = {
    ColorOrder.GRB: (1, 0, 2),
    ColorOrder.RGB: (0, 1, 2),
    ColorOrder.BRG: (2, 0, 1),
}

_DECODE_CHANNEL_PERM: Dict[ColorOrder, Tuple[int, int, int]] = {
    ColorOrder.GRB: (1, 0, 2),
    ColorOrder.RGB: (0, 1, 2),
    ColorOrder.BRG: (1, 2, 0),
}


def build_pixel_map(
    width: int,
    height: int,
    layout: LayoutMode,
    start_corner: StartCorner = StartCorner.TOP_LEFT,
    rotate: int = 0,
    flip: FlipMode = FlipMode.NONE,
) -> np.ndarray:
    """Return 1D array perm where perm[phys_idx] is flat (y*width + x) display index."""
    grid = np.arange(width * height, dtype=np.int64).reshape(height, width)

    if flip in (FlipMode.HORIZONTAL, FlipMode.BOTH):
        grid = np.fliplr(grid)
    if flip in (FlipMode.VERTICAL, FlipMode.BOTH):
        grid = np.flipud(grid)

    rot_steps = (int(rotate) // 90) % 4
    if rot_steps:
        grid = np.rot90(grid, k=-rot_steps)

    rows, _cols = grid.shape
    from_bottom = start_corner in (StartCorner.BOTTOM_LEFT, StartCorner.BOTTOM_RIGHT)
    from_right = start_corner in (StartCorner.TOP_RIGHT, StartCorner.BOTTOM_RIGHT)
    row_order = range(rows - 1, -1, -1) if from_bottom else range(rows)

    strips = []
    for step, r in enumerate(row_order):
        reverse_row = from_right
        if layout == LayoutMode.SERPENTINE and (step % 2 == 1):
            reverse_row = not reverse_row
        row_vals = grid[r, ::-1] if reverse_row else grid[r, :]
        strips.append(row_vals)

    return np.concatenate(strips).astype(np.int64, copy=False)


def apply_color_order(pixels_rgb: np.ndarray, color_order: ColorOrder) -> np.ndarray:
    if color_order == ColorOrder.RGB:
        return np.ascontiguousarray(pixels_rgb)
    idx = _ENCODE_CHANNEL_PERM[color_order]
    return np.ascontiguousarray(pixels_rgb[:, idx])


def decode_color_order(pixels_raw: np.ndarray, color_order: ColorOrder) -> np.ndarray:
    if color_order == ColorOrder.RGB:
        return np.ascontiguousarray(pixels_raw)
    idx = _DECODE_CHANNEL_PERM[color_order]
    return np.ascontiguousarray(pixels_raw[:, idx])


def map_frame_to_physical(
    rgb_frame: np.ndarray,
    pixel_map: np.ndarray,
    color_order: ColorOrder,
) -> np.ndarray:
    phys_rgb = rgb_frame.reshape(-1, 3)[pixel_map]
    return apply_color_order(phys_rgb, color_order)


def unmap_physical_to_rgb(
    phys_raw: np.ndarray,
    width: int,
    height: int,
    pixel_map: np.ndarray,
    color_order: ColorOrder,
) -> np.ndarray:
    phys_rgb = decode_color_order(phys_raw, color_order)
    flat = np.empty_like(phys_rgb)
    flat[pixel_map] = phys_rgb
    return flat.reshape(height, width, 3)
