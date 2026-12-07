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
DEFAULT_SOURCES = [
    "https://www.tiktok.com/@einatholland/playlist/%D7%9C%D7%9E%D7%99%20%D7%90%D7%9B%D7%A4%D7%AA-7674155325377366805",
    "https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I",
]
MAX_SOURCES = 12
GUIDES = ("youtube_style_guide", "tiktok_shorts_insights", "editor_thinking_playbook")
CATALOGS = {"youtube": "youtube_catalog.json", "tiktok": "tiktok_catalog.json"}
_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_TT_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
_LIST_ID = re.compile(r"^[A-Za-z0-9_-]{10,64}$")


def ci_dir() -> Path:
    d = paths.app_dirs().profiles / DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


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
    f = ci_dir() / "sources.json"
    if not f.is_file():
        write_json_atomic(f, {"urls": DEFAULT_SOURCES})
        return list(DEFAULT_SOURCES)
    try:
        urls = read_json(f).get("urls", [])
    except (EngineError, AttributeError):
        urls = DEFAULT_SOURCES
    return [u for u in urls if isinstance(u, str)]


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


def read_catalog(platform: str) -> list[dict]:
    f = ci_dir() / CATALOGS[platform]
    try:
        d = read_json(f) if f.is_file() else {}
    except EngineError:
        d = {}
    items = d.get("items", []) if isinstance(d, dict) else []
    return [i for i in items if isinstance(i, dict)]


def append_catalog(platform: str, item: dict) -> None:
    items = [i for i in read_catalog(platform) if i.get("id") != item.get("id")]
    items.append(item)
    write_json_atomic(ci_dir() / CATALOGS[platform], {"items": items}, indent=None)


def delta(listing_ids: list[str], st: dict, max_failures: int = 3) -> list[str]:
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
        return {"name": name, "text": f.read_text(encoding="utf-8") if f.is_file() else "", "items": []}
    if name == "catalog":
        items = []
        for plat in ("youtube", "tiktok"):
            for i in read_catalog(plat):
                body = str(i.get("description") or i.get("transcript") or "")
                items.append({"id": i.get("id", ""), "platform": plat, "title": str(i.get("title") or "")[:200], "url": i.get("url", ""),
                              "preview": body[:400], "source": i.get("text_source", "")})
        return {"name": name, "text": "", "items": items}
    raise EngineError("E_INVALID_ARGUMENT", details={"field": "name"})


def write_guide(name: str, text: str) -> None:
    if name not in GUIDES:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "name"})
    write_bytes_atomic(ci_dir() / f"{name}.md", text.strip().encode("utf-8") + b"\n")
