"""Quote Snapper: locate the editor's (often phonetic) quotes in the word-level transcript.

Pipeline (blueprint §3.3.1, §0.2 #6):
  1. candidates: word spans of len(quote)±2 whose boundary word lies in a window around report_time + drift
  2. score: max over normalization representations of (glued-string ratio, token-sort ratio), with
     word-level single-prefix tolerance (ו/ה/ב/ל/כ/מ/ש), minus a small time-distance penalty
  3. drift: robust median of Δt over confident anchors, then re-search with re-centred windows
  4. joint monotonic alignment (Viterbi over top-K candidates in report order)
  5. confidence: green / yellow / red
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Literal, Sequence

from rapidfuzz import fuzz

from .hebrew_norm import PREFIX_LETTERS, base_norm, collapse, skeleton

Side = Literal["in", "out"]


@dataclass
class Word:
    idx: int
    text: str
    start: float
    end: float


@dataclass
class Anchor:
    key: str                     # e.g. "L7.in"
    quote: str
    t_report: float | None
    side: Side
    prefer: Literal["first", "last"] | None = None
    not_before: str | None = None  # key of an anchor that must precede this one (in → out pairs)


@dataclass
class Candidate:
    w_start: int
    w_end: int
    time: float                   # boundary time used for ordering (start for "in", end for "out")
    score: float                  # text similarity 0..100
    adj: float = 0.0              # score after time penalty / preference bonus


@dataclass
class Snap:
    anchor: Anchor
    word_idx: int | None
    time: float | None
    score: float
    margin: float
    delta_t: float | None
    confidence: Literal["green", "yellow", "red"]
    alternatives: list[Candidate] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _strip1(w: str) -> str:
    return w[1:] if len(w) >= 3 and w[0] in PREFIX_LETTERS else w


_REPS = (base_norm, collapse, skeleton)


class TranscriptIndex:
    def __init__(self, words: Sequence[Word]):
        self.words = list(words)
        self.reps = [[f(w.text) for w in self.words] for f in _REPS]
        self.reps_np = [[" ".join(_strip1(t) for t in x.split()) for x in rep] for rep in self.reps]
        self.starts = [w.start for w in self.words]

    def span_text(self, rep: int, a: int, b: int, noprefix: bool) -> str:
        src = self.reps_np[rep] if noprefix else self.reps[rep]
        return " ".join(t for t in src[a:b + 1] if t)


def _word_sim(x: str, y: str) -> float:
    if not x or not y:
        return 0.0
    return max(fuzz.ratio(x, y), fuzz.ratio(_strip1(x), _strip1(y)), fuzz.ratio(_strip1(x), y), fuzz.ratio(x, _strip1(y)))


EDGE_DROP_PENALTY = 14.0  # 100 - 14 = 86: a perfect match minus one edge word can be yellow, never green


def text_score(quote: str, idx: TranscriptIndex, a: int, b: int, side: Side = "in") -> float:
    """Order-sensitive similarity. (token_sort was dropped in M0: it scored rotated spans inside a
    repeated retake as 100.) A boundary-word check keeps the span edge on the quote's edge.

    Real Episode 81 audio (M0): the editor wrote "בדיוק על הגישה" where ASR has "על הגישה" (word not
    heard or not said). For quotes of >= 3 words we also score the quote minus its first or last word,
    with a fixed penalty, so such anchors land on the right word as yellow instead of red."""
    best = _score(quote, idx, a, b, side)
    words = quote.split()
    if len(words) >= 3:
        for trimmed in (" ".join(words[1:]), " ".join(words[:-1])):
            if not low_information(trimmed):
                best = max(best, _score(trimmed, idx, a, b, side) - EDGE_DROP_PENALTY)
    return best


def _score(quote: str, idx: TranscriptIndex, a: int, b: int, side: Side) -> float:
    best = 0.0
    for r, f in enumerate(_REPS):
        q = f(quote)
        for noprefix in (False, True):
            qq = " ".join(_strip1(t) for t in q.split()) if noprefix else q
            s = idx.span_text(r, a, b, noprefix)
            if not qq or not s:
                continue
            glued = fuzz.ratio(qq.replace(" ", ""), s.replace(" ", ""))
            ordered = fuzz.ratio(qq, s)
            best = max(best, glued, ordered)
    # boundary agreement on the skeleton representation
    qw = skeleton(quote).split()
    sw = [t for t in idx.reps[2][a:b + 1] if t]
    if qw and sw:
        edge = _word_sim(qw[0], sw[0]) if side == "in" else _word_sim(qw[-1], sw[-1])
        # glued quotes ("ההסתדרותועל") have a longer first/last token: compare by prefix/suffix instead
        if edge < 60:
            edge = max(edge, fuzz.partial_ratio(sw[0], qw[0]) if side == "in" else fuzz.partial_ratio(sw[-1], qw[-1]))
        if edge < 60:
            best -= 12
    return best


def low_information(quote: str) -> bool:
    letters = collapse(quote).replace(" ", "")
    return len(quote.split()) <= 2 and len(letters) <= 4


def candidates(anchor: Anchor, idx: TranscriptIndex, center: float | None, half_window: float,
               top_k: int = 6) -> list[Candidate]:
    n = max(1, len(base_norm(anchor.quote).split()))
    lengths = range(max(1, n - 2), n + 3)
    out: list[Candidate] = []
    words = idx.words
    for L in lengths:
        for a in range(0, len(words) - L + 1):
            b = a + L - 1
            t = words[a].start if anchor.side == "in" else words[b].end
            if center is not None and abs(t - center) > half_window:
                continue
            sc = text_score(anchor.quote, idx, a, b, anchor.side)
            if sc < 50:
                continue
            out.append(Candidate(a, b, t, sc))
    # keep best per boundary word (different lengths of the same anchor point are duplicates)
    by_boundary: dict[int, Candidate] = {}
    for c in out:
        k = c.w_start if anchor.side == "in" else c.w_end
        if k not in by_boundary or c.score > by_boundary[k].score:
            by_boundary[k] = c
    ranked = sorted(by_boundary.values(), key=lambda c: -c.score)
    return ranked[:top_k]


def _adjust(cands: list[Candidate], anchor: Anchor, expected: float | None) -> None:
    for c in cands:
        pen = 0.0 if expected is None else min(15.0, 0.3 * abs(c.time - expected))
        c.adj = c.score - pen
    if anchor.prefer and len(cands) > 1:
        top = max(c.score for c in cands)
        close = [c for c in cands if top - c.score <= 5 and c.score >= 80]
        if len(close) > 1:
            pick = min(close, key=lambda c: c.time) if anchor.prefer == "first" else max(close, key=lambda c: c.time)
            pick.adj += 4.0


def snap_all(anchors: list[Anchor], words: Sequence[Word], window: float = 15.0,
             wide_window: float = 60.0) -> tuple[list[Snap], dict]:
    idx = TranscriptIndex(words)

    # pass 1: no drift
    first: dict[str, list[Candidate]] = {}
    for a in anchors:
        first[a.key] = candidates(a, idx, a.t_report, window) if a.t_report is not None else candidates(a, idx, None, 0)
    deltas = []
    for a in anchors:
        cs = first[a.key]
        if a.t_report is None or not cs or low_information(a.quote):
            continue
        margin = cs[0].score - (cs[1].score if len(cs) > 1 else 0)
        if cs[0].score >= 90 and margin >= 8:
            deltas.append(cs[0].time - a.t_report)
    drift = statistics.median(deltas) if len(deltas) >= 3 else 0.0

    # pass 2: re-centred windows; widen when nothing good is found
    cand: dict[str, list[Candidate]] = {}
    notes: dict[str, list[str]] = {a.key: [] for a in anchors}
    for a in anchors:
        if a.t_report is None:
            cs = candidates(a, idx, None, 0)
            notes[a.key].append("no timestamp: global search")
            expected = None
        else:
            expected = a.t_report + drift
            cs = candidates(a, idx, expected, window)
            if not cs or cs[0].score < 70:
                cs = candidates(a, idx, expected, wide_window)
                notes[a.key].append(f"widened to ±{wide_window:.0f}s")
            if not cs or cs[0].score < 70:
                cs = candidates(a, idx, None, 0)
                notes[a.key].append("global search")
        _adjust(cs, a, expected)
        cand[a.key] = sorted(cs, key=lambda c: -c.adj)

    # joint monotonic alignment (Viterbi). Anchors without candidates are skipped in the chain.
    chain = [a for a in anchors if cand[a.key]]
    INF = float("-inf")
    best: list[list[float]] = []
    violations: set[tuple[int, int]] = set()
    back: list[list[int]] = []
    for i, a in enumerate(chain):
        cs = cand[a.key]
        row, brow = [], []
        for c in cs:
            if i == 0:
                row.append(c.adj)
                brow.append(-1)
                continue
            prev_cs = cand[chain[i - 1].key]
            opts = []
            for j, p in enumerate(prev_cs):
                ok = c.time >= p.time - 1.0
                if a.not_before == chain[i - 1].key:
                    ok = ok and c.time > p.time
                opts.append(best[i - 1][j] + c.adj if ok and best[i - 1][j] != INF else INF)
            # allow breaking monotonicity at a heavy cost rather than failing the whole chain
            j_best = max(range(len(opts)), key=lambda j: opts[j])
            if opts[j_best] == INF:
                j_best = max(range(len(prev_cs)), key=lambda j: best[i - 1][j])
                row.append(best[i - 1][j_best] + c.adj - 50)
                violations.add((i, len(row) - 1))
            else:
                row.append(opts[j_best])
            brow.append(j_best)
        best.append(row)
        back.append(brow)

    chosen: dict[str, Candidate] = {}
    if chain:
        j = max(range(len(best[-1])), key=lambda j: best[-1][j])
        for i in range(len(chain) - 1, -1, -1):
            chosen[chain[i].key] = cand[chain[i].key][j]
            if (i, j) in violations:
                notes[chain[i].key].append("order violation vs previous anchor")
            j = back[i][j]

    snaps: list[Snap] = []
    for a in anchors:
        cs = cand[a.key]
        c = chosen.get(a.key)
        if c is None:
            snaps.append(Snap(a, None, None, 0.0, 0.0, None, "red", [], notes[a.key] + ["quote not found"]))
            continue
        others = [o for o in cs if o is not c and abs(o.time - c.time) > 1.0]
        margin = c.score - (max(o.score for o in others) if others else 0.0)
        dt = None if a.t_report is None else c.time - a.t_report
        resid = None if dt is None else abs(dt - drift)
        if c.score >= 90 and margin >= 10 and (resid is None or resid <= 10):
            conf = "green"
        elif c.score >= 75:
            conf = "yellow"
        else:
            conf = "red"
        if low_information(a.quote) and conf == "green":
            conf = "yellow"
            notes[a.key].append("low-information quote: capped at yellow")
        word_idx = c.w_start if a.side == "in" else c.w_end
        snaps.append(Snap(a, word_idx, c.time, c.score, margin, dt, conf, others[:3], notes[a.key]))
    return snaps, {"drift_sec": round(drift, 2), "drift_samples": len(deltas)}
