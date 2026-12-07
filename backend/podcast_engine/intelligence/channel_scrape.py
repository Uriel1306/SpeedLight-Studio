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
from pathlib import Path
from typing import Callable

from ..core.errors import Cancelled, EngineError
from ..core.log import log, technical
from ..core.procs import CancelToken, run
from . import channel as ch

UP_TO_DATE_HE = "הכול מעודכן — אין סרטונים חדשים"
TT_JITTER = (1.0, 2.0)
_TS = re.compile(r"^\d{1,2}:\d{2}[:.]\d{2}.*-->")
_TAG = re.compile(r"<[^>]+>")


def _base() -> list[str]:
    from ..workspace.shorts_library import ytdlp_cmd

    return ytdlp_cmd()


def _json(text: str) -> dict:
    for line in reversed(text.strip().splitlines()):
        try:
            d = json.loads(line)
            if isinstance(d, dict):
                return d
        except ValueError:
            continue
    return {}


def list_playlist(url: str, cancel: CancelToken | None, runner: Callable = run) -> list[dict]:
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


def _youtube_item(vid: str, cancel, runner) -> dict:
    cmd = [*_base(), "--skip-download", "--dump-json", "--no-playlist", "--no-warnings", "--no-config", "--socket-timeout", "20", "--",
           f"https://www.youtube.com/watch?v={vid}"]
    res = runner(cmd, cancel=cancel, timeout=120, check=False, stage="intelligence")
    d = _json(res.text)
    if res.returncode != 0 or not d:
        raise EngineError("E_DOWNLOAD_BLOCKED", details={"technical": res.stderr.decode("utf-8", "replace")[-300:]})
    return {"id": vid, "title": d.get("title") or "", "description": (d.get("description") or "")[:6000], "upload_date": d.get("upload_date"),
            "view_count": d.get("view_count"), "url": d.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}"}


def _tiktok_item(entry: dict, cancel, runner, transcribe: Callable) -> dict:
    vid, url = entry["id"], entry.get("url") or ""
    tmp = Path(tempfile.mkdtemp(prefix="ci_tt_"))
    try:
        cmd = [*_base(), "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "he,iw", "--sub-format", "vtt/srt/best",
               "--print-json", "--no-playlist", "--no-warnings", "--no-config", "--socket-timeout", "20", "-o", str(tmp / "v.%(ext)s"), "--", url]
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
            a = [*_base(), "-f", "ba/b", "--no-playlist", "--no-warnings", "--no-config", "--max-filesize", "60M", "--socket-timeout", "20",
                 "-o", str(tmp / "audio.%(ext)s"), "--", url]
            r2 = runner(a, cancel=cancel, timeout=180, check=False, stage="intelligence")
            audio = next((p for p in tmp.glob("audio.*") if p.suffix.lower() not in (".part", ".ytdl")), None)
            if r2.returncode != 0 or audio is None:
                raise EngineError("E_DOWNLOAD_BLOCKED", details={"technical": r2.stderr.decode("utf-8", "replace")[-300:]})
            words, _ = transcribe(audio, tmp, cancel, 1)
            audio.unlink(missing_ok=True)
            text, src = " ".join(w["text"] for w in words), "whisper"
        return {"id": vid, "title": info.get("title") or info.get("description") or entry.get("title") or "", "view_count": info.get("view_count"),
                "duration": info.get("duration"), "url": info.get("webpage_url") or url, "transcript": text[:6000], "text_source": src}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def sync(*, cancel: CancelToken | None = None, on_progress: Callable[[str, int, int], None] | None = None, runner: Callable = run,
         transcribe: Callable | None = None, sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None) -> dict:
    """-> {up_to_date, new, youtube, tiktok, failed, he_message}. Raises `Cancelled` (state already checkpointed)."""
    from ..workspace import shorts_library as lib

    transcribe = transcribe or lib.transcribe_clip
    rng = rng or random.Random()
    say = on_progress or (lambda *_: None)
    state = ch.read_state()
    plans: list[tuple[str, str, list[dict]]] = []
    say("בודק פלייליסטים...", 0, 0)
    listing_failed = 0
    for url in ch.read_sources():
        if cancel:
            cancel.check("intelligence")
        try:
            plat, url = ch.normalize_url(url)
            entries = list_playlist(url, cancel, runner)
        except Cancelled:
            raise
        except EngineError as e:
            log("intelligence", f"playlist listing failed: {e.code}", level="ERROR", exc=e, url=url)
            listing_failed += 1
            continue
        st = state.setdefault(url, {})
        st["last_count"] = len(entries)
        fresh = set(ch.delta([e["id"] for e in entries], st))
        plans.append((plat, url, [e for e in entries if e["id"] in fresh]))
    total = sum(len(p[2]) for p in plans)
    if total == 0:
        for _, url, _ in plans:
            state[url]["last_synced_at"] = ch.now_iso()
        ch.write_state(state)
        return {"up_to_date": listing_failed == 0, "new": 0, "youtube": 0, "tiktok": 0, "failed": listing_failed,
                "he_message": UP_TO_DATE_HE if listing_failed == 0 else "לא הצלחתי לקרוא חלק מהפלייליסטים"}
    say(f"נמצאו {total} חדשים", 0, total)
    done = {"youtube": 0, "tiktok": 0}
    failed = listing_failed
    n = 0
    for plat, url, entries in plans:
        st = state[url]
        for e in entries:
            if cancel:
                cancel.check("intelligence")
            n += 1
            say(f"מעבד {n}/{total}...", n, total)
            try:
                item = _youtube_item(e["id"], cancel, runner) if plat == "youtube" else _tiktok_item(e, cancel, runner, transcribe)
            except Cancelled:
                raise
            except Exception as ex:                          # noqa: BLE001 — one bad video never aborts the batch
                log("intelligence", f"video skipped: {e['id']}", level="WARN", exc=ex, platform=plat, technical=technical(ex))
                st.setdefault("failed", {})[e["id"]] = st.get("failed", {}).get(e["id"], 0) + 1
                failed += 1
                ch.write_state(state)
                continue
            ch.append_catalog(plat, item)                     # checkpoint: catalog first, then the id -> a crash in between only re-fetches one item
            st["seen_video_ids"] = [*st.get("seen_video_ids", []), e["id"]]
            st.get("failed", {}).pop(e["id"], None)
            st["last_synced_at"] = ch.now_iso()
            ch.write_state(state)
            done[plat] += 1
            if plat == "tiktok" and n < total:
                sleep(rng.uniform(*TT_JITTER))
    return {"up_to_date": False, "new": done["youtube"] + done["tiktok"], **done, "failed": failed,
            "he_message": f"נוספו {done['youtube'] + done['tiktok']} סרטונים (YouTube: {done['youtube']} · TikTok: {done['tiktok']})"}
