"""Unit 2: subtitle cleaning, language gate, track choice and the per-video store."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import channel as ch
from podcast_engine.intelligence import transcripts as tr

HE = "שלום לכולם וברוכים הבאים"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(tmp_path / "בית"))


def test_rolling_captions_tags_entities_and_headers_are_cleaned():
    vtt = ("WEBVTT\nKind: captions\nLanguage: iw\n\nSTYLE\n::cue { color: red }\n\nNOTE a\ncomment\n\n"
           "00:00:00.000 --> 00:00:02.000 align:start\n \nשלום<00:00:00.500><c> לכולם</c>\n\n"
           "00:00:02.000 --> 00:00:02.010\nשלום לכולם\n \n\n"
           "00:00:02.010 --> 00:00:04.000\nשלום לכולם\nטוב &amp; יפה&nbsp;מאוד\n\n"
           "00:00:04.000 --> 00:00:06.000\nטוב &amp; יפה&nbsp;מאוד\nסוף\n")
    assert tr.clean_captions(vtt) == "שלום לכולם טוב & יפה מאוד סוף"


def test_srt_numbers_are_dropped_but_a_spoken_number_stays_and_a_growing_line_is_kept_once():
    srt = "1\n00:00:01,000 --> 00:00:02,000\nיש לנו\n\n2\n00:00:02,000 --> 00:00:03,000\nיש לנו 5\n\n3\n00:00:09,000 --> 00:00:10,000\n5\n\n4\n00:00:20,000 --> 00:00:21,000\n5 דקות\n"
    assert tr.clean_captions(srt) == "יש לנו 5 5 5 דקות"        # the last two are far apart in time: two sentences, not a rolling line
    assert tr.clean_captions("") == "" and tr.clean_captions("WEBVTT\n") == ""
    assert tr.clean_captions("WEBVTT\n\n01:02.500 --> 01:03.000\nקצר\n") == "קצר"          # timings without hours


@pytest.mark.parametrize("text,lang,status", [
    (HE, "he", "ok"), (HE, "en", "lang_mismatch"), ("Hello everyone", "he", "lang_mismatch"), ("Hello everyone", "en", "ok"), ("[מוזיקה] ♪ (צחוק)", "he", "missing"), ("", "he", "missing"),
    ("היום נדבר על Machine Learning עם גוגל", "he", "ok"), ("Привет всем друзья", "en", "lang_mismatch")])
def test_the_language_gate_checks_real_speech_in_the_right_script(text, lang, status):
    assert tr.judge(text, lang)[0] == status


def _t(lang, tlang=None):
    return [{"ext": "json3", "url": "https://y/x"}, {"ext": "vtt", "url": f"https://y/api/timedtext?lang={lang}&fmt=vtt" + (f"&tlang={tlang}" if tlang else "")}]


def test_uploaded_subtitles_win_and_machine_translations_never_count():
    both = {"subtitles": {"en": _t("en"), "iw": _t("iw")}, "automatic_captions": {"iw-orig": _t("iw")}}
    track, _ = tr.pick_track(both, "he")
    assert (track.kind, track.lang) == ("manual", "iw")
    auto = {"subtitles": {}, "automatic_captions": {"iw-orig": _t("iw"), "iw": _t("iw"), "en": _t("iw", "en")}}
    assert tr.pick_track(auto, "he")[0].kind == "auto"
    assert tr.pick_track(auto, "en") == (None, True)                              # an English translation of Hebrew speech is not English subtitles
    english = {"subtitles": {}, "automatic_captions": {"en-orig": _t("en"), "en": _t("en"), "iw": _t("en", "iw"), "he-en": _t("en", "iw")}}
    assert tr.pick_track(english, "he") == (None, True)
    assert tr.pick_track({}, "he") == (None, False) and tr.pick_track({"subtitles": {"live_chat": _t("x")}}, "he") == (None, False)


def test_records_are_separate_per_language_with_light_flags_and_only_manual_is_not_style_only():
    tr.save(tr.from_text("youtube", "aB-_1234567", "he", HE, "auto", "iw"))
    tr.save(tr.from_text("youtube", "aB-_1234567", "en", "Hello everyone", "manual"))
    he, en = tr.load("youtube", "aB-_1234567", "he"), tr.load("youtube", "aB-_1234567", "en")
    assert (he["text"], he["style_only"], he["lang"]) == (HE, True, "iw") and (en["text"], en["style_only"]) == ("Hello everyone", False)
    assert tr.flags("he") == {("youtube", "aB-_1234567"): {"has_transcript": True, "transcript_status": "ok", "transcript_lang": "iw", "transcript_kind": "auto", "char_count": len(HE)}}
    assert HE not in (tr._dir() / "index.json").read_text("utf-8")
    assert not list(tr._dir().rglob("*.tmp"))
    assert all(tr.from_text("tiktok", "1", "he", HE, k)["style_only"] for k in ("auto", "embedded", "fallback"))


def test_a_damaged_index_is_rebuilt_and_a_damaged_text_file_is_an_error_that_is_fetched_again():
    tr.save(tr.from_text("youtube", "v1", "he", HE, "auto"))
    (tr._dir() / "index.json").write_text("{", "utf-8")
    assert tr.flags("he")[("youtube", "v1")]["has_transcript"] is True
    f = tr.path_of("youtube", "v1", "he")
    for bad in ("{", "[]", json.dumps({"status": "ok"})):
        f.write_text(bad, "utf-8")
        with pytest.raises(EngineError):
            tr.load("youtube", "v1", "he")
        assert tr.is_fresh("youtube", "v1", "he") is False


def test_a_file_of_another_video_is_never_returned():
    tr.save(tr.from_text("youtube", "abc", "he", HE, "auto"))
    f = tr.path_of("youtube", "abc", "he")
    d = json.loads(f.read_text("utf-8")) | {"video_id": "ABC"}                    # Windows: ABC and abc are one file name
    f.write_text(json.dumps(d), "utf-8")
    assert tr.load("youtube", "abc", "he") is None


@pytest.mark.parametrize("status,days,fresh", [("ok", 900, True), ("missing", 1, True), ("missing", 8, False), ("lang_mismatch", 6, True), ("lang_mismatch", 8, False), ("error", 0, False)])
def test_what_is_cached_and_for_how_long(status, days, fresh):
    rec = tr.record("youtube", "v", "he", status=status, text=HE) | {"checked_at": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()}
    tr.save(rec)
    assert tr.is_fresh("youtube", "v", "he") is fresh and tr.is_fresh("youtube", "v", "en") is False


@pytest.mark.parametrize("vid", ["../../x", "..\\x", "a/b", "C:evil"])
def test_a_video_id_cannot_leave_the_folder(vid):
    assert tr.path_of("youtube", vid, "he").parent == tr._dir() / "youtube"
    with pytest.raises(EngineError):
        tr.path_of("../youtube", "v", "he")


def test_old_tiktok_text_is_adopted_as_the_local_transcription_it_was_and_the_catalog_is_untouched():
    long = "מילה " * 300
    ch.append_catalog("tiktok", {"id": "1", "transcript": long, "text_source": "whisper"})
    ch.append_catalog("tiktok", {"id": "2", "transcript": HE, "text_source": "subtitles"})
    ch.append_catalog("tiktok", {"id": "3", "transcript": "", "text_source": ""})
    before = (ch.ci_dir() / "tiktok_catalog.json").read_bytes()
    assert tr.adopt_catalog() == 2 and tr.adopt_catalog() == 0
    one = tr.load("tiktok", "1", "he")
    assert (one["source_kind"], one["style_only"], one["status"], one["text"]) == ("fallback", True, "ok", long.strip())
    assert tr.load("tiktok", "2", "he")["source_kind"] == "embedded" and tr.load("tiktok", "3", "he") is None
    assert (ch.ci_dir() / "tiktok_catalog.json").read_bytes() == before


@pytest.mark.parametrize("text,reason", [
    ("ERROR: HTTP Error 429: Too Many Requests", "rate_limited"), ("Sign in to confirm you’re not a bot. Use --cookies", "rate_limited"),
    ("Sign in to confirm your age", "login_required"), ("Private video. Sign in if you've been granted access", "login_required"),
    ("Requested content is not available, rate-limit reached or login required", "login_required"), ("Video unavailable. This video has been removed", "video_unavailable"),
    ("There is no video in this post", "video_unavailable"), ("HTTP Error 503: Service Unavailable", "network"), ("<urlopen error timed out>", "network"), ("HTTP Error 403: Forbidden", "unknown")])
def test_failures_get_a_reason_and_only_the_video_is_blamed_for_its_own(text, reason):
    assert tr.reason_of(EngineError("E_DOWNLOAD_BLOCKED", details={"technical": text})) == reason
    msg = tr.issue("youtube", "v", "כותרת", reason, "he")["user_message"]
    assert ("ולא במנוע" in msg) is (reason in ("login_required", "video_unavailable"))


def test_no_editing_code_reads_the_subtitles():
    root = Path(tr.__file__).resolve().parents[1]
    users = {f.relative_to(root).as_posix() for f in root.rglob("*.py") if re.search(r"import transcripts\b|intelligence\.transcripts", f.read_text("utf-8"))}
    assert users == {"intelligence/channel_scrape.py", "ipc/handlers.py"}


def test_a_video_that_is_gone_is_not_asked_for_again_on_every_sync():
    tr.save(tr.record("youtube", "v", "he", status="error", reason="video_unavailable"))
    tr.save(tr.record("youtube", "w", "he", status="error", reason="network"))
    assert tr.is_fresh("youtube", "v", "he") and not tr.is_fresh("youtube", "w", "he")


def test_a_damaged_tiktok_file_is_fetched_again_and_never_replaced_by_the_excerpt():
    full = "מילה " * 1000
    ch.append_catalog("tiktok", {"id": "1", "transcript": full[:tr.EXCERPT_CHARS], "text_source": "whisper"})
    tr.save(tr.from_text("tiktok", "1", "he", full, "fallback"))
    assert not tr.needs_hebrew(ch.read_catalog("tiktok")[0])
    tr.path_of("tiktok", "1", "he").write_text("{", "utf-8")
    assert tr.adopt_catalog() == 0 and tr.needs_hebrew(ch.read_catalog("tiktok")[0])
    tr.path_of("tiktok", "1", "he").unlink()
    assert tr.adopt_catalog() == 0 and tr.needs_hebrew(ch.read_catalog("tiktok")[0])
    (tr._dir() / "index.json").unlink()                                         # the whole folder is gone: an excerpt is still not the full text
    assert tr.adopt_catalog() == 0 and tr.needs_hebrew(ch.read_catalog("tiktok")[0])
