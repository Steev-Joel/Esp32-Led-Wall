from dataclasses import dataclass
from pathlib import Path
import struct
from typing import BinaryIO, Optional

import numpy as np

from .config import ColorOrder, LayoutMode, LedType

MAGIC = b"LEDV"
VERSION = 1
HEADER_SIZE = 32
_HEADER_STRUCT = struct.Struct("<4sBHHBIBBBBBB12s")


@dataclass
class LedHeader:
    width: int
    height: int
    fps: int
    frame_count: int
    color_order: ColorOrder
    led_type: LedType
    gpio: int
    loop: bool
    brightness: int
    layout: LayoutMode
    version: int = VERSION

    @property
    def frame_bytes(self) -> int:
        return int(self.width) * int(self.height) * 3

    def pack(self) -> bytes:
        return _HEADER_STRUCT.pack(
            MAGIC,
            int(self.version),
            int(self.width),
            int(self.height),
            int(self.fps),
            int(self.frame_count),
            int(self.color_order),
            int(self.led_type),
            int(self.gpio),
            1 if self.loop else 0,
            int(self.brightness),
            int(self.layout),
            b"\x00" * 12,
        )

    @classmethod
    def unpack(cls, data: bytes) -> "LedHeader":
        if len(data) != HEADER_SIZE:
            raise ValueError(f"Expected {HEADER_SIZE}-byte header, got {len(data)}")
        (
            magic,
            version,
            width,
            height,
            fps,
            frame_count,
            color_order,
            led_type,
            gpio,
            loop,
            brightness,
            layout,
            _pad,
        ) = _HEADER_STRUCT.unpack(data)
        if magic != MAGIC:
            raise ValueError(f"Invalid magic {magic!r}, expected {MAGIC!r}")
        if version != VERSION:
            raise ValueError(f"Unsupported version {version}, expected {VERSION}")
        return cls(
            width=width,
            height=height,
            fps=fps,
            frame_count=frame_count,
            color_order=ColorOrder(color_order),
            led_type=LedType(led_type),
            gpio=gpio,
            loop=bool(loop),
            brightness=brightness,
            layout=LayoutMode(layout),
            version=version,
        )


class LedFileWriter:
    """Streams encoded physical LED frames to disk and finalizes the header."""

    def __init__(self, path: Path | str, header: LedHeader) -> None:
        self.path = Path(path)
        self.header = header
        self._fp: Optional[BinaryIO] = None
        self._frames_written = 0

    def __enter__(self) -> "LedFileWriter":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fp = self.path.open("wb")
        self._fp.write(b"\x00" * HEADER_SIZE)
        return self

    def write_frame(self, phys_bytes: np.ndarray | bytes) -> None:
        if self._fp is None:
            raise RuntimeError("Writer is not open")
        raw = phys_bytes.tobytes() if isinstance(phys_bytes, np.ndarray) else phys_bytes
        if len(raw) != self.header.frame_bytes:
            raise ValueError(
                f"Frame byte size {len(raw)} does not match expected {self.header.frame_bytes}"
            )
        self._fp.write(raw)
        self._frames_written += 1

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._fp is None:
            return
        try:
            if exc_type is None:
                self.header.frame_count = self._frames_written
                self._fp.seek(0)
                self._fp.write(self.header.pack())
        finally:
            self._fp.close()
            self._fp = None


class LedFileReader:
    """Random-access reader for .led files."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.file_size = self.path.stat().st_size
        self._fp: BinaryIO = self.path.open("rb")
        try:
            self.header = LedHeader.unpack(self._fp.read(HEADER_SIZE))
        except Exception:
            self._fp.close()
            raise

    def read_frame_raw(self, index: int) -> np.ndarray:
        if index < 0 or index >= self.header.frame_count:
            raise IndexError(f"Frame index {index} out of range 0..{self.header.frame_count - 1}")
        frame_bytes = self.header.frame_bytes
        self._fp.seek(HEADER_SIZE + index * frame_bytes)
        data = self._fp.read(frame_bytes)
        if len(data) != frame_bytes:
            raise EOFError(f"Unexpected EOF reading frame {index}")
        return np.frombuffer(data, dtype=np.uint8).reshape(
            self.header.width * self.header.height, 3
        )

    def close(self) -> None:
        if self._fp and not self._fp.closed:
            self._fp.close()

    def __enter__(self) -> "LedFileReader":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
