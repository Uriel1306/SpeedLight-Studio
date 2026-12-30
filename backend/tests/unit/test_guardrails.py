"""Guardrails: whatever the LLM proposes, Shorts respect count, duration, sentence boundaries, overlap and Sponsor Shield."""
from __future__ import annotations

from fractions import Fraction

from hypothesis import given, settings, strategies as st

from podcast_engine.intelligence import guardrails as g
from podcast_engine.models.transcript import Sentence, Transcript, Word

WPS, STEP = 5, 0.5                       # 5 words per sentence, 0.5 s per word -> 2.5 s sentences
N = 600


def tr() -> Transcript:
    words = [Word(id=i + 1, text=f"מ{i}", start=i * STEP, end=i * STEP + 0.4) for i in range(N)]
    sents = [Sentence(id=f"U{k + 1:04d}", w0=k * WPS + 1, w1=k * WPS + WPS, start=words[k * WPS].start, end=words[k * WPS + WPS - 1].end,
                      text="x") for k in range(N // WPS)]
    return Transcript(model="t", compute_type="int8", words=words, sentences=sents)


T = tr()
BOUNDS = [(s.w0 - 1, s.w1 - 1) for s in T.sentences]


def run(cands, shield=(), **kw):
    p = dict(min_count=3, max_count=6, min_sec=30, max_sec=60)
    p.update(kw)
    return g.fit(T, [g.Candidate(*c) if isinstance(c, tuple) else c for c in cands], sponsor_blocks=list(shield), **p)


def duration(s: g.Short) -> Fraction:
    return Fraction(T.words[s.w_end].end).limit_denominator(1000) - Fraction(T.words[s.w_start].start).limit_denominator(1000)


def test_boundaries_snap_to_whole_sentences_and_duration_fits():
    r = run([(7, 100, 90), (130, 300, 80), (400, 440, 70)])
    assert [s.id for s in r.shorts] == ["Short_01", "Short_02", "Short_03"]
    for s in r.shorts:
        assert (s.w_start, s.w_end) in [(a, b) for a in (x for x, _ in BOUNDS) for b in (y for _, y in BOUNDS)]
        assert s.w_start % WPS == 0 and s.w_end % WPS == WPS - 1
        assert 30 <= duration(s) <= 60
    assert r.shorts[0].fit in ("trimmed", "in_range", "extended") and r.shorts[1].fit == "trimmed"      # 85 s -> <= 60 s


def test_too_short_is_extended_and_unfittable_is_dropped():
    r = run([(50, 52, 50)])
    assert len(r.shorts) == 1 and r.shorts[0].fit == "extended" and duration(r.shorts[0]) >= 30
    r2 = run([(0, 3, 10)], min_sec=700, max_sec=900)
    assert r2.shorts == [] and r2.dropped[0]["reason"] in ("too_short", "cannot_fit_max_duration")
    assert "W_SHORTS_UNDER_MIN" in r2.warnings


def test_sponsor_shield_and_overlap_and_count():
    r = run([(100, 140, 90), (120, 160, 95), (300, 340, 60), (310, 350, 50), (500, 540, 40)], shield=[(110, 130)], max_count=2)
    assert all(s.w_end < 110 or s.w_start > 130 for s in r.shorts)
    reasons = {d["reason"] for d in r.dropped}
    assert "sponsor_shield" in reasons and "overlap" in reasons
    assert len(r.shorts) <= 2
    assert [s.w_start for s in r.shorts] == sorted(s.w_start for s in r.shorts)


@settings(max_examples=120, deadline=None)
@given(st.lists(st.tuples(st.integers(0, N - 1), st.integers(0, N - 1), st.integers(0, 100)), max_size=25),
       st.lists(st.tuples(st.integers(0, N - 1), st.integers(0, N - 1)).map(lambda t: (min(t), max(t))), max_size=3),
       st.integers(1, 4), st.integers(4, 8))
def test_invariants_hold_for_any_llm_output(cands, shield, lo, hi):
    r = run(cands, shield, min_count=lo, max_count=hi)
    assert len(r.shorts) <= hi
    spans = [(s.w_start, s.w_end) for s in r.shorts]
    assert all(b >= a for a, b in spans) and all(spans[i][1] < spans[i + 1][0] for i in range(len(spans) - 1))
    for s in r.shorts:
        assert 30 <= duration(s) <= 60
        assert s.w_start % WPS == 0 and s.w_end % WPS == WPS - 1
        assert all(s.w_end < a or s.w_start > b for a, b in shield)
    assert [s.id for s in r.shorts] == [f"Short_{i:02d}" for i in range(1, len(r.shorts) + 1)]
    assert r == run(cands, shield, min_count=lo, max_count=hi)                                 # deterministic
    assert ("W_SHORTS_UNDER_MIN" in r.warnings) == (len(r.shorts) < lo)


def test_kill_tree_survives_a_process_that_vanishes_mid_walk(monkeypatch):
    import psutil

    from podcast_engine.core import procs

    class Gone:
        def children(self, recursive=False):
            raise psutil.NoSuchProcess(1)

    monkeypatch.setattr(psutil, "Process", lambda pid: Gone())
    procs.kill_tree(12345)                                  # must not raise


def test_a_too_long_short_loses_its_start_before_its_ending():
    r = run([(0, 299, 90)], min_count=1)                                    # 150 s
    assert r.shorts[0].w_end == 299 and r.shorts[0].fit == "trimmed" and 30 <= duration(r.shorts[0]) <= 60
