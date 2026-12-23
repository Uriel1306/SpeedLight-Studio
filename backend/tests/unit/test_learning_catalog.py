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
    assert ai.calls == 2 and out == {"rated": 4, "remaining": 0, "waiting": 0}              # y0 is editor-rated: not sent to the AI
    assert "[y0]" not in "".join(ai.prompts)
    by = {i["id"]: i for i in ch.catalog_all()}
    assert by["y1"]["ai_rating"] == 4 and by["y0"].get("ai_rating") is None
    assert ch.effective_rating(by["y0"]) == 2 and ch.effective_rating(by["y1"]) == 4
    ch.set_editor_rating("youtube", "y1", 1, None, set_note=False)           # editor overrides the AI; the AI text stays
    ch.append_catalog("youtube", {"id": "y1", "title": "re-scraped", "view_count": 7})   # a re-sync must keep every rating field
    y1 = {i["id"]: i for i in ch.catalog_all()}["y1"]
    assert y1["title"] == "re-scraped" and y1["editor_rating"] == 1 and y1["ai_rating"] == 4 and ch.effective_rating(y1) == 1
    assert st.rate_catalog(FakeAi()) == {"rated": 0, "remaining": 0, "waiting": 0}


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
    budget.set_cap(1.0)                                                      # the first batch alone costs ₪1.11   # paid-only model: a free-tier name on an untyped key is ₪0 by design
    client = lc.GeminiClient(allow_cloud=True, api_key="K", model="gemini-2.5-pro")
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
    assert win.count("\n- ") == 4 and lose.count("\n- ") == 2                  # compact: 4 winners, 2 underperformers
    assert win.index("[העורכת] ״שורט 1״") < win.index("שורט 0")                 # editor-rated winner leads
    assert lose.index("[העורכת] ״שורט 8״") < lose.index("שורט 7")
    assert "מעורבות 5.0%" in pack and "עורכת 1" in pack
    assert pack in st.channel_context()                                       # ...and that is what stage-decide injects
    assert st.stamp()


# --------------------------------------------------------------------------- M23: full metadata, duration, forced refresh, guides
TT_PL = "https://www.tiktok.com/@einatholland/playlist/%D7%9C%D7%9E%D7%99%20%D7%90%D7%9B%D7%A4%D7%AA-7674155325377366805"


def _tt_json(ids):
    return json.dumps({"itemList": [{"id": i, "desc": f"d{i}", "author": {"uniqueId": "a"}, "createTime": 1767571200, "video": {"duration": 31, "cover": f"https://c/{i}.jpg"},
                                      "stats": {"playCount": 2000, "diggCount": 100, "commentCount": 7, "shareCount": 3}} for i in ids], "hasMore": False})


def test_duration_default_thumbnail_and_youtube_html_metrics():
    assert cs.meta_from_info({"duration": 61.4}, "youtube")["duration_sec"] == 61 and cs.meta_from_info({}, "youtube")["duration_sec"] is None
    html = ('<script>var ytInitialPlayerResponse = {"videoDetails": {"videoId": "abc", "title": "כותרת", "shortDescription": "תיאור", "viewCount": "4000", "lengthSeconds": "125"}};</script>'
            '<script>var ytInitialData = {"x": {"likeCount": "200"}, "commentCount": "1,234", "uploadDate": "2026-01-05"};</script>')
    d = cs.youtube_watch_meta("abc", lambda u: html)
    assert (d["duration"], d["like_count"], d["comment_count"], d["upload_date"]) == (125, 200, 1234, "20260105")
    item = cs._youtube_item("abc", None, lambda cmd, **k: _res("", 1, "Sign in to confirm you're not a bot"), fetch=lambda u: html)       # yt-dlp blocked -> HTML only
    assert item["duration_sec"] == 125 and item["engagement_rate"] == 0.05 and item["upload_date"] == "20260105"
    assert item["thumbnail_url"] == "https://i.ytimg.com/vi/abc/hqdefault.jpg"                               # default when nothing else provides one


def test_tiktok_json_stats_fill_what_yt_dlp_lacks():
    entries = cs.list_playlist(TT_PL, None, fetch=lambda u: _tt_json(["760000000000000001"]))
    meta = entries[0]["meta"]
    assert meta == {"platform": "tiktok", "view_count": 2000, "like_count": 100, "comment_count": 7, "share_count": 3, "upload_date": "20260105", "duration_sec": 31,
                    "thumbnail_url": "https://c/760000000000000001.jpg", "engagement_rate": 0.05}


class FakeMd:
    def __init__(self, fail_for=()):
        self.fail_for, self.prompts = fail_for, []

    def generate(self, system, user, schema, **kw):
        self.prompts.append(user)
        if any(k in system for k in self.fail_for):
            raise EngineError("E_API_OVERLOADED")
        return st.MdDoc(markdown="# מדריך")


def test_tiktok_guide_is_written_even_when_the_youtube_guide_fails_and_uses_metrics():
    ch.append_catalog("youtube", {"id": "y", "title": "פרק"})
    ch.append_catalog("tiktok", {"id": "t", "title": "שורט", "transcript": "", "description": "תיאור בלבד", "view_count": 5000, "engagement_rate": 0.04})
    ai = FakeMd(fail_for=(st.YT_SYSTEM[:20],))
    with pytest.raises(EngineError):
        st.synthesize(ai)
    assert (ch.ci_dir() / "tiktok_shorts_insights.md").is_file() and (ch.ci_dir() / "editor_thinking_playbook.md").is_file()
    assert not (ch.ci_dir() / "youtube_style_guide.md").is_file()
    assert "מעורבות 4.0%" in ai.prompts[-2] and "5000 צפיות" in ai.prompts[-2] and "תיאור בלבד" in ai.prompts[-2]       # empty transcript: still a useful row
    assert st.synthesize(FakeMd()) == ["youtube_style_guide", "tiktok_shorts_insights", "editor_thinking_playbook"]


def test_force_refresh_updates_every_item_keeps_transcripts_and_ratings_and_only_fills_empty_ones(tmp_path):
    ch.save_sources([TT_PL])
    ch.append_catalog("youtube", {"id": "y1", "title": "פרק", "view_count": 1, "meta_v": 2, "editor_rating": 3, "editor_note": "שלי", "ai_rating": 5})
    ch.append_catalog("tiktok", {"id": "760000000000000001", "title": "א", "transcript": "תמלול קיים", "text_source": "subtitles", "meta_v": 2, "editor_rating": 1})
    ch.append_catalog("tiktok", {"id": "760000000000000002", "title": "ב", "transcript": "", "url": "https://www.tiktok.com/@a/video/760000000000000002", "meta_v": 2})
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        if "--write-subs" in cmd:                                                   # tiktok: empty-transcript item only
            from pathlib import Path

            (Path(cmd[cmd.index("-o") + 1]).parent / "v.he.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nטקסט חדש\n", encoding="utf-8")
            return _res(json.dumps({"title": "ב"}))                    # yt-dlp has no counters: the playlist JSON provides them
        return _res(json.dumps({"title": "פרק", "view_count": 5000, "like_count": 250, "comment_count": 12, "duration": 600, "upload_date": "20260102",
                                "thumbnail": "https://t/y1.jpg", "comments": [{"text": "מעולה", "like_count": 3}]}))

    n = cs.backfill_metadata(force=True, runner=runner, fetch=lambda u: _tt_json(["760000000000000001", "760000000000000002"]), sleep=lambda s: None)
    assert n == 3
    by = {i["id"]: i for i in ch.catalog_all()}
    y = by["y1"]
    assert (y["view_count"], y["like_count"], y["duration_sec"], y["upload_date"], y["thumbnail_url"], y["top_comments"]) == (5000, 250, 600, "20260102", "https://t/y1.jpg", ["מעולה"])
    assert y["engagement_rate"] == 0.05 and y["editor_rating"] == 3 and y["editor_note"] == "שלי" and y["ai_rating"] == 5
    t1, t2 = by["760000000000000001"], by["760000000000000002"]
    assert t1["transcript"] == "תמלול קיים" and t1["text_source"] == "subtitles" and t1["editor_rating"] == 1       # never overwritten
    assert (t1["view_count"], t1["duration_sec"], t1["share_count"], t1["thumbnail_url"]) == (2000, 31, 3, "https://c/760000000000000001.jpg")
    assert t2["transcript"] == "טקסט חדש" and t2["view_count"] == 2000 and t2["meta_v"] == cs.META_VERSION           # the empty one got its transcript
    assert sum("--write-subs" in c for c in calls) == 1                                                             # only that item was transcribed
    assert cs.backfill_metadata(runner=runner, fetch=lambda u: _tt_json([]), sleep=lambda s: None) == 0             # nothing stale, nothing empty: a normal sync does nothing


def test_reset_ai_ratings_keeps_metadata_and_editor_fields_unless_asked():
    ch.append_catalog("youtube", {"id": "y1", "title": "פרק 3 · א", "view_count": 100, "top_comments": ["ס"], "transcript": "t"})
    ch.append_catalog("tiktok", {"id": "t1", "title": "פרק 3 · שורט", "view_count": 50})
    st.rate_catalog(FakeAi())
    ch.set_editor_rating("youtube", "y1", 2, "הערה", set_note=True)
    before = st.stamp() if hasattr(st, "stamp") else None
    assert st.reset_ai_ratings() == 2
    by = {i["id"]: i for i in ch.catalog_all()}
    assert "ai_rating" not in by["y1"] and "ai_explanation" not in by["t1"] and by["y1"]["editor_rating"] == 2 and by["y1"]["editor_note"] == "הערה"
    assert by["y1"]["transcript"] == "t" and by["y1"]["top_comments"] == ["ס"] and by["y1"]["view_count"] == 100
    if before is not None:
        assert st.stamp() != before                                                   # the decide cache key moved
    assert st.reset_ai_ratings(True) == 1 and "editor_rating" not in {i["id"]: i for i in ch.catalog_all()}["y1"]


def test_rating_prompt_carries_timeline_neighbours_cross_platform_note_and_comment_sample_hint():
    for n in range(5):
        ch.append_catalog("youtube", {"id": f"y{n}", "title": f"פרק {n} · כותרת", "upload_date": f"2026010{n + 1}", "view_count": 100 * (n + 1), "engagement_rate": 0.01 * (n + 1)})
    ch.append_catalog("tiktok", {"id": "t2", "title": "פרק 2 · שורט", "upload_date": "20260103", "view_count": 10})
    ai = FakeAi()
    st.rate_catalog(ai, batch=10)
    p = "\n".join(ai.prompts)
    assert "יחסית לפרקים סמוכים" in p and "שורט טיקטוק תואם לפרק 2" in p and "12" in st.RATE_SYSTEM
    assert "השפעת טיקטוק: 1 שורטים" in p                                              # the TikTok published within the window of y2 (same day)


def test_stalled_job_is_released_with_a_clear_error_and_can_be_retried_at_once():
    import threading
    import time

    from podcast_engine.core.procs import CancelToken
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as m

    out: list[dict] = []
    e = Engine(out.append)
    e.stall_sec, e.watch_poll_sec = 0.05, 0.02
    gate = threading.Event()
    t = threading.Thread(target=lambda: gate.wait(5), daemon=True)
    t.start()
    tok = CancelToken()
    with e._job_lock:
        e._import = (tok, t)
    e._watch(m.RateCatalogVideos(id="r1"), tok, t)
    for _ in range(200):
        if e._import is None and any(o.get("code") == "E_JOB_STALLED" for o in out):
            break
        time.sleep(0.02)
    gate.set()
    assert e._import is None and tok.is_set()
    assert any(o.get("type") == "error" and o.get("code") == "E_JOB_STALLED" and o.get("re") == "r1" for o in out)
    ch.append_catalog("youtube", {"id": "y", "title": "x"})
    e.on_reset_ai_ratings(m.ResetAiRatings(id="r2"))                   # the lock is free: the user can act immediately


def test_reset_ai_insights_clears_ratings_and_guides_but_keeps_metadata_keys_caps_and_ledger():
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as m

    ch.append_catalog("youtube", {"id": "y1", "title": "פרק 3 · א", "url": "https://y/1", "view_count": 100, "duration_sec": 60, "upload_date": "20260101", "transcript": "t"})
    ch.append_catalog("tiktok", {"id": "t1", "title": "פרק 3 · שורט", "view_count": 50})
    st.rate_catalog(FakeAi())
    ch.set_editor_rating("youtube", "y1", 2, "הערה", set_note=True)
    for g in ch.GUIDES:
        ch.write_guide(g, "תוכן")
    ch.write_state({"u": {"last_synced_at": "2026-01-01T00:00:00Z", "seen_video_ids": ["y1"]}})
    entries = [{"id": "a", "key": "AIza-free", "tier": "free", "label": "f", "cap_ils": 0.0}, {"id": "b", "key": "AIza-paid", "tier": "paid", "label": "p", "cap_ils": 12.5}]
    before_keys = json.loads(json.dumps(entries))
    budget.set_cap(35, 4.0)
    budget.record("gemini-2.5-flash", 100_000, 10_000, is_paid_key=True, key_fp="fpA")
    ledger_before = budget.read()
    assert ledger_before["spent_ils"] > 0 and ledger_before["cap_ils"] == 35

    emitted = []
    eng = NS(gemini_entries=entries, _job_lock=__import__("threading").RLock(), _job=None, _import=None, _cleaning=False,
             _emit_catalog=lambda c=None: emitted.append("catalog"), _emit_intelligence=lambda c=None: emitted.append("status"), ack=lambda c: emitted.append("ack"))
    Engine.on_reset_ai_insights(eng, m.ResetAiInsights(id="r1"))

    by = {i["id"]: i for i in ch.catalog_all()}
    assert set(by) == {"y1", "t1"} and by["y1"]["title"] == "פרק 3 · א" and by["y1"]["url"] == "https://y/1" and by["y1"]["view_count"] == 100
    assert by["y1"]["duration_sec"] == 60 and by["y1"]["upload_date"] == "20260101" and by["y1"]["editor_rating"] == 2
    assert all("ai_rating" not in i and "ai_explanation" not in i and "ai_rated_at" not in i for i in by.values())
    assert all(not f["exists"] and f["mtime"] is None for f in ch.file_status())
    assert len(st.unrated()) == 1                                         # t1 is eligible for "דרג ונתח עם AI" again
    assert ch.read_state()["u"]["last_synced_at"] == "2026-01-01T00:00:00Z"
    assert eng.gemini_entries == before_keys and budget.read() == ledger_before
    assert emitted == ["catalog", "status", "ack"]
