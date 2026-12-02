from dataclasses import dataclass
from enum import IntEnum, Enum
import math
from typing import Optional, Tuple


class LedType(IntEnum):
    WS2812B = 0
    WS2811 = 1


class ColorOrder(IntEnum):
    GRB = 0
    RGB = 1
    BRG = 2


class LayoutMode(IntEnum):
    PROGRESSIVE = 0
    SERPENTINE = 1


class StartCorner(str, Enum):
    TOP_LEFT = "top_left"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_RIGHT = "bottom_right"


class FlipMode(str, Enum):
    NONE = "none"
    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"
    BOTH = "both"


class ResizeMode(str, Enum):
    FIT = "fit"
    FILL = "fill"
    STRETCH = "stretch"


FORBIDDEN_GPIO_FLASH = set(range(6, 12))
FORBIDDEN_GPIO_INPUT_ONLY = set(range(34, 40))
SD_MMC_1BIT_PINS = {2, 14, 15}
SD_MMC_4BIT_EXTRA_PINS = {4, 12, 13}
DEFAULT_GPIO = 18
MAX_VIDEO_SECONDS = 60.0


def validate_gpio(gpio: int) -> Tuple[bool, str, Optional[str]]:
    """Return (is_valid, error_message, warning_message)."""
    if not isinstance(gpio, int) or gpio < 0 or gpio > 39:
        return False, "GPIO must be between 0 and 39.", None
    if gpio in FORBIDDEN_GPIO_FLASH:
        return False, f"GPIO {gpio} is reserved for ESP32 flash (6-11).", None
    if gpio in FORBIDDEN_GPIO_INPUT_ONLY:
        return False, f"GPIO {gpio} is input-only on ESP32 (34-39).", None
    if gpio in SD_MMC_1BIT_PINS:
        return (
            True,
            "",
            f"GPIO {gpio} conflicts with SD_MMC 1-bit pins (2, 14, 15).",
        )
    if gpio in SD_MMC_4BIT_EXTRA_PINS:
        return (
            True,
            "",
            f"GPIO {gpio} conflicts with SD_MMC 4-bit pins (4, 12, 13).",
        )
    return True, "", None


def compute_max_fps(width: int, height: int) -> float:
    leds = max(1, int(width) * int(height))
    return 1.0 / (leds * 30e-6 + 300e-6)


def clamp_fps(target_fps: int, width: int, height: int) -> int:
    max_fps_int = min(255, int(math.floor(compute_max_fps(width, height))))
    if max_fps_int < 1:
        return 1
    return max(1, min(int(target_fps), max_fps_int))


@dataclass
class LedConfig:
    led_type: LedType = LedType.WS2812B
    width: int = 16
    height: int = 16
    layout: LayoutMode = LayoutMode.SERPENTINE
    start_corner: StartCorner = StartCorner.TOP_LEFT
    rotate: int = 0
    flip: FlipMode = FlipMode.NONE
    color_order: ColorOrder = ColorOrder.GRB
    gpio: int = DEFAULT_GPIO
    target_fps: int = 30
    resize_mode: ResizeMode = ResizeMode.FIT
    brightness: int = 255
    gamma_enabled: bool = True
    loop: bool = True
    psu_volts: float = 5.0
    psu_amps: float = 10.0
    ma_per_pixel: float = 60.0

    @property
    def led_count(self) -> int:
        return int(self.width) * int(self.height)

    @property
    def clamped_fps(self) -> int:
        return clamp_fps(self.target_fps, self.width, self.height)
