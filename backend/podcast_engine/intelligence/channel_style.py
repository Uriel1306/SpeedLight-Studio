"""Channel Style Intelligence, AI side: catalogs -> 3 Markdown guides, a compact prompt block for `decide`, and the title / description pass."""
from __future__ import annotations

from typing import Callable

from pydantic import BaseModel, Field

from ..core.log import log
from . import channel as ch

CONTEXT_CHARS = {"youtube_style_guide": 1000, "tiktok_shorts_insights": 1200, "editor_thinking_playbook": 1000}

SEED_PLAYBOOK = """# מדריך חשיבה לעורך (איך לחשוב ולא רק מה לבחור)
1. מבחן ההוק: האם 3 השניות הראשונות יוצרות סקרנות או מתח גם למי שלא מכיר את הפרק? אם צריך הקשר כדי להבין — לא מתחילים שם.
2. מבחן עצמאות (subtext): האם הקטע עומד לבד, בלי הרקע שלפניו? אם חסר משפט הקשר קצר — כללו אותו, אחרת דחו.
3. עקומת מתח רגשית: פתיחה חזקה, בנייה, שיא (פאנץ׳ / וידוי / הפתעה), וסיום חד. חתכו מיד אחרי השיא, לא אחרי ההסבר שלו.
4. תזמון "פיתיון לתגובות": סיימו על שאלה פתוחה, דעה חריפה או חצי-משפט שמזמין תגובה, ולא על סיכום מנומס.
5. מסגור ויזואלי וכתוביות: כתובית קצרה וקריאה (עד שתי שורות), הדגשת מילת הפאנץ׳, בלי כיסוי הפנים.
6. קצב: להסיר שתיקות, מילות מילוי וטייקים חוזרים, אך לשמור צחוק ותגובות — הם חלק מהפאנץ׳.
7. חשיבה עצמאית: אם הקטע חזק אך שובר כלל כתוב — הסבירו בשורה אחת למה, והציעו אותו.
"""


class MdDoc(BaseModel):
    markdown: str = Field(max_length=7000)


class ShortIdeas(BaseModel):
    short_id: str
    title_ideas: list[str] = []


class IdeasOut(BaseModel):
    episode_title_ideas: list[str] = []
    short_title_ideas: list[ShortIdeas] = []
    youtube_description: str = Field("", max_length=5000)


def _top(items: list[dict], n: int) -> list[dict]:
    return sorted(items, key=lambda i: -(i.get("view_count") or 0))[:n]


def _read(name: str) -> str:
    f = ch.ci_dir() / f"{name}.md"
    return f.read_text(encoding="utf-8").strip() if f.is_file() else ""


def ensure_playbook() -> None:
    """The playbook exists from the first run (deterministic seed); AI synthesis only refines it."""
    if not _read("editor_thinking_playbook"):
        ch.write_guide("editor_thinking_playbook", SEED_PLAYBOOK)


def stamp() -> str:
    """Changes whenever a guide changes: part of the decide cache key."""
    out = []
    for g in ch.GUIDES:
        f = ch.ci_dir() / f"{g}.md"
        out.append(f"{f.stat().st_size}:{int(f.stat().st_mtime)}" if f.is_file() else "-")
    return "|".join(out)


def _cut(text: str, n: int) -> str:
    if len(text) <= n:
        return text
    cut = text[:n]
    return cut[:cut.rfind("\n")] if "\n" in cut[n // 2:] else cut


def channel_context() -> str:
    """Compact block appended to the decide prompts. Empty when nothing has been learned yet (the seed playbook alone is not worth tokens)."""
    try:
        parts = [(g, _read(g)) for g in ch.GUIDES]
    except OSError:
        return ""
    if not any(t for g, t in parts if g != "editor_thinking_playbook"):
        return ""
    head = {"youtube_style_guide": "סגנון כותרות ותקצירים ביוטיוב", "tiktok_shorts_insights": "תובנות שורטס מטיקטוק", "editor_thinking_playbook": "איך לחשוב כעורך"}
    return "תובנות הערוץ (נלמדו מהפלייליסטים שלו):\n" + "\n\n".join(f"## {head[g]}\n{_cut(t, CONTEXT_CHARS[g])}" for g, t in parts if t)


# ------------------------------------------------------------------------------------------------ synthesis
YT_SYSTEM = ("אתה אנליסט תוכן של ערוץ יוטיוב בעברית. קיבלת כותרות ותיאורים של פרקים קיימים בערוץ. החזר JSON: markdown = מדריך סגנון בעברית (Markdown). "
             "פתח ב'תמצית' של עד 8 נקודות. אחר כך: דפוסי כותרות (הוקים פרובוקטיביים, מבנה, אורך, פיסוק/אימוג׳ים, פורמטים חוזרים) עם דוגמאות מהנתונים; "
             "ותבנית תקציר לפרק (סדר הסעיפים המדויק, טון, קישורים/קרדיטים/חסויות קבועים, סגנון סיום). הסתמך רק על הנתונים. אל תמציא.")
TT_SYSTEM = ("אתה אנליסט שורטס של טיקטוק בעברית. קיבלת כותרות ותמלולים של סרטונים מצליחים בערוץ. החזר JSON: markdown = תובנות טקטיות בעברית (Markdown), מוכנות להזנה כפרומפט. "
             "פתח ב'תמצית' של עד 8 נקודות. כסה: פתיחות הוק, נושאים חוזרים, קצב הפאנץ׳, סלנג וטון ישראלי, מה מניע תגובות ושיתופים. הסתמך רק על הנתונים. אל תמציא.")
PB_SYSTEM = ("אתה מאמן עורכים. קיבלת מדריך חשיבה קיים ותובנות שורטס. החזר JSON: markdown = מדריך חשיבה מעודכן בעברית (Markdown, עד 3500 תווים) שמלמד את ה-AI "
             "לחשוב עצמאית ולעצב שורטס: מבחן הוק, מבחן עצמאות (subtext), עקומת מתח רגשית, תזמון חיתוך לפיתיון תגובות, מסגור ויזואלי וכתוביות. שמור על המבנה וחדד לפי התובנות.")


def synthesize(client, progress: Callable[[str], None] | None = None) -> list[str]:
    """Rebuild the guides whose catalog has items. A failing call leaves the previous file untouched (and is reported to the caller)."""
    say = progress or (lambda _t: None)
    ensure_playbook()
    written: list[str] = []
    yt, tt = ch.read_catalog("youtube"), ch.read_catalog("tiktok")
    if yt:
        say("מנתח את סגנון היוטיוב...")
        titles = "\n".join(f"- {i.get('title', '')} ({i.get('view_count') or 0} צפיות)" for i in _top(yt, 80))
        descs = "\n\n".join(f"### {i.get('title', '')}\n{str(i.get('description', ''))[:2200]}" for i in sorted(yt, key=lambda i: str(i.get("upload_date") or ""), reverse=True)[:5])
        ch.write_guide("youtube_style_guide", client.generate(YT_SYSTEM, f"כותרות:\n{titles}\n\nתיאורים לדוגמה:\n{descs}", MdDoc).markdown)
        written.append("youtube_style_guide")
    if tt:
        say("מנתח את שורטס הטיקטוק...")
        rows = "\n".join(f"- {str(i.get('title', ''))[:120]} | {str(i.get('transcript', ''))[:350]}" for i in _top(tt, 40))
        ch.write_guide("tiktok_shorts_insights", client.generate(TT_SYSTEM, f"סרטונים (כותרת | תמלול):\n{rows}", MdDoc).markdown)
        written.append("tiktok_shorts_insights")
        say("מעדכן את מדריך החשיבה...")
        ch.write_guide("editor_thinking_playbook", client.generate(PB_SYSTEM, f"מדריך קיים:\n{_read('editor_thinking_playbook')}\n\nתובנות:\n{_read('tiktok_shorts_insights')}", MdDoc).markdown)
        written.append("editor_thinking_playbook")
    return written


# ------------------------------------------------------------------------------------------------ title ideas + description
IDEAS_SYSTEM = ("אתה מפיק יוטיוב/טיקטוק בעברית. החזר JSON: episode_title_ideas = בדיוק {n_ep} רעיונות לכותרת הפרק המלא (פרובוקטיביים, CTR גבוה, בסגנון הערוץ); "
                "short_title_ideas = לכל שורט {{short_id, title_ideas}} עם בדיוק {n_sh} כותרות טיקטוק/ריילס; "
                "youtube_description = תקציר מוכן להדבקה ביוטיוב, בדיוק לפי מדריך הסגנון (סדר הסעיפים, טון, קרדיטים, סגירה). אל תמציא עובדות שלא בתמלול.")


def generate_ideas(client, persona, tr, dec) -> IdeasOut | None:
    n_ep, n_sh = persona.shorts.episode_title_ideas_count, persona.shorts.short_title_ideas_count
    if client is None or (n_ep == 0 and n_sh == 0 and not _read("youtube_style_guide")):
        return None
    guide = _cut(_read("youtube_style_guide"), 3500) or "(אין עדיין מדריך סגנון: כתוב תקציר ענייני וקצר בעברית)"
    step = max(1, len(tr.sentences) // 60)
    digest = "\n".join(s.text for s in tr.sentences[::step])[:5000]
    chapters = "\n".join(f"- {c.get('title_he', '')}" for c in dec.chapters)
    shorts = "\n".join(f"{s.get('id', '')}: {s.get('title_he', '')} | {s.get('hook', '')}" for s in dec.shorts)
    user = f"מדריך סגנון:\n{guide}\n\nפרקים:\n{chapters}\n\nשורטס:\n{shorts}\n\nדגימת תמלול:\n{digest}"
    out = client.generate(IDEAS_SYSTEM.format(n_ep=n_ep, n_sh=n_sh), user, IdeasOut)
    clean = lambda xs, n: list(dict.fromkeys(" ".join(x.split()) for x in xs if x and x.strip()))[:n]  # noqa: E731
    return IdeasOut(episode_title_ideas=clean(out.episode_title_ideas, n_ep),
                    short_title_ideas=[ShortIdeas(short_id=s.short_id, title_ideas=clean(s.title_ideas, n_sh)) for s in out.short_title_ideas],
                    youtube_description=out.youtube_description.strip())


def apply_ideas(dec, ideas: IdeasOut | None) -> None:
    if ideas is None:
        return
    dec.episode_title_ideas = ideas.episode_title_ideas
    dec.youtube_description = ideas.youtube_description
    by = {s.short_id: s.title_ideas for s in ideas.short_title_ideas}
    for s in dec.shorts:
        s["title_ideas"] = by.get(s.get("id", ""), [])


def render_titles_txt(dec) -> str:
    L = ["רעיונות לכותרות לפודקאסט", *[f"{i}. {t}" for i, t in enumerate(dec.episode_title_ideas, 1)], ""]
    for s in dec.shorts:
        L += [f"{s.get('id', '')} — {s.get('title_he', '')}", *[f"  • {t}" for t in s.get("title_ideas", [])], ""]
    L += ["תקציר ליוטיוב", dec.youtube_description or "", ""]
    return "\n".join(L)
