"""Seam validator: angle classification, snapping to camera cuts at word boundaries only, markers when nothing helps."""
from __future__ import annotations

import numpy as np

from podcast_engine.core import timebase as tb
from podcast_engine.intelligence import continuity as ct
from podcast_engine.models.timeline import Decisions, Keep
from podcast_engine.pipeline.cues import Cues
from podcast_engine.pipeline.optimize import build_offset_map
from tests.unit.test_auto_edit import persona, transcript

A, B = np.full((36, 64), 40, np.uint8), np.full((36, 64), 200, np.uint8)
P = persona()


def cues(shots: list[tuple[float, np.ndarray]], cuts: list[float] | None = None, tags: list[dict] | None = None) -> Cues:
    """`shots` = [(start, frame)]; camera cuts default to every shot change."""
    return Cues([{"ts": t, "score": 20.0} for t in (cuts if cuts is not None else [s for s, _ in shots[1:]])], tags or [],
                grab=lambda t: next(f for s, f in reversed(shots) if t >= s or s == 0))


# words last 0.4 s and start every 0.5 s: word 20 = 10.0-10.4, word 100 = 50.0-50.4
def test_different_angles_are_clean():
    s = ct.check_seam(transcript(), 20, 100, cues([(0, A), (30, B)]), P)
    assert s.status == "cross_angle" and not s.needs_check and (s.out_word, s.in_word, s.snap_in, s.snap_out) == (20, 100, None, None)


def test_the_same_angle_snaps_to_the_nearest_camera_cut_on_a_word_boundary():
    s = ct.check_seam(transcript(), 20, 100, cues([(0, A), (50.9, B), (70, A)]), P)
    assert s.status == "snapped" and (s.out_word, s.in_word) == (20, 102)          # 51.0 is the first word that starts after the cut
    assert float(tb.fraction_from_str(s.snap_in)) == 50.9


def test_a_camera_cut_inside_a_word_never_splits_the_word():
    s = ct.check_seam(transcript(), 20, 100, cues([(0, A), (50.7, B), (70, A)]), P)     # inside word 101 (50.5-50.9)
    assert s.in_word == 102 and float(tb.fraction_from_str(s.snap_in)) == 50.9


def test_outside_the_window_or_without_a_cut_the_seam_is_marked():
    far = ct.check_seam(transcript(), 20, 100, cues([(0, A), (53, B)]), P)
    none = ct.check_seam(transcript(), 20, 100, cues([(0, A)], cuts=[]), P)
    assert (far.status, none.status) == ("same_angle", "same_angle") and far.needs_check and none.needs_check


def test_the_callers_rules_can_refuse_every_move():
    assert ct.check_seam(transcript(), 20, 100, cues([(0, A), (50.9, B)]), P, lambda o, i: False).needs_check


def test_single_camera_uses_its_cuts_and_is_marked_without_them():
    tags = [{"start": 0.0, "end": 300.0, "tag": "single_cam"}]
    assert ct.check_seam(transcript(), 20, 100, cues([(0, A)], cuts=[], tags=tags), P).status == "single_cam"
    assert ct.check_seam(transcript(), 20, 100, cues([(0, A)], cuts=[50.95], tags=tags), P).status == "snapped"


def test_missing_cues_never_crash_and_ask_for_a_check():
    s = ct.check_seam(transcript(), 20, 100, Cues(), P)
    assert s.status == "unknown" and s.needs_check


def test_angle_tags_decide_when_no_frame_can_be_read():
    tags = [{"start": 0.0, "end": 30.0, "tag": "A"}, {"start": 30.0, "end": 300.0, "tag": "B"}]
    assert ct.check_seam(transcript(), 20, 100, Cues(angle_tags=tags), P).status == "cross_angle"
    assert ct.check_seam(transcript(), 20, 40, Cues(angle_tags=tags), P).status == "same_angle"


def test_the_rendered_range_starts_exactly_on_the_snapped_frame():
    t = transcript()
    s = ct.check_seam(t, 20, 100, cues([(0, A), (50.9, B), (70, A)]), P)
    dec = Decisions(mode="auto", keeps=[Keep(id="K01", w_start=0, w_end=s.out_word, confidence="green"),
                                        Keep(id="K02", w_start=s.in_word, w_end=200, confidence="green", snap_in=s.snap_in)])
    om = build_offset_map(dec, t, tb.Rate(25, 1), 25 * 300, "v", "a", P, {})
    assert om.segments[1].src_in in (1272, 1273)                                    # 50.9 s = frame 1272.5; the padding alone would give 1273.75 -> 1273
    exact = dec.model_copy(update={"keeps": [dec.keeps[0], dec.keeps[1].model_copy(update={"snap_in": "1273/25"})]})
    assert build_offset_map(exact, t, tb.Rate(25, 1), 25 * 300, "v", "a", P, {}).segments[1].src_in == 1273
