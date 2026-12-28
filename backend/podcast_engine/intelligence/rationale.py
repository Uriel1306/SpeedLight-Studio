"""`output/Shorts_Rationale.md`: plain Hebrew on why each Short was picked, what was trimmed, and what was rejected."""
from __future__ import annotations

from ..models.timeline import Decisions, short_spans
from ..models.transcript import Transcript

REJECT_HE = {
    "sponsor_shield": "חופף לחסות מוגנת (Sponsor Shield)",
    "cannot_fit_max_duration": "אי אפשר לקצר אותו לגבולות משפט בתוך המשך המרבי",
    "too_short": "קצר מדי, ואין הקשר סמוך (בלי חסות) שאפשר להרחיב אליו",
    "reel_segments": "לא נמצאו מספיק קטעים שלמים לרילס (צריך 4 עד 10)",
    "overlap": "חופף לקליפ אחר עם ציון גבוה יותר",
    "below_floor": "מתחת לסף האיכות, ולא נדרש להשלמת המינימום",
    "llm_not_selected": "לא נבחר על ידי המודל מבין המועמדים",
    "over_max_count": "חורג ממספר הקליפים המרבי שהוגדר בפרסונה",
}
FIT_HE = {"in_range": "נחתך בדיוק על גבולות משפט", "trimmed": "קוצר למשך המרבי בגבולות משפט", "extended": "הורחב למשך המינימלי בגבולות משפט"}


def _mmss(t: float) -> str:
    s = int(t)
    return f"{s // 60:02d}:{s % 60:02d}"


def one_line(s: dict) -> str:
    """The single line shown under a Short card in Review."""
    r = s.get("rationale", {})
    why = r.get("why_he") or (f"הוק: {r['hook']}" if r.get("hook") else "נבחר לפי ציון הוויראליות")
    return f"{why} (ציון {s.get('virality', 0)})"


def render(dec: Decisions, tr: Transcript) -> str:
    L = ["# נימוקי בחירת הקליפים", ""]
    if not dec.shorts:
        L += ["לא נבחרו קליפים בהרצה זו.", ""]
    for s in dec.shorts:
        r = s.get("rationale", {})
        a, b = tr.words[s["w_start"]].start, tr.words[s["w_end"]].end
        L += [f"## {s['id']} — {s.get('title_he') or 'ללא כותרת'}",
              (f"- **{len(s['segments'])} קטעים, לפי סדר ההשמעה:** " + ", ".join(f"{_mmss(tr.words[x].start)}–{_mmss(tr.words[y].end)}" for x, y in short_spans(s))
               + f" ({int(s.get('play_sec', 0))} שניות), ציון ויראליות {s.get('virality', 0)}") if s.get("segments") else
              f"- **טווח:** {_mmss(a)}–{_mmss(b)} ({int(b - a)} שניות), ציון ויראליות {s.get('virality', 0)}",
              f"- **למה נבחר:** {r.get('why_he') or 'נבחר לפי ציון הוויראליות והתאמה לפרסונה'}"
              + (f". הוק: ״{r['hook']}״" if r.get("hook") else ""),
              f"- **מה קוצץ בפנים:** {r.get('trimmed_fillers', 0)} מילות מילוי, {r.get('trimmed_pauses', 0)} הפסקות ארוכות",
              f"- **גבולות:** {FIT_HE.get(r.get('fit', s.get('fit', '')), '')}", ""]
    if dec.rejected_shorts:
        L += ["## מועמדים מובילים שנדחו", ""]
        for x in dec.rejected_shorts:
            L.append(f"- {x.get('title_he') or 'מועמד ללא כותרת'} (ציון {x.get('virality', 0)}): {x.get('why_he') or REJECT_HE.get(x['reason'], x['reason'])}")
        L.append("")
    return "\n".join(L)
