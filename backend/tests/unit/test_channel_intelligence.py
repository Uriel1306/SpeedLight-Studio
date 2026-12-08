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


def test_the_two_default_sources_are_saved_and_editable():
    assert ch.read_sources() == [TT, YT]
    assert (ch.ci_dir() / "sources.json").is_file()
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
    assert "סגנון כותרות" in ctx and len(ctx) < 3400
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
