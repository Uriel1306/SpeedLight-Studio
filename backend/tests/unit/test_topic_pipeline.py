"""Topic map -> episode cutter -> reels: Python enforces lengths, sponsors, order and overlap whatever the model answers."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from podcast_engine.core import timebase as tb
from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.intelligence import topic_pipeline as tp
from podcast_engine.models.timeline import Decisions, Keep, SponsorBlock, TopicBlock
from podcast_engine.pipeline.cues import Cues
from tests.unit.test_auto_edit import long_transcript, persona

MIN = 60.0


def block(i: int, start: float, minutes: float, prio: int = 5, value: float = 5, sponsor: bool = False) -> TopicBlock:
    return TopicBlock(id=f"B{i:02d}", start=start * MIN, end=(start + minutes) * MIN, topic=f"נושא {i}", value_score=value, is_sponsor=sponsor, cut_priority=prio)


def row(*minutes: float, **by) -> list[TopicBlock]:
    out, t = [], 0.0
    for i, m in enumerate(minutes, 1):
        out.append(block(i, t, m, **{k: v[i - 1] for k, v in by.items()}))
        t += m
    return out


def kept_min(blocks) -> float:
    return sum(b.end - b.start for b in blocks if not b.dropped) / MIN


def drop(blocks, verdicts=()):
    return tp.macro_drop(blocks, list(verdicts), 55 * MIN, 60 * MIN, 70 * MIN)


# ------------------------------------------------------------------------------------------------ macro drops
def test_whole_topics_go_by_cut_priority_until_the_episode_fits():
    b = drop(row(20, 20, 20, 20, 20, prio=[1, 9, 2, 8, 3]))
    assert [x.id for x in b if x.dropped] == ["B02", "B04"] and kept_min(b) == 60
    assert all(x.drop_reason for x in b if x.dropped)


def test_a_sponsor_is_never_dropped_even_with_the_highest_priority():
    b = drop(row(20, 20, 20, 20, prio=[10, 1, 2, 3], sponsor=[True, False, False, False]), [tp.CutVerdict(id="B01", action="drop", cut_priority=10, drop_reason="x")])
    assert not b[0].dropped and [x.id for x in b if x.dropped] == ["B04"]


def test_a_drop_that_would_land_under_the_minimum_is_skipped():
    """72 min and the only droppable topic is 20 min long: 72 -> 52 is refused, so the episode stays at 72 for the tangent pass."""
    b = drop(row(52, 20, prio=[1, 10], sponsor=[True, False]))
    assert not any(x.dropped for x in b) and kept_min(b) == 72
    smaller = drop(row(30, 20, 12, 10, prio=[1, 10, 5, 2]))                       # the skipped topic does not block a smaller one: 72 -> 60
    assert [x.id for x in smaller if x.dropped] == ["B03"] and kept_min(smaller) == 60


def test_exactly_the_minimum_is_allowed_and_equal_to_the_maximum_needs_nothing():
    assert kept_min(drop(row(55, 17, prio=[1, 9]))) == 55
    assert not any(x.dropped for x in drop(row(35, 35, prio=[9, 9]), [tp.CutVerdict(id="B01", action="drop", cut_priority=9)]))


def test_marked_topics_keep_going_only_down_to_the_target():
    v = [tp.CutVerdict(id=f"B{i:02d}", action="drop", cut_priority=p) for i, p in ((2, 9), (3, 8), (4, 7))]
    b = drop(row(50, 12, 6, 6), v)                                                 # 74 -> 62 fits; another 6 would land under 60
    assert [x.id for x in b if x.dropped] == ["B02"] and kept_min(b) == 62


# ------------------------------------------------------------------------------------------------ whole pipeline
class Client:
    """Scripted by schema name; records (tier, schema)."""

    def __init__(self, **replies):
        self.replies, self.calls, self.tier, self.prompts = replies, [], None, []

    def set_tier(self, t):
        self.tier = t

    def generate(self, system, user, schema, *, cache=True):
        self.calls.append((self.tier, schema.__name__))
        self.prompts.append((schema.__name__, system, user))
        r = self.replies.get(schema.__name__)
        if isinstance(r, Exception):
            raise r
        return r(user) if callable(r) else r if r is not None else schema()


def topics(t, starts_min: list[float], **kw) -> tp.TopicMap:
    out = []
    for n, m in enumerate(starts_min):
        s = next(s for s in t.sentences if s.start >= m * MIN - 0.01)
        out.append(tp.TopicOut(from_id=s.id, topic=f"נושא {n + 1}", summary_he="תקציר", value_score=kw.get("scores", [5] * 99)[n], is_sponsor=n in kw.get("ads", ())))
    return tp.TopicMap(topics=out)


def test_72_minutes_that_cannot_drop_a_topic_fall_through_to_tangents_and_the_warning():
    t = long_transcript(72)
    m = topics(t, [0, 52], ads=(0,))
    cl = Client(TopicMap=m, EpisodeCut=tp.EpisodeCut(blocks=[tp.CutVerdict(id="B02", action="drop", cut_priority=10, drop_reason="חלש")]))
    dec, warns = tp.run(t, persona(), cl)
    assert not any(b.dropped for b in dec.topic_map) and "W_EPISODE_OVER_TARGET" in warns
    assert any(n == "TopicCleanup" and tp.TANGENT_ASK in s for n, s, _ in cl.prompts)              # the cleanup was asked for tangents too
    assert tp.kept_sec(t, dec.keeps) > 70 * MIN


def test_a_long_episode_is_cut_to_the_target_and_the_sponsor_inside_a_dropped_topic_survives():
    t = long_transcript(100)
    ids = [s.id for s in t.sentences]
    at = next(i for i, s in enumerate(t.sentences) if s.start >= 25 * MIN)
    m = topics(t, [0, 20, 40, 60, 80])
    m.sponsors = [ae.SponsorOut(from_id=ids[at], to_id=ids[at + 11], name="ספונסר")]
    cl = Client(TopicMap=m, EpisodeCut=lambda u: tp.EpisodeCut(blocks=[tp.CutVerdict(id=x.split(" ")[0], action="drop", cut_priority=9 if "נושא 2" in x or "נושא 4" in x else 1, drop_reason="חוזר")
                                                                     for x in u.split("\n") if x.startswith("B")]))
    dec, warns = ae.run(t, persona(), cl)
    assert 55 * MIN <= tp.kept_sec(t, dec.keeps) <= 70 * MIN and "W_EPISODE_OVER_TARGET" not in warns
    sp = [b for b in dec.topic_map if b.is_sponsor]
    kept = {i for k in dec.keeps for i in range(k.w_start, k.w_end + 1)}
    assert sp and all(not b.dropped and set(range(b.w_start, b.w_end + 1)) <= kept for b in sp)
    assert all(not kept & set(range(b.w_start, b.w_end + 1)) for b in dec.topic_map if b.dropped)
    assert dec.cut_reasons["topic_drop"] == sum(b.dropped for b in dec.topic_map)
    assert [(a.w_end + 1) for a in dec.topic_map[:-1]] == [b.w_start for b in dec.topic_map[1:]]     # contiguous, nothing lost
    assert dec.topic_map[0].w_start == 0 and dec.topic_map[-1].w_end == len(t.words) - 1


def test_an_episode_inside_the_range_is_never_compressed():
    t = long_transcript(50)
    cl = Client(TopicMap=topics(t, [0, 15, 30]))
    dec, _ = tp.run(t, persona(), cl)
    assert "EpisodeCut" not in [n for _, n in cl.calls] and not any(b.dropped for b in dec.topic_map)
    assert sum(k.w_end - k.w_start + 1 for k in dec.keeps) == len(t.words)


def test_an_unusable_map_falls_back_to_even_blocks():
    t = long_transcript(50)
    dec, warns = tp.run(t, persona(), Client())
    assert "W_TOPIC_MAP_FALLBACK" in warns and 4 <= len(dec.topic_map) <= 6


def test_tiers_per_stage():
    t = long_transcript(80)
    cl = Client(TopicMap=topics(t, [0, 15, 30, 45, 60]), ReelPlan=lambda u: reel_plan(u))
    dec, _ = tp.run(t, persona(), cl)
    tiers = {n: {x for x, m in cl.calls if m == n} for _, n in cl.calls}
    assert tiers["TopicMap"] == {"paid_economy"} and tiers["SeamReport"] == {"paid_economy"}
    assert tiers["EpisodeCut"] == tiers["TopicCleanup"] == tiers["ReelPlan"] == {"quality"}
    assert [n for _, n in cl.calls].count("TopicMap") == 1 and [n for _, n in cl.calls].count("SeamReport") == 1


def test_a_failed_seam_check_only_warns_but_a_cancel_stops():
    t = long_transcript(50)
    base = {"TopicMap": topics(t, [0, 15, 30]), "ReelPlan": lambda u: reel_plan(u)}
    dec, warns = tp.run(t, persona(), Client(**base, SeamReport=EngineError("E_API_RATE_LIMIT")))
    assert "W_SEAM_CHECK_SKIPPED" in warns and dec.shorts and dec.seam_notes == []
    with pytest.raises(EngineError):
        tp.run(t, persona(), Client(**base, SeamReport=EngineError("E_CANCELLED")))


def test_each_stage_sees_only_its_own_guidance(monkeypatch):
    monkeypatch.setattr(tp.channel_style, "_read", lambda name: f"GUIDE::{name}")
    p = persona(editor_prompt="כללי <full_episode_editing_rules>LONGFORM</full_episode_editing_rules> <shorts_selection_rules>SHORTFORM</shorts_selection_rules>")
    t = long_transcript(80)
    cl = Client(TopicMap=topics(t, [0, 15, 30, 45, 60]))
    tp.run(t, p, cl)
    s = {n: sys for n, sys, _ in cl.prompts}
    assert "editor_thinking_playbook" in s["TopicMap"] and "youtube_style_guide" not in s["TopicMap"] and "LONGFORM" not in s["TopicMap"]
    assert "youtube_style_guide" in s["EpisodeCut"] and "LONGFORM" in s["EpisodeCut"] and "SHORTFORM" not in s["EpisodeCut"] and "tiktok" not in s["EpisodeCut"]
    assert "tiktok_shorts_insights" in s["ReelPlan"] and "SHORTFORM" in s["ReelPlan"] and "LONGFORM" not in s["ReelPlan"] and "youtube_style_guide" not in s["ReelPlan"]


# ------------------------------------------------------------------------------------------------ reels
def _ids(user: str) -> list[str]:
    import re

    return list(dict.fromkeys(re.findall(r"U\d{4,}", user)))


def reel_plan(user: str, n: int = 6, size: int = 5) -> tp.ReelPlan:
    """A hook taken from late in the topic, then pieces in order."""
    ids = _ids(user)
    at = [60, 0, 12, 24, 36, 48][:n]
    roles = ["hook", "setup", "escalation", "escalation", "escalation", "punchline"]
    return tp.ReelPlan(segments=[tp.ReelSegmentOut(from_id=ids[a], to_id=ids[a + size - 1], role=r) for a, r in zip(at, roles)], title_he="רילס", virality=90)


def one_block(t) -> TopicBlock:
    return TopicBlock(id="B01", start=t.words[0].start, end=t.words[-1].end, topic="נושא", w_start=0, w_end=len(t.words) - 1)


def seg(t, a: int, b: int, role: str) -> tp.ReelSegmentOut:
    return tp.ReelSegmentOut(from_id=t.sentences[a].id, to_id=t.sentences[b].id, role=role)


def make(t, *segs, shield=()):
    return tp.assemble_reel(t, tp.ReelPlan(segments=list(segs), virality=90, title_he="א"), one_block(t), list(shield), set(), persona())


def test_a_reel_plays_the_hook_first_without_overlap_and_within_60_to_90_seconds():
    t = long_transcript(10)
    r, why = make(t, seg(t, 0, 4, "setup"), seg(t, 60, 64, "hook"), seg(t, 12, 17, "escalation"), seg(t, 15, 22, "escalation"), seg(t, 40, 44, "punchline"))
    assert why == "" and [s["role"] for s in r["segments"]][0] == "hook" and r["segments"][0]["w_start"] > r["segments"][1]["w_start"]
    used = [i for s in r["segments"] for i in range(s["w_start"], s["w_end"] + 1)]
    assert len(used) == len(set(used)) and 60 <= r["play_sec"] <= 95
    assert float(tb.fraction_from_str(r["duration_sec"])) == pytest.approx(r["play_sec"], abs=0.001)
    assert (r["start"], r["end"]) == (min(s["start"] for s in r["segments"]), max(s["end"] for s in r["segments"]))


@pytest.mark.parametrize("size", [1, 5, 40])
def test_short_and_long_plans_are_fitted_to_the_length(size):
    t = long_transcript(20)
    r, why = make(t, *[seg(t, a, a + size - 1, x) for a, x in ((200, "hook"), (0, "setup"), (50, "escalation"), (100, "escalation"), (150, "punchline"))])
    assert why == "" and 60 <= r["play_sec"] <= 95 and 4 <= len(r["segments"]) <= 10


def test_too_few_segments_are_rejected_and_too_many_are_reduced():
    t = long_transcript(20)
    assert make(t, seg(t, 0, 10, "hook"), seg(t, 20, 30, "punchline"))[1] == "reel_segments"
    r, _ = make(t, *[seg(t, a * 10, a * 10 + 2, "hook" if a == 0 else "punchline" if a == 13 else "escalation") for a in range(14)])
    assert len(r["segments"]) <= 10 and r["segments"][-1]["role"] == "punchline"


def test_a_reel_never_touches_a_sponsor():
    t = long_transcript(10)
    ad = (t.sentences[13].w0 - 1, t.sentences[16].w1 - 1)
    r, _ = make(t, seg(t, 60, 64, "hook"), seg(t, 0, 4, "setup"), seg(t, 12, 20, "escalation"), seg(t, 30, 35, "escalation"), seg(t, 40, 44, "punchline"), shield=[ad])
    assert r and not any(s["w_start"] <= ad[1] and ad[0] <= s["w_end"] for s in r["segments"])


def test_unverifiable_seams_are_marked_and_the_length_rule_survives():
    t = long_transcript(10)
    r, _ = make(t, *[seg(t, a, a + 5, x) for a, x in ((60, "hook"), (0, "setup"), (12, "escalation"), (24, "escalation"), (40, "punchline"))])
    out = tp.check_reel_seams(t, r, one_block(t), [], persona(), Cues())
    assert [m["segment"] for m in out["markers"]] == [1, 2, 3, 4] and {m["category"] for m in out["markers"]} == {"JUMP_CUT_CHECK"}
    assert out["play_sec"] == r["play_sec"]


# ------------------------------------------------------------------------------------------------ schema
def test_decisions_validate_segments_and_keep_their_order():
    s = lambda a, b, r="setup": {"start": a, "end": b, "role": r}  # noqa: E731
    d = Decisions(keeps=[], shorts=[{"id": "Short_01", "start": 0, "end": 1, "segments": [s(50, 60, "hook"), s(10, 20)]}])
    assert [x["start"] for x in d.shorts[0]["segments"]] == [50, 10] and (d.shorts[0]["start"], d.shorts[0]["end"]) == (10, 60)
    for bad in ([s(10, 10)], [s(10, 20), s(15, 30)]):
        with pytest.raises(ValidationError):
            Decisions(keeps=[], shorts=[{"id": "Short_01", "segments": bad}])
    old = {"id": "Short_01", "w_start": 0, "w_end": 9, "keeps": [[0, 9]]}
    assert Decisions(keeps=[], shorts=[old]).shorts == [old] and Decisions(keeps=[]).topic_map == []                    # an old file loads unchanged


def test_sponsor_blocks_of_the_decisions_match_the_map():
    t = long_transcript(50)
    dec, _ = tp.run(t, persona(), Client(TopicMap=topics(t, [0, 20, 22, 40], ads=(1,))))
    ad = next(b for b in dec.topic_map if b.is_sponsor)
    assert dec.sponsor_blocks == [SponsorBlock(w_start=ad.w_start, w_end=ad.w_end)]


# ------------------------------------------------------------------------------------------------ Critic fixes
def test_a_stuck_greedy_drop_takes_the_combination_that_fits():
    b = drop(row(10, 18, 18, 18, 18, 18, prio=[10, 5, 5, 5, 5, 5]))                 # greedy: 100 -> 90 -> 72, then 54 is refused
    assert kept_min(b) == 64 and sum(x.dropped for x in b) == 2


def test_long_silences_count_before_topics_are_dropped():
    """86 min raw with a 6 s pause every 75 s: the pauses go anyway, so the topic budget must not land under the minimum."""
    t = long_transcript(80)
    shift, words = 0.0, []
    for i, w in enumerate(t.words):
        shift += 6.0 if i and i % 150 == 0 else 0.0
        words.append(w.model_copy(update={"start": w.start + shift, "end": w.end + shift}))
    t = t.model_copy(update={"words": words, "sentences": [s.model_copy(update={"start": words[s.w0 - 1].start, "end": words[s.w1 - 1].end}) for s in t.sentences]})
    for n in (6, 8, 10, 12):
        step = t.words[-1].end / MIN / n
        dec, warns = tp.run(t, persona(), Client(TopicMap=topics(t, [i * step for i in range(n)])))
        assert 55 * MIN <= tp.kept_sec(t, dec.keeps) <= 70 * MIN, n
        assert not {"W_EPISODE_UNDER_MIN", "W_EPISODE_OVER_TARGET"} & set(warns)


def test_topics_with_the_same_title_keep_their_own_summary():
    t = long_transcript(80)
    m = topics(t, [0, 20, 40, 60])
    for i, x in enumerate(m.topics):
        x.topic, x.summary_he = "שיחה", f"SUM{i}"
    cl = Client(TopicMap=m)
    tp.run(t, persona(), cl)
    user = next(u for n, _, u in cl.prompts if n == "EpisodeCut")
    assert all(user.count(f"SUM{i}") == 1 for i in range(4))


def test_overlapping_and_zero_length_words_still_give_a_readable_file():
    t = long_transcript(10)
    words = list(t.words)
    a = t.sentences[5].w0 - 1                                                       # its first word starts before the previous one ends
    words[a] = words[a].model_copy(update={"start": words[a - 1].end - 0.1})
    t = t.model_copy(update={"words": words})
    r, why = make(t, seg(t, 60, 66, "hook"), seg(t, 0, 4, "setup"), seg(t, 5, 12, "escalation"), seg(t, 20, 27, "escalation"), seg(t, 40, 46, "punchline"))
    assert why == "" and any(y["start"] < x["end"] for x in r["segments"] for y in r["segments"] if y["w_start"] == x["w_end"] + 1)
    d = Decisions(keeps=[], shorts=[{"id": "Short_01", **r}])
    assert Decisions.model_validate_json(d.model_dump_json()) == d
    z = t.model_copy(update={"words": [w.model_copy(update={"end": w.start}) if i == 0 else w for i, w in enumerate(t.words)]})
    s = tp._refresh(z, {"segments": [{"role": "hook", "w_start": 0, "w_end": 0, "keeps": [[0, 0]]}]}, persona())["segments"][0]
    assert s["end"] > s["start"]


@pytest.mark.parametrize(("cut_sec", "stale", "final_sec", "expected"), [
    (70 * MIN + 1, ["W_EPISODE_OVER_TARGET"], 70 * MIN - 1, set()),                  # trimmed back under the maximum: cleared
    (55 * MIN - 1, ["W_EPISODE_UNDER_MIN"], 55 * MIN + 1, set()),                    # extended back over the minimum: cleared
    (55 * MIN + 1, [], 55 * MIN - 1, {"W_EPISODE_UNDER_MIN"}),                       # a snap crossed the minimum: added
    (70 * MIN - 1, [], 70 * MIN + 1, {"W_EPISODE_OVER_TARGET"}),                     # a snap crossed the maximum: added
])
def test_length_warnings_are_recomputed_after_the_seam_check(monkeypatch, cut_sec, stale, final_sec, expected):
    t = long_transcript(80)

    def keep(sec: float) -> list[Keep]:
        return [Keep(id="K01", w_start=0, w_end=max(i for i, w in enumerate(t.words) if w.end <= sec), confidence="green")]

    def cut(tr, persona, client, blocks, *a, **k):
        return Decisions(mode="auto", keeps=keep(cut_sec), topic_map=blocks), [*stale, "W_LLM_UNKNOWN_ID"]
    seen: list[float] = []

    def snap(tr, dec, *a, **k):
        seen.append(tp.kept_sec(tr, dec.keeps))
        return dec.model_copy(update={"keeps": keep(final_sec)})
    monkeypatch.setattr(tp, "cut_episode", cut)
    monkeypatch.setattr(tp, "check_episode_seams", snap)
    dec, warns = tp.run(t, persona(), Client(TopicMap=topics(t, [0, 20, 40, 60])))
    assert seen == [pytest.approx(cut_sec, abs=1)] and tp.kept_sec(t, dec.keeps) == pytest.approx(final_sec, abs=1)
    assert {w for w in warns if w.startswith("W_EPISODE_")} == expected
    assert "W_LLM_UNKNOWN_ID" in warns                                               # other warnings are left alone
