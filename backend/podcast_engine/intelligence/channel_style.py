"""Channel Style Intelligence, AI side: catalogs -> 3 Markdown guides, a compact prompt block for `decide`, and the title / description pass."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable

from pydantic import BaseModel, Field

from ..core.errors import Cancelled, EngineError
from ..core.log import log
from ..core.procs import CancelToken
from . import channel as ch

CONTEXT_CHARS = {"tiktok_shorts_insights": 1200, "editor_thinking_playbook": 1200}     # per-window cut prompt (repeated ~13x on a 2h episode): the YouTube style guide is NOT here
IDEAS_CHARS = {"youtube_style_guide": 3500, "tiktok_shorts_insights": 1200, "editor_thinking_playbook": 1200, "editor_prompt": 1500}

_SUB_CONFIRM_RE = re.compile(r"([?&]sub_confirmation=)(?![0-9])")


def fix_sub_confirmation(text: str) -> str:
    """Repair incomplete YouTube subscribe links (`?sub_confirmation=` -> `?sub_confirmation=1`)."""
    return _SUB_CONFIRM_RE.sub(r"\g<1>1", text) if text else text


class MdDoc(BaseModel):
    markdown: str = Field(max_length=7000)


class ShortIdeas(BaseModel):
    short_id: str
    title_ideas: list[str] = []


class IdeasOut(BaseModel):
    episode_title_ideas: list[str] = []
    short_title_ideas: list[ShortIdeas] = []
    youtube_description: str = Field("", max_length=5000)


def _metrics(i: dict) -> str:
    eng = i.get("engagement_rate")
    return f"{i.get('view_count') or 0} צפיות" + (f", מעורבות {eng * 100:.1f}%" if eng is not None else "")


def _top(items: list[dict], n: int) -> list[dict]:
    """Best first by effective rating (editor > AI; unrated counts as a neutral 3), then by views."""
    return sorted(items, key=lambda i: (-(ch.effective_rating(i) or 3), -(i.get("view_count") or 0)))[:n]


def _read(name: str) -> str:
    f = ch.ci_dir() / f"{name}.md"
    return f.read_text(encoding="utf-8").strip() if f.is_file() else ""


def _hash(*parts: str) -> str:
    import hashlib

    return hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()[:16]


def cut_stamp(long: bool | None = None, selected: list[str] | None = None) -> str:
    """Every channel input the cut's prompts really contain, so a changed guide is a changed cut. `long` = the topic pipeline (its guides per stage,
    see STAGE_GUIDE / LONG_GUIDES); False = the window pass (`channel_context`: two guides + the rated examples); None = unknown, both.
    Left out on purpose: view / engagement numbers. They move on every metrics refresh and would outdate every reviewed cut."""
    parts: list[str] = []
    if long is not False:
        parts += [_read(name) for name in LONG_GUIDES]
    if long is not True:
        parts += [_read(name) for name in CONTEXT_CHARS]
        parts += sorted(f"{p['title']}|{p['rating']}|{p['editor']}|{p['why']}" for p in _pool(selected))
    return _hash(*parts)


def ideas_stamp() -> str:
    """What the title ideas were built from: the YouTube style guide plus the rated catalogs (top-rated real titles are injected)."""
    cats = [f"{f.stat().st_size}:{int(f.stat().st_mtime)}" if (f := ch.ci_dir() / n).is_file() else "-" for n in ("youtube_catalog.json", "tiktok_catalog.json")]
    return _hash(*(_read(g) or "" for g in ("youtube_style_guide", "tiktok_shorts_insights", "editor_thinking_playbook")), *cats)


def stamp() -> str:
    """Changes whenever a guide or a catalog rating changes: part of the decide cache key."""
    out = []
    for g in (*ch.GUIDES, "youtube_catalog.json", "tiktok_catalog.json"):
        f = ch.ci_dir() / (g if g.endswith(".json") else f"{g}.md")
        out.append(f"{f.stat().st_size}:{int(f.stat().st_mtime)}" if f.is_file() else "-")
    return "|".join(out)


def _cut(text: str, n: int) -> str:
    """Trim to <= n chars on a LINE boundary (never mid-line); a trailing heading left without its body is dropped too."""
    if len(text) <= n:
        return text
    kept: list[str] = []
    size = 0
    for ln in text.split("\n"):
        if size + len(ln) + 1 > n:
            break
        kept.append(ln)
        size += len(ln) + 1
    while kept and (not kept[-1].strip() or kept[-1].lstrip().startswith("#")):
        kept.pop()
    return "\n".join(kept)


def channel_context(transcript: str = "", selected: list[str] | None = None, exclude_ids=()) -> str:
    """Compact block appended to the decide prompts (sent once per window). Empty when nothing has been learned yet. The YouTube style guide is deliberately absent: it only serves title ideas / the description."""
    try:
        parts = [(g, _read(g)) for g in CONTEXT_CHARS]
    except OSError:
        return ""
    pack = contrastive_pack(transcript, selected, exclude_ids)
    if not any(t for g, t in parts if g != "editor_thinking_playbook"):
        return pack
    head = {"tiktok_shorts_insights": "תובנות שורטס מטיקטוק", "editor_thinking_playbook": "איך לחשוב כעורך"}
    guides = "תובנות הערוץ (נלמדו מהפלייליסטים שלו):\n" + "\n\n".join(f"## {head[g]}\n{_cut(t, CONTEXT_CHARS[g])}" for g, t in parts if t)
    return guides + ("\n\n" + pack if pack else "")


# Long episodes: the stages that shape the EPISODE see only the YouTube guide. The playbook is distilled from TikTok, so it stays with the Shorts stage.
STAGE_GUIDE = {"topic_map": (("youtube_style_guide", "מדריך סגנון יוטיוב", 1200),), "episode": (("youtube_style_guide", "מדריך סגנון יוטיוב", 2500),),
               "reel": (("tiktok_shorts_insights", "תובנות שורטס מטיקטוק", 1200), ("editor_thinking_playbook", "איך לחשוב כעורך", 1200))}
LONG_GUIDES = ("editor_thinking_playbook", "youtube_style_guide", "tiktok_shorts_insights")      # every guide named above; this order is part of the saved decide keys


def stage_context(stage: str) -> str:
    """The learned guides a stage of the topic pipeline may see ('' when none exists yet)."""
    try:
        texts = [(head, _cut(_read(name), limit)) for name, head, limit in STAGE_GUIDE[stage]
                 if name != "editor_thinking_playbook" or _read("tiktok_shorts_insights")]      # without insights it is an old install's built-in text, not something learned
    except OSError:
        return ""
    return "\n\n".join(f"## {head}\n{text}" for head, text in texts if text)


# ------------------------------------------------------------------------------------------------ contrastive few-shot pack
WINNERS, LOSERS, PACK_CHARS = 4, 2, 1800


def _count(n) -> str:
    return "—" if n is None else f"{n / 1000:.1f}K" if n >= 1000 else str(n)


_TOKEN = re.compile(r"[\u0590-\u05FFA-Za-z0-9]{3,}")


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN.findall(text or "")}


def _pool(selected: list[str] | None = None, exclude_ids=()) -> list[dict]:
    """Rated catalog items + the project's SELECTED Shorts-library items (None = all), minus those already sent as few_shot (`exclude_ids`)."""
    out = []
    for i in ch.catalog_all():
        r = ch.effective_rating(i)
        if r is None:
            continue
        eng = i.get("engagement_rate")
        why = (i.get("editor_note") or i.get("ai_explanation") or "").strip()
        out.append({"title": str(i.get("title") or "")[:90], "rating": r, "editor": i.get("editor_rating") is not None, "rel": i.get("rel_views") or 0,
                    "metrics": f"{_count(i.get('view_count'))} צפיות" + (f", מעורבות {eng * 100:.1f}%" if eng is not None else ""), "why": why[:220]})
    try:
        from ..workspace import shorts_library as lib

        skip = set(exclude_ids)
        for it in lib.read_items():
            if (selected is not None and it["id"] not in set(selected)) or it["id"] in skip:
                continue
            out.append({"title": str(it.get("display_name") or "")[:90], "rating": it["rating"], "editor": True, "rel": 0, "metrics": "ספריית השורטס",
                        "why": str(it.get("reason") or "")[:220]})
    except Exception:                                           # noqa: BLE001 — no library yet / unreadable: the catalog alone is fine
        pass
    return out


def contrastive_pack(transcript: str = "", selected: list[str] | None = None, exclude_ids=()) -> str:
    """Top winners (4-5 stars) and a few underperformers (1-2 stars): what works AND what to avoid. With the current `transcript`, the examples that
    share the most keywords with it come first (before the character cap); then the editor's own ratings."""
    pool = _pool(selected, exclude_ids)
    want = _tokens(transcript)
    for p in pool:
        p["ov"] = len(want & _tokens(p["title"] + " " + p["why"])) if want else 0
    win = sorted((p for p in pool if ch.tier_of({"editor_rating": p["rating"]}) == "top"), key=lambda p: (-p["ov"], not p["editor"], -p["rating"], -p["rel"]))[:WINNERS]
    lose = sorted((p for p in pool if ch.tier_of({"editor_rating": p["rating"]}) == "avoid"), key=lambda p: (-p["ov"], not p["editor"], p["rating"], p["rel"]))[:LOSERS]
    if not win and not lose:
        return ""

    def line(p: dict) -> str:
        return f"- ★{p['rating']}{' [העורכת]' if p['editor'] else ''} ״{p['title']}״ ({p['metrics']})" + (f": {p['why']}" if p["why"] else "")

    parts = ["דוגמאות מנוגדות מהערוץ (למד מה עובד ומה להימנע ממנו):"]
    if win:
        parts += ["מנצחים:", *map(line, win)]
    if lose:
        parts += ["פחות הצליחו:", *map(line, lose)]
    return _cut("\n".join(parts), PACK_CHARS)


# ------------------------------------------------------------------------------------------------ AI auto-rating
class VideoRating(BaseModel):
    id: str
    ai_rating: int = Field(ge=1, le=5)
    ai_explanation: str = Field(max_length=900)


class RatingBatch(BaseModel):
    items: list[VideoRating]


RATE_SYSTEM = ("אתה אנליסט ביצועים של ערוץ יוטיוב/טיקטוק בעברית. לכל סרטון קיבלת: כותרת, מדדים (צפיות ואחוז מעורבות, וכן יחס לחציון הערוץ באותה פלטפורמה), "
               "תמלול או תיאור, ותגובות מובילות (דגימה של עד 12 תגובות בלבד: אל תעניש על מספר תגובות נמוך/12), והשוואה לשכנים בציר הזמן. החזר JSON: items = לכל סרטון {id, ai_rating (מספר שלם 1-5 לפי סולם קבוע: 5 = בטופ ~15% מול השכנים בציר הזמן המקומי + מעורבות חזקה / דיון בתגובות / שורט נלווה ויראלי; "
               "4 = מעל קו הבסיס של השכנים בבירור; 3 = בסביבת החציון; 2 = מתחת לקו הבסיס; 1 = הוק חלש ומתחת לקו הבסיס משמעותית. "
               "המדד הוא צפיות ליום (מנורמל לגיל, מינימום 7 ימים), לא צפיות גולמיות), "
               "ai_explanation (פסקה אחת בעברית: למה הצליח או לא, לפי ההוק, הנושא, המדדים ותגובות הקהל)}. החזר בדיוק פריט אחד לכל id שקיבלת. הסתמך רק על הנתונים.")
RATE_BATCH = 6


NEIGHBORS_BEFORE, NEIGHBORS_AFTER = 3, 2          # how many previous / next uploads of the same platform a video is compared with
TIKTOK_WINDOW_DAYS = (-3, 7)                      # a TikTok published from 3 days before to 7 days after a YouTube episode counts as its companion
EPISODE_RE = re.compile(r"פרק\s*(\d+)")


def _day(s) -> "datetime.date | None":
    try:
        return datetime.strptime(str(s), "%Y%m%d").date()
    except ValueError:
        return None


def _neighbor_ctx() -> dict[tuple[str, str], str]:
    """Per platform sorted by `upload_date`: how each video did against its ~3 previous + ~3 next uploads (median views / engagement),
    plus a note when a YouTube `פרק X` has a matching TikTok Short (and vice versa)."""
    out: dict[tuple[str, str], str] = {}
    rows = ch.catalog_all()
    eps: dict[str, dict[str, list[str]]] = {}
    for i in rows:
        mm = EPISODE_RE.search(str(i.get("title") or ""))
        if mm:
            eps.setdefault(mm.group(1), {}).setdefault(i["platform"], []).append(i["id"])
    for plat in ("youtube", "tiktok"):
        seq = sorted((i for i in rows if i["platform"] == plat), key=lambda i: str(i.get("upload_date") or ""))
        for k, i in enumerate(seq):
            near = seq[max(0, k - NEIGHBORS_BEFORE):k] + seq[k + 1:k + 1 + NEIGHBORS_AFTER]
            parts = []
            mv = ch.median([n.get("views_per_day") for n in near if n.get("views_per_day")])
            if mv and i.get("views_per_day"):
                parts.append(f"יחסית לפרקים סמוכים: צפיות ליום ×{i['views_per_day'] / mv:.2f} (חציון שכנים {_count(int(mv))} ליום)")
            me = ch.median([n.get("engagement_rate") for n in near if n.get("engagement_rate") is not None])
            if me and i.get("engagement_rate") is not None:
                parts.append(f"מעורבות {(i['engagement_rate'] - me) * 100:+.1f} נק׳ מול השכנים")
            if plat == "youtube":
                d0 = _day(i.get("upload_date"))
                tt = [t for t in rows if t["platform"] == "tiktok" and d0 is not None and (d := _day(t.get("upload_date"))) is not None
                      and TIKTOK_WINDOW_DAYS[0] <= (d - d0).days <= TIKTOK_WINDOW_DAYS[1]]
                tv = ch.median([t.get("view_count") for t in tt if t.get("view_count")])
                if tt and tv:
                    parts.append(f"השפעת טיקטוק: {len(tt)} שורטים סביב הפרסום, חציון צפיות {_count(int(tv))}")
            mm = EPISODE_RE.search(str(i.get("title") or ""))
            other = "tiktok" if plat == "youtube" else "youtube"
            if mm and eps.get(mm.group(1), {}).get(other):
                parts.append(f"יש גם {'שורט טיקטוק' if other == 'tiktok' else 'פרק יוטיוב'} תואם לפרק {mm.group(1)}")
            if parts:
                out[(plat, i["id"])] = " · ".join(parts)
    return out


def _rate_row(i: dict, ctx: str = "") -> str:
    eng, rel = i.get("engagement_rate"), i.get("rel_views")
    body = str(i.get("transcript") or i.get("description") or "")[:280].replace("\n", " ")
    com = " | ".join(c[:90] for c in (i.get("top_comments") or [])[:5])
    return (f"[{i['id']}] {i['platform']} ״{str(i.get('title') or '')[:110]}״ צפיות={_count(i.get('view_count'))} יחס_לחציון={rel if rel is not None else '?'} "
            f"מעורבות={'?' if eng is None else f'{eng * 100:.1f}%'} תגובות={_count(i.get('comment_count'))}\n  טקסט: {body}\n  תגובות מובילות (דגימה של עד 12): {com or '—'}" + (f"\n  הקשר: {ctx}" if ctx else ""))


def reset_ai_ratings(include_editor_overrides: bool = False) -> int:
    """Clear every AI rating + explanation (editor ratings kept unless asked). The catalogs are rewritten, which also invalidates the decide cache stamp."""
    return ch.reset_ai_ratings(include_editor_overrides)


def unrated() -> list[dict]:
    return [i for i in ch.catalog_all() if ch.effective_rating(i) is None and not i.get("is_new")]      # a video under 7 days old is rated once it matures


def rate_catalog(client, progress: Callable[[str], None] | None = None, batch: int = RATE_BATCH,
                 cancel: CancelToken | None = None) -> dict:
    """AI-rate every video that has neither an editor nor an AI rating, `batch` per call. Each batch is saved before the next call, so a budget
    stop (`E_BUDGET_CAP_REACHED` from the client) keeps everything rated so far. Only `ai_*` fields are ever written: editor fields are untouched."""
    say = progress or (lambda _t: None)
    todo = unrated()
    ctx = _neighbor_ctx() if todo else {}
    done = 0
    for k in range(0, len(todo), batch):
        if cancel:
            cancel.check("intelligence")
        chunk = todo[k:k + batch]
        from . import budget

        am = budget.active_model()
        say(f"מדרג ומנתח עם AI ({done}/{len(todo)})" + (f" · {am}" if am else "") + "...")
        getattr(client, "set_tier", lambda _t: None)("paid_economy")      # paid key first, cheapest price tier first (free fallback when capped)
        out = client.generate(RATE_SYSTEM, "\n\n".join(_rate_row(i, ctx.get((i["platform"], i["id"]), "")) for i in chunk), RatingBatch)
        by = {(i["platform"], i["id"]) for i in chunk}
        plat_of = {i["id"]: i["platform"] for i in chunk}
        for r in out.items:
            plat = plat_of.get(r.id)
            if plat and (plat, r.id) in by and ch.update_catalog_item(plat, r.id, {"ai_rating": r.ai_rating, "ai_explanation": r.ai_explanation.strip(), "ai_rated_at": ch.now_iso()}):
                done += 1
    waiting = sum(1 for i in ch.catalog_all() if ch.effective_rating(i) is None and i.get("is_new"))      # under 7 days old: not rateable yet
    return {"rated": done, "remaining": len(unrated()), "waiting": waiting}


# ------------------------------------------------------------------------------------------------ synthesis
YT_SYSTEM = ("אתה אנליסט תוכן של ערוץ יוטיוב בעברית. קיבלת כותרות ותיאורים של פרקים קיימים בערוץ, מחולקים לפי דירוג: למד מהמובילים, והזהר מהדפוסים של אלה שהצליחו פחות. החזר JSON: markdown = מדריך סגנון בעברית (Markdown). "
             "פתח ב'תמצית' של עד 8 נקודות. אחר כך: דפוסי כותרות (הוקים פרובוקטיביים, מבנה, אורך, פיסוק/אימוג׳ים, פורמטים חוזרים) עם דוגמאות מהנתונים; "
             "ותבנית תקציר לפרק (סדר הסעיפים המדויק, טון, קישורים/קרדיטים/חסויות קבועים, סגנון סיום). הסתמך רק על הנתונים. אל תמציא.")
TT_SYSTEM = ("אתה אנליסט שורטס של טיקטוק בעברית. קיבלת כותרות ותמלולים של סרטונים מהערוץ, מחולקים לפי דירוג: למד מהמובילים, והזהר מהדפוסים של אלה שהצליחו פחות. החזר JSON: markdown = תובנות טקטיות בעברית (Markdown), מוכנות להזנה כפרומפט. "
             "פתח ב'תמצית' של עד 8 נקודות. כסה: פתיחות הוק, נושאים חוזרים, קצב הפאנץ׳, סלנג וטון ישראלי, מה מניע תגובות ושיתופים. הסתמך רק על הנתונים. אל תמציא.")
PB_SYSTEM = ("אתה מאמן עורכים. קיבלת תובנות שורטס, ומדריך חשיבה קיים אם יש. החזר JSON: markdown = מדריך חשיבה מעודכן בעברית (Markdown, עד 3500 תווים) שמלמד את ה-AI "
             "לחשוב עצמאית ולעצב שורטס: מבחן הוק, מבחן עצמאות (subtext), עקומת מתח רגשית, תזמון חיתוך לפיתיון תגובות, מסגור ויזואלי וכתוביות. אם יש מדריך קיים, שמור על המבנה שלו וחדד לפי התובנות.")


AVOID_ROWS = 10
TIER_HEADS = (("top", "מובילים (4-5 כוכבים)"), ("rest", "בינוניים או לא מדורגים"), ("avoid", "הצליחו פחות (1-2 כוכבים), להימנע מהדפוסים שלהם"))


def _by_tier(items: list[dict], n: int, line: Callable[[dict], str]) -> str:
    """The best `n` items plus a few low-rated ones, under a heading per tier, so a weak video is never presented as a model to copy."""
    good = _top([i for i in items if ch.tier_of(i) != "avoid"], n)
    bad = sorted((i for i in items if ch.tier_of(i) == "avoid"), key=lambda i: (ch.effective_rating(i), i.get("view_count") or 0))[:AVOID_ROWS]
    groups = {"top": [i for i in good if ch.tier_of(i) == "top"], "rest": [i for i in good if ch.tier_of(i) != "top"], "avoid": bad}
    return "\n\n".join(f"{head}:\n" + "\n".join(map(line, groups[k])) for k, head in TIER_HEADS if groups[k])


def synthesize(client, progress: Callable[[str], None] | None = None, *, cancel: CancelToken | None = None) -> list[str]:
    """Rebuild the guides whose catalog has items. A failing call leaves the previous file untouched (and is reported to the caller)."""
    say = progress or (lambda _t: None)
    written: list[str] = []
    errors: list[EngineError] = []
    yt, tt = ch.read_catalog("youtube"), ch.read_catalog("tiktok")

    def step(name: str, make: Callable[[], str]) -> bool:
        """One guide never blocks another: a failure is remembered, the rest still run. A budget stop or cancel ends everything at once."""
        if cancel:
            cancel.check("intelligence")
        try:
            ch.write_guide(name, make())
        except Cancelled:
            raise
        except EngineError as e:
            if e.code in ("E_BUDGET_CAP_REACHED", "E_LOCAL_ONLY", "E_API_KEY_MISSING", "E_API_AUTH", "E_API_DAILY_QUOTA"):
                raise
            log("intelligence", f"guide failed: {name}: {e.code}", level="ERROR", exc=e)
            errors.append(e)
            return False
        written.append(name)
        return True

    if yt:
        if cancel:
            cancel.check("intelligence")
        say("מנתח את סגנון היוטיוב...")
        titles = _by_tier(yt, 80, lambda i: f"- {i.get('title', '')} ({i.get('view_count') or 0} צפיות" + (f", ★{r}" if (r := ch.effective_rating(i)) else "") + ")")
        descs = "\n\n".join(f"### {i.get('title', '')}\n{fix_sub_confirmation(str(i.get('description', ''))[:2200])}" for i in sorted([i for i in yt if ch.tier_of(i) != "avoid"] or yt, key=lambda i: str(i.get("upload_date") or ""), reverse=True)[:5])
        getattr(client, "set_tier", lambda _t: None)("paid_economy")
        step("youtube_style_guide", lambda: fix_sub_confirmation(client.generate(YT_SYSTEM, f"כותרות:\n{titles}\n\nתיאורים לדוגמה:\n{descs}", MdDoc).markdown))
    if tt:
        if cancel:
            cancel.check("intelligence")
        say("מנתח את שורטס הטיקטוק...")
        rows = _by_tier(tt, 40, lambda i: f"- {str(i.get('title', ''))[:120]} | {_metrics(i)} | {str(i.get('transcript') or i.get('description') or '')[:350]}")
        getattr(client, "set_tier", lambda _t: None)("paid_economy")      # insights extraction: paid keys first, cheapest price tier first (free fallback via W_BUDGET_FALLBACK_FREE when capped)
        ok = step("tiktok_shorts_insights", lambda: client.generate(TT_SYSTEM, f"סרטונים (כותרת | מדדים | תמלול):\n{rows}", MdDoc).markdown)
        if ok or _read("tiktok_shorts_insights"):
            if cancel:
                cancel.check("intelligence")
            say("מעדכן את מדריך החשיבה...")
            getattr(client, "set_tier", lambda _t: None)("paid_economy")
            step("editor_thinking_playbook", lambda: client.generate(PB_SYSTEM, f"מדריך קיים:\n{_read('editor_thinking_playbook') or '(אין)'}\n\nתובנות:\n{_read('tiktok_shorts_insights')}", MdDoc).markdown)
    if errors:
        raise errors[0]                                          # the guides that did succeed are already saved
    return written


# ------------------------------------------------------------------------------------------------ title ideas + description
IDEAS_SYSTEM = ("אתה מפיק יוטיוב/טיקטוק בעברית. החזר JSON: episode_title_ideas = בדיוק {n_ep} רעיונות לכותרת הפרק המלא (פרובוקטיביים, CTR גבוה, בסגנון הערוץ); "
                "short_title_ideas = לכל שורט {{short_id, title_ideas}} עם בדיוק {n_sh} כותרות טיקטוק/ריילס; "
                "youtube_description = תקציר מוכן להדבקה ביוטיוב, בדיוק לפי מדריך הסגנון (סדר הסעיפים, טון, קרדיטים, סגירה). אל תמציא עובדות שלא בתמלול.")


DIGEST_CHARS = 5000


def chapter_digest(tr, dec, limit: int = DIGEST_CHARS) -> str:
    """~`limit` chars sampled PROPORTIONALLY per chapter (evenly spaced sentences inside each), so a long episode's later chapters are not lost.
    No chapters -> one even sample over the whole transcript."""
    S = tr.sentences
    if not S:
        return ""
    starts = sorted({0, *[next((j for j, s in enumerate(S) if s.w1 - 1 >= c.get("at_word", 0)), 0) for c in dec.chapters]})
    spans = [(a, b) for a, b in zip(starts, [*starts[1:], len(S)]) if b > a]
    out: list[str] = []
    for k, (a, b) in enumerate(spans):
        share = int(limit * (b - a) / len(S))
        title = next((c.get("title_he", "") for c in dec.chapters if c.get("at_word", 0) <= S[a].w1 - 1), "") if dec.chapters else ""
        total = sum(len(s.text) + 1 for s in S[a:b])
        step = max(1, round(total / max(share, 1)))
        pick = "\n".join(s.text for s in S[a:b:step])[:max(share, 80)]
        out.append((f"[{title}]\n" if title else "") + pick)
    return "\n".join(out)[:limit + 400 * len(spans)]


def top_titles() -> str:
    """The channel's 5 best-rated real YouTube titles and 3 best TikTok hooks (with their stars): the model matches what actually worked.
    Plus up to 3 low-rated (1-2 stars) titles to steer away from."""
    rows = [(ch.effective_rating(i), i) for i in ch.catalog_all()]
    rows = [(r, i) for r, i in rows if r is not None and i.get("title")]

    def best(plat: str, n: int) -> list[str]:
        sel = sorted((x for x in rows if x[1]["platform"] == plat), key=lambda x: (-x[0], -(x[1].get("rel_views") or 0)))[:n]
        return [f"- ★{r} ״{str(i['title'])[:100]}״" for r, i in sel if ch.tier_of(i) == "top"]
    yt, tt = best("youtube", 5), best("tiktok", 3)
    bad = [f"- ★{r} ״{str(i['title'])[:80]}״" for r, i in sorted((x for x in rows if x[0] <= 2), key=lambda x: (x[0], x[1].get("rel_views") or 0))[:3]]
    if not yt and not tt:
        return ""
    return ("כותרות אמיתיות שהצליחו בערוץ:\n" + "\n".join(yt) + ("\nהוקים מטיקטוק:\n" + "\n".join(tt) if tt else "")
            + ("\nכותרות שהצליחו פחות (להימנע מהסגנון):\n" + "\n".join(bad) if bad else "")) + "\n\n"


def generate_ideas(client, persona, tr, dec, tier: str = "paid_economy") -> IdeasOut | None:
    n_ep, n_sh = persona.shorts.episode_title_ideas_count, persona.shorts.short_title_ideas_count
    if client is None or (n_ep == 0 and n_sh == 0 and not _read("youtube_style_guide")):
        return None
    guide = fix_sub_confirmation(_cut(_read("youtube_style_guide"), IDEAS_CHARS["youtube_style_guide"])) or "(אין עדיין מדריך סגנון: כתוב תקציר ענייני וקצר בעברית)"
    extra = "".join(f"{h}:\n{_cut(t, IDEAS_CHARS[k])}\n\n" for k, h, t in (
        ("tiktok_shorts_insights", "תובנות שורטס מטיקטוק", _read("tiktok_shorts_insights")),
        ("editor_thinking_playbook", "איך לחשוב כעורך", _read("editor_thinking_playbook")),
        ("editor_prompt", "הנחיית העורכת", (getattr(persona, "editor_prompt", "") or "").strip())) if t)
    digest = chapter_digest(tr, dec)
    chapters = "\n".join(f"- {c.get('title_he', '')}" for c in dec.chapters)
    shorts = "\n".join(f"{s.get('id', '')}: {s.get('title_he', '')} | {s.get('hook', '')}" for s in dec.shorts)
    user = f"מדריך סגנון:\n{guide}\n\n{extra}{top_titles()}פרקים:\n{chapters}\n\nשורטס:\n{shorts}\n\nדגימת תמלול (לפי פרקים):\n{digest}"
    getattr(client, "set_tier", lambda _t: None)(tier)             # default paid_economy; a caller that wants the strongest model passes "quality"
    out = client.generate(IDEAS_SYSTEM.format(n_ep=n_ep, n_sh=n_sh), user, IdeasOut)
    clean = lambda xs, n: list(dict.fromkeys(" ".join(x.split()) for x in xs if x and x.strip()))[:n]  # noqa: E731
    return IdeasOut(episode_title_ideas=clean(out.episode_title_ideas, n_ep),
                    short_title_ideas=[ShortIdeas(short_id=s.short_id, title_ideas=clean(s.title_ideas, n_sh)) for s in out.short_title_ideas],
                    youtube_description=fix_sub_confirmation(out.youtube_description.strip()))


def apply_ideas(dec, ideas: IdeasOut | None) -> None:
    if ideas is None:
        return
    dec.episode_title_ideas = ideas.episode_title_ideas
    dec.ideas_key = ideas_stamp()
    dec.youtube_description = ideas.youtube_description
    by = {s.short_id: s.title_ideas for s in ideas.short_title_ideas}
    for s in dec.shorts:
        s["title_ideas"] = by.get(s.get("id", ""), [])


def render_titles_txt(dec) -> str:
    L = ["רעיונות לכותרות לפודקאסט", *[f"{i}. {t}" for i, t in enumerate(dec.episode_title_ideas, 1)], ""]
    for s in dec.shorts:
        L += [f"{s.get('id', '')} — {s.get('title_he', '')}", *[f"  • {t}" for t in s.get("title_ideas", [])], ""]
    L += ["תקציר ליוטיוב", fix_sub_confirmation(dec.youtube_description or ""), ""]
    return "\n".join(L)
