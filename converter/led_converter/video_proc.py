from dataclasses import dataclass
import math
from pathlib import Path
import threading
from typing import Callable, Optional

import cv2
import numpy as np

from .config import LedConfig, MAX_VIDEO_SECONDS, ResizeMode
from .led_format import LedFileWriter, LedHeader
from .mapping import build_pixel_map, map_frame_to_physical


class ConversionCancelled(Exception):
    pass


@dataclass
class VideoInfo:
    path: Path
    width: int
    height: int
    fps: float
    frame_count: int
    duration_sec: float

    @property
    def is_within_limit(self) -> bool:
        return 0.0 < self.duration_sec < MAX_VIDEO_SECONDS


def inspect_video(path: Path | str) -> VideoInfo:
    video_path = Path(path)
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"Could not open video: {video_path}")

    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

        if frame_count <= 0 or fps <= 0.0:
            counted = 0
            last_ms = 0.0
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                if counted == 0 and (width <= 0 or height <= 0):
                    height, width = frame.shape[:2]
                counted += 1
                pos_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
                if pos_ms > last_ms:
                    last_ms = pos_ms
                if counted > 18000:
                    break
            frame_count = counted
            if fps <= 0.0:
                fps = (frame_count / (last_ms / 1000.0)) if last_ms > 0 else 10.0

        if frame_count <= 0 or width <= 0 or height <= 0:
            raise ValueError("Video contains no readable frames.")

        duration = frame_count / fps if fps > 0 else 0.0
        return VideoInfo(
            path=video_path,
            width=width,
            height=height,
            fps=fps,
            frame_count=frame_count,
            duration_sec=duration,
        )
    finally:
        cap.release()


def resize_frame(
    frame_rgb: np.ndarray,
    target_w: int,
    target_h: int,
    mode: ResizeMode,
) -> np.ndarray:
    src_h, src_w = frame_rgb.shape[:2]
    if src_w == target_w and src_h == target_h:
        return frame_rgb

    if mode == ResizeMode.STRETCH:
        interp = (
            cv2.INTER_AREA
            if (target_w < src_w or target_h < src_h)
            else cv2.INTER_LINEAR
        )
        return cv2.resize(frame_rgb, (target_w, target_h), interpolation=interp)

    scale_w = target_w / float(src_w)
    scale_h = target_h / float(src_h)

    if mode == ResizeMode.FIT:
        scale = min(scale_w, scale_h)
        new_w = max(1, min(target_w, int(round(src_w * scale))))
        new_h = max(1, min(target_h, int(round(src_h * scale))))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        resized = cv2.resize(frame_rgb, (new_w, new_h), interpolation=interp)
        canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
        y_off = (target_h - new_h) // 2
        x_off = (target_w - new_w) // 2
        canvas[y_off : y_off + new_h, x_off : x_off + new_w] = resized
        return canvas

    # ResizeMode.FILL
    scale = max(scale_w, scale_h)
    new_w = max(target_w, int(math.ceil(src_w * scale)))
    new_h = max(target_h, int(math.ceil(src_h * scale)))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(frame_rgb, (new_w, new_h), interpolation=interp)
    y_off = (new_h - target_h) // 2
    x_off = (new_w - target_w) // 2
    return np.ascontiguousarray(resized[y_off : y_off + target_h, x_off : x_off + target_w])


def build_color_lut(
    brightness: int,
    gamma_enabled: bool,
    gamma: float = 2.2,
) -> np.ndarray:
    x = np.arange(256, dtype=np.float32) / 255.0
    if gamma_enabled:
        x = np.power(x, gamma)
    b = max(0, min(255, int(brightness)))
    return np.clip(np.rint(x * float(b)), 0, 255).astype(np.uint8)


def sample_video_duty_factor(
    video_path: Path | str,
    config: LedConfig,
    max_samples: int = 24,
) -> float:
    """Estimate average normalized pixel load (0..1) from evenly spaced video frames."""
    info = inspect_video(video_path)
    lut = build_color_lut(255, config.gamma_enabled)
    step = max(1, info.frame_count // max_samples)

    cap = cv2.VideoCapture(str(info.path))
    if not cap.isOpened():
        return 0.35

    total_sum = 0.0
    sample_count = 0
    try:
        idx = 0
        while True:
            ok, bgr = cap.read()
            if not ok:
                break
            if idx % step == 0:
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                resized = resize_frame(rgb, config.width, config.height, config.resize_mode)
                corrected = lut[resized]
                total_sum += float(corrected.mean()) / 255.0
                sample_count += 1
                if sample_count >= max_samples:
                    break
            idx += 1
    finally:
        cap.release()

    return (total_sum / sample_count) if sample_count > 0 else 0.35


def convert_video(
    video_path: Path | str,
    output_path: Path | str,
    config: LedConfig,
    effective_brightness: Optional[int] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> LedHeader:
    info = inspect_video(video_path)
    if not info.is_within_limit:
        raise ValueError(
            f"Video duration {info.duration_sec:.2f}s exceeds the <{MAX_VIDEO_SECONDS:.0f}s limit."
        )

    out_path = Path(output_path)
    brightness = (
        config.brightness if effective_brightness is None else int(effective_brightness)
    )
    brightness = max(0, min(255, brightness))
    target_fps = config.clamped_fps

    total_out_frames = max(1, int(round(info.duration_sec * target_fps)))
    needed_src = [
        min(info.frame_count - 1, int(math.floor(i * info.fps / float(target_fps))))
        for i in range(total_out_frames)
    ]

    pixel_map = build_pixel_map(
        width=config.width,
        height=config.height,
        layout=config.layout,
        start_corner=config.start_corner,
        rotate=config.rotate,
        flip=config.flip,
    )
    lut = build_color_lut(brightness, config.gamma_enabled)

    header = LedHeader(
        width=config.width,
        height=config.height,
        fps=target_fps,
        frame_count=0,
        color_order=config.color_order,
        led_type=config.led_type,
        gpio=config.gpio,
        loop=config.loop,
        brightness=brightness,
        layout=config.layout,
    )

    cap = cv2.VideoCapture(str(info.path))
    if not cap.isOpened():
        raise ValueError(f"Could not open video: {info.path}")

    try:
        with LedFileWriter(out_path, header) as writer:
            src_idx = 0
            out_cursor = 0
            while out_cursor < total_out_frames:
                if cancel_event is not None and cancel_event.is_set():
                    raise ConversionCancelled("Conversion cancelled by user.")

                ok, bgr = cap.read()
                if not ok:
                    break

                if needed_src[out_cursor] == src_idx:
                    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                    resized = resize_frame(rgb, config.width, config.height, config.resize_mode)
                    corrected = lut[resized]
                    phys = map_frame_to_physical(corrected, pixel_map, config.color_order)

                    while out_cursor < total_out_frames and needed_src[out_cursor] == src_idx:
                        if cancel_event is not None and cancel_event.is_set():
                            raise ConversionCancelled("Conversion cancelled by user.")
                        writer.write_frame(phys)
                        out_cursor += 1
                        if progress_cb is not None:
                            progress_cb(out_cursor, total_out_frames)

                src_idx += 1

            if writer._frames_written == 0:
                raise ValueError("No frames were decoded from the input video.")
    except Exception:
        if out_path.exists():
            try:
                out_path.unlink()
            except OSError:
                pass
        raise
    finally:
        cap.release()

    return header
