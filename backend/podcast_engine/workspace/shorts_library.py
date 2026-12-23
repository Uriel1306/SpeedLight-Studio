"""The global Shorts library: Shorts the editor imported to teach the AI her taste, shared by ALL projects.

profiles/shorts_library/index.json                 summary of every item (newest last)
profiles/shorts_library/<short_NNN>/video.mp4       the video (kept for ever, previewable)
profiles/shorts_library/<short_NNN>/metadata.json   id, display_name, source_url, platform, is_good, duration_sec, hook, notes, stats...
profiles/shorts_library/<short_NNN>/transcript.json local Hebrew ASR (same Transcript schema as an episode)
Every change re-syncs the `few_shot` entries (those with `library_id`) of the persona, so every project inherits them.
"""
from __future__ import annotations

import ipaddress
import json
import re
import shutil
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from ..core import hardware, paths
from ..core.atomic import read_json, write_bytes_atomic, write_json_atomic
from ..core.errors import EngineError
from ..core.procs import CancelToken, child_env, ffprobe_json, find_tool, run, run_ffmpeg
from ..models.persona import pick_library_entries, sync_library_few_shot
from ..models.transcript import Transcript, Word

LIB_NAME = "shorts_library"
ID_RE = re.compile(r"^short_\d{3,6}$")
VIDEO_SUFFIXES = {".mp4", ".m4v", ".mov"}
MAX_DURATION_SEC = 600.0           # these are Shorts; a 2 h episode is a mistake, not an example
MAX_FILESIZE = "300M"
ASR_CHUNK_SEC = 120.0
MAX_LOCAL_BYTES = 2 * 2**30
_lock = threading.RLock()
_NUMERIC_LABEL = re.compile(r"^(0x[0-9a-f]+|\d+)$", re.I)

_BLOCK_HINTS = ("403", "429", "forbidden", "blocked", "captcha", "login", "sign in", "unable to extract", "unsupported url",
                "private", "not available", "geo", "ip address", "unable to download", "http error", "timed out", "urlopen error")


def lib_dir() -> Path:
    return paths.app_dirs().profiles / LIB_NAME


def item_dir(short_id: str) -> Path:
    if not ID_RE.match(short_id or ""):
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_id"})
    d = lib_dir() / short_id
    return d


# --------------------------------------------------------------------------- source validation
def classify_source(src: str) -> tuple[str, str]:
    """('url', normalized) for a safe http(s) URL, ('file', path) for a local video. Raises E_INVALID_ARGUMENT otherwise.
    A URL is only ever handed to yt-dlp as ONE argv element after `--`, never through a shell."""
    s = (src or "").strip().strip('"')
    if not s or len(s) > 2048 or any(ord(c) < 32 or c == "\x7f" for c in s):
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "source"})
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]+:", s):                    # any URL-ish scheme (a single letter is a drive: C:\...)
        u = urlparse(s)
        host = (u.hostname or "").lower().rstrip(".")
        if u.scheme not in ("http", "https") or not host or u.username or u.password or " " in s:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "source", "reason": "scheme"})
        if all(_NUMERIC_LABEL.match(x) for x in host.split(".")):        # 2130706433, 127.1, 0x7f.0.0.1, 0177.0.0.1: alternative IP spellings
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "source", "reason": "numeric_host"})
        if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "source", "reason": "local_host"})
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "source", "reason": "private_ip"})
        return "url", s
    if s.startswith(("\\\\", "//")):                                  # UNC: opening it would send the user's credentials to that host
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "source", "reason": "unc"})
    p = Path(s)
    if p.suffix.lower() not in VIDEO_SUFFIXES:
        raise EngineError("E_UNSUPPORTED_MEDIA", details={"path": s})
    if not p.is_file():
        raise EngineError("E_SOURCE_NOT_FOUND", details={"path": s})
    return "file", str(p)


def assert_public_host(url: str, resolver=None) -> None:
    """Resolve the name and require every address to be globally routable (blocks nip.io-style names pointing at 127.0.0.1 / 169.254.x).
    A name that does not resolve is left to yt-dlp, which will simply fail."""
    import socket

    host = (urlparse(url).hostname or "").rstrip(".")
    try:
        infos = (resolver or socket.getaddrinfo)(host, None)
    except OSError:
        return
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            continue
        if not ip.is_global:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "source", "reason": "non_public_address"})


def resolve_redirects(url: str, opener=None, max_hops: int = 5, cancel: CancelToken | None = None) -> str:
    """Follow redirects ourselves (short links like vt.tiktok.com), validating EVERY hop (scheme, numeric hosts, non-public addresses)
    before yt-dlp is given the final URL. A network error just returns the URL reached so far; yt-dlp will report it."""
    import urllib.error
    import urllib.request
    from urllib.parse import urljoin

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    op = opener or urllib.request.build_opener(_NoRedirect)
    cur = url
    for _ in range(max_hops):
        if cancel:
            cancel.check("shorts_library")
        assert_public_host(cur)
        try:
            req = urllib.request.Request(cur, headers={"Range": "bytes=0-0", "User-Agent": "Mozilla/5.0"})
            with op.open(req, timeout=10) as r:
                loc = r.headers.get("Location") if 300 <= r.status < 400 else None
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if 300 <= e.code < 400 else None
            e.close()
        except (urllib.error.URLError, OSError, ValueError):
            return cur
        if not loc:
            return cur
        nxt = urljoin(cur, loc)
        classify_source(nxt)                                   # raises E_INVALID_ARGUMENT for a hop to ftp:, 127.1, localhost, creds...
        cur = nxt
    raise EngineError("E_INVALID_ARGUMENT", details={"field": "source", "reason": "too_many_redirects"})


def platform_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for key, name in (("tiktok", "tiktok"), ("instagram", "instagram"), ("youtube", "youtube"), ("youtu.be", "youtube"),
                      ("facebook", "facebook"), ("fb.watch", "facebook")):
        if key in host:
            return name
    return "web"


# --------------------------------------------------------------------------- download
def ytdlp_cmd() -> list[str]:
    import importlib.util
    import os

    env = os.environ.get("PODCASTSTUDIO_YTDLP")
    if env and Path(env).is_file():
        return [env]
    frozen = getattr(sys, "frozen", False)
    if frozen:                                              # installed app: optional override next to the engine / ffmpeg folder
        exe_dir = Path(sys.executable).resolve().parent
        for d in (exe_dir, exe_dir.parent / "yt-dlp", exe_dir.parent / "ffmpeg"):
            if (d / "yt-dlp.exe").is_file():
                return [str(d / "yt-dlp.exe")]
    if importlib.util.find_spec("yt_dlp") is not None:      # frozen & dev: bundled yt_dlp via our subcommand (injects OS truststore)
        return [sys.executable, "yt-dlp"] if frozen else [sys.executable, "-m", "podcast_engine", "yt-dlp"]
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    raise EngineError("E_YTDLP_MISSING")


def download_url(url: str, dest_dir: Path, cancel: CancelToken | None = None, runner: Callable = run) -> dict:
    """-> yt-dlp's JSON info (title, uploader, stats...); the video is `dest_dir/video.mp4`."""
    base = ytdlp_cmd()
    ffdir = str(Path(find_tool("ffmpeg")).parent)
    cmd = [*base, "--no-playlist", "--no-warnings", "--no-progress", "--no-config", "--max-filesize", MAX_FILESIZE,
           "--socket-timeout", "20", "--retries", "2", "--ffmpeg-location", ffdir, "-f", "mp4/bv*+ba/b",
           "--merge-output-format", "mp4", "--print-json", "-o", str(dest_dir / "video.%(ext)s"), "--", url]
    res = runner(cmd, cancel=cancel, timeout=300, check=False, stage="shorts_library")
    out = res.text.strip().splitlines()
    if res.returncode != 0 or not out:
        tail = res.stderr.decode("utf-8", "replace")[-300:]
        raise EngineError("E_DOWNLOAD_BLOCKED", details={"returncode": res.returncode, "stderr": tail,
                                                         "blocked_hint": any(h in tail.lower() for h in _BLOCK_HINTS)})
    try:
        info = json.loads(out[-1])
    except ValueError:
        info = {}
    vid = dest_dir / "video.mp4"
    if not vid.is_file():
        found = [p for p in dest_dir.glob("video.*") if p.suffix.lower() in VIDEO_SUFFIXES | {".webm", ".mkv"}]
        if not found:
            raise EngineError("E_DOWNLOAD_BLOCKED", details={"reason": "no_file"})
        found[0].replace(vid)
    return info if isinstance(info, dict) else {}


# --------------------------------------------------------------------------- transcription (local, same worker as an episode)
def transcribe_clip(video: Path, work: Path, cancel: CancelToken | None = None, beam: int = 5) -> tuple[list[dict], float]:
    """-> (words, duration_sec). One ffmpeg pass to 16 kHz mono, then the existing ASR worker on <=2-minute chunks."""
    info = ffprobe_json(video)
    if not any(s.get("codec_type") == "audio" for s in info.get("streams", [])):
        raise EngineError("E_NO_AUDIO", details={"path": video.name})
    dur = float((info.get("format") or {}).get("duration") or 0)
    if dur <= 0 or dur > MAX_DURATION_SEC:
        raise EngineError("E_INVALID_ARGUMENT", "הסרטון ארוך מדי לדוגמת שורט (עד 10 דקות)", details={"duration_sec": dur})
    model = paths.resolve_asr_model()
    if model is None or not (model / "model.bin").is_file():
        raise EngineError("E_MODEL_MISSING", details={"model": paths.MODEL_NAME})
    wav = work / "audio_16k.wav"
    run_ffmpeg(["-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], duration_sec=dur, cancel=cancel, stage="shorts_library")
    asr = work / "asr"
    asr.mkdir(exist_ok=True)
    chunks, t, i = [], 0.0, 0
    while t < dur - 0.01:
        end = min(dur, t + ASR_CHUNK_SEC)
        chunks.append({"idx": i, "key": f"lib{i}", "dec_start": round(t, 3), "dec_end": round(end, 3)})
        t, i = end, i + 1
    (asr / "plan.json").write_text(json.dumps({"chunks": chunks}), encoding="utf-8")
    prof = hardware.profile()
    plan = hardware.current_plan()
    from ..pipeline.asr_worker import chunk_path

    cmd = [sys.executable, *(["asr-worker"] if getattr(sys, "frozen", False) else ["-m", "podcast_engine.pipeline.asr_worker"]),
           "--model", str(model), "--wav", str(wav), "--plan", str(asr / "plan.json"), "--out", str(asr), "--threads", str(plan.cpu_threads),
           "--compute-type", prof.compute_type, "--device", prof.device, "--beam", str(beam)]
    res = run(cmd, cancel=cancel, cwd=Path(__file__).resolve().parents[2], check=False, stage="shorts_library")
    words: list[dict] = []
    for c in chunks:
        try:
            d = json.loads(chunk_path(asr, c["idx"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise EngineError("E_ASR_CRASH", details={"returncode": res.returncode, "stderr": res.stderr.decode("utf-8", "replace")[-300:]}) from None
        words.extend(d["words"])
    return words, dur


def build_transcript(words: list[dict], dur: float) -> Transcript:
    from ..pipeline.transcribe import build_sentences

    ws = [Word(id=i + 1, text=w["text"], start=w["start"], end=w["end"], prob=w.get("prob")) for i, w in enumerate(words)]
    return Transcript(model=paths.MODEL_NAME, compute_type="n/a", audio_sec=round(dur, 3), words=ws, sentences=build_sentences(ws))


# --------------------------------------------------------------------------- AI distillation (optional, one call)
class Insight(BaseModel):
    why: str = Field(max_length=400)                   # one or two Hebrew sentences: why this Short worked / failed
    rules: list[str] = Field(default_factory=list)   # 3-5 short Hebrew taste rules (trimmed to 5 by `distill`)


DISTILL_SYSTEM = ("אתה עורך שורטס מנוסה. קיבלת תמלול של שורט שהעורכת סימנה כדוגמה {kind}. "
                  "החזר JSON בלבד: why = משפט או שניים בעברית למה הוא {verb}; rules = 3 עד 5 כללי טעם קצרים וניתנים ליישום לבחירת שורטס עתידיים. "
                  "הסתמך רק על התמלול. אל תמציא עובדות.")


def distill(client, transcript_text: str, is_good: bool, note: str) -> Insight:
    system = DISTILL_SYSTEM.format(kind="טובה" if is_good else "פחות טובה", verb="עבד" if is_good else "לא עבד")
    user = f"תמלול:\n{transcript_text[:6000]}\n\nהערת העורכת: {note or '—'}"
    getattr(client, "set_tier", lambda _t: None)("economy")        # background distillation: free key first, never a stale tier
    ins = client.generate(system, user, Insight)
    ins.rules = [r.strip()[:160] for r in ins.rules if r.strip()][:5]
    return ins


# --------------------------------------------------------------------------- store
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_name(s: str | None, fallback: str) -> str:
    n = " ".join((s or "").split())[:80]
    return n or fallback


def normalize(m: dict) -> dict:
    """Older items had is_good + why_it_worked/failed; newer ones rating (1-5) + reason. Always returns the new shape."""
    r = m.get("rating")
    if not isinstance(r, int) or isinstance(r, bool) or not 1 <= r <= 5:
        r = 5 if m.get("is_good", True) else 2
    m["rating"] = r
    m["is_good"] = r >= 3
    m["reason"] = str(m.get("reason") or m.get("why_it_worked") or m.get("why_it_failed") or m.get("editor_note") or "")
    return m


def _name_key(n: str) -> str:
    return " ".join(str(n).split()).casefold()


def unique_name(name: str, taken: set[str]) -> str:
    """'שם' -> 'שם (2)' -> 'שם (3)' when the name (case/space-insensitive) is already in the library."""
    if _name_key(name) not in taken:
        return name
    i = 2
    while True:
        suffix = f" ({i})"
        cand = name[: 80 - len(suffix)].rstrip() + suffix
        if _name_key(cand) not in taken:
            return cand
        i += 1


def read_items() -> list[dict]:
    root = lib_dir()
    items = []
    if root.is_dir():
        for d in sorted(root.iterdir()):
            if d.is_dir() and ID_RE.match(d.name) and (d / "metadata.json").is_file():
                try:
                    items.append(normalize(read_json(d / "metadata.json")))
                except EngineError:
                    continue
    return items


def _write_index(items: list[dict]) -> None:
    keys = ("id", "display_name", "rating", "is_good", "duration_sec", "platform", "hook", "created_at")
    write_json_atomic(lib_dir() / "index.json", {"schema_version": 1, "items": [{k: it.get(k) for k in keys} for it in items]})


def _next_id() -> str:
    used = [int(d.name[6:]) for d in lib_dir().iterdir() if d.is_dir() and ID_RE.match(d.name)] if lib_dir().is_dir() else []
    return f"short_{(max(used) + 1 if used else 1):03d}"


def few_shot_entries(items: list[dict]) -> list[dict]:
    out = []
    for it in items:
        good = bool(it.get("is_good"))
        why = (it.get("reason") or "").strip() or ("הועדף על ידי העורכת" if good else "סומן על ידי העורכת כפחות טוב")
        e = {"library_id": it["id"], "is_good": good, "rating": it.get("rating"), "title": it.get("display_name", ""), "hook": (it.get("hook") or it.get("display_name") or "—")[:200],
             "transcript_excerpt": (it.get("excerpt") or "")[:500], "why_it_worked" if good else "why_it_failed": why[:400]}
        if 5 <= (it.get("duration_sec") or 0) <= 180:
            e["duration_sec"] = int(round(it["duration_sec"]))
        out.append(e)
    return out


def sync_persona(persona_path: Path, default_text: Callable[[], str]) -> bool:
    """Rewrite the library-managed few_shot entries in the app persona (comments kept). False if the result would be invalid."""
    from ..models.persona import validate_persona_text

    with _lock:                                                  # read-modify-write: never overwrite a concurrent save from the editor form
        try:
            text = persona_path.read_text(encoding="utf-8-sig") if persona_path.is_file() else default_text()
            new = sync_library_few_shot(text, few_shot_entries(read_items()))
        except Exception:  # noqa: BLE001 - a hand-corrupted persona (bad YAML, wrong types) must not break the import that just succeeded
            return False
        persona, errors = validate_persona_text(new)
        if persona is None or errors:
            return False
        if new != text or not persona_path.is_file():
            persona_path.parent.mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(persona_path, new.encode("utf-8"))
        return True


def import_one(item: dict, *, cancel: CancelToken | None = None, ai: Callable[[str, bool, str], Insight | None] | None = None,
               transcriber: Callable | None = None, downloader: Callable | None = None) -> dict:
    """Download/copy -> local ASR -> persist `<id>/`. Returns the metadata. The item is only visible once it is complete."""
    transcriber, downloader = transcriber or transcribe_clip, downloader or download_url
    kind, value = classify_source(item["source"])
    root = lib_dir()
    root.mkdir(parents=True, exist_ok=True)
    for stale in root.glob(".import-*"):                                    # left behind by a hard kill
        shutil.rmtree(stale, ignore_errors=True)
    fetch = value
    if kind == "url":
        fetch = resolve_redirects(value, cancel=cancel)
    elif Path(value).stat().st_size > MAX_LOCAL_BYTES:
        raise EngineError("E_UNSUPPORTED_MEDIA", "הקובץ גדול מדי לדוגמת שורט", details={"path": value})
    tmp = Path(tempfile.mkdtemp(prefix=".import-", dir=root))
    try:
        info: dict = {}
        if kind == "url":
            info = downloader(fetch, tmp, cancel)
        else:
            shutil.copyfile(value, tmp / "video.mp4")
        words, dur = transcriber(tmp / "video.mp4", tmp, cancel)
        tr = build_transcript(words, dur)
        text = " ".join(s.text for s in tr.sentences)
        hook = (tr.sentences[0].text if tr.sentences else "")[:200]
        rating = item.get("rating") if isinstance(item.get("rating"), int) else (5 if item.get("is_good", True) else 2)
        rating = max(1, min(5, int(rating)))
        is_good = rating >= 3
        reason = str(item.get("reason") or item.get("note") or "").strip()[:400]
        title = str(info.get("title") or info.get("description") or "").strip()
        name = _clean_name(item.get("display_name"), _clean_name(title, hook[:40] or "שורט ללא שם"))
        meta = {"id": "", "display_name": name, "source_url": value if kind == "url" else None, "platform": platform_of(value) if kind == "url" else "local",
                "rating": rating, "is_good": is_good, "duration_sec": round(dur, 2), "hook": hook, "reason": reason,
                "created_at": _now(), "excerpt": text[:500], "suggested_rules": [],
                "stats": {k: info[k] for k in ("view_count", "like_count", "comment_count", "repost_count", "uploader") if info.get(k) is not None}}
        if ai is not None and text.strip():
            ins = ai(text, is_good, reason)
            if ins is not None:
                meta["reason"] = reason or ins.why.strip()[:400]            # the editor's own words always win
                meta["suggested_rules"] = ins.rules
        with _lock:
            sid = _next_id()
            meta["id"] = sid
            meta["display_name"] = unique_name(meta["display_name"], {_name_key(x["display_name"]) for x in read_items()})
            write_json_atomic(tmp / "transcript.json", json.loads(tr.model_dump_json()), keep_bak=False)
            write_json_atomic(tmp / "metadata.json", meta, keep_bak=False)
            tmp.replace(root / sid)
            _write_index(read_items())
        return meta
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def update_item(short_id: str, fields: dict) -> dict:
    d = item_dir(short_id)
    with _lock:
        if not (d / "metadata.json").is_file():
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_id"})
        meta = read_json(d / "metadata.json")
        allowed = {"display_name", "rating", "is_good", "note", "reason"}
        if set(fields) - allowed:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "fields"})
        meta = normalize(meta)
        if "rating" in fields:
            r = fields["rating"]
            if not isinstance(r, int) or isinstance(r, bool) or not 1 <= r <= 5:
                raise EngineError("E_INVALID_ARGUMENT", details={"field": "rating"})
            meta["rating"] = r
        elif "is_good" in fields:                                  # legacy switch
            meta["rating"] = 5 if bool(fields["is_good"]) else 2
        meta["is_good"] = meta["rating"] >= 3
        if "display_name" in fields:
            new = _clean_name(str(fields["display_name"]), meta["display_name"])
            if _name_key(new) in {_name_key(x["display_name"]) for x in read_items() if x["id"] != short_id}:
                raise EngineError("E_DUPLICATE_NAME", details={"name": new})
            meta["display_name"] = new
        for k in ("reason", "note"):
            if k in fields:
                meta["reason"] = str(fields[k]).strip()[:400]
                meta["why_it_worked"] = meta["why_it_failed"] = meta["editor_note"] = ""
        write_json_atomic(d / "metadata.json", meta, keep_bak=False)
        _write_index(read_items())
    return meta


def delete_item(short_id: str) -> None:
    d = item_dir(short_id)
    with _lock:
        if not d.is_dir():
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_id"})
        if d.resolve().parent != lib_dir().resolve():                       # never follow a link out of the library
            raise EngineError("E_PATH_POLICY", details={"path": short_id})
        shutil.rmtree(d)
        _write_index(read_items())


def is_inside_library(p: Path) -> bool:
    try:
        p.resolve().relative_to(lib_dir().resolve())
        return True
    except (ValueError, OSError):
        return False
