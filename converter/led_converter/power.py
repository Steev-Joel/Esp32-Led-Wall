from dataclasses import dataclass
import math
from typing import Optional

from .config import LedConfig


@dataclass
class PowerReport:
    led_count: int
    user_brightness: int
    effective_brightness: int
    auto_cap_brightness: int
    was_capped: bool
    psu_volts: float
    psu_amps: float
    ma_per_pixel: float
    worst_case_amps_uncapped: float
    worst_case_amps: float
    worst_case_watts: float
    typical_duty_factor: float
    typical_amps: float
    typical_watts: float
    recommended_psu_amps: float
    recommended_psu_watts: float
    recommended_psu_amps_uncapped: float
    exceeds_psu_uncapped: bool
    exceeds_psu_effective: bool


def worst_case_amps(led_count: int, ma_per_pixel: float, brightness: int) -> float:
    return float(led_count) * (float(ma_per_pixel) / 1000.0) * (float(brightness) / 255.0)


def recommended_psu_amps(worst_amps: float, margin: float = 0.20) -> float:
    return float(worst_amps) * (1.0 + margin)


def safe_brightness_cap(
    led_count: int,
    ma_per_pixel: float,
    psu_amps: float,
    margin: float = 0.20,
) -> int:
    full_white_amps = float(led_count) * (float(ma_per_pixel) / 1000.0)
    if full_white_amps <= 0.0:
        return 255
    safe_amps = max(0.0, float(psu_amps)) / (1.0 + margin)
    cap = int(math.floor(255.0 * safe_amps / full_white_amps))
    return max(0, min(255, cap))


def calculate_power_report(
    config: LedConfig,
    sampled_duty_factor: Optional[float] = None,
    apply_auto_cap: bool = True,
    margin: float = 0.20,
) -> PowerReport:
    led_count = config.led_count
    user_b = max(0, min(255, int(config.brightness)))
    cap_b = safe_brightness_cap(led_count, config.ma_per_pixel, config.psu_amps, margin=margin)

    worst_uncapped = worst_case_amps(led_count, config.ma_per_pixel, user_b)
    rec_uncapped = recommended_psu_amps(worst_uncapped, margin=margin)
    exceeds_uncapped = rec_uncapped > float(config.psu_amps)

    if apply_auto_cap and cap_b < user_b:
        eff_b = cap_b
        was_capped = True
    else:
        eff_b = user_b
        was_capped = False

    worst_eff = worst_case_amps(led_count, config.ma_per_pixel, eff_b)
    rec_eff = recommended_psu_amps(worst_eff, margin=margin)
    exceeds_eff = rec_eff > float(config.psu_amps)

    duty = 0.35 if sampled_duty_factor is None else max(0.0, min(1.0, float(sampled_duty_factor)))
    typical_a = worst_eff * duty

    volts = float(config.psu_volts)
    return PowerReport(
        led_count=led_count,
        user_brightness=user_b,
        effective_brightness=eff_b,
        auto_cap_brightness=cap_b,
        was_capped=was_capped,
        psu_volts=volts,
        psu_amps=float(config.psu_amps),
        ma_per_pixel=float(config.ma_per_pixel),
        worst_case_amps_uncapped=worst_uncapped,
        worst_case_amps=worst_eff,
        worst_case_watts=worst_eff * volts,
        typical_duty_factor=duty,
        typical_amps=typical_a,
        typical_watts=typical_a * volts,
        recommended_psu_amps=rec_eff,
        recommended_psu_watts=rec_eff * volts,
        recommended_psu_amps_uncapped=rec_uncapped,
        exceeds_psu_uncapped=exceeds_uncapped,
        exceeds_psu_effective=exceeds_eff,
    )
