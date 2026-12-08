from fractions import Fraction
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from podcast_engine.core import offsets as off, timebase as tb
from podcast_engine.core.errors import EngineError
from podcast_engine.export import captions_writer as cw
from podcast_engine.models.persona import validate_persona_text
from podcast_engine.models.timeline import Decisions, InsertDecision, Keep, MarkerDecision
from podcast_engine.models.transcript import Transcript, Word
from podcast_engine.pipeline.optimize import build_offset_map

BACKEND = Path(__file__).resolve().parents[2]
PERSONA = validate_persona_text((BACKEND / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8"))[0]
RATE = tb.Rate(50, 1)


def transcript(n=400, step=0.5, dur=0.4) -> Transcript:
    ws = [Word(id=i + 1, text=f"מ{i}", start=i * step, end=i * step + dur) for i in range(n)]
    return Transcript(model="t", compute_type="int8", words=ws, sentences=[])


def decisions(keeps, inserts=(), markers=()):
    return Decisions(keeps=[Keep(id=f"K{i + 1:02d}", w_start=a, w_end=b, confidence="green") for i, (a, b) in enumerate(keeps)],
                     inserts=list(inserts), markers=list(markers))


def omap(keeps, inserts=(), markers=(), assets=None, total=50 * 300, **kw):
    return build_offset_map(decisions(keeps, inserts, markers), transcript(), RATE, total, "v.mp4", "a.wav", PERSONA,
                            assets or {}, **kw)


def test_ranges_are_padded_but_stay_inside_the_gap_to_dropped_words():
    m = omap([(10, 20), (40, 60)])
    a, b = m.segments
    # word 10 starts at 5.0 s; pad 150 ms -> 4.85 s (frame 242) but prev word ends at 4.9: midpoint 4.95 wins -> frame 247
    assert a.src_in == tb.time_to_frame(Fraction(495, 100), RATE, "floor") == 247
    # word 20 ends at 10.4; +200 ms = 10.6, midpoint to next word start (10.5) = 10.45 -> ceil frame 523
    assert a.src_out == 523
    assert b.master_in == a.src_out - a.src_in
    assert off.check_invariants(m, 50 * 300) == []


def test_touching_keeps_merge_and_overlap_never_happens():
    m = omap([(10, 20), (21, 30)])           # gap between words is 0.1 s: the padded ranges overlap -> one segment
    assert len(m.segments) == 1 and m.segments[0].src_out > 523


def test_jcut_lead_is_limited_by_the_previous_dropped_word():
    m = omap([(10, 20), (40, 60)])
    assert m.segments[0].audio_lead_frames == 0                 # first segment never leads
    assert m.segments[1].audio_lead_frames == PERSONA.cleanup.jcut_frames
    tight = build_offset_map(decisions([(10, 20), (41, 60)]), _tight(), RATE, 15000, "v", "a", PERSONA, {})
    assert tight.segments[1].audio_lead_frames <= PERSONA.cleanup.jcut_frames


def _tight() -> Transcript:
    tr = transcript()
    tr.words[40].end = tr.words[41].start - 0.01                # previous word ends 10 ms before the keep
    return tr


def test_inserts_become_asset_segments_and_missing_assets_are_skipped():
    ins = [InsertDecision(asset="opener", position="at_start"),
           InsertDecision(asset="beat", position="after_keep", after_keep="K01"),
           InsertDecision(asset="gone", position="after_keep", after_keep="K02")]
    warned = []
    m = omap([(10, 20), (40, 60)], ins, assets={"opener": (100, "i.mp4", 0.0), "beat": (75, "b.mp4", -2.0)},
             warn=lambda code, **kw: warned.append((code, kw["asset"])))
    kinds = [(s.kind, s.asset) for s in m.segments]
    assert kinds == [("asset", "opener"), ("source", None), ("asset", "beat"), ("source", None)]
    assert warned == [("W_ASSET_MISSING", "gone")]
    assert m.segments[0].master_in == 0 and m.segments[1].master_in == 100
    assert m.segments[1].audio_lead_frames > 0                  # a J-cut leads out of the opener too
    assert m.master_frames == sum(s.length for s in m.segments)
    assert off.check_invariants(m) == []


def test_keeps_around_an_insert_are_not_merged():
    ins = [InsertDecision(asset="beat", position="after_keep", after_keep="K01")]
    m = omap([(10, 20), (21, 30)], ins, assets={"beat": (50, "b.mp4", 0.0)})
    assert [s.kind for s in m.segments] == ["source", "asset", "source"]
    assert m.segments[2].src_in >= m.segments[0].src_out


def test_markers_map_to_master_and_cut_words_to_the_next_kept_frame():
    marks = [MarkerDecision(category="CAM", at_word=45, note="x"), MarkerDecision(category="NOTE", at_word=30, note="cut word")]
    m = omap([(10, 20), (40, 60)], markers=marks)
    seg2 = m.segments[1]
    assert m.markers[0]["master_frame"] == off.src_frame_to_master(m, "V1", 45 * 25)
    assert m.markers[1]["master_frame"] == seg2.master_in


def test_empty_timeline_is_an_error():
    with pytest.raises(EngineError) as e:
        build_offset_map(decisions([]), transcript(), RATE, 15000, "v", "a", PERSONA, {})
    assert e.value.code == "E_TIMELINE_EMPTY"


@settings(max_examples=60, deadline=None)
@given(st.sets(st.integers(0, 380), min_size=2, max_size=24))
def test_any_keep_set_yields_a_valid_map_and_no_kept_word_is_cut(points):
    pts = sorted(points)
    keeps = [(pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, 2)]
    m = omap(keeps)
    assert off.check_invariants(m, 15000) == []
    for a, b in keeps:                                          # every word of a keep survives (words never inside cuts)
        for w in (a, b):
            f = tb.time_to_frame(tb.float_to_fraction(transcript().words[w].start), RATE, "floor")
            assert off.src_frame_to_master(m, "V1", f) is not None


def test_captions_follow_the_master_timeline_and_split_at_cuts():
    tr = transcript()
    m = omap([(10, 20), (40, 60)])
    words = cw.kept_words(tr, m)
    assert [w[2] for w in words][:2] == ["מ10", "מ11"] and all(w[3] in (0, 1) for w in words)
    cues = cw.build_cues(words)
    assert all(a < b for a, b, _ in cues) and all(cues[i][1] <= cues[i + 1][0] for i in range(len(cues) - 1))
    first_of_second = next(i for i, c in enumerate(cues) if "מ40" in " ".join(c[2]))
    assert "מ39" not in " ".join(cues[first_of_second][2])      # a cue never spans a cut
    srt = cw.write_srt(cues).decode("utf-8")
    assert srt.startswith("\ufeff1\n00:00:00,") and "\u200f" in srt
    assert "-->" in srt and srt.count("\n\n") >= len(cues) - 1


def test_txt_and_timecodes_use_isolated_timestamps():
    tr = transcript()
    tr.sentences = [__import__("podcast_engine.models.transcript", fromlist=["Sentence"]).Sentence(
        id="U0001", w0=11, w1=21, start=5.0, end=10.4, text="x")]
    m = omap([(10, 20), (40, 60)], markers=[MarkerDecision(category="CAM", at_word=45, note="n")])
    txt = cw.write_txt(tr, m).decode("utf-8")
    assert "\u2066[00:00:00]\u2069" in txt
    tcs = cw.write_timecodes(m).decode("utf-8")
    assert "SOURCE K01" in tcs and "CAM" in tcs
