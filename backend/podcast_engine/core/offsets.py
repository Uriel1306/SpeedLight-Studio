"""TimelineOffsetMap pure functions (ARCHITECTURE §6.5). The one source → master mapping.

All of SRT/TXT/NLE/Shorts derive from this. Source frames are integers on the verified CFR grid; times are Fractions.
"""
from __future__ import annotations

import bisect
from fractions import Fraction

from ..models.timeline import OffsetMap, Segment
from . import timebase as tb


def rate_of(m: OffsetMap) -> tb.Rate:
    return tb.Rate(m.fps.num, m.fps.den)


def source_segments(m: OffsetMap) -> list[Segment]:
    return [s for s in m.segments if s.kind == "source"]


def _starts(m: OffsetMap) -> list[int]:
    return [s.src_in for s in source_segments(m) if True]  # source segments are ordered by src_in (keeps are monotonic)


def src_frame_to_master(m: OffsetMap, source_id: str, f: int) -> int | None:
    """Master frame of source frame `f`, or None when that frame was cut."""
    segs = sorted((s for s in source_segments(m) if s.video == source_id), key=lambda s: s.src_in)      # master order may differ from source order
    i = bisect.bisect_right([s.src_in for s in segs], f) - 1
    hits = [s for s in segs[max(0, i - 2):i + 1] if f < s.src_out]     # a padded neighbour may overlap: the nearest earlier ones can still hold `f`
    if not hits:
        return None
    s = max(hits, key=lambda x: x.master_in)                          # a range that plays twice (cold-open teaser): the real place wins, not the copy
    return s.master_in + (f - s.src_in)


def src_time_to_master(m: OffsetMap, source_id: str, t: Fraction) -> Fraction | None:
    """Quantize `t` onto the frame grid (floor: a word starting inside frame k belongs to frame k), then map."""
    rate = rate_of(m)
    mf = src_frame_to_master(m, source_id, tb.time_to_frame(t, rate, "floor"))
    return None if mf is None else tb.frame_to_time(mf, rate)


def master_frame_to_sample(m: OffsetMap, f: int) -> int:
    return tb.frame_to_sample(f, rate_of(m), m.sample_rate)


def master_to_src_frame(m: OffsetMap, f: int) -> tuple[Segment, int] | None:
    for s in m.segments:
        if s.master_in <= f < s.master_in + s.length:
            return s, (s.src_in + f - s.master_in) if s.kind == "source" else (f - s.master_in)
    return None


def check_invariants(m: OffsetMap, total_src_frames: int | None = None, ordered: bool = False) -> list[str]:
    """Empty list = valid. Used by the optimizer before writing and by property tests."""
    errs: list[str] = []
    pos, prev_out = 0, -1
    for i, s in enumerate(m.segments):
        if s.master_in != pos:
            errs.append(f"seg{i}: master_in {s.master_in} != running sum {pos}")
        if s.length <= 0:
            errs.append(f"seg{i}: empty")
        if s.kind == "source":
            if s.src_in < 0 or (total_src_frames is not None and s.src_out > total_src_frames):
                errs.append(f"seg{i}: source range outside the media")
            if s.src_in < prev_out and not ordered:
                errs.append(f"seg{i}: source ranges overlap or go backwards")
            prev_out = s.src_out
        pos += s.length
    if pos != m.master_frames:
        errs.append(f"master_frames {m.master_frames} != sum {pos}")
    return errs
