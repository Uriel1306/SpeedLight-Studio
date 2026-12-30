"""Incremental playlist sync for Channel Style Intelligence.

1. a fast `yt-dlp --flat-playlist` listing per playlist, diffed against `seen_video_ids` (nothing new -> return at once);
2. only the new IDs are processed, the state + catalog are checkpointed after EVERY item (an interrupted run resumes cleanly);
3. YouTube: metadata only (`--skip-download`, never any media); TikTok: Hebrew subtitles first, else audio-only + local Whisper (beam 1),
   the temp audio is deleted at once; a failing video is logged and skipped, never aborts the batch."""
from __future__ import annotations

import json
import random
import re
import shutil
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from urllib.parse import quote
from pathlib import Path
from typing import Callable

from ..core.errors import Cancelled, EngineError
from ..core.log import log, technical
from ..core.procs import CancelToken, find_tool, run
from . import channel as ch

UP_TO_DATE_HE = "הכול מעודכן — אין סרטונים חדשים"
TT_JITTER = (1.0, 2.0)
_TS = re.compile(r"^\d{1,2}:\d{2}[:.]\d{2}.*-->")
_TAG = re.compile(r"<[^>]+>")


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


def _http_get(url: str, timeout: int = 20) -> str:
    """Plain public GET with a browser User-Agent (no cookies, no download). Raises OSError on any failure."""
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:                       # noqa: S310 — https only (normalised upstream)
        return r.read(3_000_000).decode("utf-8", "replace")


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


def list_playlist(url: str, cancel: CancelToken | None, runner: Callable = run, fetch: Callable[[str], str] = _http_get) -> list[dict]:
    if tiktok_mix_id(url):
        return tiktok_playlist(url, fetch)
    cmd = [*_base(), "--flat-playlist", "--dump-single-json", "--no-warnings", "--no-config", "--socket-timeout", "20", "--", url]
    res = runner(cmd, cancel=cancel, timeout=180, check=False, stage="intelligence")
    d = _json(res.text)
    if res.returncode != 0 or not d:
        tail = res.stderr.decode("utf-8", "replace")[-300:]
        raise EngineError("E_DOWNLOAD_BLOCKED", "לא הצלחתי לקרוא את הפלייליסט (חסום או לא נגיש)", details={"url": url, "stderr": tail, "technical": tail})
    out = []
    for e in d.get("entries") or []:
        if isinstance(e, dict) and e.get("id"):
            out.append({"id": str(e["id"]), "url": e.get("url") or e.get("webpage_url") or "", "title": e.get("title") or ""})
    if not out:                                                # a private / deleted playlist lists nothing: that is not "up to date"
        raise EngineError("E_DOWNLOAD_BLOCKED", "הפלייליסט ריק או לא נגיש", details={"url": url, "technical": "empty playlist"})
    return out


def vtt_to_text(vtt: str) -> str:
    """WebVTT / SRT -> plain spoken text (no timings, tags or consecutive duplicates)."""
    lines: list[str] = []
    for ln in vtt.replace("\ufeff", "").splitlines():
        t = ln.strip()
        if not t or t.startswith(("WEBVTT", "NOTE", "Kind:", "Language:")) or _TS.match(t) or t.isdigit():
            continue
        t = _TAG.sub("", t).strip()
        if t and (not lines or lines[-1] != t):
            lines.append(t)
    return " ".join(lines)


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


def _youtube_item(vid: str, cancel, runner, fetch: Callable[[str], str] = _http_get, *, on_item: ItemCb | None = None) -> dict:
    if on_item:
        on_item("שולף מטא-דאטה", 10, None)
    cmd = [*_base(), "--skip-download", "--dump-json", "--no-playlist", "--no-warnings", "--no-config", "--socket-timeout", "20",
           *_YT_ARGS, "--", f"https://www.youtube.com/watch?v={vid}"]
    res = runner(cmd, cancel=cancel, timeout=120, check=False, stage="intelligence")
    d = _json(res.text)
    if res.returncode != 0 or not d:
        tail = res.stderr.decode("utf-8", "replace")[-300:]
        try:                                                  # bot check / sign-in wall: the public page still carries title + description
            d = youtube_watch_meta(vid, fetch)
            log("intelligence", "yt-dlp blocked, used the public watch page", level="WARN", video=vid)
        except (OSError, ValueError) as e:
            raise EngineError("E_DOWNLOAD_BLOCKED", details={"technical": f"{tail} | html: {e}"[-400:]}) from None
    return {**_yt_meta(d, vid), "id": vid, "title": d.get("title") or "", "description": (d.get("description") or "")[:6000],
            "url": d.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}"}


def _tiktok_item(entry: dict, cancel, runner, transcribe: Callable, download_image: Callable[[str], bytes] | None = None, on_item: ItemCb | None = None) -> dict:
    vid, url = entry["id"], entry.get("url") or ""
    step = on_item or (lambda *_: None)
    step("שולף מטא-דאטה", 10, None)
    tmp = Path(tempfile.mkdtemp(prefix="ci_tt_"))
    try:
        cmd = [*_base(), "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "he,iw", "--sub-format", "vtt/srt/best",
               "--write-comments", "--print-json", "--no-playlist", "--no-warnings", "--no-config", "--socket-timeout", "20", "-o", str(tmp / "v.%(ext)s"), "--", url]
        res = runner(cmd, cancel=cancel, timeout=120, check=False, stage="intelligence")
        info = _json(res.text)
        if res.returncode != 0 and not info:
            raise EngineError("E_DOWNLOAD_BLOCKED", details={"technical": res.stderr.decode("utf-8", "replace")[-300:]})
        text, src = "", ""
        for f in sorted(tmp.glob("v.*")):
            if f.suffix.lower() in (".vtt", ".srt"):
                text = vtt_to_text(f.read_text(encoding="utf-8", errors="replace"))
                if text:
                    src = "subtitles"
                    break
        if not text:                                           # tier 2: audio only, local Whisper, deleted straight away
            from ..core import paths
            from ..workspace import shorts_library as lib

            if transcribe is not lib.transcribe_clip or paths.resolve_asr_model() is not None:
                step("מוריד אודיו", 40, None)
                a = [*_base(), *_ffmpeg_args(), "-f", "ba/b", "--no-playlist", "--no-warnings", "--no-config", "--max-filesize", "60M", "--socket-timeout", "20",
                     "-o", str(tmp / "audio.%(ext)s"), "--", url]
                r2 = runner(a, cancel=cancel, timeout=180, check=False, stage="intelligence")
                audio = next((p for p in tmp.glob("audio.*") if p.suffix.lower() not in (".part", ".ytdl")), None)
                if r2.returncode != 0 or audio is None:
                    raise EngineError("E_DOWNLOAD_BLOCKED", details={"technical": r2.stderr.decode("utf-8", "replace")[-300:]})
                step("מתמלל", 65, _asr_model_id())
                try:
                    words, _ = transcribe(audio, tmp, cancel, 1)
                    text, src = " ".join(w["text"] for w in words), "whisper"
                except EngineError as ex:
                    if ex.code != "E_MODEL_MISSING":
                        raise
                    log("intelligence", f"tiktok whisper deferred until ASR model installed: {vid}", level="INFO")
                finally:
                    audio.unlink(missing_ok=True)
            else:
                log("intelligence", f"tiktok whisper deferred until ASR model installed: {vid}", level="INFO")
        merged = _fill(meta_from_info(info, "tiktok"), entry.get("meta") or {})
        if merged.get("thumbnail_url"):
            cached = cache_thumbnail("tiktok", vid, merged["thumbnail_url"], download_image)
            merged["thumbnail_url"] = cached or (None if is_expired_url(merged["thumbnail_url"]) else merged["thumbnail_url"])
        return {**merged, "id": vid, "title": info.get("title") or info.get("description") or entry.get("title") or "",
                "duration": info.get("duration"), "url": info.get("webpage_url") or url, "transcript": text[:6000], "text_source": src}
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
        return can_transcribe and p == "tiktok" and not str(i.get("transcript") or "").strip()

    def needs_thumb(p: str, i: dict) -> bool:
        return dl is not None and p == "tiktok" and (i.get("thumb_tries") or 0) < 2 and ch.local_thumb_path("tiktok", str(i.get("id") or "")) is None

    todo = [(p, i) for p in ("youtube", "tiktok") for i in ch.read_catalog(p)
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
                if no_text(plat, it):                           # fill ONLY an empty transcript (subtitles, else local Whisper)
                    full = _tiktok_item({"id": vid, "url": url, "title": it.get("title") or "", "meta": fields}, cancel, runner, transcribe, download_image=dl, on_item=on_item)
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
            else:
                res = runner([*_base(), "--skip-download", "--dump-json", "--no-playlist", "--no-warnings", "--no-config", "--socket-timeout", "20",
                              *_YT_ARGS, "--", url], cancel=cancel, timeout=120, check=False, stage="intelligence")
                d = _json(res.text) if res.returncode == 0 else {}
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


def sync(*, cancel: CancelToken | None = None, on_progress: Callable[[str, int, int], None] | None = None, runner: Callable = run,
         on_title: Callable[[str], None] | None = None, transcribe: Callable | None = None, sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None,
         fetch: Callable[[str], str] = _http_get, download_image: Callable[[str], bytes] | None = None, on_item: ItemCb | None = None) -> dict:
    """-> {up_to_date, new, youtube, tiktok, failed, errors, he_message}. Raises `Cancelled` (state already checkpointed)."""
    from ..workspace import shorts_library as lib

    dl = download_image if download_image is not None else (_download_bytes if fetch is _http_get else None)
    transcribe = transcribe or lib.transcribe_clip
    rng = rng or random.Random()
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
    for idx, url in enumerate(sources, 1):
        if cancel:
            cancel.check("intelligence")
        say(f"סורק {idx}/{num_sources} פלייליסטים ({round((idx - 1) * 100 / num_sources)}%)...", idx - 1, num_sources)
        if on_item:
            on_item("שולף רשימת סרטונים", round((idx - 1) * 100 / num_sources), None)
        try:
            plat, url = ch.normalize_url(url)
            ch.writable_catalog(plat)                              # unreadable: this playlist is reported before anything is downloaded for it
            entries = list_playlist(url, cancel, runner, fetch)
        except Cancelled:
            raise
        except EngineError as e:
            if e.code == "E_YTDLP_MISSING":
                raise
            log("intelligence", f"playlist listing failed: {e.code}", level="ERROR", exc=e, url=url)
            add_error(url, e)
            listing_failed += 1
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
    if total == 0:
        for _, url, _ in plans:
            state[url]["last_synced_at"] = ch.now_iso()
        ch.write_state(state)
        msg = UP_TO_DATE_HE if listing_failed == 0 else ("לא הצלחתי לקרוא את הפלייליסטים" if not plans else "לא הצלחתי לקרוא חלק מהפלייליסטים")
        msg += _abandoned_he(abandoned)
        if listing_failed == 0 and num_sources > 0:
            say(msg, num_sources, num_sources)
        return {"up_to_date": listing_failed == 0, "new": 0, "youtube": 0, "tiktok": 0, "failed": listing_failed, "errors": errors, "he_message": msg}
    say(f"נמצאו {total} סרטונים חדשים (0%)...", 0, total)
    done = {"youtube": 0, "tiktok": 0}
    failed = listing_failed
    n = 0
    for plat, url, entries in plans:
        st = state[url]
        for e in entries:
            if cancel:
                cancel.check("intelligence")
            n += 1
            if on_title:
                on_title(str(e.get("title") or e["id"]))          # live title (the video id until its metadata is fetched)
            say(f"מסנכרן סרטון {n}/{total} ({round((n - 1) * 100 / total)}%)...", n - 1, total)
            try:
                item = _youtube_item(e["id"], cancel, runner, fetch, on_item=on_item) if plat == "youtube" else _tiktok_item(e, cancel, runner, transcribe, download_image=dl, on_item=on_item)
            except Cancelled:
                raise
            except Exception as ex:                          # noqa: BLE001 — one bad video never aborts the batch
                if isinstance(ex, EngineError) and ex.code == "E_YTDLP_MISSING":
                    raise
                log("intelligence", f"video skipped: {e['id']}", level="WARN", exc=ex, platform=plat, technical=technical(ex))
                add_error(f"{plat}:{e['id']}", ex)
                st.setdefault("failed", {})[e["id"]] = st.get("failed", {}).get(e["id"], 0) + 1
                failed += 1
                ch.write_state(state)
                say(f"סונכרנו {n}/{total} סרטונים ({round(n * 100 / total)}%)...", n, total)
                continue
            if on_item:
                on_item("שומר", 95, None)
            ch.append_catalog(plat, item)                     # checkpoint: catalog first, then the id -> a crash in between only re-fetches one item
            st["seen_video_ids"] = [*st.get("seen_video_ids", []), e["id"]]
            st.get("failed", {}).pop(e["id"], None)
            st["last_synced_at"] = ch.now_iso()
            ch.write_state(state)
            done[plat] += 1
            say(f"סונכרנו {n}/{total} סרטונים ({round(n * 100 / total)}%)...", n, total)
            if plat == "tiktok" and n < total:
                sleep(rng.uniform(*TT_JITTER))
    if on_title:
        on_title("")
    if on_item:
        on_item("", 0, None)
    added = done["youtube"] + done["tiktok"]
    if added == 0 and failed > 0 and listing_failed == 0:           # only individual videos skipped/blocked, every playlist was read: a warning, not a failure
        msg = f"הושלם · 0 חדשים, {failed} דולג" + ("ו" if failed > 1 else "")
    elif added == 0 and failed > 0:
        msg = f"הסנכרון נכשל — נוספו 0 סרטונים ({failed} שגיאות)"
    elif failed > 0:
        msg = f"נוספו {added} סרטונים (YouTube: {done['youtube']} · TikTok: {done['tiktok']} · נכשלו: {failed})"
    else:
        msg = f"נוספו {added} סרטונים (YouTube: {done['youtube']} · TikTok: {done['tiktok']})"
    msg += _abandoned_he(abandoned)
    return {"up_to_date": False, "new": added, **done, "failed": failed, "listing_failed": listing_failed, "errors": errors, "he_message": msg}
