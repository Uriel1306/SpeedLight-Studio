"""Unit 2: the subtitle part of the playlist sync (pool, retries, cache, warnings, cancel, IPC)."""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
from types import SimpleNamespace as NS

import psutil
import pytest

from podcast_engine.core import paths
from podcast_engine.core.errors import Cancelled, EngineError
from podcast_engine.core.procs import CancelToken, run
from podcast_engine.intelligence import channel as ch
from podcast_engine.intelligence import channel_scrape as cs
from podcast_engine.intelligence import channel_style as sty
from podcast_engine.intelligence import transcripts as tr

YT = "https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"
IG = "https://www.instagram.com/reel/Cabc123_-x/"
TT1 = "https://www.tiktok.com/@a/video/7600000000000000001"
VTT = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nשלום לכולם\n"
nosleep = {"sleep": lambda s: None}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(cs, "_base", lambda: ["yt-dlp"])
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: None)


def res(out="", rc=0, err=""):
    return NS(text=out, returncode=rc, stderr=err.encode())


def vid_of(cmd):
    return cmd[-1].split("v=")[-1]


def yt(entries, info=lambda v: {}, fail=lambda v: None, calls=None):
    def runner(cmd, **kw):
        if calls is not None:
            calls.append(cmd)
        if "--flat-playlist" in cmd:
            return res(json.dumps({"entries": [{"id": i, "title": f"כותרת {i}"} for i in entries]}))
        v = vid_of(cmd)
        if err := fail(v):
            return res("", 1, err)
        return res(json.dumps({"title": f"כותרת {v}", "view_count": 5, "upload_date": "20260101", "formats": [{}], **info(v)}))
    return runner


def track(lang="iw", tlang=""):
    return [{"ext": "vtt", "url": f"https://yt/timedtext?lang={lang}{tlang}"}]


def auto(_v):
    return {"automatic_captions": {"iw-orig": track(), "iw": track(), "en": track(tlang="&tlang=en")}}


def test_youtube_subtitles_are_stored_apart_and_never_fetched_twice():
    ch.save_sources([YT])
    calls, fetched = [], []

    def fetch(u):
        fetched.append(u)
        return VTT
    out = cs.sync(runner=yt(["v1", "v2"], auto, calls=calls), fetch=fetch, **nosleep)
    assert out["new"] == 2 and out["item_issues"] == [] and len(fetched) == 2
    rec = tr.load("youtube", "v1", "he")
    assert (rec["text"], rec["source_kind"], rec["style_only"], rec["lang"]) == ("שלום לכולם", "auto", True, "iw")
    assert all("transcript" not in i for i in ch.read_catalog("youtube"))
    calls.clear()
    assert cs.sync(runner=yt(["v1", "v2"], auto, calls=calls), fetch=fetch, **nosleep)["up_to_date"] is True
    assert len(calls) == 1 and len(fetched) == 2


def test_videos_saved_before_this_feature_get_their_subtitles_without_counting_as_new():
    ch.save_sources([YT])
    ch.write_state({YT: {"seen_video_ids": ["v1"]}})
    ch.append_catalog("youtube", {"id": "v1", "title": "ישן", "view_count": 7, "editor_rating": 4})
    before = (ch.ci_dir() / "youtube_catalog.json").read_bytes()
    out = cs.sync(runner=yt(["v1"], auto), fetch=lambda u: VTT, **nosleep)
    assert out["new"] == 0 and out["subtitles"] == 1 and "נוספו כתוביות ל-1" in out["he_message"]        # new = 0: no AI synthesis is triggered
    assert (ch.ci_dir() / "youtube_catalog.json").read_bytes() == before and tr.load("youtube", "v1", "he")["status"] == "ok"


def test_missing_and_wrong_language_are_named_once_and_never_count_as_a_failed_sync():
    ch.save_sources([YT])
    info = {"none": {}, "eng": {"automatic_captions": {"en-orig": track("en"), "iw": track("en", "&tlang=iw")}}, "ok": auto("")}
    out = cs.sync(runner=yt(["none", "eng", "ok"], info.get), fetch=lambda u: VTT, **nosleep)
    assert out["failed"] == 0 and out["errors"] == [] and out["new"] == 3
    assert [(i["video_id"], i["title"], i["platform"], i["reason_code"]) for i in out["item_issues"]] == [
        ("none", "כותרת none", "youtube", "captions_missing"), ("eng", "כותרת eng", "youtube", "captions_wrong_language")]
    assert all("ולא במנוע" in i["user_message"] for i in out["item_issues"])
    calls = []
    assert cs.sync(runner=yt(["none", "eng", "ok"], info.get, calls=calls), fetch=lambda u: VTT, **nosleep)["item_issues"] == [] and len(calls) == 1


def test_refused_subtitles_are_an_error_to_retry_not_a_video_without_subtitles():
    ch.save_sources([YT])

    def runner(cmd, **kw):
        r = yt(["v1"])(cmd, **kw)
        return r if "--flat-playlist" in cmd else NS(text=r.text, returncode=0, stderr=b"WARNING: v1: There are missing subtitles languages because a PO token was not provided.")
    out = cs.sync(runner=runner, fetch=lambda u: VTT, **nosleep)
    assert out["new"] == 1 and out["item_issues"][0]["reason_code"] == "rate_limited" and not tr.is_fresh("youtube", "v1", "he")
    assert cs.sync(runner=yt(["v1"], auto), fetch=lambda u: VTT, **nosleep)["subtitles"] == 1


def test_a_temporary_failure_is_retried_with_a_growing_pause():
    ch.save_sources([YT])
    slept, n = [], [0]

    def fetch(u):
        n[0] += 1
        if n[0] < 3:
            raise urllib.error.HTTPError(u, 429, "Too Many Requests", None, None)
        return VTT
    cs.sync(runner=yt(["v1"], auto), fetch=fetch, sleep=slept.append)
    assert n[0] == 3 and len(slept) == 2 and 2 <= slept[0] <= 3 and 8 <= slept[1] <= 9 and tr.load("youtube", "v1", "he")["status"] == "ok"


def test_a_blocking_site_is_left_alone_and_costs_the_videos_no_strike():
    ch.save_sources([YT])
    ids, tried = [f"v{i}" for i in range(12)], set()
    out = cs.sync(runner=yt(ids, fail=lambda v: tried.add(v) or "HTTP Error 429: Too Many Requests"), fetch=lambda u: "<html>", **nosleep)
    assert out["failed"] <= tr.POLICY.stop_after_blocks + tr.POLICY.workers["youtube"] - 1 and len(tried) < 12
    assert not ch.read_state()[YT].get("failed") and "ההמשך בסנכרון הבא" in out["he_message"]
    assert {i["reason_code"] for i in out["item_issues"]} == {"rate_limited"} and "במנוע" not in out["item_issues"][0]["user_message"]
    assert cs.sync(runner=yt(ids, auto), fetch=lambda u: VTT, **nosleep)["new"] == 12


def test_the_pool_is_bounded_and_one_thread_saves_in_playlist_order(monkeypatch):
    ch.save_sources([YT])
    ids = [f"v{i}" for i in range(9)]
    lock, live, peak, writers = threading.Lock(), [0], [0], set()
    base = yt(ids, auto)

    def runner(cmd, **kw):
        if "--flat-playlist" not in cmd:
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            time.sleep(0.05 if int(vid_of(cmd)[1:]) % 3 == 0 else 0.01)                   # the first of each window is the slowest
            with lock:
                live[0] -= 1
        return base(cmd, **kw)
    for mod, name in ((tr, "save"), (ch, "append_catalog"), (ch, "write_state")):
        real = getattr(mod, name)
        monkeypatch.setattr(mod, name, lambda *a, _r=real: (writers.add(threading.get_ident()), _r(*a))[1])
    cs.sync(runner=runner, fetch=lambda u: VTT, **nosleep)
    assert 1 < peak[0] <= tr.POLICY.workers["youtube"] and writers == {threading.get_ident()}
    assert [i["id"] for i in ch.read_catalog("youtube")] == ids == ch.read_state()[YT]["seen_video_ids"]


def _children(ids, token, started):
    """A runner whose video calls are REAL child processes, started through the engine's own `run`."""
    base = yt(ids, auto)

    def runner(cmd, cancel=None, **kw):
        if "--flat-playlist" in cmd or vid_of(cmd) == "v0":
            return base(cmd)
        started.append(cancel)
        return run([sys.executable, "-c", "import time; time.sleep(60)"], cancel=cancel, stage="t")
    return runner


def _sleepers():
    return [p for p in psutil.Process().children(recursive=True) if p.is_running() and p.status() != psutil.STATUS_ZOMBIE and "time.sleep(60)" in " ".join(p.cmdline())]


def test_cancel_kills_every_child_process_and_keeps_what_was_saved():
    ch.save_sources([YT])
    tok, started = CancelToken(), []

    def cancel_soon():
        end = time.monotonic() + 20
        while time.monotonic() < end and not (len(_sleepers()) >= 3 and ch.read_state().get(YT, {}).get("seen_video_ids")):
            time.sleep(0.05)
        seen.append(len(_sleepers()))
        tok.cancel()
    seen: list[int] = []
    t = threading.Thread(target=cancel_soon)
    t.start()
    with pytest.raises(Cancelled):
        cs.sync(cancel=tok, runner=_children(["v0", "v1", "v2", "v3", "v4"], tok, started), fetch=lambda u: VTT, **nosleep)
    t.join()
    assert seen[0] >= 3 and _sleepers() == []
    assert ch.read_state()[YT]["seen_video_ids"] == ["v0"] and tr.load("youtube", "v0", "he")["status"] == "ok"
    assert cs.sync(runner=yt(["v0", "v1", "v2", "v3", "v4"], auto), fetch=lambda u: VTT, **nosleep)["new"] == 4


def test_a_sync_that_fails_by_itself_leaves_no_child_process_either(monkeypatch):
    ch.save_sources([YT])

    def full_disk(*a):
        end = time.monotonic() + 20
        while time.monotonic() < end and not _sleepers():
            time.sleep(0.05)
        raise OSError("disk full")
    monkeypatch.setattr(ch, "append_catalog", full_disk)
    tok = CancelToken()
    with pytest.raises(OSError):
        cs.sync(cancel=tok, runner=_children(["v0", "v1", "v2"], tok, []), fetch=lambda u: VTT, **nosleep)
    assert _sleepers() == [] and not tok.is_set()


def test_a_tiktok_video_without_speech_is_not_downloaded_again_on_every_sync():
    ch.append_catalog("tiktok", {"id": "1", "title": "ריקוד", "transcript": "", "url": TT1, "meta_v": cs.META_VERSION})
    audio = []

    def runner(cmd, **kw):
        if "--write-subs" not in cmd:
            audio.append(cmd)
            (__import__("pathlib").Path(cmd[cmd.index("-o") + 1]).parent / "audio.m4a").write_bytes(b"x")
            return res("")
        return res(json.dumps({"title": "ריקוד"}))
    kw = dict(runner=runner, fetch=lambda u: "", transcribe=lambda *a: ([], 5.0), **nosleep)
    cs.backfill_metadata(**kw)
    assert len(audio) == 1 and tr.load("tiktok", "1", "he")["status"] == "missing"
    assert cs.backfill_metadata(**kw) == 0 and len(audio) == 1


def test_tiktok_captions_are_asked_for_by_the_codes_tiktok_uses_and_english_never_runs_whisper():
    import re

    ch.save_sources([TT1])
    cmds = []

    def runner(cmd, **kw):
        cmds.append(cmd)
        folder = __import__("pathlib").Path(cmd[cmd.index("-o") + 1]).parent
        (folder / "v.heb-IL.vtt").write_text(VTT, "utf-8")
        return res(json.dumps({"title": "טיק", "subtitles": {"heb-IL": []}}))
    cs.sync(runner=runner, transcribe=lambda *a: pytest.fail("whisper"), **nosleep)
    langs = cmds[0][cmds[0].index("--sub-langs") + 1].split(",")
    assert any(re.fullmatch(x, "heb-IL") for x in langs)
    rec = tr.load("tiktok", "7600000000000000001", "he")
    assert (rec["status"], rec["source_kind"], rec["lang"], rec["style_only"]) == ("ok", "embedded", "heb-IL", True)
    ch.set_subtitle_lang("en")
    out = cs.sync(runner=lambda cmd, **kw: res(json.dumps({"title": "טיק", "subtitles": {"heb-IL": []}})), transcribe=lambda *a: pytest.fail("whisper"), **nosleep)
    assert out["item_issues"][0]["reason_code"] == "captions_wrong_language" and tr.load("tiktok", "7600000000000000001", "he")["status"] == "ok"


def test_full_text_goes_to_its_file_and_the_catalog_keeps_an_excerpt_that_covers_the_prompts():
    ch.save_sources([TT1])
    words = [{"text": "מילה"}] * 3000

    def runner(cmd, **kw):
        if "--write-subs" not in cmd:
            (__import__("pathlib").Path(cmd[cmd.index("-o") + 1]).parent / "audio.m4a").write_bytes(b"x")
        return res(json.dumps({"title": "טיק"}))
    cs.sync(runner=runner, transcribe=lambda *a: (words, 5.0), **nosleep)
    rec, row = tr.load("tiktok", "7600000000000000001", "he"), ch.read_catalog("tiktok")[0]
    assert rec["char_count"] == len(rec["text"]) == 14999 and rec["source_kind"] == "fallback" and row["transcript"] == rec["text"][:400] and "_record" not in row


def test_single_links_are_accepted_and_instagram_is_public_videos_only():
    assert ch.normalize_url("https://youtu.be/dQw4w9WgXcQ?si=x") == ("youtube", "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert ch.normalize_url(TT1 + "?is_from_webapp=1") == ("tiktok", TT1)
    assert ch.normalize_url("https://instagram.com/some.user/reels/Cabc123_-x/?igsh=1") == ("instagram", IG)
    assert ch.normalize_url("https://www.instagram.com/p/Cabc123_-x") == ("instagram", "https://www.instagram.com/p/Cabc123_-x/")
    assert [ch.single_id(u) for u in (YT, TT1, IG, "https://www.youtube.com/watch?v=dQw4w9WgXcQ")] == [None, "7600000000000000001", "Cabc123_-x", "dQw4w9WgXcQ"]
    for bad in ("https://www.instagram.com/some.user/", "https://www.instagram.com/stories/a/123456/", "https://evil.example/reel/Cabc123_-x/", "https://instagram.com.evil.example/reel/Cabc123_-x/"):
        with pytest.raises(EngineError):
            ch.normalize_url(bad)


def test_instagram_saves_metadata_only_and_stays_out_of_every_prompt_and_key():
    ch.append_catalog("youtube", {"id": "y", "title": "פרק", "view_count": 3, "editor_rating": 5})
    tr.save(tr.record("youtube", "y", "he", status="missing"))
    stamp, pack = sty.cut_stamp(), sty.contrastive_pack()
    ch.save_sources([IG])
    cmds = []

    def runner(cmd, **kw):
        cmds.append(cmd)
        return res(json.dumps({"title": "Video by someone", "description": "רגע מצחיק\nמהפרק", "like_count": 9}))
    out = cs.sync(runner=runner, transcribe=lambda *a: pytest.fail("whisper"), **nosleep)
    assert out["new"] == out["instagram"] == 1 and out["failed"] == 0 and len(cmds) == 1 and "--skip-download" in cmds[0]
    assert not any("cookies" in a for a in cmds[0])
    row = ch.read_catalog("instagram")[0]
    assert (row["title"], row["like_count"]) == ("רגע מצחיק מהפרק", 9) and out["item_issues"][0]["reason_code"] == "captions_missing"
    ch.set_editor_rating("instagram", "Cabc123_-x", 5, "מעולה", set_note=True)
    assert sty.cut_stamp() == stamp and sty.contrastive_pack() == pack and all(i["platform"] != "instagram" for i in sty.unrated())
    ch.save_sources([IG.replace("abc", "xyz")])
    wall = cs.sync(runner=lambda cmd, **kw: res("", 1, "ERROR: Requested content is not available, rate-limit reached or login required"), **nosleep)
    assert wall["item_issues"][0]["reason_code"] == "login_required" and "במנוע" not in wall["item_issues"][0]["user_message"]
    assert not next(iter(v for k, v in ch.read_state().items() if "xyz" in k)).get("failed")          # it may be a temporary block: never given up on


def test_a_subtitle_sync_leaves_the_cut_stamp_the_persona_and_the_rows_text_alone():
    ch.save_sources([YT])
    ch.write_state({YT: {"seen_video_ids": ["v1"]}})
    ch.append_catalog("youtube", {"id": "v1", "title": "א", "editor_rating": 5})
    ch.append_catalog("tiktok", {"id": "1", "title": "ב", "transcript": "טקסט קיים", "text_source": "whisper", "editor_rating": 2})
    persona = paths.profile_dir() / "editorial_persona.yaml"
    persona.write_text("show: {}\n", "utf-8")
    stamps = (sty.cut_stamp(), sty.ideas_stamp(), persona.read_bytes())
    ch.set_subtitle_lang("he")
    cs.sync(runner=yt(["v1"], auto), fetch=lambda u: VTT, **nosleep)
    ch.set_subtitle_lang("en")
    assert (sty.cut_stamp(), sty.ideas_stamp(), persona.read_bytes()) == stamps
    ch.append_catalog("tiktok", {"id": "1", "title": "ב", "transcript": "", "text_source": ""})       # scraped again without text
    assert (ch.read_catalog("tiktok")[0]["transcript"], ch.read_catalog("tiktok")[0]["editor_rating"]) == ("טקסט קיים", 2)


def test_a_rating_given_during_a_sync_is_not_lost():
    for i in range(20):
        ch.append_catalog("youtube", {"id": f"v{i}", "title": "א"})
    t = threading.Thread(target=lambda: [ch.append_catalog("youtube", {"id": f"n{i}", "title": "ב"}) for i in range(20)])
    t.start()
    for i in range(20):
        ch.set_editor_rating("youtube", f"v{i}", 4, None, set_note=False)
    t.join()
    rows = ch.read_catalog("youtube")
    assert len(rows) == 40 and sum(r.get("editor_rating") == 4 for r in rows) == 20


def test_ipc_lists_flags_only_and_the_window_always_gets_the_current_language():
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as m

    out: list[dict] = []
    e = Engine(out.append)
    ch.save_sources([YT])
    ch.append_catalog("youtube", {"id": "v1", "title": "א"})
    tr.save(tr.from_text("youtube", "v1", "he", "טקסט סודי מלא", "auto", "iw"))

    def ask(cmd):
        out.clear()
        e.handle(cmd)
        for x in out:
            m.EVENT_ADAPTER.validate_python({k: v for k, v in x.items() if v is not None or k != "job"})
        return {x["type"]: x for x in out}
    row = ask(m.GetLearningCatalog(id="1"))["learning_catalog"]["items"][0]
    assert (row["has_transcript"], row["transcript_lang"], row["transcript_kind"], row["char_count"]) == (True, "iw", "auto", 13)
    st = ask(m.GetIntelligenceStatus(id="2"))
    assert "סודי" not in json.dumps([row, st, ask(m.ReadIntelligenceFile(id="3", name="catalog"))], ensure_ascii=False)
    ev = ask(m.GetVideoTranscript(id="4", platform="youtube", video_id="v1"))["video_transcript"]
    assert (ev["re"], ev["text"], ev["status"], ev["target_lang"], ev["style_only"]) == ("4", "טקסט סודי מלא", "ok", "he", True)
    sw = ask(m.SavePlaylistSources(id="5", subtitle_lang="en"))
    assert sw["intelligence_status"]["subtitle_lang"] == "en" and sw["learning_catalog"]["items"][0]["has_transcript"] is False and ch.read_sources() == [YT]
    ev = ask(m.GetVideoTranscript(id="6", platform="youtube", video_id="v1"))["video_transcript"]
    assert (ev["status"], ev["target_lang"], ev.get("text", "")) == ("none", "en", "")
    ch.set_subtitle_lang("he")
    tr.path_of("youtube", "v1", "he").write_text("{", "utf-8")
    assert ask(m.GetVideoTranscript(id="7", platform="youtube", video_id="v1"))["video_transcript"]["status"] == "error"


def test_the_sync_command_reports_structured_issues(monkeypatch):
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as m

    out: list[dict] = []
    e = Engine(out.append)
    one = tr.issue("youtube", "v1", "כותרת", "captions_missing", "he")
    monkeypatch.setattr(cs, "sync", lambda **k: {"up_to_date": False, "new": 0, "failed": 1, "listing_failed": 0, "errors": ["x"], "item_issues": [one], "he_message": "ok"})
    monkeypatch.setattr(cs, "backfill_metadata", lambda **k: 0)
    e.handle(m.SyncPlaylists(id="s"))
    e._import[1].join(20)
    done = next(x for x in out if x["type"] == "intelligence_done")
    assert done["item_issues"] == [one] and done["listing_failed"] == 0
    m.EVENT_ADAPTER.validate_python({k: v for k, v in done.items() if v is not None})


GENERIC = ("\nWARNING: [youtube] v: No video formats found!\nWARNING: No video formats found!\nWARNING: Requested format is not available. Use --list-formats for a list of available formats")
WALL = ("WARNING: [youtube] v: Sign in to confirm you’re not a bot. Use --cookies-from-browser or --cookies for the authentication. See  https://github.com/yt-dlp/yt-dlp/wiki/FAQ"
        "#how-do-i-pass-cookies-to-yt-dlp  for how to manually pass cookies. Also see  https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies  for tips on "
        "effectively exporting YouTube cookies" + GENERIC)                          # the real text: the cause is at the start, "cookies" at the end


def walled(ids, title="youtube video #x", err=WALL, extra=None):
    """What yt-dlp answers behind a wall with `--ignore-no-formats-error`: success, a made-up title, the reason only as a warning."""
    return lambda cmd, **kw: yt(ids)(cmd) if "--flat-playlist" in cmd else NS(text=json.dumps({"title": title, "formats": [], **(extra or {})}), returncode=0, stderr=err.encode())


def test_a_bot_wall_that_yt_dlp_reports_as_success_is_never_saved_as_a_video():
    ch.save_sources([YT])
    page = 'ytInitialPlayerResponse = {"videoDetails": {"videoId": "v1", "title": "הכותרת האמיתית", "viewCount": "7"}};'
    out = cs.sync(runner=walled(["v1"]), fetch=lambda u: page, **nosleep)
    assert ch.read_catalog("youtube")[0]["title"] == "הכותרת האמיתית" and out["item_issues"][0]["reason_code"] == "rate_limited"
    assert not tr.is_fresh("youtube", "v1", "he")
    cs.sync(runner=walled(["v1", "v2"]), fetch=lambda u: "<html>", **nosleep)
    assert [i["id"] for i in ch.read_catalog("youtube")] == ["v1"]
    cs.backfill_metadata(force=True, runner=walled([]), fetch=lambda u: "<html>", **nosleep)
    assert ch.read_catalog("youtube")[0]["title"] == "הכותרת האמיתית"
    ch.append_catalog("youtube", {"id": "v3", "title": "ישן"})                     # and a real title does not prove the subtitles were readable
    cs.sync(runner=walled(["v1"], title="כותרת"), fetch=lambda u: "<html>", **nosleep)
    assert tr.load("youtube", "v3", "he")["status"] == "error"


@pytest.mark.parametrize("err", ["WARNING: There are missing subtitles languages because a PO token was not provided.", WALL])
def test_blocked_subtitles_never_hold_back_the_metadata(err):
    ch.save_sources([YT])
    ids = [f"v{i}" for i in range(20)]
    out = cs.sync(runner=walled(ids, title="כותרת", err=err), fetch=lambda u: VTT, **nosleep)
    assert out["new"] == 20 and out["failed"] == 0 and len(out["item_issues"]) < 20 and "ההמשך בסנכרון הבא" in out["he_message"]
    assert cs.sync(runner=yt(ids, auto), fetch=lambda u: VTT, **nosleep)["subtitles"] == 20


def test_a_failed_subtitle_waits_for_the_next_sync():
    ch.save_sources([YT])
    calls = []
    out = cs.sync(runner=yt(["v1", "v2"], auto, calls=calls), fetch=lambda u: "", **nosleep)
    assert len(calls) == 3 and [i["reason_code"] for i in out["item_issues"]] == ["captions_unreadable"] * 2


def test_an_offline_sync_gives_up_quickly():
    ch.save_sources([YT])
    for i in range(30):
        ch.append_catalog("youtube", {"id": f"v{i}", "title": "א"})
    calls, off = [], lambda cmd, **kw: (calls.append(cmd), res("", 1, "<urlopen error [Errno 11001] getaddrinfo failed>"))[1]
    out = cs.sync(runner=off, fetch=lambda u: VTT, **nosleep)
    assert len(calls) == 1 and out["listing_failed"] == 1 and out["item_issues"] == []
    calls.clear()                                                                 # the list still answers, then the line drops
    cs.sync(runner=lambda cmd, **kw: res(json.dumps({"entries": [{"id": "v0"}]})) if "--flat-playlist" in cmd else off(cmd), fetch=lambda u: (_ for _ in ()).throw(OSError("timed out")), **nosleep)
    assert len({c[-1] for c in calls}) <= 6


def test_a_dropped_caption_download_keeps_the_video_and_gives_no_strike():
    import http.client

    ch.save_sources([YT])

    def drop(u):
        raise http.client.IncompleteRead(b"x")
    out = cs.sync(runner=yt(["v1"], auto), fetch=drop, **nosleep)
    assert out["new"] == 1 and out["failed"] == 0 and tr.load("youtube", "v1", "he")["reason_code"] == "network" and not ch.read_state()[YT].get("failed")


def test_english_subtitles_never_replace_the_hebrew_text_the_prompts_read():
    ch.save_sources([TT1])
    ch.set_subtitle_lang("en")

    def runner(cmd, **kw):
        code, body = ("eng-US", "hello everyone") if "en.*" in cmd else ("heb-IL", "שלום לכולם")
        (__import__("pathlib").Path(cmd[cmd.index("-o") + 1]).parent / f"v.{code}.vtt").write_text(f"WEBVTT\n\n00:00:00.000 --> 00:00:02.000\n{body}\n", "utf-8")
        return res(json.dumps({"title": "טיק"}))
    kw = dict(runner=runner, transcribe=lambda *a: pytest.fail("whisper"), **nosleep)
    vid = "7600000000000000001"
    cs.sync(**kw)
    assert ch.read_catalog("tiktok")[0]["transcript"] == "" and tr.load("tiktok", vid, "en")["text"] == "hello everyone"
    cs.backfill_metadata(fetch=lambda u: "", **kw)
    assert ch.read_catalog("tiktok")[0]["transcript"] == "שלום לכולם" == tr.load("tiktok", vid, "he")["text"]
    assert tr.load("tiktok", vid, "en")["text"] == "hello everyone"


def test_a_real_bot_wall_is_temporary_for_old_and_new_videos_alike():
    ids = [f"v{i}" for i in range(20)]
    ch.save_sources([YT])
    out = cs.sync(runner=walled(ids), fetch=lambda u: "<html>", **nosleep)
    assert out["failed"] <= 5 and not ch.read_state()[YT].get("failed") and {i["reason_code"] for i in out["item_issues"]} == {"rate_limited"}
    for i in ids:
        ch.append_catalog("youtube", {"id": i, "title": "ישן"})
    ch.write_state({YT: {"seen_video_ids": ids}})
    out = cs.sync(runner=walled(ids), fetch=lambda u: "<html>", **nosleep)
    assert len(out["item_issues"]) <= 5 and "ההמשך בסנכרון הבא" in out["he_message"] and not any(tr.is_fresh("youtube", i, "he") for i in ids)


def test_a_half_blocked_video_gets_its_missing_details_from_the_public_page():
    ch.save_sources([YT])
    page = 'ytInitialPlayerResponse = {"videoDetails": {"videoId": "v1", "title": "x", "shortDescription": "תיאור", "viewCount": "7"}};'
    cs.sync(runner=walled(["v1"], title="כותרת"), fetch=lambda u: page, **nosleep)
    row = ch.read_catalog("youtube")[0]
    assert (row["title"], row["view_count"], row["description"]) == ("כותרת", 7, "תיאור")


def test_a_healthy_video_whose_streams_cannot_be_read_is_not_called_removed():
    ch.save_sources([YT])
    out = cs.sync(runner=walled(["v1"], title="כותרת", err=GENERIC, extra={"view_count": 3, "description": "ת"}), fetch=lambda u: pytest.fail("not needed"), **nosleep)
    assert out["item_issues"][0]["reason_code"] == "captions_missing"
