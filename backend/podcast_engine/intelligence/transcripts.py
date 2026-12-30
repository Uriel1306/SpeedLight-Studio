"""Subtitles of the synced channel videos: one file per (platform, video, target language), apart from the metadata catalogs.

`channel_intelligence/transcripts/<platform>/<id>.<lang>.json` holds the text; `transcripts/index.json` holds only the flags the library list shows and is
rebuilt from the files when it is missing or damaged. Text only, never timings: nothing here may reach audio padding or word-boundary code."""
from __future__ import annotations

import html
import http.client
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..core.atomic import read_json, write_json_atomic
from ..core.errors import EngineError
from . import channel as ch


@dataclass(frozen=True)
class SubtitlePolicy:
    """Every number of the subtitle sync. Starting values: calibrate here, nowhere else."""
    workers: dict[str, int] = field(default_factory=lambda: {"youtube": 3, "tiktok": 2, "instagram": 1})
    tries: int = 3
    backoff_sec: tuple[float, ...] = (2.0, 8.0)
    jitter_sec: float = 1.0
    stop_after_blocks: int = 3                     # temporary failures in a row, per platform: the rest waits for the next sync
    recheck_days: int = 7                          # `missing` / `lang_mismatch` (YouTube may add captions later) and videos that are gone or private
    min_letters: int = 3
    min_script_ratio: dict[str, float] = field(default_factory=lambda: {"he": 0.5, "en": 0.8})
    cancel_grace_sec: float = 5.0
    max_caption_bytes: int = 20_000_000


POLICY = SubtitlePolicy()
EXCERPT_CHARS = 400                                # what a catalog row keeps: the prompts read up to 350, the preview 400
VERSION = 1
LANG_CODES = {"he": {"he", "iw", "heb"}, "en": {"en", "eng"}}      # YouTube still says `iw`, TikTok says `heb-IL`
TRANSIENT = {"rate_limited", "network"}
GONE = {"video_unavailable", "login_required"}
_LETTERS = {"he": re.compile(r"[\u05d0-\u05ea]"), "en": re.compile(r"[A-Za-z]")}
_ANY_LETTER = re.compile(r"[^\W\d_]")
_SOUND = re.compile(r"\[[^\]]*\]|\([^)]*\)|[♪♫]")
_lock = threading.RLock()


# --------------------------------------------------------------------------- cleaning
_STAMP = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,:](\d{1,3})"
_TIMING = re.compile(rf"^{_STAMP}\s*-->\s*{_STAMP}")
_TAG = re.compile(r"<[^>]+>")


def _sec(h, m, s, ms) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def clean_captions(raw: str) -> str:
    """WebVTT / SRT -> plain spoken text: no timings, tags, entities, or the repeated lines of rolling captions."""
    lines = [ln.strip() for ln in raw.replace("\ufeff", "").splitlines()]
    out: list[str] = []
    cue, last_cue, prev_end, joined, started, skipping = 0, 0, -1.0, False, False, False
    for k, ln in enumerate(lines):
        if not ln:
            skipping = False
            continue
        if m := _TIMING.match(ln):
            g = m.groups()
            joined = _sec(*g[:4]) <= prev_end + 0.1          # this cue continues the previous one: a rolling caption
            prev_end = _sec(*g[4:])
            cue, started, skipping = cue + 1, True, False
            continue
        if not started or skipping:
            continue
        after_blank = not lines[k - 1]
        if after_blank and (ln.split(" ")[0] in ("NOTE", "STYLE", "REGION")):
            skipping = True
            continue
        if k + 1 < len(lines) and _TIMING.match(lines[k + 1]):      # the cue number / id
            continue
        t = " ".join(html.unescape(_TAG.sub("", ln)).split())
        if not t or (out and out[-1] == t):
            if t:
                last_cue = cue
            continue
        if out and joined and last_cue == cue - 1 and t.startswith(out[-1] + " "):       # "a" -> "a b": the same line growing
            out[-1] = t
        else:
            out.append(t)
        last_cue = cue
    return " ".join(out)


def judge(text: str, lang: str, policy: SubtitlePolicy = POLICY) -> tuple[str, str | None]:
    """-> (status, reason_code): real speech, in the script of `lang`."""
    spoken = _SOUND.sub(" ", text)
    letters = len(_ANY_LETTER.findall(spoken))
    if letters < policy.min_letters:
        return "missing", "captions_missing"
    if len(_LETTERS[lang].findall(spoken)) / letters < policy.min_script_ratio[lang]:
        return "lang_mismatch", "captions_wrong_language"
    return "ok", None


def is_lang(code: str | None, lang: str) -> bool:
    return str(code or "").lower().replace("_", "-").split("-")[0] in LANG_CODES[lang]


@dataclass(frozen=True)
class Track:
    url: str
    lang: str
    kind: str                                      # manual / auto


def _native(formats) -> dict | None:
    """The VTT of a track in its own language; `tlang` in the address = a machine translation."""
    for f in formats or []:
        if isinstance(f, dict) and f.get("ext") == "vtt" and str(f.get("url") or "").startswith("https://") and "tlang" not in parse_qs(urlparse(f["url"]).query):
            return f
    return None


def pick_track(info: dict, lang: str) -> tuple[Track | None, bool]:
    """yt-dlp info -> (the best track in `lang`, whether the video has a track in another language). Uploaded subtitles win over automatic ones."""
    other = False
    for key, kind in (("subtitles", "manual"), ("automatic_captions", "auto")):
        for code in sorted(info.get(key) or {}, key=lambda c: (len(c), c)):
            f = _native(info[key][code])
            if f is None or code == "live_chat":
                continue
            if is_lang(code, lang):
                return Track(f["url"], code, kind), other
            other = True
    return None, other


# --------------------------------------------------------------------------- records
def record(platform: str, vid: str, target: str, *, status: str, reason: str | None = None, text: str = "", kind: str | None = None, lang: str | None = None) -> dict:
    text = text if status == "ok" else ""
    return {"v": VERSION, "platform": platform, "video_id": vid, "target_lang": target, "lang": lang, "source_kind": kind, "style_only": kind != "manual",
            "status": status, "reason_code": reason, "text": text, "char_count": len(text), "checked_at": ch.now_iso()}


def from_text(platform: str, vid: str, target: str, text: str, kind: str, lang: str | None = None, policy: SubtitlePolicy = POLICY) -> dict:
    status, reason = judge(text, target, policy)
    return record(platform, vid, target, status=status, reason=reason, text=text, kind=kind, lang=lang or target)


def _dir() -> Path:
    return ch.ci_dir() / "transcripts"


def path_of(platform: str, vid: str, target: str) -> Path:
    sid = re.sub(r"[^A-Za-z0-9_-]", "_", str(vid).strip())[:80]
    if platform not in ch.CATALOGS or target not in LANG_CODES or not sid:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "video_id"})
    return _dir() / platform / f"{sid}.{target}.json"


def _valid(d) -> bool:
    return (isinstance(d, dict) and d.get("platform") in ch.CATALOGS and isinstance(d.get("video_id"), str) and d.get("target_lang") in LANG_CODES
            and d.get("status") in ("ok", "missing", "lang_mismatch", "error") and isinstance(d.get("text"), str) and (d["status"] != "ok" or bool(d["text"])))


def load(platform: str, vid: str, target: str) -> dict | None:
    """The saved record, None when there is none. A damaged file raises E_STATE_CORRUPT."""
    f = path_of(platform, vid, target)
    if not f.is_file():
        return None
    try:
        d = read_json(f)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise EngineError("E_STATE_CORRUPT", details={"path": str(f)}) from e
    if not _valid(d):
        raise EngineError("E_STATE_CORRUPT", details={"path": str(f)})
    return d if (d["platform"], d["video_id"], d["target_lang"]) == (platform, vid, target) else None      # ids differing only by case share a Windows file name


def is_fresh(platform: str, vid: str, target: str, policy: SubtitlePolicy = POLICY) -> bool:
    """Nothing to fetch: `ok` for good, `missing` / `lang_mismatch` / a video that is gone until the re-check, any other error or a damaged file never."""
    try:
        d = load(platform, vid, target)
    except EngineError:
        return False
    if d is None or (d["status"] == "error" and d.get("reason_code") not in GONE):
        return False
    if d["status"] == "ok":
        return True
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(d["checked_at"]) < timedelta(days=policy.recheck_days)
    except (KeyError, TypeError, ValueError):
        return False


_FLAGS = ("lang", "source_kind", "status", "char_count")


def _scan() -> dict:
    rows: dict[str, dict] = {}
    for f in _dir().glob("*/*.json"):
        try:
            d = read_json(f)
        except (EngineError, OSError):
            continue
        if _valid(d):
            rows[f"{d['platform']}:{d['video_id']}:{d['target_lang']}"] = {k: d.get(k) for k in _FLAGS}
    return rows


def _index() -> dict:
    f = _dir() / "index.json"
    try:
        rows = read_json(f)["items"]
        if isinstance(rows, dict) and all(isinstance(r, dict) for r in rows.values()):
            return rows
    except (EngineError, OSError, KeyError, TypeError):
        pass
    return _scan()


def save(rec: dict) -> None:
    """The text file first, then the index: a crash in between only leaves a stale flag, which the next save of that video repairs."""
    with _lock:
        write_json_atomic(path_of(rec["platform"], rec["video_id"], rec["target_lang"]), rec, keep_bak=False, indent=None)
        rows = _index()
        rows[f"{rec['platform']}:{rec['video_id']}:{rec['target_lang']}"] = {k: rec.get(k) for k in _FLAGS}
        write_json_atomic(_dir() / "index.json", {"items": rows}, keep_bak=False, indent=None)


def flags(target: str) -> dict[tuple[str, str], dict]:
    """(platform, id) -> the light list fields for `target`. Never the text."""
    out = {}
    with _lock:
        rows = _index()
    for key, r in rows.items():
        plat, _, rest = key.partition(":")
        vid, _, lang = rest.rpartition(":")
        if lang == target:
            ok = r.get("status") == "ok"
            out[(plat, vid)] = {"has_transcript": ok, "transcript_status": r.get("status"), "transcript_lang": r.get("lang") if ok else None,
                                "transcript_kind": r.get("source_kind") if ok else None, "char_count": r.get("char_count") or 0}
    return out


def _known(platform: str, vid: str, target: str) -> bool:
    """A record was saved once, even if its file is damaged or gone now."""
    return path_of(platform, vid, target).is_file() or f"{platform}:{vid}:{target}" in _index()


def _legacy_text(row: dict) -> str:
    """The complete Hebrew text an older version left in a TikTok row; '' for no text, another language, or today's cut-off excerpt."""
    raw = str(row.get("transcript") or "")
    return raw.strip() if len(raw) != EXCERPT_CHARS and judge(raw, "he")[0] == "ok" else ""


def needs_hebrew(row: dict) -> bool:
    """A TikTok row whose Hebrew text still has to be fetched: the guides read it whatever language the subtitles are collected in."""
    vid = str(row.get("id") or "")
    return bool(vid) and not is_fresh("tiktok", vid, "he") and (_known("tiktok", vid, "he") or not _legacy_text(row))


def adopt_catalog() -> int:
    """TikTok text saved inside the catalog by older versions -> its own Hebrew record, with no network call. The catalog row stays as it is.
    Only for a video that never had a record: a damaged file is fetched again, not replaced by the row's excerpt."""
    n = 0
    for i in ch.read_catalog("tiktok"):
        vid, text = str(i.get("id") or ""), _legacy_text(i)
        if vid and text and not _known("tiktok", vid, "he"):
            save(from_text("tiktok", vid, "he", text, "embedded" if i.get("text_source") == "subtitles" else "fallback"))
            n += 1
    return n


# --------------------------------------------------------------------------- failures, in words
_LANG_HE = {"he": "בעברית", "en": "באנגלית"}
_NOT_ENGINE = "הבעיה היא בסרטון ולא במנוע."
MESSAGES = {
    "video_unavailable": f"הסרטון לא זמין: הוסר, חסום או שאין בו וידאו. {_NOT_ENGINE}",
    "login_required": f"הסרטון פרטי או דורש התחברות, ואנחנו קוראים רק קישורים ציבוריים. {_NOT_ENGINE}",
    "captions_missing": f"אין לסרטון כתוביות {{lang}}. {_NOT_ENGINE}",
    "captions_wrong_language": f"הכתוביות של הסרטון אינן {{lang}}. {_NOT_ENGINE}",
    "captions_unreadable": "קובץ הכתוביות הגיע ריק או לא קריא. ננסה שוב בסנכרון הבא.",
    "rate_limited": "האתר חסם זמנית את הקריאה. ננסה שוב בסנכרון הבא.",
    "network": "החיבור לאתר נכשל. ננסה שוב בסנכרון הבא.",
    "unknown": "לא הצלחנו לקרוא את הסרטון או את הכתוביות שלו, ודילגנו. שאר הסרטונים לא נפגעו.",
}


def issue(platform: str, vid: str, title: str, reason: str | None, target: str) -> dict:
    code = reason if reason in MESSAGES else "unknown"
    msg = MESSAGES[code].format(lang=_LANG_HE[target])
    if platform == "instagram" and code == "captions_missing":
        msg = "אינסטגרם לא מספק כתוביות לסרטונים. הפרטים של הסרטון נשמרו."
    if platform == "instagram" and code == "login_required":                      # its one message for "private" and for "too many requests"
        msg = "אינסטגרם לא נתן לקרוא את הסרטון בלי התחברות. ייתכן שהוא פרטי או שזו חסימה זמנית. ננסה שוב בסנכרון הבא."
    return {"video_id": vid, "title": title or vid, "platform": platform, "reason_code": code, "user_message": msg}


_REASONS = (                                       # first match wins
    ("rate_limited", re.compile(r"http error 429|too many requests|not a bot|po token")),
    ("login_required", re.compile(r"log ?in|sign in|private|members[- ]only|cookies")),
    ("rate_limited", re.compile(r"rate[- ]?limit")),
    ("network", re.compile(r"timed out|timeout|urlopen error|getaddrinfo|connection (?:reset|refused|aborted)|failed to resolve|http error 5\d\d")),
    ("video_unavailable", re.compile(r"unavailable|not available|removed|deleted|no video in this post|http error 4(?:04|10)|does not exist")),
)


def reason_of(ex: Exception | str) -> str:
    """A failure -> its reason code. `rate_limited` and `network` are temporary and never blamed on the video."""
    if isinstance(ex, EngineError):
        if ex.details.get("sync_reason") in MESSAGES:            # decided from the full output, before it was cut for display
            return ex.details["sync_reason"]
        if "timeout" in ex.details:
            return "network"
        text = " ".join(str(ex.details.get(k) or "") for k in ("technical", "stderr"))
    elif isinstance(ex, (TimeoutError, ConnectionError, http.client.HTTPException)):
        return "network"
    else:
        text = str(ex)
    text = text.lower().replace("’", "'").replace("requested format is not available", "")      # said of every video without streams, healthy or not
    return next((code for code, rx in _REASONS if rx.search(text)), "unknown")
