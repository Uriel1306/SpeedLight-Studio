"""Channel Style Intelligence: the persistent playlist sources, the incremental sync state and the scraped catalogs.

Everything lives in `profiles/channel_intelligence/` of the app data dir (outside any episode, shared by every project):
`sources.json`, `sync_state.json`, `youtube_catalog.json`, `tiktok_catalog.json` + the three generated Markdown guides."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..core import paths
from ..core.atomic import read_json, write_bytes_atomic, write_json_atomic
from ..core.errors import EngineError

DIR_NAME = "channel_intelligence"
THUMBS_DIR = "thumbs"
_THUMB_EXTS = (".jpg", ".webp", ".png")
_SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")
MAX_SOURCES = 12
GUIDES = ("youtube_style_guide", "tiktok_shorts_insights", "editor_thinking_playbook")
CATALOGS = {"youtube": "youtube_catalog.json", "tiktok": "tiktok_catalog.json"}
_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_TT_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
_LIST_ID = re.compile(r"^[A-Za-z0-9_-]{10,64}$")


def ci_dir() -> Path:
    d = paths.profile_dir() / DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def thumbs_dir() -> Path:
    d = ci_dir() / THUMBS_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def local_thumb_path(platform: str, vid: str) -> Path | None:
    if platform not in CATALOGS:
        return None
    sid = _SAFE_ID.sub("_", str(vid).strip())[:80]
    if not sid:
        return None
    d = ci_dir() / THUMBS_DIR
    if not d.is_dir():
        return None
    for ext in _THUMB_EXTS:
        p = d / f"{platform}_{sid}{ext}"
        try:
            if p.is_file() and p.stat().st_size > 0:
                return p
        except OSError:
            continue
    return None


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- sources
def normalize_url(raw: str) -> tuple[str, str]:
    """-> (platform, canonical playlist url). YouTube `watch?v=..&list=PL..` -> `playlist?list=PL..`; TikTok loses every query param."""
    u = urlparse((raw or "").strip())
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https"):
        raise EngineError("E_INVALID_ARGUMENT", "הכתובת חייבת להתחיל ב-https", details={"field": "url"})
    if host in _YT_HOSTS:
        lid = (parse_qs(u.query).get("list") or [""])[0]
        if not _LIST_ID.match(lid):
            raise EngineError("E_INVALID_ARGUMENT", "בכתובת היוטיוב חסר מזהה פלייליסט (list=...)", details={"field": "url"})
        return "youtube", f"https://www.youtube.com/playlist?list={lid}"
    if host in _TT_HOSTS:
        if not re.search(r"/@[^/]+/(playlist|collection)/[^/]+", u.path):
            raise EngineError("E_INVALID_ARGUMENT", "זו לא כתובת של פלייליסט בטיקטוק (…/@משתמש/playlist/…)", details={"field": "url"})
        return "tiktok", f"https://www.tiktok.com{u.path.rstrip('/')}"
    raise EngineError("E_INVALID_ARGUMENT", "נתמכים רק פלייליסטים של YouTube ו-TikTok", details={"field": "url"})


def read_sources() -> list[str]:
    """The saved playlists, else those of the local default profile, else none. An unreadable file is an error: other playlists never stand in for it."""
    f: Path | None = ci_dir() / "sources.json"
    if not f.is_file():
        f = paths.local_default("sources.json")
    if f is None:
        return []
    try:
        urls = read_json(f)["urls"]
        return [u for u in urls if isinstance(u, str)]
    except (EngineError, KeyError, TypeError) as e:
        raise EngineError("E_STATE_CORRUPT", "רשימת הפלייליסטים השמורה פגומה. הוסיפו את הפלייליסטים מחדש בהגדרות", details={"path": str(f)}) from e


def save_sources(urls: list[str]) -> list[str]:
    """Normalises, de-duplicates and persists; any invalid URL refuses the whole save (the UI shows which)."""
    if len(urls) > MAX_SOURCES:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "urls"})
    seen, out = set(), []
    for u in urls:
        _, n = normalize_url(u)
        if n not in seen:
            seen.add(n)
            out.append(n)
    write_json_atomic(ci_dir() / "sources.json", {"urls": out})
    return out


def sources_view() -> list[dict]:
    st = read_state()
    out = []
    for u in read_sources():
        try:
            plat, n = normalize_url(u)
        except EngineError:
            continue
        s = st.get(n, {})
        out.append({"url": n, "platform": plat, "last_count": s.get("last_count", 0), "last_synced_at": s.get("last_synced_at"), "seen": len(s.get("seen_video_ids", []))})
    return out


# --------------------------------------------------------------------------- sync state + catalogs
def read_state() -> dict:
    f = ci_dir() / "sync_state.json"
    try:
        d = read_json(f) if f.is_file() else {}
    except EngineError:
        d = {}
    return d if isinstance(d, dict) else {}


def write_state(st: dict) -> None:
    write_json_atomic(ci_dir() / "sync_state.json", st, indent=None)


def reset_failed_counts() -> int:
    """Clear stale failure counters in `sync_state.json` without touching seen IDs, catalogs, or sources. -> cleared count."""
    state = read_state()
    cleared = 0
    for st in state.values():
        if not isinstance(st, dict):
            continue
        failed = st.get("failed")
        if isinstance(failed, dict):
            if failed:
                cleared += len(failed)
                st["failed"] = {}
        elif failed:
            cleared += 1
            st["failed"] = {}
    if cleared:
        write_state(state)
    return cleared


def read_catalog(platform: str) -> list[dict]:
    f = ci_dir() / CATALOGS[platform]
    try:
        d = read_json(f) if f.is_file() else {}
    except EngineError:
        d = {}
    items = d.get("items", []) if isinstance(d, dict) else []
    return [i for i in items if isinstance(i, dict)]


def writable_catalog(platform: str) -> list[dict]:
    """The items for a read-modify-write. Unlike `read_catalog`, an unreadable file (and backup) is refused: writing would erase every rating in it."""
    f = ci_dir() / CATALOGS[platform]
    d = read_json(f) if f.is_file() else {}
    if not isinstance(d, dict) or not isinstance(d.get("items", []), list):
        raise EngineError("E_STATE_CORRUPT", "קובץ הסרטונים השמורים פגום ולכן לא שונה", details={"path": str(f)})
    return [i for i in d.get("items", []) if isinstance(i, dict)]


PRESERVED = ("editor_rating", "editor_note", "ai_rating", "ai_explanation", "ai_rated_at")     # a re-scrape never touches the ratings


def append_catalog(platform: str, item: dict) -> None:
    have = writable_catalog(platform)
    old = next((i for i in have if i.get("id") == item.get("id")), {})
    item = {**item, **{k: old[k] for k in PRESERVED if k in old}}
    items = [i for i in have if i.get("id") != item.get("id")]
    items.append(item)
    write_json_atomic(ci_dir() / CATALOGS[platform], {"items": items}, indent=None)


AI_FIELDS = ("ai_rating", "ai_explanation", "ai_rated_at")


def reset_ai_ratings(include_editor_overrides: bool = False) -> int:
    """Drop the AI rating/explanation from every catalog item (metadata, transcripts and top_comments stay). Editor fields only on request.
    The catalog files are rewritten, so the decide cache key (which stamps them) changes. -> items changed."""
    drop = AI_FIELDS + (("editor_rating", "editor_note") if include_editor_overrides else ())
    n = 0
    for plat, items in {p: writable_catalog(p) for p in CATALOGS}.items():      # all are read first: an unreadable one stops the reset before anything changed
        hit = 0
        for i in items:
            if any(k in i for k in drop):
                for k in drop:
                    i.pop(k, None)
                hit += 1
        if hit:
            write_json_atomic(ci_dir() / CATALOGS[plat], {"items": items}, indent=None)
            n += hit
    return n


def reset_ai_insights() -> dict:
    """Clear only derived AI intelligence: AI ratings/explanations on every catalog row (rows + raw metadata + editor ratings stay) and the three
    generated guides (their mtime goes with them). Keys, caps and the spend ledger live elsewhere and are never touched. -> {ratings, guides}."""
    ratings = reset_ai_ratings(False)
    guides = 0
    for g in GUIDES:
        f = ci_dir() / f"{g}.md"
        if f.is_file():
            f.unlink()
            guides += 1
    return {"ratings": ratings, "guides": guides}


def update_catalog_item(platform: str, vid: str, fields: dict) -> bool:
    """Read-modify-write one catalog entry in place (rating / metadata updates). -> whether the id exists."""
    items = writable_catalog(platform)
    hit = next((i for i in items if i.get("id") == vid), None)
    if hit is None:
        return False
    hit.update(fields)
    write_json_atomic(ci_dir() / CATALOGS[platform], {"items": items}, indent=None)
    return True


def effective_rating(i: dict) -> int | None:
    """The editor's own rating always wins over the AI's."""
    r = i.get("editor_rating") if i.get("editor_rating") is not None else i.get("ai_rating")
    return r if isinstance(r, int) and 1 <= r <= 5 else None


def tier_of(i: dict) -> str | None:
    """`top` (4-5 stars) / `mid` (3) / `avoid` (1-2), None = not rated. Derived every time and never stored, so it cannot disagree with the stars."""
    r = effective_rating(i)
    return None if r is None else "top" if r >= 4 else "avoid" if r <= 2 else "mid"


def median(vals: list[float]) -> float:
    v = sorted(x for x in vals if isinstance(x, (int, float)) and x >= 0)
    if not v:
        return 0.0
    mid = len(v) // 2
    return float(v[mid]) if len(v) % 2 else (v[mid - 1] + v[mid]) / 2


MIN_AGE_DAYS = 7                                    # younger videos have partial numbers: views/day divides by at least this, and they are not auto-rated
NEW_LABEL = "חדש (<7 ימים — נתונים חלקיים)"


def age_days(upload_date, today: "datetime | None" = None) -> int | None:
    try:
        d = datetime.strptime(str(upload_date), "%Y%m%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return max(0, ((today or datetime.now(timezone.utc)) - d).days)


def views_per_day(item: dict, today: "datetime | None" = None) -> float | None:
    """`view_count / max(age_days, 7)`: a 2-day-old video is not compared raw against a year-old one. No upload date -> raw views."""
    v = item.get("view_count")
    if not v:
        return None
    a = age_days(item.get("upload_date"), today)
    return v / max(a, MIN_AGE_DAYS) if a is not None else float(v)


def catalog_all() -> list[dict]:
    """Both catalogs, each item tagged with its platform, `age_days` / `is_new` / `views_per_day` and with `rel_views` (views per day, age-normalised)
    / `rel_engagement` vs. the channel (per-platform) median."""
    out: list[dict] = []
    now = datetime.now(timezone.utc)
    for plat in ("youtube", "tiktok"):
        items = [{**i, "platform": plat} for i in read_catalog(plat)]
        for i in items:
            lp = local_thumb_path(plat, str(i.get("id") or ""))
            if lp is not None:
                i["thumbnail_url"] = str(lp)
            else:
                tu = i.get("thumbnail_url")
                if isinstance(tu, str) and tu and not tu.startswith(("http://", "https://", "data:", "blob:")) and not Path(tu).is_file():
                    i["thumbnail_url"] = None
            a = age_days(i.get("upload_date"), now)
            vpd = views_per_day(i, now)
            i["age_days"], i["is_new"] = a, a is not None and a < MIN_AGE_DAYS
            i["views_per_day"] = round(vpd, 2) if vpd is not None else None
        mv = median([i["views_per_day"] for i in items if i["views_per_day"]])
        me = median([i.get("engagement_rate") for i in items if i.get("engagement_rate") is not None])
        for i in items:
            e = i.get("engagement_rate")
            i["rel_views"] = round(i["views_per_day"] / mv, 2) if i["views_per_day"] and mv else None
            i["rel_engagement"] = round(e / me, 2) if e is not None and me else None
        out += items
    return out


def set_editor_rating(platform: str, vid: str, rating: int | None, note: str | None, *, set_note: bool) -> bool:
    fields: dict = {}
    if rating is not None:
        if not 1 <= rating <= 5:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "editor_rating"})
        fields["editor_rating"] = rating
    if set_note:
        fields["editor_note"] = (note or "").strip()[:600] or None
    return update_catalog_item(platform, vid, fields)


MAX_FAILURES = 3


def given_up(listing_ids: list[str], st: dict) -> int:
    """How many listed videos are no longer tried after `MAX_FAILURES` failed downloads (the sync result says so)."""
    seen, failed = set(st.get("seen_video_ids", [])), st.get("failed", {})
    return sum(1 for i in dict.fromkeys(listing_ids) if i not in seen and failed.get(i, 0) >= MAX_FAILURES)


def delta(listing_ids: list[str], st: dict, max_failures: int = MAX_FAILURES) -> list[str]:
    """IDs in the playlist we have neither stored nor given up on (`failed` counts per id)."""
    seen = set(st.get("seen_video_ids", []))
    failed = st.get("failed", {})
    return [i for i in dict.fromkeys(listing_ids) if i not in seen and failed.get(i, 0) < max_failures]


# --------------------------------------------------------------------------- viewer
def file_status() -> list[dict]:
    d = ci_dir()
    out = []
    for g in GUIDES:
        f = d / f"{g}.md"
        out.append({"name": g, "exists": f.is_file(), "mtime": f.stat().st_mtime if f.is_file() else None})
    return out


def read_file(name: str) -> dict:
    """The three guides as text; `catalog` = every scraped item (descriptions / transcripts trimmed for the preview)."""
    if name in GUIDES:
        f = ci_dir() / f"{name}.md"
        return {"name": name, "text": f.read_text(encoding="utf-8") if f.is_file() else "", "items": [], "mtime": f.stat().st_mtime if f.is_file() else None}
    if name == "catalog":
        items = []
        for plat in ("youtube", "tiktok"):
            for i in read_catalog(plat):
                body = str(i.get("description") or i.get("transcript") or "")
                items.append({"id": i.get("id", ""), "platform": plat, "title": str(i.get("title") or "")[:200], "url": i.get("url", ""),
                              "preview": body[:400], "source": i.get("text_source", "")})
        stamps = [f.stat().st_mtime for plat in ("youtube", "tiktok") if (f := ci_dir() / f"{plat}_catalog.json").is_file()]
        return {"name": name, "text": "", "items": items, "mtime": max(stamps) if stamps else None}
    raise EngineError("E_INVALID_ARGUMENT", details={"field": "name"})


def write_guide(name: str, text: str) -> None:
    if name not in GUIDES:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "name"})
    if not re.search(r"\w", text or ""):                     # an empty answer never replaces a good guide
        raise EngineError("E_LLM_INVALID_OUTPUT", details={"guide": name, "reason": "empty"})
    write_bytes_atomic(ci_dir() / f"{name}.md", text.strip().encode("utf-8") + b"\n")
