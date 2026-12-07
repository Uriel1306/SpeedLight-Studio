"""Rich catalog metadata, AI auto-rating with editor overrides + budget cap, contrastive few-shot pack."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import budget, channel as ch, channel_scrape as cs, channel_style as st


def _res(text="", rc=0, err=""):
    return NS(text=text, returncode=rc, stderr=err.encode())


def test_metadata_top_comments_and_engagement_are_extracted_and_never_fail_a_video():
    info = {"title": "T", "thumbnail": "https://i/x.jpg", "upload_date": "20260101", "view_count": 2000, "like_count": 100, "comment_count": 9, "repost_count": 4,
            "comments": [{"text": "low", "like_count": 1}, {"text": " best  one ", "like_count": 50}] + [{"text": f"c{i}", "like_count": 2} for i in range(20)]}
    m = cs.meta_from_info(info, "tiktok")
    assert m["engagement_rate"] == 0.05 and m["share_count"] == 4 and m["thumbnail_url"] == "https://i/x.jpg"
    assert m["top_comments"][0] == "best one" and len(m["top_comments"]) == cs.MAX_COMMENTS
    bare = cs.meta_from_info({}, "youtube")                                  # comments disabled / counters hidden
    assert bare["top_comments"] == [] and bare["engagement_rate"] is None and bare["view_count"] is None
    item = cs._youtube_item("v1", None, lambda cmd, **k: _res(json.dumps(info)))
    assert item["like_count"] == 100 and item["platform"] == "youtube" and "--write-comments" in cs._YT_ARGS


def test_median_relative_performance_per_platform():
    ch.append_catalog("youtube", {"id": "a", "view_count": 100, "engagement_rate": 0.01})
    ch.append_catalog("youtube", {"id": "b", "view_count": 300, "engagement_rate": 0.03})
    ch.append_catalog("youtube", {"id": "c", "view_count": 1000, "engagement_rate": 0.02})
    ch.append_catalog("tiktok", {"id": "t", "view_count": 50})
    by = {i["id"]: i for i in ch.catalog_all()}
    assert ch.median([100, 300, 1000]) == 300 and ch.median([1, 3]) == 2.0 and ch.median([]) == 0.0
    assert by["b"]["rel_views"] == 1.0 and by["c"]["rel_views"] == 3.33 and by["t"]["rel_views"] == 1.0 and by["b"]["rel_engagement"] == 1.5


class FakeAi:
    def __init__(self):
        self.calls = 0
        self.prompts = []

    def generate(self, system, user, schema, **kw):
        self.calls += 1
        self.prompts.append(user)
        ids = [ln[1:ln.index("]")] for ln in user.splitlines() if ln.startswith("[")]
        return st.RatingBatch(items=[st.VideoRating(id=i, ai_rating=4, ai_explanation=f"הסבר {i}") for i in ids])


def test_ai_rating_batches_skips_rated_and_never_overwrites_editor_fields():
    for n in range(5):
        ch.append_catalog("youtube", {"id": f"y{n}", "title": f"כותרת {n}", "view_count": 100 * (n + 1)})
    assert ch.set_editor_rating("youtube", "y0", 2, "הערה שלי", set_note=True)
    ai = FakeAi()
    out = st.rate_catalog(ai, batch=2)
    assert ai.calls == 2 and out == {"rated": 4, "remaining": 0}              # y0 is editor-rated: not sent to the AI
    assert "[y0]" not in "".join(ai.prompts)
    by = {i["id"]: i for i in ch.catalog_all()}
    assert by["y1"]["ai_rating"] == 4 and by["y0"].get("ai_rating") is None
    assert ch.effective_rating(by["y0"]) == 2 and ch.effective_rating(by["y1"]) == 4
    ch.set_editor_rating("youtube", "y1", 1, None, set_note=False)           # editor overrides the AI; the AI text stays
    ch.append_catalog("youtube", {"id": "y1", "title": "re-scraped", "view_count": 7})   # a re-sync must keep every rating field
    y1 = {i["id"]: i for i in ch.catalog_all()}["y1"]
    assert y1["title"] == "re-scraped" and y1["editor_rating"] == 1 and y1["ai_rating"] == 4 and ch.effective_rating(y1) == 1
    assert st.rate_catalog(FakeAi()) == {"rated": 0, "remaining": 0}


def test_ai_rating_stops_on_the_budget_cap_and_keeps_the_batches_already_rated(monkeypatch):
    import sys
    import types

    from podcast_engine.intelligence import llm_client as lc

    for n in range(4):
        ch.append_catalog("tiktok", {"id": f"t{n}", "title": f"ט{n}"})
    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setitem(sys.modules, "google.genai", types.ModuleType("google.genai"))
    sys.modules["google"].genai = sys.modules["google.genai"]
    calls = {"n": 0}

    class Models:
        def generate_content(self, **kw):
            calls["n"] += 1
            ids = [ln[1:ln.index("]")] for ln in kw["contents"].splitlines() if ln.startswith("[")]
            body = json.dumps({"items": [{"id": i, "ai_rating": 5, "ai_explanation": "x"} for i in ids]})
            return NS(text=body, prompt_feedback=None, candidates=[NS(finish_reason="STOP", safety_ratings=[])],
                      usage_metadata=NS(prompt_token_count=1_000_000, candidates_token_count=0, thoughts_token_count=0))

    monkeypatch.setattr(lc.GeminiClient, "_client", lambda self: NS(models=Models()))
    monkeypatch.setattr(lc.GeminiClient, "_config", lambda self, *a: None)
    budget.set_cap(1.0)                                                      # the first batch alone costs ₪1.11
    client = lc.GeminiClient(allow_cloud=True, api_key="K", model="gemini-2.5-flash")
    with pytest.raises(EngineError) as ei:
        st.rate_catalog(client, batch=2)
    assert ei.value.code == "E_BUDGET_CAP_REACHED" and calls["n"] == 1
    assert sum(1 for i in ch.catalog_all() if i.get("ai_rating")) == 2       # the first batch survived


def test_contrastive_pack_puts_the_editors_ratings_first_and_feeds_the_decide_context():
    for n, (r, ed) in enumerate([(5, False), (5, True), (4, False), (4, False), (5, False), (4, False), (4, False), (1, False), (2, True), (2, False), (1, False)]):
        ch.append_catalog("tiktok", {"id": f"t{n}", "title": f"שורט {n}", "view_count": 1000 * (n + 1), "engagement_rate": 0.05,
                                     **({"editor_rating": r, "editor_note": f"עורכת {n}"} if ed else {"ai_rating": r, "ai_explanation": f"AI {n}"})})
    pack = st.contrastive_pack()
    win, lose = pack.split("פחות הצליחו:")
    assert win.count("\n- ") == 5 and lose.count("\n- ") == 3                  # 5 winners, 3 underperformers
    assert win.index("[העורכת] ״שורט 1״") < win.index("שורט 0")                 # editor-rated winner leads
    assert lose.index("[העורכת] ״שורט 8״") < lose.index("שורט 7")
    assert "מעורבות 5.0%" in pack and "עורכת 1" in pack
    assert pack in st.channel_context()                                       # ...and that is what stage-decide injects
    assert st.stamp()
