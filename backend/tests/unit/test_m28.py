"""M28: age-normalised metrics + 7-day guard, split decide cache, coherence pass + block order, review order, ASS subtitles."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from fractions import Fraction as F

from podcast_engine.export import captions_writer as cw
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.intelligence import channel as ch
from podcast_engine.intelligence import channel_style as cs
from podcast_engine.models.timeline import Decisions, Keep
from podcast_engine.pipeline import review_data as rd

from test_auto_edit import FakeClient, persona, transcript


def _day(n: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%Y%m%d")


def test_views_per_day_is_age_normalised_and_new_videos_are_flagged(monkeypatch):
    items = [{"id": "old", "title": "a", "view_count": 7000, "upload_date": _day(70)},       # 100/day
             {"id": "mid", "title": "b", "view_count": 1400, "upload_date": _day(14)},       # 100/day
             {"id": "new", "title": "c", "view_count": 700, "upload_date": _day(2)}]         # 2 days old: divided by 7, not 2
    monkeypatch.setattr(ch, "read_catalog", lambda plat: [dict(i) for i in items] if plat == "youtube" else [])
    rows = {i["id"]: i for i in ch.catalog_all()}
    assert rows["old"]["views_per_day"] == 100 and rows["mid"]["views_per_day"] == 100 and rows["new"]["views_per_day"] == 100
    assert rows["new"]["is_new"] and not rows["old"]["is_new"] and rows["old"]["rel_views"] == 1.0
    assert [i["id"] for i in cs.unrated()] == ["old", "mid"]                                  # a video under 7 days waits until it matures


def test_the_rubric_and_the_split_cache_stamps(tmp_path, monkeypatch):
    assert "15%" in cs.RATE_SYSTEM and "5 = " in cs.RATE_SYSTEM
    monkeypatch.setattr(cs.ch, "ci_dir", lambda: tmp_path)
    a, short = cs.cut_stamp(True), cs.cut_stamp(False)
    (tmp_path / "youtube_style_guide.md").write_text("חדש", encoding="utf-8")
    (tmp_path / "youtube_catalog.json").write_text("[]", encoding="utf-8")
    assert cs.cut_stamp(True) != a                              # the Episode Cutter reads the style guide: a new guide is a new cut ...
    assert cs.cut_stamp(False) == short                         # ... but the window pass of a short recording never sees it
    b = cs.cut_stamp(True)
    (tmp_path / "youtube_catalog.json").write_text("[ ]", encoding="utf-8")
    assert cs.cut_stamp(True) == b                              # a metrics refresh alone changes nothing
    (tmp_path / "editor_thinking_playbook.md").write_text("x", encoding="utf-8")
    assert cs.cut_stamp(True) != b and cs.cut_stamp(False) != short      # both read the playbook
    assert cs.ideas_stamp()


def _dec() -> Decisions:
    ks = [Keep(id=f"K{i}", w_start=a, w_end=b, confidence="green") for i, (a, b) in enumerate([(0, 99), (150, 299), (350, 449), (500, 599)], 1)]
    return Decisions(mode="auto", keeps=ks)


def test_coherence_pass_restores_a_broken_join_and_proposes_an_order():
    t = transcript()
    plan = ae.BoundaryPlan(joins=[ae.JoinVerdict(after_keep="K1", verdict="restore"), ae.JoinVerdict(after_keep="K2", verdict="ok")],
                           reordered_blocks=[ae.BlockRole(block_id="K4", role="body"), ae.BlockRole(block_id="K3", role="body")])
    c = FakeClient()
    c.boundary = lambda u: plan
    dec, warns = ae.coherence_pass(t, _dec(), persona(), c)
    assert not warns and [(k.id, k.w_start, k.w_end) for k in dec.keeps] == [("K1", 0, 299), ("K3", 350, 449), ("K4", 500, 599)]
    assert dec.suggested_order[-3:] == ["K1", "K4", "K3"] and {b["block_id"] for b in dec.reordered_blocks} >= {"K3", "K4"}
    assert len(dec.teaser_options) >= 2 and dec.suggested_order[0] == "T1"                    # a 5-minute episode always gets 2-3 teaser options


def test_coherence_pass_failure_keeps_the_cut():
    from podcast_engine.core.errors import EngineError

    class Boom(FakeClient):
        def generate(self, *a, **k):
            raise EngineError("E_API_OVERLOADED")
    dec, warns = ae.coherence_pass(transcript(), _dec(), persona(), Boom())
    assert warns == ["W_BOUNDARY_SKIPPED"] and len(dec.keeps) == 4


def test_review_order_ids_become_the_active_block_order():
    dec = _dec()
    assert rd.apply(dec, {"order_ids": []}).ordered_block_ids == []                    # chronological is the default
    out = rd.apply(dec, {"order_ids": ["K3", "K1"], "drop_keeps": ["K2"]})
    assert out.ordered_block_ids == ["K3", "K1", "K4"]
    assert rd.write_overrides.__defaults__ is not None


def test_offset_map_follows_a_custom_block_order():
    from podcast_engine.core import offsets as off

    t = transcript()
    from podcast_engine.core import timebase as tb
    from podcast_engine.pipeline.optimize import build_offset_map

    rate = tb.Rate(25, 1)
    dec = _dec().model_copy(update={"ordered_block_ids": ["K4", "K1", "K2", "K3"]})
    omap = build_offset_map(dec, t, rate, 25 * 400, "v.mp4", "a.wav", persona(), {})
    srcs = [s.src_in for s in off.source_segments(omap)]
    assert srcs[0] > srcs[1] and not off.check_invariants(omap, 25 * 400, ordered=True)
    first = off.source_segments(omap)[0]
    assert off.src_frame_to_master(omap, "V1", first.src_in) == 0                      # lookups work out of source order


def test_ass_cues_have_at_most_two_short_lines_in_a_fixed_frame():
    ass = cw.write_ass([(F(1), F(5), ["שלום עולם זה משפט ארוך מאוד שצריך להתחלק לכמה שורות קצרות כדי שלא יגלוש מהמסך בכלל"])]).decode("utf-8-sig")
    for k in ("PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 2", ",56,", ",2,60,60,260,1"):
        assert k in ass
    ev = [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]
    assert len(ev) >= 2
    for ln in ev:
        lines = ln.rsplit(",,", 1)[1].split("\\N")
        assert len(lines) <= 2 and all(len(x.lstrip("‏")) <= 20 for x in lines)
    assert "PlayResX: 1920" in cw.write_ass([(F(0), F(1), ["a"])], vertical=False).decode("utf-8-sig")


def test_removed_stretches_are_listed_restorable_and_short_edges_trim_the_clip():
    dec = _dec().model_copy(update={"shorts": [{"id": "Short_01", "title_he": "x", "virality": 80, "w_start": 150, "w_end": 199, "keeps": [[150, 199]]}]})
    gaps = rd.gaps_of(dec, 600)
    assert [(g["id"], g["w_start"], g["w_end"]) for g in gaps] == [("G01", 100, 149), ("G02", 300, 349), ("G03", 450, 499)]
    clean = rd.write_overrides(__import__("pathlib").Path(__import__("tempfile").mkdtemp()), {"restore_gaps": ["G02"], "short_edges": {"Short_01": {"start": 152, "end": 197}}}, dec, "k", 600)
    assert [g["id"] for g in clean["restore_gaps"]] == ["G02"] and clean["short_edges"] == {"Short_01": {"start": 152, "end": 197}}
    out = rd.apply(dec, clean)
    assert [k.id for k in out.keeps] == ["K1", "K2", "G02", "K3", "K4"] and out.keeps[2].tags == ["restored"]
    assert out.shorts[0]["w_start"] == 152 and out.shorts[0]["keeps"] == [[152, 197]]
    assert [k.id for k in rd.apply(dec, clean, drops=False).keeps] == ["K1", "K2", "K3", "K4"]          # the Review screen lists the gap apart


def test_reorder_exports_the_cold_open_teaser_alone():
    from podcast_engine.core import timebase as tb
    from podcast_engine.pipeline.export import cold_open_clip
    from podcast_engine.pipeline.optimize import build_offset_map

    dec = _dec().model_copy(update={"ordered_block_ids": ["K3", "K1", "K2", "K4"], "reordered_blocks": [{"block_id": "K3", "role": "cold_open"}],
                                    })
    clip = cold_open_clip(dec)
    assert clip and clip["id"] == "ColdOpen" and (clip["w_start"], clip["w_end"]) == (350, 449)
    assert cold_open_clip(_dec()) is None
    omap = build_offset_map(dec, transcript(), tb.Rate(25, 1), 25 * 400, "v.mp4", "a.wav", persona(), {})
    assert omap.segments[0].kind == "source"                   # the cold open teaser plays first


def test_min_cut_guard_puts_back_short_removals_but_not_long_dead_air():
    t = transcript()
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0002", to_id="U0002", reason="tangent"),         # 2.5 s: a jump cut mid-dialogue
                                     ae.Removal(from_id="U0010", to_id="U0013", reason="tangent"),         # 10 s: allowed
                                     ae.Removal(from_id="U0030", to_id="U0032", reason="dead_silence")])   # 7.5 s of dead air (>4 s)
    ranges = ae.sentence_ranges(t)
    gone = set()
    for r in plan.removals:
        gone.update(range(ranges[r.from_id][0], ranges[r.to_id][1] + 1))
    kept = ae.enforce_min_cut(t, gone, plan, ranges)
    assert not (set(range(*[ranges["U0002"][0], ranges["U0002"][1] + 1])) & kept)
    assert set(range(ranges["U0010"][0], ranges["U0013"][1] + 1)) <= kept and set(range(ranges["U0030"][0], ranges["U0032"][1] + 1)) <= kept


def test_scored_blocks_protect_strong_ones_and_teasers_are_validated():
    t = transcript()
    blk = ae.ScoredBlock(from_id="U0001", to_id="U0020", score=9, category="hook")
    plan = ae.AutoEditPlan(blocks=[blk], removals=[ae.Removal(from_id="U0003", to_id="U0008", reason="tangent")])
    dec, _ = ae.build(t, persona(), plan, None)
    assert dec.blocks and dec.blocks[0]["score"] == 9 and dec.keeps[0].w_start == 0 and dec.keeps[0].w_end >= 99        # an 8-10 block stays whole
    teasers = ae._teasers(t, dec.model_copy(update={"blocks": []}), dec.keeps,
                          [ae.TeaserOut(start_s=1, end_s=3, angle_he="קצר"), ae.TeaserOut(start_s=5, end_s=20, angle_he="טוב", quote_he="ציטוט")])
    assert [x["id"] for x in teasers] == ["T1"] and teasers[0]["angle_he"] == "טוב"


def test_shorts_are_diversified_by_archetype():
    S = transcript().sentences
    mk = lambda a, v, arch: {"a": a, "b": a + 1, "virality": v, "archetype": arch}                # noqa: E731
    picked = [mk(0, 90, "story"), mk(10, 80, "story"), mk(20, 70, "story"), mk(30, 60, "banter")]
    out = ae.diversify(S, picked, 4, 1)                                                           # cap = ceil(4/4) = 1 per archetype
    assert [c["a"] for c in out] == [0, 30]
    assert len(ae.diversify(S, picked, 4, 3)) == 3                                                # the minimum count is still honoured
    assert len(ae.diversify(S, [mk(0, 9, "story"), mk(10, 8, "story")], 4, 1)) == 2             # nothing tagged: nothing to diversify


def test_floor_runs_after_cleanup_and_touching_keeps_merge(monkeypatch):
    from podcast_engine.intelligence import auto_edit as ae2
    t = transcript(texts={20: "אה", 90: "אה", 200: "אה"})                       # three fillers a persona would cut
    monkeypatch.setattr(ae2, "MIN_CUT_SECONDS", 8.0)
    dec, _ = ae2.build(t, persona(), ae2.AutoEditPlan(), None)
    assert len(dec.keeps) <= 2                                                 # not one fragment per filler / trimmed pause
    monkeypatch.setattr(ae2, "MIN_CUT_SECONDS", 0.0)
    assert len(ae2.build(t, persona(), ae2.AutoEditPlan(), None)[0].keeps) > len(dec.keeps)


def test_a_late_climax_is_pulled_up_when_the_model_proposes_no_order():
    t = transcript()
    dec = _dec().model_copy(update={"blocks": [{"w_start": 500, "w_end": 599, "score": 9, "category": "hook", "action": "keep", "reason_he": ""}]})
    c = FakeClient()
    c.boundary = lambda u: ae.BoundaryPlan()
    out, _ = ae.coherence_pass(t, dec, persona(), c)
    assert out.suggested_order[-4:] == ["K1", "K4", "K2", "K3"] and any(b["block_id"] == "K4" for b in out.reordered_blocks)


def test_no_teaser_by_default_and_the_export_record_says_what_was_rendered():
    from podcast_engine.pipeline.export import cold_open_clip, export_info

    ai = _dec().model_copy(update={"reordered_blocks": [{"block_id": "K3", "role": "cold_open"}], "teaser_options": [{"id": "T1", "w_start": 10, "w_end": 20}]})
    assert cold_open_clip(ai) is None                                         # the AI's pick alone never creates a cold open
    assert export_info(ai) == {"order": "chrono", "teaser": None}
    picked = ai.model_copy(update={"ordered_block_ids": ["T1", "K3", "K1", "K2", "K4"]})
    assert cold_open_clip(picked)["w_start"] == 10 and export_info(picked) == {"order": "ai", "teaser": "T1"}
    no_teaser = ai.model_copy(update={"ordered_block_ids": ["K3", "K1", "K2", "K4"]})
    assert export_info(no_teaser) == {"order": "ai", "teaser": None}
