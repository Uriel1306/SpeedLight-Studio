"""Sliding-window Map-Reduce helpers (UPGRADE-2): pure, deterministic, zero LLM cost.

Windows are `K` minutes long and advance by `K/2` (50% overlap), snapped to sentence boundaries. An episode of at most
`K` minutes is ONE window (no extra call, no merge). Overlap zones are resolved by CENTER-WEIGHTED OWNERSHIP: a
sentence takes its cut decision from the window whose temporal centre is closest to it (most context on both sides).
"""
from __future__ import annotations

from dataclasses import dataclass

from ..models.transcript import Transcript


@dataclass(frozen=True)
class Window:
    index: int
    s0: int                 # first sentence index (inclusive)
    s1: int                 # last sentence index (inclusive)
    t0: float
    t1: float

    @property
    def center(self) -> float:
        return (self.t0 + self.t1) / 2


def make_windows(tr: Transcript, k_min: float) -> list[Window]:
    S = tr.sentences
    if not S:
        return []
    last = len(S) - 1
    K = float(k_min) * 60.0
    if S[last].end - S[0].start <= K:
        return [Window(0, 0, last, S[0].start, S[last].end)]
    stride = K / 2
    out: list[Window] = []
    i = 0
    while True:
        a, b = i * stride, i * stride + K
        s0 = 0 if i == 0 else next((j for j, s in enumerate(S) if s.start >= a), last)
        s1 = last if b >= S[last].end else max(s0, max((j for j, s in enumerate(S) if s.end <= b), default=s0))
        w = Window(len(out), s0, s1, S[s0].start, S[s1].end)
        if out and (w.s0, w.s1) == (out[-1].s0, out[-1].s1):
            i += 1                                          # one long sentence spans two strides: slide on, never stop short of `last`
            continue
        out.append(w)
        if s1 == last:
            break
        i += 1
    return out


def owners(tr: Transcript, wins: list[Window]) -> list[int]:
    """sentence index -> index of the window that owns its decision (closest centre; ties -> the earlier window)."""
    own = [-1] * len(tr.sentences)
    for j, s in enumerate(tr.sentences):
        mid = (s.start + s.end) / 2
        best = None
        for w in wins:
            if w.s0 <= j <= w.s1:
                d = abs(mid - w.center)
                if best is None or d < best[0]:
                    best = (d, w.index)
        own[j] = best[1] if best else 0
    return own


def iou(a: tuple[int, int], b: tuple[int, int]) -> float:
    inter = min(a[1], b[1]) - max(a[0], b[0]) + 1
    if inter <= 0:
        return 0.0
    return inter / ((a[1] - a[0] + 1) + (b[1] - b[0] + 1) - inter)


def overlap(a: tuple[int, int], b: tuple[int, int]) -> float:
    """Overlap coefficient |A∩B| / min(|A|,|B|): a trimmed or extended copy of a Short still counts as the same Short."""
    inter = min(a[1], b[1]) - max(a[0], b[0]) + 1
    return max(inter, 0) / min(a[1] - a[0] + 1, b[1] - b[0] + 1)


def dedup(cands: list[dict], threshold: float = 0.8) -> list[dict]:
    """Cross-window duplicates (overlap coefficient >= threshold) collapse to the better one: higher score, then the one
    nearer its own window's centre (`off`), then not clipped by a window edge, then the earlier window.
    Candidates: {a, b, virality, edge, off, window, ...}."""
    kept: list[dict] = []
    for c in sorted(cands, key=lambda c: (-c["virality"], c.get("off", 0), c["edge"], c["window"], c["a"])):
        if any(k["window"] != c["window"] and overlap((k["a"], k["b"]), (c["a"], c["b"])) >= threshold for k in kept):
            continue
        kept.append(c)
    return sorted(kept, key=lambda c: (c["a"], c["b"]))
