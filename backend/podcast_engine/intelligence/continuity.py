"""Seam validator: does a cut between two pieces look clean, and if not, can it land on a real camera cut?

Pure: frames and exact cut times come from `pipeline.cues.Cues` (injected). Cuts only ever move to word boundaries.
 * cross_angle              -> clean
 * same_angle / single_cam  -> snap to the nearest camera cut within `snap_window_sec`, else a JUMP_CUT_CHECK marker
 * unknown (no cues)        -> JUMP_CUT_CHECK marker
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import Callable

from ..core import timebase as tb
from ..models.persona import Persona
from ..models.transcript import Transcript
from ..pipeline.cues import Cues, frame_distance

PROBE_SEC = 0.1                 # the two frames compared: this far before the out point and after the in point
MAX_HOLD_SEC = 1.0              # a snapped edge never leaves more than this much silence next to the word
NOTE_HE = "לבדיקה: ייתכן ג׳אמפ-קאט (אותה זווית מצלמה)"


@dataclass
class Seam:
    status: str                             # cross_angle | same_angle | single_cam | unknown | snapped
    out_word: int                           # last word before the cut
    in_word: int                            # first word after it
    snap_out: str | None = None
    snap_in: str | None = None

    @property
    def needs_check(self) -> bool:
        return self.status not in ("cross_angle", "snapped")


def _exact(t: float) -> str:
    return tb.fraction_to_str(tb.float_to_fraction(t))


def in_time(tr: Transcript, w: int, persona: Persona) -> float:
    """When a piece that starts on word `w` really starts (the same padding rule as `optimize.keep_frame_range`)."""
    t = max(0.0, tr.words[w].start - persona.cleanup.pads.before_ms / 1000)
    return max(t, (tr.words[w - 1].end + tr.words[w].start) / 2) if w > 0 else t


def out_time(tr: Transcript, w: int, persona: Persona) -> float:
    t = tr.words[w].end + persona.cleanup.pads.after_ms / 1000
    return min(t, (tr.words[w].end + tr.words[w + 1].start) / 2) if w + 1 < len(tr.words) else t


def angle_at(tags: list[dict], t: float) -> str:
    i = bisect.bisect_right([x["start"] for x in tags], t) - 1
    return tags[i]["tag"] if tags and i >= 0 else ""


def classify(t_out: float, t_in: float, cues: Cues, threshold: float) -> str:
    a, b = angle_at(cues.angle_tags, t_out - PROBE_SEC), angle_at(cues.angle_tags, t_in + PROBE_SEC)
    if "single_cam" in (a, b):
        return "single_cam"
    fa = cues.grab(t_out - PROBE_SEC)
    fb = cues.grab(t_in + PROBE_SEC) if fa is not None else None
    if fa is not None and fb is not None:
        return "same_angle" if frame_distance(fa, fb) < threshold else "cross_angle"
    if a and b:
        return "same_angle" if a == b else "cross_angle"
    return "unknown"


def visible(tr: Transcript, out_word: int, in_word: int, persona: Persona) -> bool:
    """Is anything missing between the two words? (Neighbouring words whose padding meets simply play on.)"""
    return in_word != out_word + 1 or in_time(tr, in_word, persona) - out_time(tr, out_word, persona) > 0.02


def check_seam(tr: Transcript, out_word: int, in_word: int, cues: Cues, persona: Persona,
               allowed: Callable[[int, int], bool] = lambda out_w, in_w: True) -> Seam:
    """`allowed(out_word, in_word)` = the caller's own rules (overlaps, sponsors, length) for a moved cut."""
    c = persona.continuity
    t_out, t_in = out_time(tr, out_word, persona), in_time(tr, in_word, persona)
    status = classify(t_out, t_in, cues, c.same_angle_threshold)
    if status in ("cross_angle", "unknown") or not cues.scene_cuts or c.snap_window_sec <= 0:
        return Seam(status, out_word, in_word)
    near = [(abs(x["ts"] - t), n, x["ts"]) for x in cues.scene_cuts for n, t in enumerate((t_in, t_out)) if abs(x["ts"] - t) <= c.snap_window_sec]
    starts, ends = [w.start for w in tr.words], [w.end for w in tr.words]
    for _, side, raw in sorted(near):
        s = cues.refine(raw)
        t = t_out if side else t_in
        if abs(s - t) > c.snap_window_sec:
            continue
        if side == 0:                                                # the next piece starts on the fresh shot
            w = bisect.bisect_left(starts, s)
            if w >= len(starts) or starts[w] - s > MAX_HOLD_SEC or not allowed(out_word, w):
                continue
            s = max(s, ends[w - 1]) if w else s                      # a camera cut inside a word: start right after that word
            new = Seam("snapped", out_word, w, snap_in=_exact(s))
            again = (t_out, s)
        else:                                                        # the previous piece ends on the camera cut
            w = bisect.bisect_right(ends, s) - 1
            if w < 0 or s - ends[w] > MAX_HOLD_SEC or not allowed(w, in_word):
                continue
            s = min(s, starts[w + 1]) if w + 1 < len(starts) else s
            new = Seam("snapped", w, in_word, snap_out=_exact(s))
            again = (s, t_in)
        if status == "single_cam" or classify(*again, cues, c.same_angle_threshold) == "cross_angle":
            return new
    return Seam(status, out_word, in_word)
