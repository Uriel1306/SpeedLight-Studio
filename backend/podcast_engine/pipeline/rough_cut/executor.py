"""Report commands → anchors → snapped word indices → canonical KeepIntervals (blueprint §0.2 Q3).

Semantics:
  * If the report contains at least one keep command with BOTH boundaries → keep-list: the union of those
    ranges is kept, then cut commands are subtracted.
  * Otherwise → cut-list: keep [episode start .. episode end] (narrowed by "start from"/"end at"
    commands), then subtract cut ranges.
  * Sponsor ranges and single-quote keeps become ProtectedRanges (cleanup may never delete inside them).
  * Keeps tagged "sponsor" (a sponsor term in their quotes) are merged into sponsor blocks: from the first to
    the last sponsor-tagged keep while consecutive tagged keeps are <= SPONSOR_GAP_SEC apart in the source. Every keep inside
    a block is protected (Sponsor Shield) and excluded from Shorts.
  * A boundary given by time only (no quote) snaps to the nearest word after drift correction: yellow.
  * "between" inserts go after the preceding keep; "between" markers go at the start of the following keep.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import Literal, Sequence

from .lexer import ReportCommand
from .snapper import Anchor, Snap, Word, snap_all


@dataclass
class KeepInterval:
    w_start: int
    w_end: int                 # inclusive
    provenance: list[int]      # report line numbers
    confidence: Literal["green", "yellow", "red"]
    tags: list[str] = field(default_factory=list)


SPONSOR_GAP_SEC = 300.0  # persona-configurable; blocks are always shown for confirmation in Review


@dataclass
class Insert:
    asset_key: str
    at_word: int | None        # insert before this word index; None + position at_start/at_end
    position: str
    line_no: int
    confidence: str
    slot: tuple[float, float] | None = None  # source range (report clock) the asset stands in for


@dataclass
class Marker:
    at_word: int | None
    note: str
    tags: list[str]
    line_no: int
    category: str


@dataclass
class ExecResult:
    keeps: list[KeepInterval]
    protected: list[tuple[int, int, int]]          # (w_start, w_end, line_no)
    inserts: list[Insert]
    markers: list[Marker]
    snaps: list[Snap]
    semantics: str
    drift: dict
    unresolved: list[int] = field(default_factory=list)
    sponsor_blocks: list[tuple[int, int, list[int]]] = field(default_factory=list)  # (w_start, w_end, lines)
    audio_patches: list[tuple[int, int, int]] = field(default_factory=list)          # (w_start, w_end, line_no)


def _worst(*c: str) -> str:
    order = {"green": 0, "yellow": 1, "red": 2}
    return max(c, key=lambda x: order[x])


def build_anchors(cmds: list[ReportCommand]) -> list[Anchor]:
    anchors: list[Anchor] = []
    for c in cmds:
        k = f"L{c.line_no}.{c.action}"
        if c.action in ("keep", "cut", "sponsor", "audio_patch"):
            if c.quote_in:
                anchors.append(Anchor(f"{k}.in", c.quote_in, c.t_in, "in", c.prefer))
            out_quote = c.quote_out or (c.quote_in if c.action in ("cut", "sponsor", "audio_patch") and c.position is None else None)
            if c.position == "at_end" and c.quote_out:
                out_quote = c.quote_out
            if out_quote:
                anchors.append(Anchor(f"{k}.out", out_quote, c.t_out if c.t_out is not None else c.t_in, "out",
                                      c.prefer, not_before=f"{k}.in" if c.quote_in else None))
        elif c.action == "insert_asset" and c.quote_in:
            side = "out" if c.position == "after" else "in"
            anchors.append(Anchor(f"{k}.{side}", c.quote_in, c.t_in, side))
        elif c.action == "marker" and c.quote_in:
            anchors.append(Anchor(f"{k}.in", c.quote_in, c.t_in, "in"))
    return anchors


def execute(cmds: list[ReportCommand], words: Sequence[Word]) -> ExecResult:
    anchors = build_anchors(cmds)
    snaps, drift = snap_all(anchors, words)
    by_key = {s.anchor.key: s for s in snaps}
    n = len(words)

    def get(key: str) -> Snap | None:
        return by_key.get(key)

    keep_ranges: list[KeepInterval] = []
    cut_ranges: list[tuple[int, int, int, str]] = []
    protected: list[tuple[int, int, int]] = []
    patches: list[tuple[int, int, int]] = []
    inserts: list[Insert] = []
    markers: list[Marker] = []
    start_word, end_word = 0, n - 1
    start_conf = end_conf = "green"
    unresolved: list[int] = []
    starts = [w.start for w in words]
    drift_sec = drift.get("drift_sec", 0.0)
    waiting_markers: list[Marker] = []   # "between" markers wait for the next keep

    def word_at(t_report: float, side: str) -> int:
        t = t_report + drift_sec
        i = bisect.bisect_right(starts, t) - 1  # last word starting at or before t
        return max(0, min(n - 1, i if side == "out" else i + (1 if i < n - 1 and words[i].end < t else 0)))

    for c in cmds:
        k = f"L{c.line_no}.{c.action}"
        si, so = get(f"{k}.in"), get(f"{k}.out")
        if any(s is not None and s.word_idx is None for s in (si, so)):
            unresolved.append(c.line_no)
            continue
        if c.action == "keep":
            if c.position == "at_start" and si:
                start_word, start_conf = si.word_idx, si.confidence
            elif c.position == "at_end" and so:
                end_word, end_conf = so.word_idx, so.confidence
            elif si and (so or c.t_out is not None):
                if so:
                    w_out, conf = so.word_idx, _worst(si.confidence, so.confidence)
                else:  # "לצאת לביט 01:44:00": exit by time only
                    w_out, conf = word_at(c.t_out, "out"), _worst(si.confidence, "yellow")
                prov = [c.line_no] + ([c.line_no_end] if c.line_no_end else [])
                keep_ranges.append(KeepInterval(si.word_idx, w_out, prov, conf, list(c.tags)))
                for m in waiting_markers:
                    m.at_word = si.word_idx
                waiting_markers.clear()
            elif si:
                protected.append((si.word_idx, si.word_idx, c.line_no))
        elif c.action == "cut" and si and so:
            cut_ranges.append((si.word_idx, so.word_idx, c.line_no, _worst(si.confidence, so.confidence)))
        elif c.action == "audio_patch" and si:
            patches.append((si.word_idx, (so or si).word_idx, c.line_no))
        elif c.action == "sponsor" and si and so:
            protected.append((si.word_idx, so.word_idx, c.line_no))
        elif c.action == "insert_asset":
            s = si or so
            pos = c.position or "at_start"
            if pos == "between":
                at = keep_ranges[-1].w_end + 1 if keep_ranges else None
                pos = "after_keep" if keep_ranges else "at_start"
            else:
                at = None if s is None else (s.word_idx + 1 if pos == "after" else s.word_idx)
            inserts.append(Insert(c.asset_key or "?", at, pos, c.line_no,
                                  "green" if s is None else s.confidence, c.asset_slot))
        elif c.action == "marker":
            cat = "CAM" if "both_frames" in c.tags or "פריים" in (c.note or "") else "NOTE"
            m = Marker(si.word_idx if si else None, c.note or c.verbatim, c.tags, c.line_no, cat)
            markers.append(m)
            if c.position == "between":
                waiting_markers.append(m)

    if keep_ranges:
        semantics = "keep-list"
        base = sorted(keep_ranges, key=lambda r: r.w_start)
    else:
        semantics = "cut-list"
        base = [KeepInterval(start_word, end_word, [], _worst(start_conf, end_conf))]

    # subtract cuts
    result: list[KeepInterval] = []
    for k in base:
        pieces = [(k.w_start, k.w_end)]
        prov = list(k.provenance)
        conf = k.confidence
        for (a, b, line, cconf) in cut_ranges:
            new = []
            for (x, y) in pieces:
                if b < x or a > y:
                    new.append((x, y))
                    continue
                prov.append(line)
                conf = _worst(conf, cconf)
                if a > x:
                    new.append((x, a - 1))
                if b < y:
                    new.append((b + 1, y))
            pieces = new
        result += [KeepInterval(x, y, sorted(set(prov)), conf, list(k.tags)) for (x, y) in pieces if y >= x]

    for m in waiting_markers:  # trailing "between" markers: end of programme
        m.at_word = n - 1

    # Sponsor Shield: merge sponsor-tagged keeps into blocks
    blocks: list[tuple[int, int, list[int]]] = []
    tagged = [i for i, k in enumerate(result) if "sponsor" in k.tags]
    if tagged:
        a = b = tagged[0]
        for i in tagged[1:] + [None]:
            if i is not None and words[result[i].w_start].start - words[result[b].w_end].end <= SPONSOR_GAP_SEC:
                b = i
                continue
            lines = sorted({ln for k in result[a:b + 1] for ln in k.provenance})
            blocks.append((result[a].w_start, result[b].w_end, lines))
            for k in result[a:b + 1]:
                if "sponsor" not in k.tags:
                    k.tags.append("sponsor")
            if i is not None:
                a = b = i
    protected += [(x, y, lines[0]) for (x, y, lines) in blocks]

    return ExecResult(result, protected, inserts, markers, snaps, semantics, drift, unresolved, blocks, patches)
