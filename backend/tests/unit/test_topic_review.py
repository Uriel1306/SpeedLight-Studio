"""Review and render of a mapped episode: toggling a topic, glued topic edges, multi-cut Shorts that refuse edge trims, old files unchanged."""
from __future__ import annotations

import pytest

from podcast_engine.core import timebase as tb
from podcast_engine.core.errors import EngineError
from podcast_engine.models import ipc as m
from podcast_engine.models.timeline import Decisions, Keep, TopicBlock, short_spans
from podcast_engine.pipeline import more_shorts as ms
from podcast_engine.pipeline import review_data as rd
from podcast_engine.pipeline.optimize import build_offset_map
from tests.unit.test_auto_edit import N, persona, transcript


def topic(i: int, a: int, b: int, **kw) -> TopicBlock:
    t = transcript()
    return TopicBlock(id=f"B{i:02d}", start=t.words[a].start, end=t.words[b].end, w_start=a, w_end=b, topic=f"נושא {i}", **kw)


def seg(a: int, b: int, role: str = "setup") -> dict:
    t = transcript()
    return {"start": t.words[a].start, "end": t.words[b].end, "role": role, "w_start": a, "w_end": b, "keeps": [[a, b]]}


def mapped(**kw) -> Decisions:
    """Topics 0-199 | 200-299 (dropped) | 300-399 (dropped) | 400-599; a removal at 100-119."""
    k = lambda i, a, b, **x: Keep(id=f"K{i:02d}", w_start=a, w_end=b, confidence="green", **x)  # noqa: E731
    return Decisions(mode="auto", keeps=[k(1, 0, 99), k(2, 120, 199, snap_out="999/10"), k(3, 400, 599)],
                     topic_map=[topic(1, 0, 199), topic(2, 200, 299, dropped=True, drop_reason="חוזר"), topic(3, 300, 399, dropped=True), topic(4, 400, N - 1)],
                     removed_spans=[{"w_start": 200, "w_end": 299, "reason": "topic_drop"}, {"w_start": 300, "w_end": 399, "reason": "topic_drop"}],
                     shorts=[{"id": "Short_01", "title_he": "א", "virality": 90, "play_sec": 61.5, "segments": [seg(450, 480, "hook"), seg(10, 40), seg(60, 80), seg(130, 150, "punchline")]}], **kw)


def omap(dec, t=None):
    return build_offset_map(dec, t or transcript(), tb.Rate(25, 1), 25 * 400, "v", "a", persona(), {})


def test_neighbouring_dropped_topics_are_separate_gaps_and_map_to_their_topic():
    d = rd.build(mapped(), transcript())
    assert [(g["w_start"], g["w_end"], g["reason"]) for g in d["gaps"]] == [(100, 119, ""), (200, 299, "topic_drop"), (300, 399, "topic_drop")]
    assert [(t["keep_ids"], t["gap_ids"]) for t in d["topic_map"]] == [(["K01", "K02"], ["G01"]), ([], ["G02"]), ([], ["G03"]), (["K03"], [])]
    assert d["shorts"][0]["play_sec"] == 61.5 and [s["role"] for s in d["shorts"][0]["segments"]] == ["hook", "setup", "setup", "punchline"]
    m.ReviewDataEv.model_validate({"project_dir": "d", **d})


def test_restoring_one_topic_puts_exactly_that_topic_back_without_a_cut_at_its_edge(tmp_path):
    dec = mapped()
    ov = rd.write_overrides(tmp_path, {"restore_gaps": ["G02"]}, dec, "k", N)
    out = rd.apply(dec, ov)
    assert [(k.w_start, k.w_end) for k in out.keeps] == [(0, 99), (120, 199), (200, 299), (400, 599)]
    assert [k.glue for k in out.keeps] == [False, False, True, False]
    assert len(omap(out).segments) == 3 and len(omap(dec).segments) == 3           # K02 + the restored topic play as one piece


def test_a_long_pause_at_a_topic_edge_survives_only_when_glued():
    t = transcript(gaps={200: 5.0})
    k = lambda glue: Decisions(mode="auto", keeps=[Keep(id="K01", w_start=0, w_end=199, confidence="green"), Keep(id="K02", w_start=200, w_end=300, confidence="green", glue=glue)])  # noqa: E731
    assert len(omap(k(True), t).segments) == 1 and len(omap(k(False), t).segments) == 2
    assert omap(k(True), t).master_frames - omap(k(False), t).master_frames > 25 * 4


def test_an_unmapped_file_keeps_one_gap_between_two_keeps():
    dec = mapped().model_copy(update={"topic_map": []})
    assert [(g["w_start"], g["w_end"]) for g in rd.gaps_of(dec, N)] == [(100, 119), (200, 399)]
    assert not any(k.glue for k in rd.apply(dec, {"restore_gaps": [{"id": "G02", "w_start": 200, "w_end": 399}]}).keeps)


def test_a_multi_cut_short_refuses_edge_trims_but_takes_a_title(tmp_path):
    with pytest.raises(EngineError) as e:
        rd.write_overrides(tmp_path, {"short_edges": {"Short_01": {"start": 12}}}, mapped(), "k", N)
    assert e.value.details["reason"] == "multi_cut"
    out = rd.apply(mapped(), rd.write_overrides(tmp_path, {"short_titles": {"Short_01": "חדש"}}, mapped(), "k", N))
    assert out.shorts[0]["title_he"] == "חדש" and len(out.shorts[0]["segments"]) == 4


def test_moving_an_edge_drops_its_camera_cut(tmp_path):
    out = rd.apply(mapped(), rd.write_overrides(tmp_path, {"edges": {"K02": {"end": 195}}}, mapped(), "k", N))
    assert out.keeps[1].w_end == 195 and out.keeps[1].snap_out is None


def test_more_shorts_only_avoids_the_pieces_a_reel_plays():
    s = mapped().shorts[0]
    assert short_spans(s) == [(450, 480), (10, 40), (60, 80), (130, 150)]
    assert ms.overlap_fraction(200, 300, short_spans(s)) == 0 and ms.overlap_fraction(10, 40, short_spans(s)) == 1


def test_stale_cleanup_never_deletes_the_editors_own_timelines(tmp_path):
    from podcast_engine.pipeline import export

    d = tmp_path / "Shorts"
    d.mkdir()
    for n in ("Short_01.mp4", "Short_01.xml", "Short_02.edl", "Short_03.fcpxml", "my_premiere_edit.xml", "client_cut.edl", "Short_01 v2.xml", "notes.txt"):
        (d / n).write_text("x", encoding="utf-8")
    export.remove_stale_shorts(tmp_path)
    assert sorted(p.name for p in d.iterdir()) == ["Short_01 v2.xml", "client_cut.edl", "my_premiere_edit.xml", "notes.txt"]


def test_a_one_range_short_reports_what_plays_and_the_engines_own_ranges():
    t = transcript()
    s = {"id": "Short_01", "title_he": "א", "virality": 90, "w_start": 0, "w_end": 119, "keeps": [[0, 29], [90, 119]]}
    dec = Decisions(mode="auto", keeps=[Keep(id="K01", w_start=0, w_end=len(t.words) - 1, confidence="green")], shorts=[s])
    cut = rd._trim_short(s, {"start": 6}, None)
    d = rd.build(dec.model_copy(update={"shorts": [cut]}), t, dec)["shorts"][0]
    sec = lambda a, b: t.words[b].end - t.words[a].start  # noqa: E731
    assert d["play_sec"] == pytest.approx(sec(6, 29) + sec(90, 119), abs=0.01) and d["w_start"] == 6
    assert d["keeps"] == [[0, 29], [90, 119]]                                                    # so that moving the edge back out is not a false "missing" warning
