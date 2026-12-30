"""M19: Channel Style Intelligence (sources, delta sync, TikTok 2-tier text, synthesis, title ideas)."""
from __future__ import annotations

import json
import random
from types import SimpleNamespace as NS

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import channel as ch
from podcast_engine.intelligence import channel_scrape as cs
from podcast_engine.intelligence import channel_style as sty

YT = "https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"
TT = "https://www.tiktok.com/@einatholland/playlist/%D7%9C%D7%9E%D7%99%20%D7%90%D7%9B%D7%A4%D7%AA-7674155325377366805"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(cs, "_base", lambda: ["yt-dlp"])


def res(out="", rc=0, err=""):
    return NS(text=out, returncode=rc, stderr=err.encode())


def test_urls_are_normalised_and_the_platform_detected():
    assert ch.normalize_url("https://www.youtube.com/watch?v=abc&list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I&index=3") == ("youtube", YT)
    assert ch.normalize_url("https://youtu.be/x?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I") == ("youtube", YT)
    assert ch.normalize_url(TT + "?is_from_webapp=1&sender_device=pc#frag") == ("tiktok", TT)
    for bad in ("https://www.youtube.com/watch?v=abc", "https://www.tiktok.com/@a/video/1", "https://evil.example/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I", "ftp://youtube.com"):
        with pytest.raises(EngineError):
            ch.normalize_url(bad)


def test_there_are_no_built_in_sources_and_the_saved_ones_are_editable():
    assert ch.read_sources() == [] and not (ch.ci_dir() / "sources.json").exists()      # a read never writes
    ch.save_sources([TT, YT])
    assert ch.read_sources() == [TT, YT]
    ch.save_sources([YT, YT + "&x=1", "https://www.youtube.com/watch?v=q&list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"])
    assert ch.read_sources() == [YT]                                             # normalised + de-duplicated
    with pytest.raises(EngineError):
        ch.save_sources([YT, "https://example.com"])
    assert ch.read_sources() == [YT]                                             # a refused save changes nothing


def test_delta_uses_seen_ids_not_counts_and_gives_up_on_repeat_failures():
    st = {"seen_video_ids": ["a", "b"], "failed": {"c": 3, "d": 1}}
    assert ch.delta(["a", "b", "c", "d", "e", "e"], st) == ["d", "e"]


def _yt_runner(entries, calls):
    def runner(cmd, **kw):
        calls.append(cmd)
        if "--flat-playlist" in cmd:
            return res(json.dumps({"entries": [{"id": i, "url": f"https://youtu.be/{i}", "title": i} for i in entries]}))
        vid = cmd[-1].split("v=")[-1]
        if vid == "bad":
            return res("", 1, "HTTP Error 403")
        return res(json.dumps({"title": f"T{vid}", "description": f"D{vid}", "upload_date": "20260101", "view_count": 5, "webpage_url": cmd[-1]}))
    return runner


def test_incremental_sync_processes_only_new_ids_checkpoints_and_skips_bad_videos():
    ch.save_sources([YT])
    calls: list = []
    out = cs.sync(runner=_yt_runner(["v1", "bad", "v2"], calls), sleep=lambda s: None)
    assert out["new"] == 2 and out["failed"] == 1 and out["youtube"] == 2
    assert not any("--no-skip-download" in c or "-f" in c for c in calls)          # metadata only: never a media format
    assert all("--skip-download" in c for c in calls if "--flat-playlist" not in c)
    assert {i["id"] for i in ch.read_catalog("youtube")} == {"v1", "v2"}
    assert ch.read_state()[YT]["seen_video_ids"] == ["v1", "v2"] and ch.read_state()[YT]["last_count"] == 3
    calls.clear()
    again = cs.sync(runner=_yt_runner(["v1", "v2"], calls), sleep=lambda s: None)
    assert again["up_to_date"] is True and again["he_message"] == "הכול מעודכן — אין סרטונים חדשים"
    assert len(calls) == 1 and "--flat-playlist" in calls[0]                       # only the fast listing ran
    calls.clear()
    third = cs.sync(runner=_yt_runner(["v1", "v2", "v3"], calls), sleep=lambda s: None)
    assert third["new"] == 1 and [c[-1] for c in calls if "--flat-playlist" not in c] == ["https://www.youtube.com/watch?v=v3"]


def test_an_interrupted_sync_resumes_where_it_stopped():
    from podcast_engine.core.procs import CancelToken

    ch.save_sources([YT])
    tok, base = CancelToken(), _yt_runner(["v1", "v2", "v3"], [])

    def runner(cmd, **kw):
        r = base(cmd, **kw)
        if "--flat-playlist" not in cmd and cmd[-1].endswith("v1"):
            tok.cancel()                                                            # the user cancels while v1 is being stored
        return r
    with pytest.raises(Exception):
        cs.sync(cancel=tok, runner=runner, sleep=lambda s: None)
    assert ch.read_state()[YT]["seen_video_ids"] == ["v1"]
    out = cs.sync(runner=_yt_runner(["v1", "v2", "v3"], []), sleep=lambda s: None)
    assert out["new"] == 2


def test_tiktok_uses_subtitles_first_then_audio_only_whisper_and_deletes_the_temp_audio(tmp_path):
    ch.save_sources([TT])
    temp_audio: list = []

    def runner(cmd, **kw):
        out = cmd[cmd.index("-o") + 1]
        folder = __import__("pathlib").Path(out).parent
        if "--write-subs" in cmd:
            if cmd[-1].endswith("/1"):
                (folder / "v.he.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nשלום <c>לכולם</c>\n\n00:00:02.000 --> 00:00:03.000\nשלום לכולם\n", encoding="utf-8")
            return res(json.dumps({"title": "כותרת", "view_count": 9, "duration": 20, "webpage_url": cmd[-1]}))
        (folder / "audio.m4a").write_bytes(b"x")                                    # tier 2: audio only
        temp_audio.append(folder / "audio.m4a")
        return res("")

    seen = {}

    def transcribe(audio, work, cancel, beam):
        seen["beam"] = beam
        return [{"text": "טקסט"}, {"text": "מוויספר"}], 5.0

    listing = json.dumps({"itemList": [{"id": "1", "author": {"uniqueId": "a"}}, {"id": "2", "author": {"uniqueId": "a"}}], "hasMore": False})
    out = cs.sync(runner=runner, transcribe=transcribe, sleep=lambda s: seen.setdefault("sleeps", []).append(s), rng=random.Random(1), fetch=lambda u: listing)
    items = {i["id"]: i for i in ch.read_catalog("tiktok")}
    assert out["tiktok"] == 2
    assert items["1"]["transcript"] == "שלום לכולם" and items["1"]["text_source"] == "subtitles"
    assert items["2"]["transcript"] == "טקסט מוויספר" and items["2"]["text_source"] == "whisper" and seen["beam"] == 1
    assert temp_audio and not temp_audio[0].exists()                                # deleted straight away
    assert all(1.0 <= s <= 2.0 for s in seen["sleeps"]) and len(seen["sleeps"]) == 1  # polite jitter between TikTok items


class FakeClient:
    def __init__(self):
        self.calls = []

    def generate(self, system, user, schema, **kw):
        self.calls.append(schema.__name__)
        if schema is sty.MdDoc:
            return sty.MdDoc(markdown="# תמצית\n- נקודה")
        return sty.IdeasOut(episode_title_ideas=["א", "ב", "ג", "ד", "ה", "ו", "א"], youtube_description="תקציר\nקרדיטים",
                            short_title_ideas=[sty.ShortIdeas(short_id="Short_01", title_ideas=["x", "y", "z"])])


def test_synthesis_writes_the_three_guides_and_the_decide_prompt_gets_a_compact_block():
    from podcast_engine.intelligence import auto_edit
    from podcast_engine.models.persona import Persona

    assert sty.channel_context() == ""                                              # nothing learned yet: no prompt tokens spent
    ch.append_catalog("youtube", {"id": "a", "title": "כותרת", "description": "תיאור", "view_count": 3, "upload_date": "20260101"})
    ch.append_catalog("tiktok", {"id": "t", "title": "טיק", "transcript": "טקסט", "view_count": 1})
    c = FakeClient()
    assert sty.synthesize(c) == ["youtube_style_guide", "tiktok_shorts_insights", "editor_thinking_playbook"]
    assert all((ch.ci_dir() / f"{g}.md").is_file() for g in ch.GUIDES)
    ctx = sty.channel_context()
    assert "סגנון כותרות" not in ctx and "תובנות שורטס" in ctx and len(ctx) < 2600         # the style guide serves title ideas only, not every cut window
    assert ctx in auto_edit.persona_block(Persona(show={"name": "ש"}))


def test_title_ideas_follow_the_configured_counts_and_render_to_the_export_file():
    from podcast_engine.models.persona import Persona
    from podcast_engine.models.timeline import Decisions

    p = Persona(show={"name": "ש"})
    assert (p.shorts.episode_title_ideas_count, p.shorts.short_title_ideas_count) == (5, 2)
    dec = Decisions(keeps=[], shorts=[{"id": "Short_01", "title_he": "כותרת"}], chapters=[])
    tr = NS(sentences=[NS(text="משפט")] * 3)
    ideas = sty.generate_ideas(FakeClient(), p, tr, dec)
    assert ideas.episode_title_ideas == ["א", "ב", "ג", "ד", "ה"]                    # de-duplicated and capped at N
    assert ideas.short_title_ideas[0].title_ideas == ["x", "y"]                       # capped at M
    sty.apply_ideas(dec, ideas)
    assert dec.shorts[0]["title_ideas"] == ["x", "y"] and dec.youtube_description.startswith("תקציר")
    txt = sty.render_titles_txt(dec)
    assert "1. א" in txt and "Short_01 — כותרת" in txt and "  • x" in txt and "תקציר ליוטיוב" in txt
    assert sty.generate_ideas(None, p, tr, dec) is None                               # local-only: no call


def test_the_viewer_reads_guides_and_the_scraped_catalog_read_only():
    ch.write_guide("youtube_style_guide", "# מדריך")
    ch.append_catalog("tiktok", {"id": "t", "title": "כותרת", "transcript": "ת" * 900, "url": "u", "text_source": "whisper"})
    assert ch.read_file("youtube_style_guide")["text"].startswith("# מדריך")
    items = ch.read_file("catalog")["items"]
    assert items[0]["platform"] == "tiktok" and len(items[0]["preview"]) == 400 and items[0]["source"] == "whisper"
    with pytest.raises(EngineError):
        ch.read_file("../../etc/passwd")
    with pytest.raises(EngineError):
        ch.write_guide("other", "x")


def test_ipc_status_save_and_read_commands():
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as m

    out: list[dict] = []
    e = Engine(out.append)
    ch.save_sources([TT, YT])
    e.handle(m.GetIntelligenceStatus(id="1"))
    st = next(x for x in out if x["type"] == "intelligence_status")
    assert [s["platform"] for s in st["sources"]] == ["tiktok", "youtube"] and st["busy"] is False
    assert [f["name"] for f in st["files"]] == list(ch.GUIDES)
    e.handle(m.SavePlaylistSources(id="2", urls=[YT + "&junk=1"]))
    assert [s["url"] for s in out[-2]["sources"]] == [YT] if out[-1]["type"] == "ack" else [s["url"] for s in out[-1]["sources"]] == [YT]
    e.handle(m.SavePlaylistSources(id="3", urls=["https://example.com/x"]))
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_INVALID_ARGUMENT"
    e.handle(m.ReadIntelligenceFile(id="4", name="catalog"))
    assert out[-1]["type"] == "intelligence_file" and out[-1]["items"] == []


# --------------------------------------------------------------------------- M20 backend fixes
@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def boom(url, *a, **k):
        raise OSError("network disabled in tests")

    monkeypatch.setattr(cs, "_http_get", boom)
    monkeypatch.setattr(cs.list_playlist, "__defaults__", (cs.run, boom))
    monkeypatch.setattr(cs._youtube_item, "__defaults__", (boom,))
    monkeypatch.setattr(cs.sync, "__kwdefaults__", {**cs.sync.__kwdefaults__, "fetch": boom})


TT_PL = "https://www.tiktok.com/@einatholland/playlist/%D7%9C%D7%9E%D7%99%20%D7%90%D7%9B%D7%A4%D7%AA-7674155325377366805"


def test_tiktok_playlist_mix_id_is_extracted_and_listed_through_the_web_json():
    assert cs.tiktok_mix_id(TT_PL) == ("einatholland", "7674155325377366805")
    assert cs.tiktok_mix_id("https://www.youtube.com/playlist?list=PLabc") is None
    seen: list[str] = []

    def fetch(u):
        seen.append(u)
        page = 1 if "cursor=0" in u else 2
        return json.dumps({"itemList": [{"id": f"76000000000000000{page}", "desc": f"d{page}", "author": {"uniqueId": "einatholland"}}], "hasMore": page == 1, "cursor": 30})

    out = cs.list_playlist(TT_PL, None, fetch=fetch)
    assert [e["id"] for e in out] == ["760000000000000001", "760000000000000002"]
    assert out[0]["url"] == "https://www.tiktok.com/@einatholland/video/760000000000000001"
    assert all("mixId=7674155325377366805" in u for u in seen)


def test_tiktok_playlist_falls_back_to_the_html_then_fails_gracefully_when_blocked():
    def fetch(u):
        if "item_list" in u:
            raise OSError("blocked")
        return '<script id="SIGI_STATE">{"x":"/@einatholland/video/7600000000000000011"}</script>'

    assert [e["id"] for e in cs.list_playlist(TT_PL, None, fetch=fetch)] == ["7600000000000000011"]
    with pytest.raises(EngineError) as ei:
        cs.list_playlist(TT_PL, None, fetch=lambda u: (_ for _ in ()).throw(OSError("403")))
    assert ei.value.code == "E_DOWNLOAD_BLOCKED"


def test_youtube_bot_check_falls_back_to_the_public_watch_page_description():
    html = 'x<script>var ytInitialPlayerResponse = {"videoDetails": {"title": "כותרת", "shortDescription": "תיאור מלא", "viewCount": "42"}};</script>'

    def runner(cmd, **kw):
        assert "youtube:player_client=android,web" in cmd
        return res("", 1, "Sign in to confirm you're not a bot. Use --cookies-from-browser or --cookies for the authentication")

    item = cs._youtube_item("abc", None, runner, fetch=lambda u: html)
    assert item["title"] == "כותרת" and item["description"] == "תיאור מלא" and item["view_count"] == 42
    with pytest.raises(EngineError):
        cs._youtube_item("abc", None, runner, fetch=lambda u: "<html>consent</html>")


def test_ideas_retry_once_on_a_fresh_client_after_a_rate_limit_and_never_on_other_errors(monkeypatch):
    from podcast_engine.core.errors import EngineError
    from podcast_engine.intelligence import auto_edit
    from podcast_engine.models.persona import Persona
    from podcast_engine.models.timeline import Decisions
    from podcast_engine.pipeline import titles

    class Limited:
        def generate(self, *a, **k):
            raise EngineError("E_API_RATE_LIMIT")

    class Broken:
        def generate(self, *a, **k):
            raise EngineError("E_API_AUTH")

    p = Persona(show={"name": "ש"})
    dec = Decisions(keeps=[], shorts=[{"id": "Short_01", "title_he": "כותרת"}], chapters=[])
    tr = NS(sentences=[NS(text="משפט")] * 3)
    slept: list[float] = []
    monkeypatch.setattr(auto_edit, "client_for", lambda ctx, persona: FakeClient())
    ideas = titles.generate_with_retry(None, Limited(), p, tr, dec, sleep=slept.append)
    assert ideas.episode_title_ideas and slept == [titles.RETRY_AFTER_SEC]
    slept.clear()
    with pytest.raises(EngineError) as ei:
        titles.generate_with_retry(None, Broken(), p, tr, dec, sleep=slept.append)
    assert ei.value.code == "E_API_AUTH" and slept == []


def test_sync_propagates_ytdlp_missing_without_poisoning_failed_state(monkeypatch):
    def missing_base():
        raise EngineError("E_YTDLP_MISSING")

    monkeypatch.setattr(cs, "_base", missing_base)
    # 1) Playlist listing raises E_YTDLP_MISSING immediately
    ch.save_sources([YT])
    with pytest.raises(EngineError) as ei:
        cs.sync(sleep=lambda s: None)
    assert ei.value.code == "E_YTDLP_MISSING"

    # 2) TikTok listing succeeds via HTTP JSON, then _tiktok_item hits E_YTDLP_MISSING -> must raise immediately, not record failed=1
    ch.save_sources([TT])
    listing = json.dumps({"itemList": [{"id": "760000000000000001", "author": {"uniqueId": "a"}}], "hasMore": False})
    with pytest.raises(EngineError) as ei2:
        cs.sync(fetch=lambda u: listing, sleep=lambda s: None)
    assert ei2.value.code == "E_YTDLP_MISSING"
    assert not ch.read_state().get(TT, {}).get("failed")


def test_sync_reports_honest_failure_when_all_videos_or_listings_fail():
    ch.save_sources([YT])
    out = cs.sync(runner=_yt_runner(["bad"], []), sleep=lambda s: None)
    assert out["new"] == 0 and out["failed"] == 1 and out["listing_failed"] == 0
    assert out["he_message"].startswith("הושלם · 0 חדשים") and "הסנכרון נכשל" not in out["he_message"]     # a skipped/blocked video is a warning
    assert out["errors"] and "E_DOWNLOAD_BLOCKED" in out["errors"][0] or "youtube:bad" in out["errors"][0]

    def fail_list(cmd, **kw):
        return res("", 1, "HTTP Error 403: Forbidden")

    out2 = cs.sync(runner=fail_list, sleep=lambda s: None)
    assert out2["new"] == 0 and out2["failed"] == 1 and out2["up_to_date"] is False
    assert "לא הצלחתי לקרוא" in out2["he_message"] and out2["errors"]


def test_first_run_tiktok_sync_without_asr_model_saves_metadata_and_self_heals_poisoned_empty_state(monkeypatch):
    from podcast_engine.core import paths

    ch.save_sources([TT])
    # Poison sync_state.json as if 3 earlier runs failed before any TikTok item was ever synced
    ch.write_state({TT: {"last_count": 2, "failed": {"1001": 3, "1002": 3}}})
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: None)

    audio_downloads = 0

    def runner(cmd, **kw):
        nonlocal audio_downloads
        if "--write-subs" in cmd:
            vid = cmd[-1].rsplit("/", 1)[-1]
            return res(json.dumps({"title": f"טיק {vid}", "view_count": 1200, "like_count": 90, "duration": 35, "webpage_url": cmd[-1]}))
        audio_downloads += 1
        out_p = cmd[cmd.index("-o") + 1]
        folder = __import__("pathlib").Path(out_p).parent
        (folder / "audio.m4a").write_bytes(b"audio")
        return res("")

    listing = json.dumps({"itemList": [{"id": "1001", "author": {"uniqueId": "a"}}, {"id": "1002", "author": {"uniqueId": "a"}}], "hasMore": False})
    progress_calls: list[tuple[str, int, int]] = []
    titles: list[str] = []
    out = cs.sync(runner=runner, sleep=lambda s: None, fetch=lambda u: listing, on_progress=lambda t, i, n: progress_calls.append((t, i, n)), on_title=titles.append)
    assert titles[:2] == ["1001", "1002"] and titles[-1] == ""      # the id until metadata exists; cleared when the sync ends
    assert out["tiktok"] == 2 and out["failed"] == 0 and audio_downloads == 0
    items = {i["id"]: i for i in ch.read_catalog("tiktok")}
    assert set(items) == {"1001", "1002"} and items["1001"]["transcript"] == "" and items["1001"]["view_count"] == 1200
    assert not ch.read_state()[TT].get("failed")
    assert any(i == 2 and n == 2 for _, i, n in progress_calls)

    # Once ASR model becomes available, backfill_metadata fills in the deferred Whisper transcripts
    assert cs.backfill_metadata(runner=runner, fetch=lambda u: listing, sleep=lambda s: None) == 0  # still no ASR model -> no wasted audio downloads
    assert audio_downloads == 0

    backfilled = cs.backfill_metadata(runner=runner, fetch=lambda u: listing, transcribe=lambda a, w, c, b: ([{"text": "תמלול"}], 5.0), sleep=lambda s: None)
    assert backfilled == 2 and audio_downloads == 2
    items2 = {i["id"]: i for i in ch.read_catalog("tiktok")}
    assert items2["1001"]["transcript"] == "תמלול" and items2["1001"]["text_source"] == "whisper"


def test_tiktok_thumbnails_cache_locally_refresh_when_expired_and_keep_youtube_intact(monkeypatch):
    from podcast_engine import devserver
    from podcast_engine.core import paths

    ch.save_sources([TT])
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: None)

    # Seed an existing TikTok item (meta_v == 2) with an expired x-expires signed CDN URL and an existing YouTube item
    expired_url = "https://p19-common-sign.tiktokcdn.com/old.jpg?x-expires=1700000000&x-signature=abc"
    yt_url = "https://i.ytimg.com/vi/yt1/hqdefault.jpg"
    ch.append_catalog("tiktok", {"id": "777", "title": "טיק ישן", "transcript": "טקסט", "thumbnail_url": expired_url, "meta_v": cs.META_VERSION, "url": "https://www.tiktok.com/@a/video/777"})
    ch.append_catalog("youtube", {"id": "yt1", "title": "פרק", "description": "תיאור", "thumbnail_url": yt_url, "meta_v": cs.META_VERSION, "url": "https://www.youtube.com/watch?v=yt1"})

    fresh_url = "https://p19-common-sign.tiktokcdn.com/fresh.webp?x-expires=4102444800&x-signature=xyz"
    listing = json.dumps({"itemList": [{"id": "777", "author": {"uniqueId": "a"}, "video": {"cover": fresh_url, "duration": 30}, "stats": {"playCount": 100, "diggCount": 10}}], "hasMore": False})
    fake_webp = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 40
    downloaded: list[str] = []

    def dl(u: str) -> bytes:
        downloaded.append(u)
        return fake_webp

    n = cs.backfill_metadata(fetch=lambda u: listing, download_image=dl, sleep=lambda s: None)
    assert n == 1 and downloaded == [fresh_url]
    local_p = ch.local_thumb_path("tiktok", "777")
    assert local_p is not None and local_p.suffix == ".webp" and local_p.is_file()

    # catalog_all returns the local cached path for TikTok and leaves YouTube's permanent URL untouched
    by_key = {(i["platform"], i["id"]): i for i in ch.catalog_all()}
    assert by_key[("tiktok", "777")]["thumbnail_url"] == str(local_p)
    assert by_key[("youtube", "yt1")]["thumbnail_url"] == yt_url

    # devserver.media_path serves cached .webp thumbnails from channel_intelligence/thumbs
    assert devserver.media_path(str(local_p), []) == local_p.resolve()

    # Second backfill_metadata skips already-cached TikTok item
    downloaded.clear()
    assert cs.backfill_metadata(fetch=lambda u: listing, download_image=dl, sleep=lambda s: None) == 0
    assert downloaded == []

    # Reject non-image payloads (JSON/HTML/AVIF/empty) and never stamp meta_v when metadata fetch failed
    for bad in (b"", b'{"status_code":403,"msg":"access denied placeholder text"}', b"<html>403 Forbidden error page</html>", b"\x00\x00\x00\x1cftypavif" + b"\x00" * 40):
        assert cs.cache_thumbnail("tiktok", "888", fresh_url, downloader=lambda _u, b=bad: b) is None
        assert ch.local_thumb_path("tiktok", "888") is None
    assert cs.cache_thumbnail("../evil", "888", fresh_url, downloader=lambda _u: fake_webp) is None
    assert cs.is_expired_url("https://p19.tiktokcdn.com/x.jpg?x-expires=\u00b2") is False

    ch.append_catalog("tiktok", {"id": "888", "title": "ישן", "transcript": "טקסט", "thumbnail_url": expired_url, "meta_v": 1, "url": "https://www.tiktok.com/@a/video/888"})
    empty_listing = json.dumps({"itemList": [], "hasMore": False})
    cs.backfill_metadata(runner=lambda cmd, **kw: res("", 1, "403"), fetch=lambda u: empty_listing, download_image=lambda _u: b'{"err":"blocked payload padding 123456"}', sleep=lambda s: None)
    item888 = next(i for i in ch.read_catalog("tiktok") if i["id"] == "888")
    assert item888["meta_v"] == 1 and item888.get("meta_tries") == 1 and item888.get("thumb_tries") == 1 and item888.get("thumbnail_url") is None


def test_cut_trims_on_line_boundaries_and_drops_a_dangling_heading():
    text = "# א\nשורה ראשונה ארוכה\n## כותרת\nשורה שנייה"
    out = sty._cut(text, 30)
    assert out == "# א\nשורה ראשונה ארוכה"                                       # whole lines only, the orphan "## כותרת" is gone
    assert sty._cut("קצר", 30) == "קצר"


def test_contrastive_pack_uses_only_selected_library_items_and_skips_those_already_sent_as_few_shot(monkeypatch):
    from podcast_engine.workspace import shorts_library as lib

    items = [{"id": i, "display_name": f"שורט {i}", "rating": 5, "reason": "טוב"} for i in ("a", "b", "c")]
    monkeypatch.setattr(lib, "read_items", lambda: items)
    assert "שורט a" in sty.contrastive_pack() and "שורט c" in sty.contrastive_pack()          # default: everything
    pack = sty.contrastive_pack("", ["a", "b"], {"a"})
    assert "שורט b" in pack and "שורט a" not in pack and "שורט c" not in pack


def test_guides_are_weighted_by_rating_and_ideas_get_the_playbook_editor_prompt_and_an_avoid_list():
    from podcast_engine.models.persona import Persona
    from podcast_engine.models.timeline import Decisions

    ch.append_catalog("youtube", {"id": "hit", "title": "הצלחה", "view_count": 10, "upload_date": "20260101", "editor_rating": 5})
    ch.append_catalog("youtube", {"id": "viral", "title": "ויראלי חלש", "view_count": 9000, "upload_date": "20260102", "ai_rating": 1})
    ch.append_catalog("youtube", {"id": "mid", "title": "בינוני", "view_count": 500, "upload_date": "20260103"})
    assert [i["id"] for i in sty._top(ch.read_catalog("youtube"), 3)] == ["hit", "mid", "viral"]       # rating beats raw views
    assert "ויראלי חלש" in sty.top_titles().split("להימנע")[1]
    ch.write_guide("tiktok_shorts_insights", "# תובנות\n- הוק חזק")
    ch.write_guide("editor_thinking_playbook", "# איך לחשוב כעורך")
    seen = {}

    class Spy(FakeClient):
        def generate(self, system, user, schema, **kw):
            seen["user"] = user
            return super().generate(system, user, schema, **kw)
    p = Persona(show={"name": "ש"}, editor_prompt="הנחיה אישית של העורכת")
    sty.generate_ideas(Spy(), p, NS(sentences=[NS(text="משפט")] * 3), Decisions(keeps=[], shorts=[], chapters=[]))
    u = seen["user"]
    assert "הוק חזק" in u and "הנחיה אישית של העורכת" in u and "איך לחשוב כעורך" in u


def test_sync_emits_item_stage_percent_and_the_asr_model_id_per_video(monkeypatch):
    from podcast_engine.core import paths

    ch.save_sources([TT])
    events: list[tuple[str, int, str | None]] = []

    def runner(cmd, **kw):
        folder = __import__("pathlib").Path(cmd[cmd.index("-o") + 1]).parent
        if "--write-subs" in cmd:
            return res(json.dumps({"title": "כותרת", "view_count": 9, "duration": 20, "webpage_url": cmd[-1]}))    # no subtitles -> audio + whisper tier
        (folder / "audio.m4a").write_bytes(b"x")
        return res("")

    listing = json.dumps({"itemList": [{"id": "1", "author": {"uniqueId": "a"}}], "hasMore": False})
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: __import__("pathlib").Path("."))
    cs.sync(runner=runner, transcribe=lambda a, w, c, b: ([{"text": "טקסט"}], 1.0), sleep=lambda s: None, fetch=lambda u: listing,
            on_item=lambda stage, pct, mdl: events.append((stage, pct, mdl)))
    stages = [e[0] for e in events]
    assert [s for s in stages if s] == ["שולף רשימת סרטונים", "שולף מטא-דאטה", "מוריד אודיו", "מתמלל", "שומר"]
    assert all(0 <= p <= 100 for _, p, _m in events)
    assert [e for e in events if e[0] == "מתמלל"][0][2] == paths.MODEL_NAME          # the exact local model id
    assert all(m is None for s, _p, m in events if s != "מתמלל")
    assert events[-1] == ("", 0, None)                                              # cleared when the run finishes
