"""Incremental playlist sync for Channel Style Intelligence.

1. a fast `yt-dlp --flat-playlist` listing per playlist, diffed against `seen_video_ids` (nothing new -> return at once);
2. only the new IDs are processed, by a small pool per platform. The workers only fetch; the sync thread alone saves, in playlist order, and
   checkpoints after EVERY item (an interrupted run resumes cleanly);
3. YouTube: metadata + the video's own subtitles (`--skip-download`, never any media); TikTok: subtitles first, else audio-only + local Whisper (beam 1),
   the temp audio is deleted at once; Instagram: metadata of single public links; a failing video is reported and skipped, never aborts the batch;
4. older videos without a subtitle record in the chosen language get one (`_collect_subtitles`)."""
from __future__ import annotations

import http.client
import json
import random
import re
import shutil
import tempfile
import threading
import time
import urllib.request
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from urllib.parse import quote
from pathlib import Path
from typing import Callable

from ..core.errors import Cancelled, EngineError
from ..core.log import log, technical
from ..core.procs import CancelToken, find_tool, run
from . import channel as ch
from . import transcripts as tr

UP_TO_DATE_HE = "הכול מעודכן — אין סרטונים חדשים"
TT_JITTER = (1.0, 2.0)
_WHISPER = threading.Semaphore(1)                        # local transcription loads the machine: one at a time, whatever the pool size


def _base() -> list[str]:
    from ..workspace.shorts_library import ytdlp_cmd

    return ytdlp_cmd()


def _ffmpeg_args() -> list[str]:
    try:
        return ["--ffmpeg-location", str(Path(find_tool("ffmpeg")).parent)]
    except EngineError:
        return []


def _json(text: str) -> dict:
    for line in reversed(text.strip().splitlines()):
        try:
            d = json.loads(line)
            if isinstance(d, dict):
                return d
        except ValueError:
            continue
    return {}


_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
_MIX = re.compile(r"/@([^/]+)/(?:playlist|collection)/[^/]*?-(\d{8,})/?$")
_TT_VIDEO = re.compile(r"/@([\w.\-]+)/video/(\d{10,})")


def _http_get(url: str, timeout: int = 20, limit: int = 3_000_000) -> str:
    """Plain public GET with a browser User-Agent (no cookies, no download). Raises OSError on any failure."""
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:                       # noqa: S310 — https only (normalised upstream)
        return r.read(limit).decode("utf-8", "replace")


def _http_captions(url: str) -> str:
    """A caption file in full: one that reaches the limit is refused, never silently cut."""
    text = _http_get(url, limit=tr.POLICY.max_caption_bytes)
    if len(text.encode("utf-8")) >= tr.POLICY.max_caption_bytes:
        raise ValueError("caption file too large")
    return text


def is_expired_url(url: str | None) -> bool:
    """True when a signed remote CDN URL (such as TikTok's `x-expires=<epoch>`) has already expired."""
    if not url or not str(url).startswith(("http://", "https://")):
        return False
    from urllib.parse import parse_qs, urlparse

    exp = (parse_qs(urlparse(str(url)).query).get("x-expires") or [None])[0]
    s = str(exp) if exp is not None else ""
    return bool(s and s.isascii() and s.isdigit() and int(s) <= int(time.time()) + 60)


def _download_bytes(url: str, timeout: int = 15) -> bytes:
    from ..core import paths

    paths.inject_truststore()
    headers = {"User-Agent": _UA, "Accept": "image/webp,image/jpeg,image/png,*/*;q=0.5"}
    if "tiktok" in url.lower():
        headers["Referer"] = "https://www.tiktok.com/"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:                       # noqa: S310 — https only
        return r.read(4_000_000)


def _thumb_ext(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def cache_thumbnail(plat: str, vid: str, url: str | None, downloader: Callable[[str], bytes] | None = _download_bytes) -> str | None:
    """Download `url` into `profiles/channel_intelligence/thumbs/<plat>_<vid>.<ext>` and return the local path (or existing cached path)."""
    if plat not in ch.CATALOGS:
        return None
    existing = ch.local_thumb_path(plat, vid)
    if not url or not str(url).startswith(("http://", "https://")):
        return str(existing) if existing else None
    if downloader is None:
        return str(existing) if existing else (None if is_expired_url(str(url)) else str(url))
    try:
        data = downloader(str(url))
    except Exception as ex:                                                       # noqa: BLE001 — thumbnail failure never aborts scraping
        log("intelligence", f"thumbnail download skipped: {plat}:{vid}", level="WARN", error=f"{type(ex).__name__}: {ex}"[:160])
        return str(existing) if existing else None
    ext = _thumb_ext(data) if data and len(data) >= 32 else None
    if ext is None:
        log("intelligence", f"thumbnail payload rejected (unsupported format): {plat}:{vid}", level="WARN", size=len(data) if data else 0)
        return str(existing) if existing else None
    sid = re.sub(r"[^A-Za-z0-9_-]", "_", str(vid).strip())[:80]
    if not sid:
        return str(existing) if existing else None
    dest = ch.thumbs_dir() / f"{plat}_{sid}{ext}"
    from ..core.atomic import write_bytes_atomic

    write_bytes_atomic(dest, data)
    for other in (".jpg", ".webp", ".png"):
        if other != ext:
            (dest.parent / f"{plat}_{sid}{other}").unlink(missing_ok=True)
    return str(dest)


def tiktok_item_meta(it: dict) -> dict:
    """One `mix/item_list` entry -> the metadata fields: stats.playCount/diggCount/commentCount/shareCount, createTime, video.duration, video.cover."""
    st, vid = it.get("stats") or {}, it.get("video") or {}
    ct = _int(it.get("createTime"))
    views, likes = _int(st.get("playCount")), _int(st.get("diggCount"))
    return {"platform": "tiktok", "view_count": views, "like_count": likes, "comment_count": _int(st.get("commentCount")), "share_count": _int(st.get("shareCount")),
            "upload_date": datetime.fromtimestamp(ct, timezone.utc).strftime("%Y%m%d") if ct else None, "duration_sec": _int(vid.get("duration")),
            "thumbnail_url": vid.get("cover") or vid.get("originCover") or None, "engagement_rate": round(likes / views, 4) if views and likes is not None else None}


def tiktok_mix_id(url: str) -> tuple[str, str] | None:
    """`.../@user/playlist/<name>-<mix_id>` -> (user, mix_id); yt-dlp cannot list these, TikTok's web API can."""
    from urllib.parse import unquote, urlparse

    m = _MIX.search(unquote(urlparse(url).path))
    return (m.group(1), m.group(2)) if m else None


def tiktok_playlist(url: str, fetch: Callable[[str], str] = _http_get, max_pages: int = 20) -> list[dict]:
    """Video list of a TikTok playlist: the web `mix/item_list` JSON (paged), else the ids found in the playlist HTML."""
    ident = tiktok_mix_id(url)
    if not ident:
        raise EngineError("E_DOWNLOAD_BLOCKED", "לא הצלחתי לזהות את מזהה הפלייליסט בטיקטוק", details={"url": url})
    user, mix = ident
    out: dict[str, dict] = {}
    cursor, err = 0, ""
    try:
        for _ in range(max_pages):
            d = json.loads(fetch(f"https://www.tiktok.com/api/mix/item_list/?aid=1988&mixId={mix}&count=30&cursor={cursor}"))
            for it in d.get("itemList") or []:
                vid = str(it.get("id") or "")
                if vid:
                    u = (it.get("author") or {}).get("uniqueId") or user
                    out.setdefault(vid, {"id": vid, "url": f"https://www.tiktok.com/@{u}/video/{vid}", "title": str(it.get("desc") or "")[:200], "meta": tiktok_item_meta(it)})
            if not d.get("hasMore") or int(d.get("cursor") or 0) <= cursor:
                break
            cursor = int(d["cursor"])
    except (OSError, ValueError, TypeError, AttributeError) as e:
        err = f"{type(e).__name__}: {e}"[:200]
        log("intelligence", "tiktok playlist JSON failed, trying the HTML", level="WARN", error=err)
    if not out:
        try:
            html = fetch(f"https://www.tiktok.com/@{quote(user)}/playlist/x-{mix}")        # SIGI_STATE / __UNIVERSAL_DATA_FOR_REHYDRATION__ embed the video links
            for u, vid in _TT_VIDEO.findall(html):
                out.setdefault(vid, {"id": vid, "url": f"https://www.tiktok.com/@{u}/video/{vid}", "title": ""})
        except OSError as e:
            err = err or f"{type(e).__name__}: {e}"[:200]
    if not out:
        raise EngineError("E_DOWNLOAD_BLOCKED", "טיקטוק חסם את קריאת הפלייליסט (נסו שוב מאוחר יותר)", details={"url": url, "technical": err or "empty playlist"})
    return list(out.values())


def list_entries(url: str, cancel: CancelToken | None, runner: Callable = run, fetch: Callable[[str], str] = _http_get) -> list[dict]:
    """The videos of a source; a single-video link is its own list of one."""
    vid = ch.single_id(url)
    return [{"id": vid, "url": url, "title": ""}] if vid else list_playlist(url, cancel, runner, fetch)


def list_playlist(url: str, cancel: CancelToken | None, runner: Callable = run, fetch: Callable[[str], str] = _http_get) -> list[dict]:
    if tiktok_mix_id(url):
        return tiktok_playlist(url, fetch)
    cmd = [*_base(), "--flat-playlist", "--dump-single-json", "--no-warnings", "--no-config", "--socket-timeout", "20", "--", url]
    res = runner(cmd, cancel=cancel, timeout=180, check=False, stage="intelligence")
    d = _json(res.text)
    if res.returncode != 0 or not d:
        raise _blocked(res.stderr.decode("utf-8", "replace"), message="לא הצלחתי לקרוא את הפלייליסט (חסום או לא נגיש)", url=url)
    out = []
    for e in d.get("entries") or []:
        if isinstance(e, dict) and e.get("id"):
            out.append({"id": str(e["id"]), "url": e.get("url") or e.get("webpage_url") or "", "title": e.get("title") or ""})
    if not out:                                                # a private / deleted playlist lists nothing: that is not "up to date"
        raise EngineError("E_DOWNLOAD_BLOCKED", "הפלייליסט ריק או לא נגיש", details={"url": url, "technical": "empty playlist"})
    return out


_JSON_VAL = re.compile(r"ytInitialPlayerResponse\s*=\s*")


def youtube_watch_meta(vid: str, fetch: Callable[[str], str] = _http_get) -> dict:
    """Public watch page -> `videoDetails` (title + shortDescription); no download, no cookies."""
    html = fetch(f"https://www.youtube.com/watch?v={vid}&hl=en")
    m = _JSON_VAL.search(html)
    if not m:
        raise OSError("ytInitialPlayerResponse not found")
    vd = json.JSONDecoder().raw_decode(html, m.end())[0].get("videoDetails") or {}
    if not vd:
        raise OSError("videoDetails missing")
    def first(*pats: str) -> str | None:
        for p in pats:
            if m2 := re.search(p, html):
                return m2.group(1)
        return None

    def num(v: str | None) -> int | None:
        return int(v.replace(",", "")) if v and v.replace(",", "").isdigit() else None

    up = first(r'"(?:uploadDate|publishDate)"\s*:\s*"(\d{4}-\d{2}-\d{2})')
    return {"title": vd.get("title") or "", "description": vd.get("shortDescription") or "",
            "view_count": int(vd["viewCount"]) if str(vd.get("viewCount", "")).isdigit() else None,
            "duration": int(vd["lengthSeconds"]) if str(vd.get("lengthSeconds", "")).isdigit() else None,
            "like_count": num(first(r'"likeCount"\s*:\s*"?(\d[\d,]*)', r'"label"\s*:\s*"([\d,]+) likes?"')),     # ytInitialData
            "comment_count": num(first(r'"commentCount"\s*:\s*"?(\d[\d,]*)', r'"commentsEntryPointHeaderRenderer".{0,400}?"simpleText"\s*:\s*"([\d,]+)"')),
            "upload_date": up.replace("-", "") if up else None, "thumbnail": f"https://i.ytimg.com/vi/{vd.get('videoId') or ''}/hqdefault.jpg" if vd.get("videoId") else None}


META_VERSION = 2                                         # 2: duration_sec + default thumbnail + TikTok JSON stats
MAX_COMMENTS = 12


def _int(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def meta_from_info(info: dict, plat: str) -> dict:
    """yt-dlp info -> the rich per-video metadata. Anything missing is None / []: a video is never failed for lacking a counter or comments."""
    views, likes = _int(info.get("view_count")), _int(info.get("like_count"))
    raw = [c for c in (info.get("comments") or []) if isinstance(c, dict) and str(c.get("text") or "").strip()]
    raw.sort(key=lambda c: -(_int(c.get("like_count")) or 0))
    return {"platform": plat, "thumbnail_url": info.get("thumbnail") or None, "upload_date": info.get("upload_date"), "view_count": views, "like_count": likes,
            "comment_count": _int(info.get("comment_count")), "share_count": _int(info.get("repost_count") if info.get("repost_count") is not None else info.get("share_count")),
            "engagement_rate": round(likes / views, 4) if views and likes is not None else None,
            "duration_sec": _int(round(info["duration"])) if isinstance(info.get("duration"), (int, float)) and not isinstance(info.get("duration"), bool) else None,
            "top_comments": [" ".join(str(c["text"]).split())[:200] for c in raw[:MAX_COMMENTS]], "meta_v": META_VERSION}


_YT_ARGS = ["--extractor-args", "youtube:player_client=android,web", "--extractor-args", f"youtube:max_comments={MAX_COMMENTS},{MAX_COMMENTS},0,0;comment_sort=top", "--write-comments"]
_YT_META = [*_YT_ARGS, "--ignore-no-formats-error"]      # only text is read: a video whose streams yt-dlp cannot open still has its metadata and subtitles


def _yt_meta(d: dict, vid: str) -> dict:
    m = meta_from_info(d, "youtube")
    m["thumbnail_url"] = m["thumbnail_url"] or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    return m


def _fill(primary: dict, fallback: dict) -> dict:
    """`primary` wins; anything it lacks (None / [] / "") comes from `fallback`."""
    return {**primary, **{k: v for k, v in fallback.items() if primary.get(k) in (None, [], "") and v not in (None, [], "")}}


ItemCb = Callable[[str, int, "str | None"], None]       # (Hebrew sub-stage, 0-100 percent of the current video, active model id or None)


def _asr_model_id() -> str:
    from ..core import paths

    return paths.MODEL_NAME


def _blocked(err: str, extra: str = "", message: str | None = None, **details) -> EngineError:
    """yt-dlp failed. The reason comes from its FULL output: the telling words are often at the start, and only the end is kept for display."""
    return EngineError("E_DOWNLOAD_BLOCKED", message, details={**details, "technical": (err[-300:] + extra)[-400:], "sync_reason": tr.reason_of(err + extra)})


_NO_TITLE = re.compile(r"^(?:youtube video #.*)?$")       # the name yt-dlp makes up when it could not read the video


def _youtube_info(vid: str, cancel, runner, extra: list[str]) -> tuple[dict, str]:
    """-> (yt-dlp info, {} when it failed; its warnings / error). Warnings stay on: yt-dlp hides refused subtitles behind one."""
    cmd = [*_base(), "--skip-download", "--dump-json", "--no-playlist", "--no-config", "--socket-timeout", "20", *extra, "--", f"https://www.youtube.com/watch?v={vid}"]
    res = runner(cmd, cancel=cancel, timeout=120, check=False, stage="intelligence")
    err = res.stderr.decode("utf-8", "replace")
    info = _json(res.text) if res.returncode == 0 else {}
    if not info.get("formats") and _NO_TITLE.match(str(info.get("title") or "")):       # a bot wall / private video that `--ignore-no-formats-error` let through empty
        info = {}
    return info, err


def _youtube_scrape(vid: str, cancel, runner, fetch: Callable[[str], str], on_item: ItemCb | None = None) -> tuple[dict, dict, str]:
    """-> (catalog item, yt-dlp info or {} when only the public page could be read, yt-dlp's stderr)."""
    if on_item:
        on_item("שולף מטא-דאטה", 10, None)
    info, err = _youtube_info(vid, cancel, runner, _YT_META)
    d = info
    if d and not d.get("formats") and (d.get("view_count") is None or not d.get("description")):      # half blocked: the public page has what is missing
        try:
            d = _fill(d, youtube_watch_meta(vid, fetch))
        except (OSError, ValueError, http.client.HTTPException):
            pass
    if not d:
        try:                                                  # bot check / sign-in wall: the public page still carries title + description
            d = youtube_watch_meta(vid, fetch)
            log("intelligence", "yt-dlp blocked, used the public watch page", level="WARN", video=vid)
        except (OSError, ValueError) as e:
            raise _blocked(err, f" | html: {e}") from None
    return {**_yt_meta(d, vid), "id": vid, "title": d.get("title") or "", "description": (d.get("description") or "")[:6000],
            "url": d.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}"}, info, err


def _youtube_item(vid: str, cancel, runner, fetch: Callable[[str], str] = _http_get, *, on_item: ItemCb | None = None) -> dict:
    return _youtube_scrape(vid, cancel, runner, fetch, on_item)[0]


def _youtube_subtitles(vid: str, info: dict, err: str, lang: str, captions: Callable[[str], str], retry: Callable, on_item: ItemCb | None = None) -> dict:
    """The video's own subtitles in `lang` -> a transcript record. Never raises for a bad file: the metadata is saved either way."""
    if not info:
        return tr.record("youtube", vid, lang, status="error", reason=tr.reason_of(err))
    track, other = tr.pick_track(info, lang)
    if track is None:
        if "missing subtitles languages because a po token" in err.lower():        # YouTube refused to list them: not the same as "has none"
            return tr.record("youtube", vid, lang, status="error", reason="rate_limited")
        if not other and not info.get("formats") and (why := tr.reason_of(err)) != "unknown":      # blocked half-way: nobody knows whether it has subtitles
            return tr.record("youtube", vid, lang, status="error", reason=why)
        return tr.record("youtube", vid, lang, status="lang_mismatch" if other else "missing", reason="captions_wrong_language" if other else "captions_missing")
    if on_item:
        on_item("שולף כתוביות", 60, None)
    try:
        raw = retry(lambda: captions(track.url))
    except (OSError, ValueError, http.client.HTTPException) as e:
        reason = tr.reason_of(e)
        return tr.record("youtube", vid, lang, status="error", reason=reason if reason in tr.TRANSIENT else "captions_unreadable")
    if not raw.strip():
        return tr.record("youtube", vid, lang, status="error", reason="captions_unreadable")
    return tr.from_text("youtube", vid, lang, tr.clean_captions(raw), track.kind, track.lang)


def _instagram_item(entry: dict, cancel, runner, download_image: Callable[[str], bytes] | None = None, on_item: ItemCb | None = None) -> dict:
    """Metadata of one public reel / post, read without signing in. yt-dlp has no subtitles for Instagram."""
    vid, url = entry["id"], entry["url"]
    if on_item:
        on_item("שולף מטא-דאטה", 10, None)
    res = runner([*_base(), "--skip-download", "--dump-single-json", "--no-playlist", "--no-warnings", "--no-config", "--socket-timeout", "20", "--", url],
                 cancel=cancel, timeout=120, check=False, stage="intelligence")
    d = _json(res.text)
    if res.returncode != 0 or not d:
        raise _blocked(res.stderr.decode("utf-8", "replace"))
    if d.get("_type") == "playlist":                             # a post with several videos: its first one
        d = _fill(d, next((e for e in d.get("entries") or [] if isinstance(e, dict)), {}))
    m = meta_from_info(d, "instagram")
    cached = cache_thumbnail("instagram", vid, m["thumbnail_url"], download_image)
    m["thumbnail_url"] = cached or m["thumbnail_url"]
    text = " ".join(str(d.get("description") or "").split())
    title = str(d.get("title") or "")
    return {**m, "id": vid, "title": text[:120] if text and (not title or title.startswith("Video by ")) else title, "description": str(d.get("description") or "")[:6000], "url": url}


def _whisper(audio: Path, tmp: Path, cancel, transcribe: Callable) -> str:
    while not _WHISPER.acquire(timeout=0.2):
        if cancel:
            cancel.check("intelligence")
    try:
        words, _ = transcribe(audio, tmp, cancel, 1)
        return " ".join(w["text"] for w in words)
    finally:
        _WHISPER.release()


def _tiktok_item(entry: dict, cancel, runner, transcribe: Callable, download_image: Callable[[str], bytes] | None = None, on_item: ItemCb | None = None, *, lang: str = "he") -> dict:
    """-> the catalog item (its text is always Hebrew: the prompts read it) + `_record`, its transcript record (None = not decided: the audio waits for the ASR model). Whisper only knows Hebrew, so another `lang` has subtitles only."""
    vid, url = entry["id"], entry.get("url") or ""
    step = on_item or (lambda *_: None)
    step("שולף מטא-דאטה", 10, None)
    tmp = Path(tempfile.mkdtemp(prefix="ci_tt_"))
    try:
        cmd = [*_base(), "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "he.*,iw.*" if lang == "he" else "en.*", "--sub-format", "vtt/srt/best",
               "--write-comments", "--print-json", "--no-playlist", "--no-warnings", "--no-config", "--socket-timeout", "20", "-o", str(tmp / "v.%(ext)s"), "--", url]
        res = runner(cmd, cancel=cancel, timeout=120, check=False, stage="intelligence")
        info = _json(res.text)
        if res.returncode != 0 and not info:
            raise _blocked(res.stderr.decode("utf-8", "replace"))
        text, src, rec = "", "", None
        for f in sorted(tmp.glob("v.*")):
            if f.suffix.lower() in (".vtt", ".srt"):
                got = tr.from_text("tiktok", vid, lang, tr.clean_captions(f.read_text(encoding="utf-8", errors="replace")), "embedded", f.name.split(".")[1])
                if rec is None or got["status"] == "ok":
                    rec = got
                if got["status"] == "ok":
                    text, src = got["text"], "subtitles"
                    break
        if not text and lang != "he":
            other = any(not tr.is_lang(c, lang) for c in (info.get("subtitles") or {}))
            rec = rec or tr.record("tiktok", vid, lang, status="lang_mismatch" if other else "missing", reason="captions_wrong_language" if other else "captions_missing")
        elif not text:                                           # tier 2: audio only, local Whisper, deleted straight away
            from ..core import paths
            from ..workspace import shorts_library as lib

            if transcribe is not lib.transcribe_clip or paths.resolve_asr_model() is not None:
                step("מוריד אודיו", 40, None)
                a = [*_base(), *_ffmpeg_args(), "-f", "ba/b", "--no-playlist", "--no-warnings", "--no-config", "--max-filesize", "60M", "--socket-timeout", "20",
                     "-o", str(tmp / "audio.%(ext)s"), "--", url]
                r2 = runner(a, cancel=cancel, timeout=180, check=False, stage="intelligence")
                audio = next((p for p in tmp.glob("audio.*") if p.suffix.lower() not in (".part", ".ytdl")), None)
                if r2.returncode != 0 or audio is None:
                    raise _blocked(r2.stderr.decode("utf-8", "replace"))
                step("מתמלל", 65, _asr_model_id())
                try:
                    text, src = _whisper(audio, tmp, cancel, transcribe), "whisper"
                    rec = tr.from_text("tiktok", vid, lang, text, "fallback")
                except EngineError as ex:
                    if ex.code in ("E_NO_AUDIO", "E_INVALID_ARGUMENT"):       # silent, or too long for it: trying again changes nothing
                        rec = tr.record("tiktok", vid, lang, status="missing", reason="captions_missing")
                    elif ex.code == "E_MODEL_MISSING":
                        rec = None
                        log("intelligence", f"tiktok whisper deferred until ASR model installed: {vid}", level="INFO")
                    else:
                        raise
                finally:
                    audio.unlink(missing_ok=True)
            else:
                rec = None
                log("intelligence", f"tiktok whisper deferred until ASR model installed: {vid}", level="INFO")
        merged = _fill(meta_from_info(info, "tiktok"), entry.get("meta") or {})
        if merged.get("thumbnail_url"):
            cached = cache_thumbnail("tiktok", vid, merged["thumbnail_url"], download_image)
            merged["thumbnail_url"] = cached or (None if is_expired_url(merged["thumbnail_url"]) else merged["thumbnail_url"])
        return {**merged, "id": vid, "title": info.get("title") or info.get("description") or entry.get("title") or "",
                "duration": info.get("duration"), "url": info.get("webpage_url") or url, **({"transcript": text[:tr.EXCERPT_CHARS], "text_source": src} if lang == "he" else {"transcript": "", "text_source": ""}), "_record": rec}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _tiktok_meta_map(fetch: Callable[[str], str]) -> dict[str, dict]:
    """id -> metadata for every video of the configured TikTok playlists, from the web JSON (one cheap listing, no per-video request)."""
    out: dict[str, dict] = {}
    try:
        sources = ch.read_sources()
    except EngineError as e:                                # the status event tells the user; the other videos are still refreshed one by one
        log("intelligence", f"playlist list unreadable: {e.code}", level="ERROR", exc=e)
        return out
    for src in sources:
        try:
            plat, url = ch.normalize_url(src)
            if plat == "tiktok":
                out.update({e["id"]: e.get("meta") or {} for e in tiktok_playlist(url, fetch)})
        except EngineError:
            continue
    return out


def backfill_metadata(*, force: bool = False, cancel: CancelToken | None = None, on_progress: Callable[[str, int, int], None] | None = None, runner: Callable = run,
                      on_title: Callable[[str], None] | None = None, fetch: Callable[[str], str] = _http_get, transcribe: Callable | None = None, sleep: Callable[[float], None] = time.sleep,
                      download_image: Callable[[str], bytes] | None = None, on_item: ItemCb | None = None) -> int:
    """Complete / refresh the metadata of EXISTING catalog items (views, likes, comments, dates, duration, thumbnail, top comments). `force` = every item,
    otherwise only those scraped before `META_VERSION` or TikTok items missing a local cached thumbnail. TikTok items whose transcript is empty also get it now. Transcripts that exist, `editor_*` and
    `ai_*` fields are never touched. -> items processed."""
    from ..core import paths

    dl = download_image if download_image is not None else (_download_bytes if fetch is _http_get else None)
    can_transcribe = transcribe is not None or paths.resolve_asr_model() is not None

    def no_text(p: str, i: dict) -> bool:
        return can_transcribe and p == "tiktok" and tr.needs_hebrew(i)

    def needs_thumb(p: str, i: dict) -> bool:
        return dl is not None and p == "tiktok" and (i.get("thumb_tries") or 0) < 2 and ch.local_thumb_path("tiktok", str(i.get("id") or "")) is None

    todo = [(p, i) for p in ch.CATALOGS if force or p != "instagram" for i in ch.read_catalog(p)
            if force or no_text(p, i) or needs_thumb(p, i) or (i.get("meta_v") != META_VERSION and (i.get("meta_tries") or 0) < 2)]
    if not todo:
        return 0
    tt = _tiktok_meta_map(fetch) if any(p == "tiktok" for p, _ in todo) else {}
    if transcribe is None and any(no_text(p, i) for p, i in todo):
        from ..workspace import shorts_library as lib

        transcribe = lib.transcribe_clip
    for n, (plat, it) in enumerate(todo, 1):
        if cancel:
            cancel.check("intelligence")
        if on_title:
            on_title(str(it.get("title") or it.get("id") or ""))
        if on_progress:
            on_progress(f"מרענן נתוני סרטונים {n}/{len(todo)} ({round((n - 1) * 100 / len(todo))}%)...", n - 1, len(todo))
        vid = it["id"]
        url = it.get("url") or (f"https://www.youtube.com/watch?v={vid}" if plat == "youtube" else "")
        fields: dict = {}
        if on_item:
            on_item("שולף מטא-דאטה", 10, None)
        try:
            if plat == "tiktok":
                fields = dict(tt.get(vid) or {})
                if no_text(plat, it):                           # fill ONLY a missing Hebrew text (subtitles, else local Whisper)
                    full = _tiktok_item({"id": vid, "url": url, "title": it.get("title") or "", "meta": fields}, cancel, runner, transcribe, download_image=dl, on_item=on_item)
                    if rec := full.pop("_record"):
                        tr.save(rec)
                    fields = {k: v for k, v in full.items() if k not in ("id", "title", "url")}
                elif (not fields or (needs_thumb(plat, it) and not fields.get("thumbnail_url"))) and url:
                    res = runner([*_base(), "--skip-download", "--dump-json", "--no-playlist", "--no-warnings", "--no-config", "--socket-timeout", "20",
                                  "--write-comments", "--", url], cancel=cancel, timeout=120, check=False, stage="intelligence")
                    fields = _fill(meta_from_info(_json(res.text), "tiktok") if res.returncode == 0 and _json(res.text) else {}, fields)
                if force or ch.local_thumb_path("tiktok", vid) is None:
                    cand = fields.get("thumbnail_url") or (it.get("thumbnail_url") if not is_expired_url(it.get("thumbnail_url")) else None)
                    cached = cache_thumbnail("tiktok", vid, cand, dl)
                    if cached and (dl is None or not cached.startswith(("http://", "https://"))):
                        fields["thumbnail_url"] = cached
                        fields["thumb_tries"] = 0
                    elif dl is not None:
                        fields.pop("thumbnail_url", None)
                        fields["thumb_tries"] = (it.get("thumb_tries") or 0) + 1
            elif plat == "instagram":
                fields = {k: v for k, v in _instagram_item({"id": vid, "url": url}, cancel, runner, dl).items() if k not in ("id", "title", "url", "description")}
            else:
                d, _err = _youtube_info(vid, cancel, runner, _YT_META)
                try:
                    fields = _yt_meta(d or youtube_watch_meta(vid, fetch), vid)
                    if d:                                        # yt-dlp worked but may lack counters: the public page fills the gaps
                        fields = _fill(fields, _yt_meta(youtube_watch_meta(vid, fetch), vid)) if fields.get("like_count") is None else fields
                except (OSError, ValueError):
                    fields = _yt_meta(d, vid) if d else {}
        except Cancelled:
            raise
        except EngineError as ex:
            if ex.code == "E_YTDLP_MISSING":
                raise
            log("intelligence", f"metadata refresh skipped: {vid}", level="WARN", exc=ex, technical=technical(ex))
        except Exception as ex:                                 # noqa: BLE001 — metadata is a bonus, never a failure
            log("intelligence", f"metadata refresh skipped: {vid}", level="WARN", exc=ex, technical=technical(ex))
        fields = {k: v for k, v in fields.items() if v not in (None, [], "")}       # never blank an existing value
        has_meta = any(k not in ("thumb_tries", "thumbnail_url") for k in fields)
        if plat == "tiktok" and ch.local_thumb_path("tiktok", vid) is None and is_expired_url(it.get("thumbnail_url")) and "thumbnail_url" not in fields:
            fields["thumbnail_url"] = None
        if plat == "tiktok" and "transcript" not in fields and no_text(plat, it):
            fields["meta_tries"] = (it.get("meta_tries") or 0) + 1
        elif has_meta:
            fields["meta_v"] = META_VERSION
        elif it.get("meta_v") != META_VERSION:
            fields["meta_tries"] = (it.get("meta_tries") or 0) + 1
        if on_item:
            on_item("שומר", 95, None)
        ch.update_catalog_item(plat, vid, fields)
        if plat == "tiktok" and n < len(todo) and "transcript" in fields:
            sleep(random.uniform(*TT_JITTER))
    if on_title:
        on_title("")
    if on_item:
        on_item("", 0, None)
    if on_progress:
        on_progress(f"רועננו נתוני {len(todo)}/{len(todo)} סרטונים (100%)", len(todo), len(todo))
    return len(todo)


def _abandoned_he(n: int) -> str:
    return f" · {n} סרטונים לא ינוסו שוב אחרי {ch.MAX_FAILURES} כישלונות" if n else ""


def _with_retry(fn: Callable, cancel: CancelToken | None, sleep: Callable[[float], None], rng: random.Random, policy: tr.SubtitlePolicy):
    """Runs `fn`, again after a growing pause while the failure is temporary (rate limit, network)."""
    for k in range(policy.tries):
        try:
            return fn()
        except Cancelled:
            raise
        except Exception as ex:                                 # noqa: BLE001 — classified, and re-raised unless it is worth another try
            if k == policy.tries - 1 or tr.reason_of(ex) not in tr.TRANSIENT:
                raise
            _pause(policy.backoff_sec[min(k, len(policy.backoff_sec) - 1)] + rng.uniform(0, policy.jitter_sec), cancel, sleep)


def _pause(sec: float, cancel: CancelToken | None, sleep: Callable[[float], None]) -> None:
    if cancel is not None and sleep is time.sleep:
        cancel.sleep(sec)                                       # wakes at once on cancel
    else:
        sleep(sec)


class _SyncToken(CancelToken):
    """The token all workers of one sync share. It follows the user's cancel, and can also end only the workers when the sync itself fails."""

    def __init__(self, parent: CancelToken | None) -> None:
        super().__init__()
        self._parent = parent

    def is_set(self) -> bool:
        return super().is_set() or (self._parent is not None and self._parent.is_set())

    def check(self, stage: str | None = None) -> None:
        if self.is_set():
            raise Cancelled(stage)

    def sleep(self, seconds: float) -> None:
        (self._parent or super()).sleep(seconds)
        self.check()

    def register(self, proc) -> None:
        super().register(proc)
        if self._parent is not None:
            self._parent.register(proc)

    def unregister(self, proc) -> None:
        super().unregister(proc)
        if self._parent is not None:
            self._parent.unregister(proc)


class _Stages:
    """Live sub-stage of the one video the progress line names, although others are already being fetched behind it."""

    def __init__(self, on_item: ItemCb | None) -> None:
        self._emit, self._lock, self._head, self._last = on_item, threading.Lock(), -1, {}

    def reporter(self, i: int) -> ItemCb:
        def report(stage: str, pct: int, mdl: str | None) -> None:
            with self._lock:
                self._last[i] = (stage, pct, mdl)
                if i == self._head and self._emit:
                    self._emit(stage, pct, mdl)
        return report

    def head(self, i: int) -> None:
        with self._lock:
            self._head = i
            if i in self._last and self._emit:
                self._emit(*self._last[i])


def _run_pool(items: list, work: Callable, *, workers: int, cancel: CancelToken, stages: _Stages, on_head: Callable, on_result: Callable, pace: Callable | None = None,
              policy: tr.SubtitlePolicy = tr.POLICY) -> bool:
    """`work(item, report)` on up to `workers` threads; `on_result(item, future)` on THIS thread, in the order of `items`. It returns False to start no more.
    Every child process belongs to `cancel`, so a cancel kills all of them; results not handed over by then are dropped. -> whether every item was handled."""
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="subtitle-sync")
    flying: deque[tuple[int, Future]] = deque()
    nxt, going = 0, True
    try:
        while nxt < len(items) or flying:
            if not flying:
                if not going:
                    return False
                cancel.check("intelligence")
                on_head(items[nxt])
                stages.head(nxt)
            else:
                on_head(items[flying[0][0]])
                stages.head(flying[0][0])
            while going and nxt < len(items) and len(flying) < workers and not cancel.is_set():
                if pace:
                    pace()
                flying.append((nxt, pool.submit(work, items[nxt], stages.reporter(nxt))))
                nxt += 1
            if not flying:
                continue
            i, fut = flying.popleft()
            waited = 0.0
            while not wait([fut], timeout=0.1).done:
                if cancel.is_set():
                    waited += 0.1
                    if waited >= policy.cancel_grace_sec:       # its process is dead already; a plain web request ends by its own timeout
                        raise Cancelled("intelligence")
            going = on_result(items[i], fut) and going
            cancel.check("intelligence")
        return True
    except BaseException:                                       # cancelled, or the sync itself failed (disk, missing yt-dlp): no child process outlives it
        cancel.cancel()
        for _, f in flying:
            f.cancel()
        wait([f for _, f in flying], timeout=policy.cancel_grace_sec)
        raise
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def sync(*, cancel: CancelToken | None = None, on_progress: Callable[[str, int, int], None] | None = None, runner: Callable = run,
         on_title: Callable[[str], None] | None = None, transcribe: Callable | None = None, sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None,
         fetch: Callable[[str], str] = _http_get, download_image: Callable[[str], bytes] | None = None, on_item: ItemCb | None = None) -> dict:
    """-> {up_to_date, new, youtube, tiktok, instagram, failed, listing_failed, subtitles, errors, item_issues, he_message}. Raises `Cancelled` (state already checkpointed)."""
    from ..workspace import shorts_library as lib

    cancel = _SyncToken(cancel)
    dl = download_image if download_image is not None else (_download_bytes if fetch is _http_get else None)
    transcribe = transcribe or lib.transcribe_clip
    rng = rng or random.Random()
    lang = ch.subtitle_lang()
    captions = _http_captions if fetch is _http_get else fetch
    issues: list[dict] = []
    limited = {p: 0 for p in ch.CATALOGS}                       # temporary failures in a row: of whole videos ..
    subs_limited = {p: 0 for p in ch.CATALOGS}                  # .. and of subtitles only, which never hold back the metadata
    handled: set[tuple[str, str]] = set()

    def retry(fn: Callable):
        return _with_retry(fn, cancel, sleep, rng, tr.POLICY)

    def note(plat: str, vid: str, title: str, reason: str | None) -> None:
        if not any((x["platform"], x["video_id"], x["reason_code"]) == (plat, vid, reason) for x in issues):
            issues.append(tr.issue(plat, vid, title, reason, lang))

    def keep_going(counter: dict[str, int], plat: str, reason: str | None) -> bool:
        counter[plat] = counter[plat] + 1 if reason in tr.TRANSIENT else 0
        return counter[plat] < tr.POLICY.stop_after_blocks

    say = on_progress or (lambda *_: None)
    state = ch.read_state()
    plans: list[tuple[str, str, list[dict]]] = []
    errors: list[str] = []

    def add_error(label: str, ex: Exception) -> None:
        if len(errors) >= 5:
            return
        if isinstance(ex, EngineError):
            tech = str(ex.details.get("technical") or ex.details.get("stderr") or "").strip()
            msg = f"{label}: {ex.he_message}" + (f" ({tech[-160:]})" if tech else "")
        else:
            msg = f"{label}: {technical(ex)}"
        if msg not in errors:
            errors.append(msg)

    sources = ch.read_sources()
    num_sources = len(sources)
    if num_sources == 0:
        say("בודק פלייליסטים...", 0, 0)
    listing_failed = abandoned = 0
    unreachable: set[str] = set()
    for idx, url in enumerate(sources, 1):
        if cancel:
            cancel.check("intelligence")
        say(f"סורק {idx}/{num_sources} פלייליסטים ({round((idx - 1) * 100 / num_sources)}%)...", idx - 1, num_sources)
        if on_item:
            on_item("שולף רשימת סרטונים", round((idx - 1) * 100 / num_sources), None)
        try:
            plat, url = ch.normalize_url(url)
            ch.writable_catalog(plat)                              # unreadable: this playlist is reported before anything is downloaded for it
            entries = list_entries(url, cancel, runner, fetch)
        except Cancelled:
            raise
        except EngineError as e:
            if e.code == "E_YTDLP_MISSING":
                raise
            log("intelligence", f"playlist listing failed: {e.code}", level="ERROR", exc=e, url=url)
            add_error(url, e)
            listing_failed += 1
            if tr.reason_of(e) in tr.TRANSIENT:
                unreachable.add(ch.normalize_url(url)[0])
            continue
        st = state.setdefault(url, {})
        if not st.get("seen_video_ids") and st.get("failed") and not ch.read_catalog(plat):
            log("intelligence", "resetting stale failed counts for unsynced playlist", url=url, cleared=len(st["failed"]))
            st["failed"] = {}
        st["last_count"] = len(entries)
        abandoned += ch.given_up([e["id"] for e in entries], st)
        fresh = set(ch.delta([e["id"] for e in entries], st))
        plans.append((plat, url, [e for e in entries if e["id"] in fresh]))
    total = sum(len(p[2]) for p in plans)
    for plat in unreachable - {p[0] for p in plans}:             # not one of its playlists answered: its saved videos would only fail one by one
        subs_limited[plat] = tr.POLICY.stop_after_blocks

    def older() -> tuple[int, bool]:
        return _collect_subtitles(lang, cancel=cancel, say=say, runner=runner, captions=captions, retry=retry, on_title=on_title, on_item=on_item, note=note,
                                  keep_going=lambda plat, reason: keep_going(subs_limited, plat, reason), limited=subs_limited, handled=handled)

    if total == 0:
        for _, url, _ in plans:
            state[url]["last_synced_at"] = ch.now_iso()
        ch.write_state(state)
        msg = UP_TO_DATE_HE if listing_failed == 0 else ("לא הצלחתי לקרוא את הפלייליסטים" if not plans else "לא הצלחתי לקרוא חלק מהפלייליסטים")
        subs, complete = older()
        msg += _abandoned_he(abandoned) + _subtitles_he(subs, complete)
        if listing_failed == 0 and num_sources > 0:
            say(msg, num_sources, num_sources)
        return {"up_to_date": listing_failed == 0, "new": 0, **{p: 0 for p in ch.CATALOGS}, "failed": listing_failed, "listing_failed": listing_failed, "subtitles": subs,
                "errors": errors, "item_issues": issues, "he_message": msg}
    say(f"נמצאו {total} סרטונים חדשים (0%)...", 0, total)
    done = {p: 0 for p in ch.CATALOGS}
    failed = listing_failed
    n = 0
    paced = False
    complete = True

    def pace() -> None:                                         # between two TikTok videos, also of two playlists
        nonlocal paced
        if paced:
            _pause(rng.uniform(*TT_JITTER), cancel, sleep)
        paced = True

    def scrape(plat: str, e: dict, report: ItemCb) -> tuple[dict, dict | None]:
        """In a worker thread: fetches only. -> (catalog item, transcript record)."""
        if plat == "youtube":
            item, info, err = _youtube_scrape(e["id"], cancel, runner, fetch, report)
            if subs_limited[plat] >= tr.POLICY.stop_after_blocks:          # subtitles are blocked: the metadata goes on, they come with the next sync
                return item, None
            return item, _youtube_subtitles(e["id"], info, err, lang, captions, retry, report)
        if plat == "instagram":
            return _instagram_item(e, cancel, runner, dl, report), tr.record(plat, e["id"], lang, status="missing", reason="captions_missing")
        item = _tiktok_item(e, cancel, runner, transcribe, dl, report, lang=lang)
        return item, item.pop("_record")

    for plat, url, entries in plans:
        if limited[plat] >= tr.POLICY.stop_after_blocks:
            complete = False
            continue
        st = state[url]

        def on_head(e: dict) -> None:
            if on_title:
                on_title(str(e.get("title") or e["id"]))          # live title (the video id until its metadata is fetched)
            say(f"מסנכרן סרטון {n + 1}/{total} ({round(n * 100 / total)}%)...", n, total)

        def on_result(e: dict, fut: Future) -> bool:
            nonlocal n, failed, complete
            try:
                item, rec = fut.result()
            except Cancelled:
                raise
            except Exception as ex:                          # noqa: BLE001 — one bad video never aborts the batch
                if isinstance(ex, EngineError) and ex.code == "E_YTDLP_MISSING":
                    raise
                n += 1
                reason = tr.reason_of(ex)
                log("intelligence", f"video skipped: {e['id']}", level="WARN", exc=ex, platform=plat, technical=technical(ex), reason=reason)
                add_error(f"{plat}:{e['id']}", ex)
                note(plat, e["id"], str(e.get("title") or ""), reason)
                if reason not in tr.TRANSIENT and (plat, reason) != ("instagram", "login_required"):       # a site that is busy says nothing about the video: no strike
                    st.setdefault("failed", {})[e["id"]] = st.get("failed", {}).get(e["id"], 0) + 1
                failed += 1
                ch.write_state(state)
                say(f"סונכרנו {n}/{total} סרטונים ({round(n * 100 / total)}%)...", n, total)
                return keep_going(limited, plat, reason)
            n += 1
            if on_item:
                on_item("שומר", 95, None)
            if rec:
                tr.save(rec)
            ch.append_catalog(plat, item)                     # checkpoint: subtitles, catalog, then the id -> a crash in between only re-fetches one item
            st["seen_video_ids"] = [*st.get("seen_video_ids", []), e["id"]]
            st.get("failed", {}).pop(e["id"], None)
            st["last_synced_at"] = ch.now_iso()
            ch.write_state(state)
            done[plat] += 1
            handled.add((plat, str(e["id"])))
            limited[plat] = 0
            if rec and rec["status"] != "ok":
                note(plat, e["id"], str(item.get("title") or ""), rec["reason_code"])
            say(f"סונכרנו {n}/{total} סרטונים ({round(n * 100 / total)}%)...", n, total)
            if rec:
                keep_going(subs_limited, plat, rec["reason_code"])
            elif plat == "youtube":                           # left for the next sync
                complete = False
            return True

        ok = _run_pool(entries, lambda e, report, plat=plat: retry(lambda: scrape(plat, e, report)), workers=tr.POLICY.workers[plat], cancel=cancel, stages=_Stages(on_item),
                       on_head=on_head, on_result=on_result, pace=pace if plat == "tiktok" else None)
        complete = complete and ok
    subs, older_complete = older()
    complete = complete and older_complete
    if on_title:
        on_title("")
    if on_item:
        on_item("", 0, None)
    added = sum(done.values())
    per = f"YouTube: {done['youtube']} · TikTok: {done['tiktok']}" + (f" · Instagram: {done['instagram']}" if done["instagram"] else "")
    if added == 0 and failed > 0 and listing_failed == 0:           # only individual videos skipped/blocked, every playlist was read: a warning, not a failure
        msg = f"הושלם · 0 חדשים, {failed} דולג" + ("ו" if failed > 1 else "")
    elif added == 0 and failed > 0:
        msg = f"הסנכרון נכשל — נוספו 0 סרטונים ({failed} שגיאות)"
    elif failed > 0:
        msg = f"נוספו {added} סרטונים ({per} · נכשלו: {failed})"
    else:
        msg = f"נוספו {added} סרטונים ({per})"
    msg += _abandoned_he(abandoned) + _subtitles_he(subs, complete)
    return {"up_to_date": False, "new": added, **done, "failed": failed, "listing_failed": listing_failed, "subtitles": subs, "errors": errors, "item_issues": issues, "he_message": msg}


def _subtitles_he(n: int, complete: bool) -> str:
    return (f" · נוספו כתוביות ל-{n} סרטונים שכבר נשמרו" if n else "") + ("" if complete else " · הקריאה מהאתר נעצרה זמנית, ההמשך בסנכרון הבא")


def _collect_subtitles(lang: str, *, cancel, say: Callable, runner: Callable, captions: Callable, retry: Callable, on_title, on_item: ItemCb | None, note: Callable,
                       keep_going: Callable, limited: dict[str, int], handled: set[tuple[str, str]]) -> tuple[int, bool]:
    """Subtitles for the saved videos that have no valid record in `lang`, except those this sync has just handled. Their metadata is left alone. -> (records with text, whether nothing was left out)."""
    tr.adopt_catalog()
    saved, complete, ran = 0, True, False
    for plat in ch.CATALOGS:
        todo = [i for i in ch.read_catalog(plat) if i.get("id") and (plat, str(i["id"])) not in handled and not tr.is_fresh(plat, str(i["id"]), lang)]
        if plat == "instagram":                                 # it has none to offer: noted without asking the site
            for i in todo:
                tr.save(tr.record(plat, i["id"], lang, status="missing", reason="captions_missing"))
            continue
        if plat == "tiktok" and lang == "he":                   # `backfill_metadata` fills these (subtitles, else Whisper)
            continue
        if not todo:
            continue
        if limited[plat] >= tr.POLICY.stop_after_blocks:
            complete = False
            continue
        ran, k = True, 0

        def scrape(i: dict, report: ItemCb) -> dict:
            if plat == "youtube":
                report("שולף כתוביות", 30, None)
                info, err = _youtube_info(i["id"], cancel, runner, ["--extractor-args", "youtube:player_client=android,web", "--ignore-no-formats-error"])
                if not info:
                    raise _blocked(err)
                return _youtube_subtitles(i["id"], info, err, lang, captions, retry, report)
            return _tiktok_item({"id": i["id"], "url": i.get("url") or ""}, cancel, runner, _no_whisper, on_item=report, lang=lang)["_record"]

        def on_head(i: dict) -> None:
            if on_title:
                on_title(str(i.get("title") or i["id"]))
            say(f"אוסף כתוביות {k + 1}/{len(todo)} ({round(k * 100 / len(todo))}%)...", k, len(todo))

        def on_result(i: dict, fut: Future) -> bool:
            nonlocal k, saved
            k += 1
            try:
                rec = fut.result()
            except Cancelled:
                raise
            except Exception as ex:                             # noqa: BLE001 — one bad video never aborts the batch
                if isinstance(ex, EngineError) and ex.code == "E_YTDLP_MISSING":
                    raise
                log("intelligence", f"subtitles skipped: {i['id']}", level="WARN", exc=ex, platform=plat, technical=technical(ex))
                rec = tr.record(plat, i["id"], lang, status="error", reason=tr.reason_of(ex))
            tr.save(rec)
            saved += rec["status"] == "ok"
            if rec["status"] != "ok":
                note(plat, i["id"], str(i.get("title") or ""), rec["reason_code"])
            say(f"נאספו כתוביות {k}/{len(todo)} ({round(k * 100 / len(todo))}%)...", k, len(todo))
            return keep_going(plat, rec["reason_code"])

        ok = _run_pool(todo, lambda i, report: retry(lambda: scrape(i, report)), workers=tr.POLICY.workers[plat], cancel=cancel, stages=_Stages(on_item), on_head=on_head, on_result=on_result)
        complete = complete and ok
    if ran:
        if on_title:
            on_title("")
        if on_item:
            on_item("", 0, None)
    return saved, complete


def _no_whisper(*_a):
    raise EngineError("E_MODEL_MISSING")
