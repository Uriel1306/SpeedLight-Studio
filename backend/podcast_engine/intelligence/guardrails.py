"""Deterministic guardrails between the LLM and the timeline (ARCHITECTURE §9 M5; PRD Shorts Hunter).

The LLM only proposes. Every number that reaches a render is decided here, with no randomness and no model:
 * sentence-boundary snapping (a Short starts at a sentence start and ends at a sentence end; a word is never split),
 * duration fitting to [min_duration_sec, max_duration_sec] by trimming or extending whole sentences,
 * Sponsor Shield: a Short never overlaps a protected sponsor block,
 * count bounds [min_count, max_count], best virality first, no overlaps, then chronological `Short_NN` ids.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Callable

from ..core import timebase as tb
from ..models.transcript import Transcript


@dataclass
class Candidate:
    w_start: int                 # 0-based word indices into transcript.words (inclusive)
    w_end: int
    virality: int = 0
    title_he: str = ""
    meta: dict = field(default_factory=dict)      # opaque to the guardrails (hook / why_he), carried to the Short it became


@dataclass
class Short:
    id: str
    w_start: int
    w_end: int
    virality: int
    title_he: str
    fit: str                     # in_range | trimmed | extended
    duration: Fraction
    meta: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"id": self.id, "w_start": self.w_start, "w_end": self.w_end, "virality": self.virality,
                "title_he": self.title_he, "fit": self.fit, "duration_sec": f"{self.duration.numerator}/{self.duration.denominator}"}


@dataclass
class Result:
    shorts: list[Short] = field(default_factory=list)
    dropped: list[dict] = field(default_factory=list)       # {w_start, w_end, reason}
    warnings: list[str] = field(default_factory=list)


def _sentence_bounds(tr: Transcript) -> list[tuple[int, int]]:
    """0-based inclusive word-index ranges of every sentence (word ids are 1-based)."""
    n = len(tr.words)
    if tr.sentences:
        return [(max(0, s.w0 - 1), min(n - 1, s.w1 - 1)) for s in tr.sentences]
    return [(0, n - 1)] if n else []


def _t0(tr: Transcript, i: int) -> Fraction:
    return tb.float_to_fraction(tr.words[i].start)


def _t1(tr: Transcript, i: int) -> Fraction:
    return tb.float_to_fraction(tr.words[i].end)


def fit(tr: Transcript, candidates: list[Candidate], *, min_count: int, max_count: int, min_sec: float, max_sec: float,
        sponsor_blocks: list[tuple[int, int]] = (), floor: int = 0,
        clean: Callable[[int, int], list[tuple[int, int]]] | None = None) -> Result:
    """`clean(w0, w1)` -> the word ranges that actually play inside [w0, w1] (fillers / long pauses removed). Durations are
    fitted on THAT, because the rendered Short is shorter than its first-word..last-word span."""
    res = Result()
    if min_count <= 0 and max_count <= 0 or not tr.words:
        return res
    sents = _sentence_bounds(tr)
    starts = [a for a, _ in sents]
    lo_t, hi_t = Fraction(str(min_sec)), Fraction(str(max_sec))
    shield = sorted((a, b) for a, b in sponsor_blocks)

    def sent_index(w: int) -> int:
        k = 0
        for i, (a, b) in enumerate(sents):
            if a <= w <= b:
                return i
            if a <= w:
                k = i
        return k

    def hits_shield(a: int, b: int) -> bool:
        return any(not (b < x or a > y) for x, y in shield)

    def dur(si: int, ei: int) -> Fraction:
        a, b = sents[si][0], sents[ei][1]
        if clean is None:
            return _t1(tr, b) - _t0(tr, a)
        return sum((_t1(tr, y) - _t0(tr, x) for x, y in clean(a, b)), Fraction(0))

    fitted: list[tuple[Candidate, int, int, str]] = []
    for c in candidates:
        a, b = max(0, min(c.w_start, c.w_end)), min(len(tr.words) - 1, max(c.w_start, c.w_end))
        si, ei = sent_index(a), sent_index(b)
        orig = (si, ei)
        if hits_shield(sents[si][0], sents[ei][1]):
            res.dropped.append({"w_start": c.w_start, "w_end": c.w_end, "reason": "sponsor_shield", "title_he": c.title_he, "virality": c.virality})
            continue
        while dur(si, ei) > hi_t and si < ei:                      # too long: drop whole sentences from the start; the ending (the punchline) only when nothing else fits
            if dur(si + 1, ei) >= lo_t:
                si += 1
            elif dur(si, ei - 1) >= lo_t:
                ei -= 1
            else:
                break                                              # no whole-sentence trim lands in range
        if dur(si, ei) > hi_t:
            res.dropped.append({"w_start": c.w_start, "w_end": c.w_end, "reason": "cannot_fit_max_duration", "title_he": c.title_he, "virality": c.virality})
            continue
        while dur(si, ei) < lo_t:                                  # too short: extend by whole sentences (after first)
            grew = False
            if ei + 1 < len(sents) and not hits_shield(sents[ei + 1][0], sents[ei + 1][1]) and dur(si, ei + 1) <= hi_t:
                ei += 1
                grew = True
            elif si > 0 and not hits_shield(sents[si - 1][0], sents[si - 1][1]) and dur(si - 1, ei) <= hi_t:
                si -= 1
                grew = True
            if not grew:
                break
        if dur(si, ei) < lo_t:
            res.dropped.append({"w_start": c.w_start, "w_end": c.w_end, "reason": "too_short", "title_he": c.title_he, "virality": c.virality})
            continue
        kind = "in_range" if (si, ei) == orig else ("trimmed" if dur(si, ei) < dur(*orig) else "extended")
        fitted.append((c, si, ei, kind))

    accepted: list[tuple[Candidate, int, int, str]] = []
    for c, si, ei, kind in sorted(fitted, key=lambda t: (-t[0].virality, t[1])):
        a, b = sents[si][0], sents[ei][1]
        if c.virality < floor and len(accepted) >= min_count:          # below the quality floor: only to reach min_count
            res.dropped.append({"w_start": a, "w_end": b, "reason": "below_floor", "title_he": c.title_he, "virality": c.virality})
            continue
        if len(accepted) >= max_count:
            res.dropped.append({"w_start": a, "w_end": b, "reason": "over_max_count", "title_he": c.title_he, "virality": c.virality})
            continue
        if any(not (b < sents[x][0] or a > sents[y][1]) for _, x, y, _ in accepted):
            res.dropped.append({"w_start": a, "w_end": b, "reason": "overlap", "title_he": c.title_he, "virality": c.virality})
            continue
        accepted.append((c, si, ei, kind))
    accepted.sort(key=lambda t: t[1])
    for n, (c, si, ei, kind) in enumerate(accepted, 1):
        res.shorts.append(Short(f"Short_{n:02d}", sents[si][0], sents[ei][1], c.virality, c.title_he, kind, dur(si, ei), c.meta))
    if len(res.shorts) < min_count:
        res.warnings.append("W_SHORTS_UNDER_MIN")
    return res
