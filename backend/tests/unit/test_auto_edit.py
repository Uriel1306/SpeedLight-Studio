"""AI Auto-Edit: LLM answers are ids only; sponsor shield, fillers, silences, unknown ids, local-only, rationale."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.models.persona import Persona
from podcast_engine.models.transcript import Sentence, Transcript, Word

EXAMPLE = Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml"
WPS, STEP, N = 5, 0.5, 600


@pytest.fixture(autouse=True)
def _no_min_cut(monkeypatch):
    """These tests cut single 2.5 s sentences: the 8 s jump-cut guard has its own tests (test_m28)."""
    monkeypatch.setattr(ae, "MIN_CUT_SECONDS", 0.0)
    monkeypatch.setattr(ae, "MIN_BY_REASON", {})


def persona(**over) -> Persona:
    d = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    for k, v in over.items():
        d[k] = {**d.get(k, {}), **v} if isinstance(v, dict) else v
    return Persona.model_validate(d)


def transcript(texts: dict[int, str] | None = None, gaps: dict[int, float] | None = None) -> Transcript:
    """600 words, 5 per sentence; `texts` overrides a word's text, `gaps` adds silence BEFORE a word index."""
    words, t = [], 0.0
    for i in range(N):
        t += (gaps or {}).get(i, 0.0)
        words.append(Word(id=i + 1, text=(texts or {}).get(i, f"מילה{i}"), start=t, end=t + 0.4))
        t += STEP
    sents = [Sentence(id=f"U{k + 1:04d}", w0=k * WPS + 1, w1=k * WPS + WPS, start=words[k * WPS].start,
                      end=words[k * WPS + WPS - 1].end, text=" ".join(w.text for w in words[k * WPS:(k + 1) * WPS]))
             for k in range(N // WPS)]
    return Transcript(model="t", compute_type="int8", words=words, sentences=sents)


class FakeClient:
    """Scripted provider: `window(user)` -> WindowPlan, `glob(user)` -> GlobalPlan; records every prompt."""

    def __init__(self, window=None, glob=None):
        self.window, self.glob, self.seen, self.schemas = window or (lambda u: ae.WindowPlan()), glob or (lambda u: ae.GlobalPlan()), [], []

    def generate(self, system, user, schema, *, cache=True):
        self.seen.append(user)
        self.schemas.append(schema)
        if schema is ae.BoundaryPlan:                         # the coherence pass after the reduce stage: scripted via `boundary` (default: all joins fine)
            return self.boundary(user) if getattr(self, "boundary", None) else ae.BoundaryPlan()
        return self.window(user) if schema is ae.WindowPlan else self.glob(user)


def windowed(t, p, c):
    """The window pass end to end. `ae.run` sends an episode of this length through the topic pipeline; clips and More Shorts still use this path."""
    plan, shorts, rejected, _ = ae.map_reduce(t, p, c)
    return ae.coherence_pass(t, ae.build(t, p, plan, shorts, extra_rejected=rejected)[0], p, c)[0]


def cut_words(dec) -> set[int]:
    kept = {i for k in dec.keeps for i in range(k.w_start, k.w_end + 1)}
    return set(range(N)) - kept


def test_removal_by_sentence_ids_becomes_word_cuts():
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0003", to_id="U0004", reason="major_stutter_retake")])
    dec, w = ae.build(transcript(), persona(), plan, None)
    assert cut_words(dec) == set(range(10, 20)) and w == [] and dec.mode == "auto"
    assert dec.cut_reasons == {"major_stutter_retake": 1}


def test_sponsor_shield_protects_persona_terms_and_llm_flagged_blocks():
    t = transcript({52: "סופר", 53: "פארם"})                       # sentence U0011 mentions a sponsor
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0010", to_id="U0012", reason="tangent")],
                           sponsors=[ae.SponsorOut(from_id="U0030", to_id="U0031")])
    plan.removals.append(ae.Removal(from_id="U0030", to_id="U0030", reason="off_topic"))
    dec, _ = ae.build(t, persona(sponsor_block_gap_sec=10, cleanup={"remove_tangents": True}), plan, None)      # two separate blocks
    gone = cut_words(dec)
    assert not (gone & set(range(50, 55)))                          # shielded sentence survives the LLM's removal
    assert gone >= set(range(45, 50)) and gone >= set(range(55, 60))
    assert not (gone & set(range(145, 155)))                        # LLM-flagged sponsor survives its own removal
    assert any(b.w_start <= 50 and b.w_end >= 54 for b in dec.sponsor_blocks)
    assert any("sponsor" in k.tags for k in dec.keeps)


def test_unknown_or_inverted_ids_are_ignored_with_a_warning():
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U9999", to_id="U9999", reason="major_stutter_retake"),
                                     ae.Removal(from_id="U0005", to_id="U0004", reason="major_stutter_retake")],
                           chapters=[ae.ChapterOut(at_id="U0777", title_he="x")])
    dec, w = ae.build(transcript(), persona(), plan, None)
    assert cut_words(dec) == set() and "W_LLM_UNKNOWN_ID" in w and dec.chapters == []


def test_fillers_and_long_silences_are_cleaned_without_any_llm():
    t = transcript({7: "אממ", 100: "אהה"}, gaps={200: 2.0})
    dec, w = ae.run(t, persona(cleanup={"filler_policy": "trim_all"}), None)
    assert cut_words(dec) == {7, 100} and "W_AUTO_LOCAL_ONLY" in w and dec.shorts == []
    assert any(k.w_end == 199 for k in dec.keeps) and any(k.w_start == 200 for k in dec.keeps)     # split at the 2 s pause
    assert dec.cut_reasons["filler"] == 2 and dec.cut_reasons["long_pause"] >= 1


def test_trim_isolated_keeps_fillers_glued_into_fluent_speech():
    t = transcript({7: "אממ", 100: "אהה"}, gaps={101: 0.5})            # 7: fluent (no pause); 100: sentence edge with a pause after
    dec, _ = ae.build(t, persona(cleanup={"filler_policy": "trim_isolated"}), None, None)
    assert cut_words(dec) == {100}


def test_persona_flags_filter_llm_removals():
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0002", to_id="U0002", reason="major_stutter_retake"),
                                     ae.Removal(from_id="U0004", to_id="U0004", reason="tangent")])
    d1, _ = ae.build(transcript(), persona(), plan, None)               # defaults: both go
    assert cut_words(d1) == set(range(5, 10)) | set(range(15, 20))
    d3, _ = ae.build(transcript(), persona(cleanup={"remove_tangents": False}), plan, None)
    assert cut_words(d3) == set(range(5, 10))
    d2, _ = ae.build(transcript(), persona(cleanup={"remove_retakes": False, "remove_tangents": True}), plan, None)
    assert cut_words(d2) == set(range(15, 20))


def test_filler_policy_keep_disables_filler_trimming():
    p = persona(cleanup={"filler_policy": "keep"})
    dec, _ = ae.build(transcript({7: "אממ"}), p, None, None)
    assert cut_words(dec) == set()


def test_shorts_are_guarded_and_carry_a_rationale():
    t = transcript({12: "אממ"})
    shorts = ae.ShortsPlan(shorts=[ae.ShortOut(from_id="U0001", to_id="U0030", virality=90, title_he="א", hook="פתיחה", why_he="הוק חזק"),
                                   ae.ShortOut(from_id="U0040", to_id="U0070", virality=80, title_he="ב", hook="h2", why_he="w2"),
                                   ae.ShortOut(from_id="U0080", to_id="U0100", virality=70, title_he="ג", hook="h3", why_he="w3"),
                                   ae.ShortOut(from_id="U0002", to_id="U0010", virality=60, title_he="חופף", hook="", why_he="")])
    dec, w = ae.build(t, persona(cleanup={"filler_policy": "trim_all"}), ae.AutoEditPlan(), shorts)
    assert [s["id"] for s in dec.shorts] == ["Short_01", "Short_02", "Short_03"]
    s1 = dec.shorts[0]
    assert s1["rationale"]["why_he"] == "הוק חזק" and s1["rationale"]["trimmed_fillers"] == 1
    assert all(12 not in range(a, b + 1) for a, b in s1["keeps"])               # the filler is not played in the Short
    assert dec.rejected_shorts and dec.rejected_shorts[0]["reason"] == "overlap"


def test_llm_sees_ids_and_text_only_and_local_only_never_calls_it():
    t = transcript()
    c = FakeClient()
    ae.run(t, persona(), c)
    assert c.seen and all("U0001" in u and "מילה0" in u for u in c.seen[:1])
    dec, w = ae.run(t, persona(), None)
    assert "W_AUTO_LOCAL_ONLY" in w


def test_removing_everything_is_refused_by_the_removal_cap_not_executed():
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0001", to_id="U0120", reason="off_topic")])
    dec, w = ae.build(transcript(), persona(cleanup={"remove_tangents": True}), plan, None)
    assert dec.keeps and "W_LLM_REMOVAL_CAP" in w


class _Ctx:
    def __init__(self, allow, factory=None):
        from types import SimpleNamespace
        self.state = SimpleNamespace(settings=SimpleNamespace(allow_cloud=allow, auto_free=False))
        self.llm_factory, self.keys, self.studio, self.project_dir = factory, {"gemini": "k"}, Path("x"), Path("x")
        self.cancel = __import__("podcast_engine.core.procs", fromlist=["CancelToken"]).CancelToken()


def test_client_for_respects_allow_cloud_and_factory(monkeypatch):
    from types import SimpleNamespace

    live = {"allow": True}
    monkeypatch.setattr(ae.projects, "load_meta", lambda d: type("M", (), {"allow_cloud": live["allow"]})())
    assert ae.client_for(_Ctx(False, lambda p, m: 1 / 0), persona()) is None            # never even calls the factory
    got = []
    assert ae.client_for(_Ctx(True, lambda p, m: got.append((p, m)) or "C"), persona()) == "C" and got == [("gemini", "gemini-3.8-flash")]
    c = ae.client_for(_Ctx(True), persona())
    assert c.provider == "gemini" and c.allow_cloud is True and "k" not in repr(c)
    live["allow"] = False                                                              # NDA switched on mid-run
    assert c.allow_cloud is False
    with pytest.raises(EngineError) as e:
        c.generate("s", "u", ae.WindowPlan)
    assert e.value.code == "E_LOCAL_ONLY"

    live["allow"] = True
    ctx_implicit = _Ctx(True)
    ctx_implicit.state.settings.llm = SimpleNamespace(provider="gemini", model=None)
    c_imp = ae.client_for(ctx_implicit, persona())
    assert c_imp._auto_resolve is True and c_imp._explicit_model is False

    ctx_explicit = _Ctx(True)
    ctx_explicit.state.settings.llm = SimpleNamespace(provider="gemini", model="gemini-2.5-pro")
    p_exp = ae.effective(persona(), SimpleNamespace(shorts=None, llm=ctx_explicit.state.settings.llm))
    c_exp = ae.client_for(ctx_explicit, p_exp)
    assert c_exp._auto_resolve is True and c_exp._explicit_model is True and c_exp.model == "gemini-2.5-pro"


def test_empty_plan_without_llm_keeps_everything():
    dec, _ = ae.run(transcript(), persona(), None)
    assert [(k.w_start, k.w_end) for k in dec.keeps] == [(0, N - 1)]


# ----------------------------------------------------------------------------------------------- map-reduce
from podcast_engine.intelligence import windows as W      # noqa: E402


def long_transcript(minutes: int = 50) -> Transcript:
    """one 6-word sentence per 3 s: `minutes` minutes of speech."""
    n_sent = minutes * 20
    words, sents = [], []
    for k in range(n_sent):
        for j in range(6):
            i = k * 6 + j
            words.append(Word(id=i + 1, text=f"w{i}", start=k * 3 + j * 0.4, end=k * 3 + j * 0.4 + 0.3))
        sents.append(Sentence(id=f"U{k + 1:04d}", w0=k * 6 + 1, w1=k * 6 + 6, start=words[k * 6].start, end=words[k * 6 + 5].end, text="x"))
    return Transcript(model="t", compute_type="int8", words=words, sentences=sents)


def test_single_window_when_the_episode_fits():
    t = long_transcript(18)
    assert len(W.make_windows(t, 18)) == 1
    c = FakeClient()
    ae.run(t, persona(), c)
    assert [x for x in c.schemas if x is not ae.BoundaryPlan] == [ae.WindowPlan]                                   # no reduce call, zero extra overhead


def test_window_size_stride_and_snapping():
    t = long_transcript(50)
    ws = W.make_windows(t, 18)
    assert [round(w.t0 / 60) for w in ws[:3]] == [0, 9, 18] and ws[-1].s1 == len(t.sentences) - 1
    for w in ws[:-1]:
        assert 17 * 60 <= w.t1 - w.t0 <= 18 * 60 + 3                      # <= K, snapped to a sentence end
    assert all(b.t0 - a.t0 <= 9 * 60 + 3 and b.t0 > a.t0 for a, b in zip(ws, ws[1:]))
    assert all(a.s1 >= b.s0 - 1 for a, b in zip(ws, ws[1:]))             # no gaps, overlap ~50%
    assert len(ws) == 5 and W.make_windows(t, 30)[1].t0 > 14 * 60


def test_center_weighted_ownership():
    t = long_transcript(50)
    ws = W.make_windows(t, 18)
    own = W.owners(t, ws)
    assert own[0] == 0 and own[-1] == ws[-1].index                        # edges belong to the only window that has them
    half = (ws[0].center + ws[1].center) / 2                               # 13.5 min: the flip point inside the 9-18 min overlap
    for j in range(ws[1].s0, ws[0].s1 + 1):
        mid = (t.sentences[j].start + t.sentences[j].end) / 2
        assert own[j] == (0 if mid < half else 1)
    assert all(own[j] in [w.index for w in ws if w.s0 <= j <= w.s1] for j in range(len(own)))


def test_overlap_cut_decisions_come_from_the_owning_window_only():
    t = long_transcript(50)
    ws = W.make_windows(t, 18)
    own = W.owners(t, ws)
    ov = next(j for j in range(ws[1].s0, ws[0].s1 + 1) if own[j] == 1)       # in windows 0 AND 1, owned by 1
    sid = t.sentences[ov].id

    def asks(k_cut):
        def window(u):
            k = int(u.split("חלון ")[1].split("/")[0])
            return ae.WindowPlan(removals=[ae.Removal(from_id=sid, to_id=sid, reason="major_stutter_retake")]) if k == k_cut else ae.WindowPlan()
        return window
    plan, _, _, w = ae.map_reduce(t, persona(), FakeClient(asks(1)), None)       # window 0 (not the owner) wants it cut
    assert plan.removals == [] and w == []
    plan, _, _, _ = ae.map_reduce(t, persona(), FakeClient(asks(2)), None)       # window 1 (the owner) wants it cut
    assert [(r.from_id, r.to_id, r.reason) for r in plan.removals] == [(sid, sid, "major_stutter_retake")]


def test_ids_outside_the_window_are_unknown():
    t = long_transcript(50)
    far = t.sentences[-1].id
    c = FakeClient(lambda u: ae.WindowPlan(removals=[ae.Removal(from_id=far, to_id=far, reason="major_stutter_retake")]) if "חלון 1/" in u else ae.WindowPlan())
    plan, _, _, w = ae.map_reduce(t, persona(), c, None)
    assert plan.removals == [] and w == ["W_LLM_UNKNOWN_ID"]


def test_adjacent_removals_coalesce_per_reason():
    t = long_transcript(10)
    ids = [s.id for s in t.sentences]
    plan, *_ = ae.map_reduce(t, persona(), FakeClient(lambda u: ae.WindowPlan(removals=[ae.Removal(from_id=ids[3], to_id=ids[5], reason="major_stutter_retake"),
                                                                               ae.Removal(from_id=ids[6], to_id=ids[6], reason="filler")])), None)
    assert [(r.from_id, r.to_id, r.reason) for r in plan.removals] == [(ids[3], ids[5], "major_stutter_retake"), (ids[6], ids[6], "filler")]


def test_iou_dedup_keeps_the_better_cross_window_candidate():
    assert W.iou((0, 9), (5, 14)) == pytest.approx(5 / 15) and W.iou((0, 9), (10, 12)) == 0
    a = {"a": 100, "b": 130, "virality": 70, "edge": 1, "window": 0}
    b = {"a": 104, "b": 134, "virality": 70, "edge": 0, "window": 1}        # IoU > .5, equal score: the one not clipped by an edge wins
    c = {"a": 105, "b": 135, "virality": 90, "edge": 1, "window": 1}
    d = {"a": 300, "b": 330, "virality": 60, "edge": 0, "window": 1}
    assert W.dedup([a, b, d]) == [b, d]
    assert W.dedup([a, b, c, d]) == [b, c, d]                                # a loses to c across windows; b is c's same-window neighbour
    same = {"a": 101, "b": 131, "virality": 50, "edge": 0, "window": 0}
    assert len(W.dedup([a, same])) == 2                                      # same-window overlaps are left to guardrails


def test_reduce_selects_ranks_and_chapters_and_rejections_flow_to_decisions():
    t = long_transcript(50)
    ids = [s.id for s in t.sentences]
    cands = {1: (ids[40], ids[60]), 2: (ids[400], ids[420]), 3: (ids[700], ids[720]), 4: (ids[403], ids[423])}   # 4 overlaps 2 across windows? same window -> kept

    def window(u):
        k = int(u.split("חלון ")[1].split("/")[0])
        return ae.WindowPlan(summary=f"סיכום {k}", shorts=[ae.ShortOut(from_id=a, to_id=b, virality=70 + n, title_he=f"כותרת{n}", hook=f"h{n}", why_he=f"w{n}")
                                                          for n, (a, b) in cands.items() if _in_window(u, a, b)])

    def _in_window(u, a, b):
        return a in u and b in u

    seen_glob = []

    def glob(u):
        seen_glob.append(u)
        assert "סיכום 1" in u and "C01" in u and "w" not in u.split("מאגר")[0].replace("חלון", "")        # summaries + pool only, no raw transcript
        return ae.GlobalPlan(selected=[ae.PoolPick(cid="C01", score=95, why_he="נבחר גלובלית")], rejected=[ae.PoolReject(cid="C02", reason_he="חוזר על C01")],
                             chapters=[ae.ChapterOut(at_id=ids[10], title_he="פתיחה"), ae.ChapterOut(at_id=ids[500], title_he="אמצע")])
    c = FakeClient(window, glob)
    dec = windowed(t, persona(shorts={"min_count": 1, "max_count": 3, "min_duration_sec": 10, "max_duration_sec": 60}), c)
    assert c.schemas.count(ae.GlobalPlan) == 1 and len(seen_glob) == 1
    assert len(dec.shorts) == 1 and dec.shorts[0]["virality"] == 95 and dec.shorts[0]["rationale"]["why_he"] == "נבחר גלובלית"
    assert [x["title_he"] for x in dec.chapters] == ["פתיחה", "אמצע"]
    assert any(r["reason"] == "llm_not_selected" and r["why_he"] == "חוזר על C01" for r in dec.rejected_shorts)


def test_reduce_fills_up_to_min_count_from_the_pool():
    t = long_transcript(50)
    ids = [s.id for s in t.sentences]
    c = FakeClient(lambda u: ae.WindowPlan(shorts=[ae.ShortOut(from_id=ids[100], to_id=ids[120], virality=80, title_he="x")]) if "חלון 1/" in u else ae.WindowPlan(),
                   lambda u: ae.GlobalPlan())
    dec = windowed(t, persona(shorts={"min_count": 1, "max_count": 3, "min_duration_sec": 10, "max_duration_sec": 60}), c)
    assert len(dec.shorts) == 1


# ------------------------------------------------------------------ Critic fixes
def test_shorts_are_fitted_on_the_cleaned_duration():
    # 31 s of speech whose long pauses (> max_silence) are dropped when rendered: the fit must use what actually plays
    t = transcript(gaps={30: 3.0, 40: 3.0})
    shorts = ae.ShortsPlan(shorts=[ae.ShortOut(from_id="U0001", to_id="U0020", virality=90, title_he="א", hook="", why_he="")])
    p = persona(shorts={"min_count": 0, "min_duration_sec": 30, "max_duration_sec": 60})
    dec, _ = ae.build(t, p, ae.AutoEditPlan(), shorts)
    for s in dec.shorts:
        played = sum(t.words[y].end - t.words[x].start for x, y in s["keeps"])
        assert played >= 30 - 1e-6


def test_fill_flagged_reaches_min_count_with_sub_floor_candidates_but_strict_does_not():
    t = transcript()
    shorts = ae.ShortsPlan(shorts=[ae.ShortOut(from_id="U0001", to_id="U0012", virality=90, title_he="a", hook="", why_he=""),
                                   ae.ShortOut(from_id="U0020", to_id="U0031", virality=40, title_he="b", hook="", why_he=""),
                                   ae.ShortOut(from_id="U0040", to_id="U0051", virality=30, title_he="c", hook="", why_he="")])
    base = {"min_count": 2, "max_count": 5, "min_duration_sec": 25, "max_duration_sec": 40, "quality_floor": 60}
    d1, _ = ae.build(t, persona(shorts={**base, "fill_policy": "fill_flagged"}), ae.AutoEditPlan(), shorts)
    assert len(d1.shorts) == 2 and d1.shorts[1]["rationale"]["flagged_below_floor"] is True
    d2, w = ae.build(t, persona(shorts={**base, "fill_policy": "strict"}), ae.AutoEditPlan(), shorts)
    assert len(d2.shorts) == 1 and "W_SHORTS_UNDER_MIN" in w


def test_rationale_follows_the_candidate_that_became_the_short_not_a_neighbour():
    t = transcript()
    shorts = ae.ShortsPlan(shorts=[ae.ShortOut(from_id="U0001", to_id="U0012", virality=90, title_he="a", hook="H1", why_he="W1"),
                                   ae.ShortOut(from_id="U0013", to_id="U0014", virality=65, title_he="b", hook="H2", why_he="W2")])
    dec, _ = ae.build(t, persona(shorts={"min_count": 0, "min_duration_sec": 20, "max_duration_sec": 40}), ae.AutoEditPlan(), shorts)
    assert dec.shorts[0]["rationale"]["why_he"] == "W1"


def test_shorts_override_is_validated():
    from types import SimpleNamespace

    from podcast_engine.models.state import ShortsRange
    with pytest.raises(Exception):
        ShortsRange(min_count=5, max_count=2)
    with pytest.raises(Exception):
        ShortsRange(max_duration_sec=999)
    st = SimpleNamespace(shorts=ShortsRange(min_count=3, max_count=8, min_duration_sec=40, max_duration_sec=60), llm=None)
    assert ae.effective(persona(), st).shorts.min_duration_sec == 40


def test_cancel_is_checked_before_every_provider_call():
    from podcast_engine.core.procs import CancelToken, Cancelled
    tok = CancelToken()
    seen = []

    class C(FakeClient):
        def generate(self, *a, **k):
            seen.append(1)
            tok.cancel()
            return super().generate(*a, **k)
    with pytest.raises(Cancelled):
        ae.map_reduce(transcript(), persona(llm={"window_minutes": 4}), C(), check=tok.check)      # many windows
    assert len(seen) == 1


def test_cancellable_sleep_wakes_immediately():
    import threading
    import time as _t

    from podcast_engine.core.procs import CancelToken, Cancelled
    tok = CancelToken()
    threading.Timer(0.1, tok.cancel).start()
    t0 = _t.monotonic()
    with pytest.raises(Cancelled):
        tok.sleep(30)
    assert _t.monotonic() - t0 < 5


def test_a_sentence_longer_than_the_stride_never_leaves_the_tail_uncovered():
    spans = [(0, 10), (10, 20), (1100, 2500)] + [(2500 + 10 * k, 2510 + 10 * k) for k in range(80)]
    words = [Word(id=i + 1, text=f"w{i}", start=a, end=b) for i, (a, b) in enumerate(spans)]
    sents = [Sentence(id=f"U{i + 1:04d}", w0=i + 1, w1=i + 1, start=a, end=b, text="x") for i, (a, b) in enumerate(spans)]
    tr = Transcript(model="t", compute_type="int8", words=words, sentences=sents)
    ws = W.make_windows(tr, 18)
    assert ws[-1].s1 == len(sents) - 1
    covered = {j for w in ws for j in range(w.s0, w.s1 + 1)}
    assert covered >= set(range(2, len(sents)))


def test_an_llm_plan_that_removes_most_of_the_episode_is_ignored():
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0001", to_id="U0110", reason="off_topic")])
    dec, w = ae.build(transcript(), persona(cleanup={"remove_tangents": True}), plan, None)
    assert sum(k.w_end - k.w_start + 1 for k in dec.keeps) > 0.9 * N
    assert "W_LLM_REMOVAL_CAP" in w


def test_chapter_titles_cannot_inject_lines():
    plan = ae.AutoEditPlan(chapters=[ae.ChapterOut(at_id="U0003", title_he="פתיחה\n0:00 מזויף\r\nעוד")])
    dec, _ = ae.build(transcript(), persona(), plan, None)
    assert "\n" not in dec.chapters[0]["title_he"] and "\r" not in dec.chapters[0]["title_he"]


def test_overlap_coefficient_dedup_catches_containment_and_near_duplicates():
    assert W.overlap((0, 9), (5, 14)) == 0.5 and W.overlap((0, 64), (10, 54)) == 1.0 and W.overlap((0, 9), (10, 12)) == 0
    big = {"a": 100, "b": 164, "virality": 70, "edge": 0, "off": 5, "window": 0}          # 65 sentences
    inner = {"a": 110, "b": 154, "virality": 70, "edge": 0, "off": 2, "window": 1}        # 45 inside it: coefficient 1.0, nearer its window centre
    assert W.dedup([big, inner]) == [inner]
    higher = dict(big, virality=90)
    assert W.dedup([higher, inner]) == [higher]                                           # score beats centre distance
    edge = {"a": 103, "b": 168, "virality": 70, "edge": 0, "off": 9, "window": 1}         # 62/65 = 95 %
    assert W.dedup([big, edge]) == [big]
    part = {"a": 150, "b": 190, "virality": 70, "edge": 0, "off": 1, "window": 1}         # 15/41 = 37 %: both stay
    assert len(W.dedup([big, part])) == 2


def test_multi_window_map_reduce_with_blocks_in_one_window_and_empty_others():
    """Regression: `blocks_out` was read before it was bound, so any scored block crashed the map stage (UnboundLocalError)."""
    t = long_transcript(50)
    ids = [s.id for s in t.sentences]
    p = persona(llm={"window_minutes": 4})
    c = FakeClient(lambda u: ae.WindowPlan(blocks=[ae.ScoredBlock(from_id=ids[0], to_id=ids[8], score=9, category="hook")]) if "חלון 1/" in u
                   else ae.WindowPlan(blocks=[ae.ScoredBlock(from_id="NOPE", to_id="NOPE", score=2)]),           # a foreign id is dropped, not fatal
                   lambda u: ae.GlobalPlan())
    plan, _, _, _ = ae.map_reduce(t, p, c)
    assert [(b.from_id, b.score) for b in plan.blocks] == [(ids[0], 9)]
    dec = windowed(t, p, c)                                                   # the whole path, incl. coherence pass
    assert dec.blocks and dec.blocks[0]["score"] == 9


def test_missing_optional_fields_never_fail_a_window():
    b = ae.ScoredBlock.model_validate({"from_id": "U0001", "to_id": "U0002"})
    assert b.score == 5 and b.category == "story" and b.action == "keep"
    assert ae.BoundaryPlan.model_validate({}).teaser_options == []
    from podcast_engine.models.timeline import Decisions
    assert ae._teasers(transcript(), Decisions(mode="auto", keeps=[]), [], []) == []         # no keeps, no teasers, no crash


def test_only_the_four_categories_remove_anything():
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0002", to_id="U0002", reason="funny_joke"),
                                     ae.Removal(from_id="U0003", to_id="U0003", reason="filler"),
                                     ae.Removal(from_id="U0004", to_id="U0004", reason="sponsor_mistake")])
    dec, w = ae.build(transcript(), persona(), plan, None)
    assert cut_words(dec) == set(range(15, 20))                                  # only sponsor_mistake took effect
    assert {x["reason"] for x in dec.removed_spans} == {"sponsor_mistake"}
    assert "W_LLM_UNKNOWN_ID" in w


def test_dead_air_is_cut_only_above_4_5_s_and_a_short_pause_is_split_for_review(monkeypatch):
    monkeypatch.setattr(ae, "MIN_CUT_SECONDS", 8.0)
    monkeypatch.setattr(ae, "MIN_BY_REASON", {"major_stutter_retake": 2.5, "sponsor_mistake": 2.5})
    long = ae.build(transcript(gaps={30: 5.0}), persona(), None, None)[0]
    assert len(long.keeps) == 2 and not any(k.needs_review for k in long.keeps)  # > 4.5 s: a real cut
    mid = ae.build(transcript(gaps={30: 3.0}), persona(), None, None)[0]
    review = [k for k in mid.keeps if k.needs_review]
    assert len(review) == 1 and review[0].review_label == "לבדיקה · שתיקה קצרה" and (review[0].w_start, review[0].w_end) == (29, 30)
    assert cut_words(mid) == set()                                               # nothing removed, only split into its own block
    short = ae.build(transcript(gaps={30: 1.0}), persona(), None, None)[0]
    assert len(short.keeps) == 1 and not short.keeps[0].needs_review             # an ordinary pause stays as it is


def test_borderline_small_talk_is_a_review_block_and_a_short_clip_is_not_force_trimmed():
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0003", to_id="U0004", reason="borderline_small_talk")])
    dec, _ = ae.build(transcript(), persona(), plan, None)
    assert cut_words(dec) == set() and [k.review_label for k in dec.keeps if k.needs_review] == ["לבדיקה · סמול טוק"]
    systems: list[str] = []
    client = FakeClient()
    orig = client.generate
    client.generate = lambda system, user, schema, **kw: (systems.append(system), orig(system, user, schema, **kw))[1]
    ae.map_reduce(transcript(), persona(), client, None)
    assert any("אל תכריח" in x for x in systems) and not any("50-70" in x for x in systems)                              # 5-minute clip: the prompt forbids forcing a trim


def _gap_build(monkeypatch, energy, texts=None, plan=None):
    monkeypatch.setattr(ae, "MIN_CUT_SECONDS", 8.0)
    monkeypatch.setattr(ae, "MIN_BY_REASON", {"major_stutter_retake": 2.5, "sponsor_mistake": 2.5})
    return ae.build(transcript(texts, gaps={30: 5.0}), persona(), plan, None, energy=energy)[0]


def test_loud_pause_is_laughter_kept_for_review_but_silent_dead_air_is_cut(monkeypatch):
    silent = _gap_build(monkeypatch, lambda t0, t1: -70.0)
    assert len(silent.keeps) == 2 and not any(k.needs_review for k in silent.keeps)          # true dead air over 4.5 s: cut
    loud = _gap_build(monkeypatch, lambda t0, t1: -20.0)
    review = [k for k in loud.keeps if k.needs_review]
    assert len(review) == 1 and review[0].review_label == "לבדיקה · צחוק / תגובה" and (review[0].w_start, review[0].w_end) == (29, 30)
    assert cut_words(loud) == set()                                                          # nothing of the laughter was dropped
    cue = _gap_build(monkeypatch, None, texts={29: "חחח"})                                   # no audio probe: the transcript cue alone protects it
    assert any(k.review_label == "לבדיקה · צחוק / תגובה" for k in cue.keeps)


def test_a_long_dead_air_removal_over_audible_sound_is_not_applied(monkeypatch):
    plan = ae.AutoEditPlan(removals=[ae.Removal(from_id="U0010", to_id="U0013", reason="long_dead_air")])      # 10 s the model called dead air
    dec = _gap_build(monkeypatch, lambda t0, t1: -30.0, plan=plan)
    assert cut_words(dec) == set()                                                          # the model's "dead air" was kept: it has sound in it
    assert any(k.needs_review and k.review_label == "לבדיקה · צחוק / תגובה" for k in dec.keeps)


def test_wav_energy_tells_silence_from_a_loud_burst(tmp_path):
    import wave

    import numpy as np

    sr = 8000
    x = np.concatenate([np.zeros(sr), 0.3 * np.sin(np.linspace(0, 2000, sr))]).astype(np.float32)
    pcm = (x * 32767).astype("<i2")
    p = tmp_path / "a.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    probe = ae.wav_energy(p)
    assert probe(0.0, 1.0) < -45 and probe(1.0, 2.0) > -45


# ---------------------------------------------------------------- graceful removal cap, Short endings, removed words
def rem(a: int, b: int, reason: str) -> ae.Removal:
    return ae.Removal(from_id=f"U{a:04d}", to_id=f"U{b:04d}", reason=reason)


def test_the_cap_keeps_the_removals_that_fit_and_reports_only_those():
    plan = ae.AutoEditPlan(removals=[rem(1, 50, "dry_small_talk"), rem(60, 100, "dry_small_talk"), rem(110, 112, "major_stutter_retake")])      # 50 + 41 + 3 of 120 sentences
    dec, w = ae.build(transcript(), persona(), plan, None)
    assert cut_words(dec) == set(range(0, 250)) | set(range(545, 560)) and "W_LLM_REMOVAL_CAP" in w                  # retake first, then the longer small talk
    assert dec.cut_reasons["dry_small_talk"] == 1 and dec.cut_reasons["major_stutter_retake"] == 1
    assert sorted(s["w_start"] for s in dec.removed_spans) == [0, 545]
    dec, w = ae.build(transcript(), persona(), ae.AutoEditPlan(removals=[rem(1, 60, "dry_small_talk")]), None)
    assert cut_words(dec) == set(range(0, 300)) and "W_LLM_REMOVAL_CAP" not in w                                     # exactly half is allowed


def test_the_cap_is_measured_on_what_is_left_after_whole_topics_went():
    plan = ae.AutoEditPlan(removals=[rem(61, 100, "dry_small_talk")])                                                # 40 of the 60 sentences that remain
    dec, w = ae.build(transcript(), persona(), plan, None, drop_spans=[(0, 299)])
    assert cut_words(dec) == set(range(0, 300)) and "W_LLM_REMOVAL_CAP" in w


def test_a_long_short_keeps_its_ending_and_quotes_its_new_opening():
    one = ae.ShortsPlan(shorts=[ae.ShortOut(from_id="U0001", to_id="U0030", virality=90, title_he="א", hook_quote_he="הציטוט הישן")])       # 75 s
    s = ae.build(transcript(), persona(shorts={"min_duration_sec": 30, "max_duration_sec": 60}), None, one)[0].shorts[0]
    assert s["w_end"] == 149 and s["w_start"] > 0
    assert s["hook_quote_he"].startswith(f"מילה{s['w_start']} ")
    fits = ae.ShortsPlan(shorts=[ae.ShortOut(from_id="U0001", to_id="U0016", virality=90, title_he="א", hook_quote_he="הציטוט המקורי")])
    assert ae.build(transcript(), persona(), None, fits)[0].shorts[0]["hook_quote_he"] == "הציטוט המקורי"


@pytest.mark.parametrize("allowed", [False, True])
def test_a_short_plays_words_the_episode_removed_only_when_allowed(allowed):
    plan = ae.AutoEditPlan(removals=[rem(5, 10, "dry_small_talk"), rem(40, 60, "dry_small_talk")])
    shorts = ae.ShortsPlan(shorts=[ae.ShortOut(from_id="U0001", to_id="U0022", virality=90, title_he="א"), ae.ShortOut(from_id="U0041", to_id="U0055", virality=80, title_he="ב")])
    dec, _ = ae.build(transcript(), persona(shorts={"allow_from_dropped": allowed, "min_duration_sec": 30, "max_duration_sec": 60}), plan, shorts)
    played = {i for s in dec.shorts for a, b in s["keeps"] for i in range(a, b + 1)}
    assert len(dec.shorts) == (2 if allowed else 1) and bool(played & cut_words(dec)) is allowed
    assert any(r["reason"] == "removed_from_episode" for r in dec.rejected_shorts) is not allowed


# ---------------------------------------------------------------- coherence pass on a very long episode
def test_the_second_half_of_a_long_episode_reaches_the_coherence_pass():
    t = long_transcript(150)
    n = 260                                                                       # 260 blocks: far above the old limits of 40 joins / 60 blocks
    size = len(t.words) // n
    keeps = [ae.Keep(id=f"K{i + 1:02d}", w_start=i * size, w_end=i * size + size - 7, confidence="green") for i in range(n)]
    seen = {}

    class C:
        def generate(self, system, user, schema, **kw):
            seen["user"] = user
            return ae.BoundaryPlan(joins=[ae.JoinVerdict(after_keep=f"K{i:02d}", verdict="restore") for i in (100, 11, 250)])
    dec, _ = ae.coherence_pass(t, ae.Decisions(mode="auto", keeps=keeps), persona(), C())
    joins = seen["user"].split("בלוקים:")[0]
    asked = [int(x.split(":")[0][1:]) for x in joins.split("\n") if x.startswith("K")]
    assert len(asked) == ae.MAX_JOINS and asked[0] == 1 and asked[-1] == n - 1 and max(b - a for a, b in zip(asked, asked[1:])) <= 2      # thinned evenly, never cut off
    assert f"\nK{n} [" in seen["user"] and len(dec.keeps) == n - 3


def test_spread_keeps_the_ends_and_the_order():
    assert ae.spread([1, 2, 3], 5) == [1, 2, 3] and ae.spread(list(range(10)), 4) == [0, 3, 6, 9]
