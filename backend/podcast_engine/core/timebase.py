"""Exact time arithmetic on a verified-CFR frame grid (ARCHITECTURE §1 rule 9, §6.5).

Everything is integer frames + `Fraction` seconds. Samples are always derived from the ABSOLUTE frame
index (`round(k * sr * den / num)`), never accumulated, so A/V drift stays <= 0.5 sample over any length.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, floor
from typing import Literal

SAMPLE_RATE = 48000
Rounding = Literal["round", "floor", "ceil"]


@dataclass(frozen=True)
class Rate:
    num: int
    den: int = 1

    def __post_init__(self) -> None:
        if self.num <= 0 or self.den <= 0:
            raise ValueError(f"invalid frame rate {self.num}/{self.den}")

    @property
    def fps(self) -> Fraction:
        return Fraction(self.num, self.den)

    @classmethod
    def parse(cls, text: str | Fraction | float) -> "Rate":
        """'50/1', '30000/1001', Fraction, or a float close to a known broadcast rate."""
        if isinstance(text, str):
            if "/" in text:
                n, d = text.split("/", 1)
                return cls(int(n), int(d))
            text = float(text)
        if isinstance(text, Fraction):
            return cls(text.numerator, text.denominator)
        known = {23.976: (24000, 1001), 29.97: (30000, 1001), 59.94: (60000, 1001), 119.88: (120000, 1001)}
        for approx, (n, d) in known.items():
            if abs(text - approx) < 0.01:
                return cls(n, d)
        return cls(round(text), 1) if abs(text - round(text)) < 1e-6 else cls.parse(Fraction(text).limit_denominator(1001))

    def __str__(self) -> str:
        return f"{self.num}/{self.den}"


def _round_half_up(x: Fraction) -> int:
    return floor(x + Fraction(1, 2))


def _to_int(x: Fraction, mode: Rounding) -> int:
    return floor(x) if mode == "floor" else ceil(x) if mode == "ceil" else _round_half_up(x)


def frame_to_time(frame: int, rate: Rate) -> Fraction:
    return Fraction(frame * rate.den, rate.num)


def time_to_frame(t: Fraction | int, rate: Rate, mode: Rounding = "round") -> int:
    return _to_int(Fraction(t) * rate.num / rate.den, mode)


def quantize(t: Fraction | int, rate: Rate, mode: Rounding = "round") -> Fraction:
    """Snap a time onto the frame grid."""
    return frame_to_time(time_to_frame(t, rate, mode), rate)


def frame_to_sample(frame: int, rate: Rate, sample_rate: int = SAMPLE_RATE) -> int:
    """round(k * sr * den / num), exact (half up) via integer arithmetic."""
    return (2 * frame * sample_rate * rate.den + rate.num) // (2 * rate.num)


def sample_to_frame(sample: int, rate: Rate, sample_rate: int = SAMPLE_RATE, mode: Rounding = "floor") -> int:
    return _to_int(Fraction(sample * rate.num, sample_rate * rate.den), mode)


def time_to_sample(t: Fraction | int, sample_rate: int = SAMPLE_RATE) -> int:
    return _round_half_up(Fraction(t) * sample_rate)


def sample_to_time(sample: int, sample_rate: int = SAMPLE_RATE) -> Fraction:
    return Fraction(sample, sample_rate)


def float_to_fraction(seconds: float, max_den: int = 1_000_000) -> Fraction:
    """Boundary for ASR floats entering the timeline."""
    return Fraction(seconds).limit_denominator(max_den)


def fraction_to_str(f: Fraction) -> str:
    return f"{f.numerator}/{f.denominator}"


def fraction_from_str(s: str) -> Fraction:
    n, _, d = s.partition("/")
    return Fraction(int(n), int(d or 1))
