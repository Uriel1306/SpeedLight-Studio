"""Long auto episodes: Global Topic Map -> Episode Cutter -> Topic-to-Reel Assembler -> seam checks -> `Decisions`.

As everywhere in `intelligence`, the model answers in sentence ids and Python owns every number on the timeline:
 * whole topics are dropped by `cut_priority` until the episode fits, never a sponsor and never below the minimum length,
 * removals inside the kept topics go through `auto_edit.build` (allowed reasons, minimum lengths, laughter guard, removal cap),
 * a reel is 1-10 non-overlapping pieces of ONE topic that stayed in the episode, as long as the run's own Shorts range, and it ends on its punchline.
Precedence of guidance: these rules > persona > the stage's platform guide > playbook > library examples.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import Field

from ..core.errors import EngineError
from ..models.base import Model
from ..models.persona import Persona
from ..models.timeline import Decisions, Keep, MarkerDecision, TopicBlock, gaps_of
from ..models.transcript import Transcript
from ..pipeline.cues import Cues
from . import auto_edit as ae, channel_style, continuity

MIN_TOPIC_SEC, SPLIT_TOPIC_SEC, FALLBACK_TOPIC_SEC = 120.0, 25 * 60.0, 600.0     # shorter: joins its neighbour; longer: split evenly; no usable map
REEL_TAIL_SEC = 5.0                                                               # the tail only lets the last sentence finish
REEL_SEGMENTS = (1, 10)            # one strong continuous story is a reel too
REEL_FULL = 4                      # up to this many pieces, sentences are trimmed before a whole piece goes
MAX_SEAM_LINES = 200
MAX_AI_DROP_FRACTION = 0.5         # `ai_decides`: at least half of the episode stays whatever the model marks
SAMPLE_CHARS = 2500                # of each topic, for the Episode Cutter


# ------------------------------------------------------------------------------------------------ LLM contracts
class TopicOut(Model):
    from_id: str
    topic: str = ""
    summary_he: str = ""
    value_score: float = Field(5, ge=0, le=10)
    is_sponsor: bool = False


class TopicMap(Model):
    topics: list[TopicOut] = []
    sponsors: list[ae.SponsorOut] = []


class CutVerdict(Model):
    id: str
    action: Literal["keep", "drop"] = "keep"
    cut_priority: int = Field(5, ge=1, le=10)
    drop_reason: str = ""


class EpisodeCut(Model):
    blocks: list[CutVerdict] = []


class TopicCleanup(Model):
    removals: list[ae.Removal] = []


class ReelSegmentOut(Model):
    from_id: str
    to_id: str
    role: Literal["hook", "setup", "escalation", "punchline"] = "escalation"


class ReelPlan(Model):
    segments: list[ReelSegmentOut] = []
    title_he: str = ""
    virality: int = Field(0, ge=0, le=100)
    hook: str = ""
    hook_quote_he: str = ""
    why_he: str = ""
    archetype: Literal["story", "hot_take", "dilemma", "banter"] = "story"


class SeamFlag(Model):
    seam_id: str
    note_he: str = ""


class SeamReport(Model):
    flags: list[SeamFlag] = []


# ------------------------------------------------------------------------------------------------ prompts
MAP_SYSTEM = ("אתה עורך ראשי של פודקאסט בעברית. קיבלת תמלול של פרק שלם (משפטים עם מזהים U0001...) ורשימת שתיקות ארוכות. "
              "חלק את הפרק כולו לבלוקים רציפים לפי נושא, בגבולות טבעיים של השיחה: 8-18 בלוקים, כל אחד 5-15 דקות (בפרק קצר: פחות בלוקים). החזר JSON בלבד: "
              "topics = לפי הסדר {from_id (המשפט הראשון של הנושא), topic (כותרת קצרה בעברית), summary_he (משפט או שניים), value_score 0-10 (ערך לצופה), is_sponsor (true רק כשכל הבלוק חסות)}; "
              "sponsors = טווחי משפטים מדויקים של קריאות חסות {from_id,to_id,name}. השתמש רק במזהים מהתמלול.")
CUT_SYSTEM = ("אתה עורך ראשי של פרק יוטיוב. קיבלת מפת נושאים של פרק ארוך. החזר JSON בלבד: blocks = לכל בלוק {id, action: keep או drop, "
              "cut_priority 1-10 (10 = הראשון להסרה), drop_reason (משפט קצר בעברית)}. נושאים מוסרים רק בשלמותם. העדף להסיר חזרות, לוגיסטיקה ונושאים חלשים, "
              "ושמור על הנושאים החזקים ועל רצף הגיוני. לעולם אל תסיר חסות.")
CLEAN_SYSTEM = ("אתה עורך וידאו מנוסה לפודקאסט בעברית. קיבלת נושא אחד מתוך פרק. שמור הכול כברירת מחדל (כימיה, בדיחות, צחוק, תגובות). "
                "החזר JSON בלבד: removals = [{from_id,to_id,reason}] רק מהסיבות: dry_small_talk (לוגיסטיקה או פטפוט חסר הומור, 8 שניות ומעלה), "
                "long_dead_air (שתיקה מעל 4.5 שניות שאינה צחוק), major_stutter_retake (התחלה מחדש של 2.5 שניות ומעלה), sponsor_mistake (טייק פגום של פרסומת). "
                "רגע גבולי: borderline_small_talk (יסומן לבדיקה ולא יוסר). השתמש רק במזהים שקיבלת.")
TANGENT_ASK = " הפרק עדיין ארוך מהיעד: סמן גם סטיות שלמות מהנושא ב-dry_small_talk, בלי לשבור משפט או פאנץ׳."
INTRO_ASK = (" זה תחילת הפרק: סמן ב-dry_small_talk לוגיסטיקה, בדיקות סאונד ופטפוט חימום שלפני הנושא האמיתי הראשון. "
             "השאר את ברכת הפתיחה הקצרה של המגישים ואת הצגת הפרק.")
FREE_LENGTH = (" אין יעד אורך לפרק הזה, גם אם מופיע אורך בהנחיות: סמן drop רק נושא שבאמת לא מוסיף לצופה, וכל השאר keep. מותר לא להסיר כלום.")
REEL_SYSTEM = ("אתה עורך רילס/טיקטוק. מנושא אחד בפודקאסט הרכב רילס אחד מ-{pieces} קטעים, {seconds} שניות בסך הכול. סיפור רציף וחזק עדיף כקטע אחד או שניים; הדבק עוד קטעים רק כשזה מחזק אותו. "
               "החזר JSON בלבד: segments = לפי סדר ההשמעה {from_id,to_id,role}: hook (המשפט החזק ביותר, מותר לקחת אותו מהמשך הנושא), setup, escalation, punchline תמיד אחרון, שלם ועם התגובה אליו; "
               "title_he, virality 0-100, hook, hook_quote_he (משפט הפתיחה המדויק), why_he, archetype (story|hot_take|dilemma|banter). "
               "בלי חפיפה בין קטעים, משפטים שלמים בלבד, וכל קטע מובן אחרי הקודם לו. השתמש רק במזהים שקיבלת.")
SEAM_SYSTEM = ("אתה בודק רצף. לכל חיבור קיבלת את הטקסט לפני החיתוך ואחריו. החזר JSON בלבד: flags = רק חיבורים בעייתיים "
               "{seam_id, note_he}: כינוי גוף בלי מי שהוא מצביע עליו, תשובה בלי שאלה או הקשר שבור. חיבור תקין לא מופיע ברשימה.")

_TAGGED = {"episode": ("shorts_selection_rules", "scoring_rubric"), "reel": ("full_episode_editing_rules",)}


def persona_slice(p: Persona, stage: str) -> str:
    """The persona as one stage may see it: the other format's tagged sections are removed (an untagged free-text prompt is sent whole)."""
    text = p.editor_prompt
    for tag in _TAGGED[stage]:
        text = re.sub(rf"<{tag}>.*?</{tag}>\s*", "", text, flags=re.S)
    upd: dict = {"editor_prompt": text, "few_shot": []}
    if stage == "episode":
        upd["shorts"] = p.shorts.model_copy(update={"hook_rules": []})
    return ae.persona_block(p.model_copy(update=upd), channel=False)


def _with_guide(stage: str) -> str:
    g = channel_style.stage_context(stage)
    return f"\n\n{ae.PRIORITY_RULE}\n<channel_context>\n{g}\n</channel_context>" if g else ""


def reel_examples(p: Persona) -> str:
    """The 3 best Shorts-library examples (hand-written ones only when the library is empty)."""
    ex = [e for e in p.few_shot if e.library_id] or list(p.few_shot)
    return "\n".join(ae.few_shot_text(e) for e in sorted(ex, key=lambda e: (not e.is_good, -(e.rating or 0)))[:3])


def _ask(client, tier: str, system: str, user: str, schema):
    getattr(client, "set_tier", lambda _t: None)(tier)
    return client.generate(system, user, schema)


def _lines(tr: Transcript, w0: int, w1: int, blocked: set[int] = frozenset()) -> str:
    return ae.transcript_block(tr.model_copy(update={"sentences": [s for s in tr.sentences if w0 <= s.w0 - 1 and s.w1 - 1 <= w1 and not blocked.issuperset(range(s.w0 - 1, s.w1))]}))


def sample_sentences(texts: list[str], budget: int = SAMPLE_CHARS) -> str:
    """As many whole sentences as fit in `budget` characters, evenly spread over the topic, always with its first and last one."""
    for n in range(len(texts), 1, -1):
        picked = ae.spread(texts, n)
        if sum(map(len, picked)) + 3 * (n - 1) <= budget:
            return " … ".join(picked)
    ends = texts if len(texts) < 2 else [texts[0], texts[-1]]              # sentences longer than the whole budget (a transcript without punctuation)
    return " … ".join(x[:budget // 2] for x in ends)


# ------------------------------------------------------------------------------------------------ 1. topic map
def _sec(tr: Transcript, a: int, b: int) -> float:
    return tr.words[b].end - tr.words[a].start


def normalize_topics(tr: Transcript, raw: list[TopicOut], shield: list[tuple[int, int]]) -> tuple[list[TopicBlock], bool, dict[str, str]]:
    """Model topics -> contiguous sentence-aligned blocks that cover the episode; every protected sponsor read becomes a block of its own, so a
    one-minute ad never locks the topic around it. -> (blocks, was the model's map usable?, {block id: summary})."""
    S = tr.sentences
    idx = {s.id: j for j, s in enumerate(S)}
    first: dict[int, TopicOut] = {}
    for t in raw:
        if t.from_id in idx:
            first.setdefault(idx[t.from_id], t)
    ok = len(first) >= 2
    starts = sorted(first) if ok else [0]
    parts: list[tuple[int, int, TopicOut]] = []
    for n, j in enumerate(starts):
        a, b = 0 if n == 0 else j, (starts[n + 1] if n + 1 < len(starts) else len(S)) - 1
        t = first.get(j) or TopicOut(from_id=S[0].id)
        if parts and S[b].end - S[a].start < MIN_TOPIC_SEC and not t.is_sponsor and not parts[-1][2].is_sponsor:
            parts[-1] = (parts[-1][0], b, parts[-1][2])
            continue
        limit = SPLIT_TOPIC_SEC if ok else FALLBACK_TOPIC_SEC
        n_cut = max(1, -(-(S[b].end - S[a].start) // limit)) if not t.is_sponsor else 1
        size = (S[b].end - S[a].start) / n_cut
        while n_cut > 1:                                                  # an oversized block: even pieces at sentence starts
            c = next((k for k in range(a + 1, b + 1) if S[k].start - S[a].start >= size), None)
            if c is None:
                break
            parts.append((a, c - 1, t))
            a, n_cut = c, n_cut - 1
        parts.append((a, b, t))
    out: list[TopicBlock] = []
    summaries: dict[str, str] = {}

    def add(w0: int, w1: int, t: TopicOut, sponsor: bool) -> None:
        out.append(TopicBlock(id=f"B{len(out) + 1:02d}", start=tr.words[w0].start, end=tr.words[w1].end, topic=("חסות" if sponsor and not t.is_sponsor else " ".join(t.topic.split())[:80]),
                              value_score=t.value_score, is_sponsor=sponsor, cut_priority=1 if sponsor else max(1, min(10, round(10 - t.value_score))),
                              w_start=w0, w_end=w1))
        summaries[out[-1].id] = t.summary_he
    for a, b, t in parts:
        w, end = (0 if a == 0 else S[a].w0 - 1), (len(tr.words) - 1 if b == len(S) - 1 else S[b].w1 - 1)
        for x, y in [] if t.is_sponsor else sorted(shield):
            x, y = max(x, w), min(y, end)
            if x > y:
                continue
            if x > w:
                add(w, x - 1, t, False)
            if out and out[-1].is_sponsor and out[-1].w_end == x - 1:      # one read across a topic edge stays one block
                out[-1] = out[-1].model_copy(update={"w_end": y, "end": tr.words[y].end})
            else:
                add(x, y, t, True)
            w = y + 1
        if w <= end:
            add(w, end, t, t.is_sponsor)
    return out, ok, summaries


def topic_map(tr: Transcript, persona: Persona, client, cues: Cues) -> tuple[list[TopicBlock], list[tuple[int, int]], dict[str, str], list[str]]:
    """-> (blocks, sponsor shield, {block id: summary}, warnings). One `paid_economy` call over the whole transcript."""
    sil = sorted(cues.peaks.get("silences", []), key=lambda s: s["start"] - s["end"])[:40]
    quiet = ", ".join(f"{ae.mmss(s['start'])} ({s['end'] - s['start']:.1f}s)" for s in sorted(sil, key=lambda s: s["start"]))
    m = _ask(client, "paid_economy", MAP_SYSTEM + _with_guide("topic_map"), f"שתיקות ארוכות: {quiet or '(אין)'}\n\nתמלול:\n{ae.transcript_block(tr)}", TopicMap)
    ranges = ae.sentence_ranges(tr)
    shield = ae.sponsor_spans(tr, persona, m.sponsors, ranges)
    blocks, ok, summaries = normalize_topics(tr, m.topics, shield)
    shield = sorted({*shield, *((b.w_start, b.w_end) for b in blocks if b.is_sponsor)})
    return blocks, shield, summaries, [] if ok else ["W_TOPIC_MAP_FALLBACK"]


# ------------------------------------------------------------------------------------------------ 2. episode cutter
def _best_drop(order: list[TopicBlock], sec: dict[str, float], least: float, most: float) -> set[str]:
    """The cheapest set of blocks (cost = 11 - cut_priority) whose length lies in least..most; empty when there is none."""
    best: dict[int, tuple[int, float, tuple[str, ...]]] = {0: (0, 0.0, ())}         # total in 0.1 s steps -> (cost, exact seconds, ids)
    for b in order:
        for cost, s, ids in list(best.values()):
            n = (cost + 11 - b.cut_priority, s + sec[b.id], (*ids, b.id))
            if n[1] <= most and (round(n[1] * 10) not in best or n[0] < best[round(n[1] * 10)][0]):
                best[round(n[1] * 10)] = n
    fits = [v for v in best.values() if v[1] >= least and v[2]]
    return set(min(fits)[2]) if fits else set()


def macro_drop(blocks: list[TopicBlock], verdicts: list[CutVerdict], lo: float, target: float, hi: float, played: dict[str, float] | None = None) -> list[TopicBlock]:
    """Pure (seconds). Whole non-sponsor blocks go, highest `cut_priority` first, until the total is at most `hi`; a drop that would land under
    `lo` is skipped; when that gets stuck above `hi`, the cheapest combination that does fit is taken. `played` = seconds per block id after the
    automatic cleanup (default: the raw length). Then, in the same order, a block still goes when that brings the total closer to `target` (never
    under `lo`), except one the model marked `keep`: inside the range the target alone never removes it. An episode already at or under `hi` is left alone."""
    by = {v.id: v for v in verdicts}
    blocks = [b.model_copy(update={"cut_priority": by[b.id].cut_priority, "drop_reason": ""}) if b.id in by and not b.is_sponsor else b for b in blocks]
    sec = {b.id: (played or {}).get(b.id, b.end - b.start) for b in blocks}
    full = total = sum(sec.values())
    gone: set[str] = set()
    order = sorted((b for b in blocks if not b.is_sponsor), key=lambda b: (-b.cut_priority, b.value_score, b.start))
    for b in order:
        if total <= hi:
            break
        if total - sec[b.id] >= lo:
            gone.add(b.id)
            total -= sec[b.id]
    if total > hi and (combo := _best_drop(order, sec, full - hi, full - lo)):
        gone, total = combo, full - sum(sec[i] for i in combo)
    if gone and total <= hi:
        for b in order:
            left = total - sec[b.id]
            if b.id in by and by[b.id].action == "keep":
                continue
            if b.id not in gone and left >= lo and abs(left - target) < abs(total - target):
                gone.add(b.id)
                total = left
    return _dropped(blocks, gone, by, "הוסר כדי להגיע לאורך היעד")


def _dropped(blocks: list[TopicBlock], gone: set[str], by: dict[str, CutVerdict], why: str) -> list[TopicBlock]:
    return [b.model_copy(update={"dropped": True, "drop_reason": (by[b.id].drop_reason if b.id in by else "")[:200] or why})
            if b.id in gone else b for b in blocks]


def free_drop(blocks: list[TopicBlock], verdicts: list[CutVerdict], played: dict[str, float]) -> list[TopicBlock]:
    """`ai_decides`: only the topics the model itself marked go, most droppable first; never a sponsor, and at least half of the episode stays."""
    by = {v.id: v for v in verdicts}
    blocks = [b.model_copy(update={"cut_priority": by[b.id].cut_priority, "drop_reason": ""}) if b.id in by and not b.is_sponsor else b for b in blocks]
    full = total = sum(played.values())
    gone: set[str] = set()
    for b in sorted((b for b in blocks if not b.is_sponsor and b.id in by and by[b.id].action == "drop"), key=lambda b: (-b.cut_priority, b.value_score, b.start)):
        if total - played[b.id] >= full * (1 - MAX_AI_DROP_FRACTION):
            gone.add(b.id)
            total -= played[b.id]
    return _dropped(blocks, gone, by, "ה-AI בחר להסיר את הנושא")


def kept_sec(tr: Transcript, keeps: list[Keep]) -> float:
    t = sum(_sec(tr, k.w_start, k.w_end) for k in keeps)
    return t + sum(tr.words[b.w_start].start - tr.words[a.w_end].end for a, b in zip(keeps, keeps[1:]) if b.glue)


def split_keeps(dec: Decisions) -> Decisions:
    """Keeps never cross a topic edge, so a topic can be dropped or restored as a set of whole keeps. `glue` = nothing was removed at the split."""
    out: list[Keep] = []
    edges = [t.w_start for t in dec.topic_map]
    for k in dec.keeps:
        a = k.w_start
        for e in [*[e for e in edges if k.w_start < e <= k.w_end], k.w_end + 1]:
            out.append(k.model_copy(update={"id": f"K{len(out) + 1:02d}", "w_start": a, "w_end": e - 1, "glue": a != k.w_start}))
            a = e
    spons = [(b.w_start, b.w_end) for b in dec.sponsor_blocks]
    out = [k.model_copy(update={"tags": [t for t in k.tags if t != "sponsor"] + (["sponsor"] if any(x <= k.w_end and k.w_start <= y for x, y in spons) else [])}) for k in out]
    return dec.model_copy(update={"keeps": out})


def cut_episode(tr: Transcript, persona: Persona, client, blocks: list[TopicBlock], shield: list[tuple[int, int]], summaries: dict[str, str],
                energy=None, check=None, thought=None) -> tuple[Decisions, list[str]]:
    """Macro (whole topics: above `max_minutes` toward the target, or what the model marks in `ai_decides`), then one cleanup call per kept topic through the gates of `auto_edit.build`."""
    ep = persona.episode
    lo, target, hi = ep.min_minutes * 60, ep.target_minutes * 60, ep.max_minutes * 60
    free = ep.mode == "ai_decides"
    long_ep = not free and _sec(tr, 0, len(tr.words) - 1) > hi
    guide = "\n\n" + persona_slice(persona, "episode") + _with_guide("episode")
    sponsors: list[ae.SponsorOut] = []                                      # one entry per unbroken read
    prev = None
    for s in tr.sentences:
        inside = any(a <= s.w0 - 1 and s.w1 - 1 <= b for a, b in shield)
        if inside and prev:
            sponsors[-1] = sponsors[-1].model_copy(update={"to_id": s.id})
        elif inside:
            sponsors.append(ae.SponsorOut(from_id=s.id, to_id=s.id))
        prev = inside

    def make(p: Persona, blocks: list[TopicBlock], rem: list[ae.Removal]) -> tuple[Decisions, list[str], float]:
        chapters = [ae.ChapterOut(at_id=s.id, title_he=b.topic) for b in blocks if not b.dropped and b.topic and not b.is_sponsor for s in tr.sentences if s.w0 - 1 == b.w_start]
        d, w = ae.build(tr, p.model_copy(update={"sponsor_block_gap_sec": 0}), ae.AutoEditPlan(removals=rem, chapters=chapters, sponsors=sponsors), None, energy=energy,
                        drop_spans=[(b.w_start, b.w_end) for b in blocks if b.dropped])
        d = split_keeps(d.model_copy(update={"topic_map": blocks}))
        return d, w, kept_sec(tr, d.keeps)
    played: dict[str, float] = {}
    if long_ep or free:                                                    # budget with what will play: long silences go anyway
        base = make(persona, blocks, [])[0].keeps
        played = {b.id: kept_sec(tr, [k for k in base if b.w_start <= k.w_start <= b.w_end]) for b in blocks}
    if free or (long_ep and sum(played.values()) > hi):
        rows = []
        for b in blocks:
            texts = [s.text for s in tr.sentences if b.w_start <= s.w0 - 1 <= b.w_end]
            rows.append(f"{b.id} [{ae.mmss(b.start)}-{ae.mmss(b.end)}] {(b.end - b.start) / 60:.1f} דק׳ ערך={b.value_score:g}{' [חסות: לא להסיר]' if b.is_sponsor else ''} "
                        f"{b.topic}: {summaries.get(b.id, '')}\n  מדגם: {sample_sentences(texts)}")
        length = FREE_LENGTH if free else f" היעד: {ep.min_minutes:g}-{ep.max_minutes:g} דקות, רצוי {ep.target_minutes:g}. {ae.LENGTH_RULE}"
        v = _ask(client, "quality", CUT_SYSTEM + length + guide, "\n".join(rows), EpisodeCut)
        blocks = free_drop(blocks, v.blocks, played) if free else macro_drop(blocks, v.blocks, lo, target, hi, played)
    over = long_ep and sum(played[b.id] for b in blocks if not b.dropped) > hi
    kept = [b for b in blocks if not b.dropped]
    ranges = ae.sentence_ranges(tr)
    removals: list[ae.Removal] = []
    bad = 0
    opening = next((b.id for b in kept if not b.is_sponsor), None)
    for n, b in enumerate(kept, 1):
        if b.is_sponsor:
            continue
        if check:
            check()
        if thought:
            thought(f"מנקה נושא {n}/{len(kept)}: {b.topic}")
        for r in _ask(client, "quality", CLEAN_SYSTEM + (INTRO_ASK if b.id == opening else "") + (TANGENT_ASK if over else "") + guide, f"נושא: {b.topic}\n{_lines(tr, b.w_start, b.w_end)}", TopicCleanup).removals:
            x, y = ranges.get(r.from_id), ranges.get(r.to_id)
            if x and y and b.w_start <= x[0] <= y[1] <= b.w_end:
                removals.append(r)
            else:
                bad += 1
    p = persona.model_copy(update={"cleanup": persona.cleanup.model_copy(update={"remove_tangents": True})}) if over else persona
    dec, warns, total = make(p, blocks, removals)
    if long_ep:                                                            # cleanup took too much: small talk comes back first, the longest cut first
        talk = sorted((r for r in removals if ae.REASON_ALIAS.get(r.reason, r.reason) == "dry_small_talk"), key=lambda r: -_sec(tr, ranges[r.from_id][0], ranges[r.to_id][1]))
        while total < lo and talk:
            removals.remove(talk.pop(0))
            dec, warns, total = make(p, blocks, removals)
        for b in sorted((b for b in blocks if b.dropped), key=lambda b: (b.cut_priority, -b.value_score)):      # then the most wanted topic that still fits
            if total >= lo:
                break
            if total + played[b.id] <= hi:
                blocks = [x.model_copy(update={"dropped": False, "drop_reason": ""}) if x.id == b.id else x for x in blocks]
                dec, warns, total = make(p, blocks, removals)
        if total < lo:
            warns.append("W_EPISODE_UNDER_MIN")
        if total > hi:
            warns.append("W_EPISODE_OVER_TARGET")
    if bad:
        warns.append("W_LLM_UNKNOWN_ID")
    scored = [{"w_start": b.w_start, "w_end": b.w_end, "score": max(1, min(10, round(b.value_score))), "category": "sponsor" if b.is_sponsor else "story",
               "action": "remove_block" if b.dropped else "keep", "reason_he": b.drop_reason or b.topic} for b in blocks]
    return dec.model_copy(update={"blocks": scored}), warns


# ------------------------------------------------------------------------------------------------ 3. reels
def reel_bounds(persona: Persona) -> tuple[float, float]:
    """The run's own Short length (Setup over persona, see `auto_edit.effective`)."""
    return float(persona.shorts.min_duration_sec), float(persona.shorts.max_duration_sec)


def assemble_reel(tr: Transcript, plan: ReelPlan, block: TopicBlock, shield: list[tuple[int, int]], fillers: set[int],
                  persona: Persona, blocked: set[int] = frozenset()) -> tuple[dict | None, str]:
    """Pure: one model plan -> a Short dict with `segments` in playback order, or (None, reject reason). `blocked` = words the episode removed:
    they never play. The last piece is the punchline: it is placed last, its end is never trimmed and nothing is added after it."""
    S = tr.sentences
    idx = {s.id: j for j, s in enumerate(S)}
    silent = fillers | blocked
    free = {j for j, s in enumerate(S) if block.w_start <= s.w0 - 1 and s.w1 - 1 <= block.w_end and not any(a <= s.w1 - 1 and s.w0 - 1 <= b for a, b in shield)
            and not blocked.issuperset(range(s.w0 - 1, s.w1))}
    asked = [[idx[o.from_id], idx[o.to_id], o.role] for o in plan.segments if o.from_id in idx and o.to_id in idx and idx[o.from_id] <= idx[o.to_id]]
    h = next((i for i, s in enumerate(asked) if s[2] == "hook"), None)
    if h:
        asked.insert(0, asked.pop(h))
    if (p := next((i for i in range(len(asked) - 1, -1, -1) if asked[i][2] == "punchline"), None)) is not None:
        asked.append(asked.pop(p))
    if h is None and asked:
        asked[0][2] = "hook"
    first = asked[0][0] if asked else None                                 # the sentence the model's quote belongs to
    segs: list[list] = []                                                  # [first sentence, last sentence, role]
    for n in [len(asked) - 1, *range(len(asked) - 1)] if asked else []:    # the ending claims its sentences first, then the others in order
        a, b, role = asked[n]
        want = [j for j in range(a, b + 1) if j in free]
        if not want:                                                       # taken by an earlier piece / a sponsor / removed from the episode
            segs.append([])
            continue
        open_ = lambda j: j in free or blocked.issuperset(range(S[j].w0 - 1, S[j].w1))  # noqa: E731 - a removed sentence is skipped over, as in the episode
        if n == len(asked) - 1:                                            # the ending keeps its last run, every other piece its first one
            b = want[-1]
            a = next((j + 1 for j in range(b, a - 1, -1) if not open_(j)), a)
        else:
            a = want[0]
            b = next((j - 1 for j in range(a, b + 1) if not open_(j)), b)
        segs.append([a, b, role])
        free -= set(range(a, b + 1))
    segs = [s for s in [*segs[1:], *segs[:1]] if s]
    max_gap = persona.cleanup.max_silence_ms / 1000

    def pieces(s: list) -> list[tuple[int, int]]:
        return ae.to_keeps(tr, silent, max_gap, S[s[0]].w0 - 1, S[s[1]].w1 - 1)

    def dur(ss: list[list]) -> float:
        return sum(continuity.out_time(tr, y, persona) - continuity.in_time(tr, x, persona) for s in ss for x, y in pieces(s))

    def drop_middle() -> bool:
        mid = [i for i in range(1, len(segs) - 1)]
        if not mid:
            return False
        s = segs.pop(min(mid, key=lambda i: (segs[i][2] == "setup", dur([segs[i]]))))
        free.update(range(s[0], s[1] + 1))
        return True
    segs = [s for s in segs if pieces(s)]
    while len(segs) > REEL_SEGMENTS[1] and drop_middle():
        pass
    lo, hi = reel_bounds(persona)

    def shorter() -> bool:
        """One sentence less, without falling under the minimum: the longest middle piece's tail, then the hook's tail, then the START of the ending."""
        middle = sorted((i for i in range(1, len(segs) - 1) if segs[i][1] > segs[i][0]), key=lambda i: -dur([segs[i]]))
        if middle or len(segs) <= REEL_FULL:
            ends = [0] if len(segs) > 1 else []
            for i in [*middle, *ends, len(segs) - 1]:
                a, b, role = segs[i]
                if a == b:
                    continue
                at_start = i == len(segs) - 1
                trial = [*segs[:i], [a + 1, b, role] if at_start else [a, b - 1, role], *segs[i + 1:]]
                if dur(trial) >= lo and pieces(trial[i]):
                    free.add(a if at_start else b)
                    segs[:] = trial
                    return True
        mid = range(1, len(segs) - 1)
        return any(dur([*segs[:i], *segs[i + 1:]]) >= lo for i in mid) and drop_middle()
    while segs and dur(segs) > hi and shorter():
        pass
    while segs and dur(segs) < lo:                                         # too short: the shortest piece that can grow takes the next (else previous) sentence
        for i in sorted(range(len(segs)), key=lambda i: dur([segs[i]])):
            a, b, role = segs[i]
            ways = [(a - 1, [a - 1, b, role])] if i == len(segs) - 1 else [(b + 1, [a, b + 1, role]), (a - 1, [a - 1, b, role])]      # nothing plays after the punchline
            grown = next((g for j, g in ways if j in free and dur([*segs[:i], g, *segs[i + 1:]]) <= hi + REEL_TAIL_SEC), None)
            if grown:
                free -= set(range(grown[0], grown[1] + 1))
                segs[i] = grown
                break
        else:
            break
    segs = [s for s in segs if pieces(s)]
    if not REEL_SEGMENTS[0] <= len(segs) <= REEL_SEGMENTS[1]:
        return None, "reel_segments"
    if not lo <= dur(segs) <= hi + REEL_TAIL_SEC:
        return None, "too_short" if dur(segs) < lo else "cannot_fit_max_duration"
    if len(segs) > 1:
        segs[0][2] = "hook"                                                # the planned hook was taken by the ending / removed: what opens now is the hook
    out = []
    for s in segs:
        kp = pieces(s)
        out.append({"role": s[2], "keeps": [list(x) for x in kp], "w_start": kp[0][0], "w_end": kp[-1][1], "snap_in": None, "snap_out": None, "angle_tag": ""})
    quote = plan.hook_quote_he if segs[0][0] == first else S[segs[0][0]].text      # the opening moved: quote what really plays first
    short = {"virality": plan.virality, "title_he": " ".join(plan.title_he.split())[:80] or block.topic[:80], "archetype": plan.archetype, "hook_quote_he": quote,
             "fit": "in_range", "segments": out, "markers": [], "topic_id": block.id,
             "rationale": {"hook": plan.hook, "why_he": plan.why_he, "trimmed_fillers": sum(1 for s in out for i in range(s["w_start"], s["w_end"] + 1) if i in fillers),
                           "trimmed_pauses": sum(len(s["keeps"]) - 1 for s in out), "fit": "in_range", "flagged_below_floor": plan.virality < persona.shorts.quality_floor}}
    return _refresh(tr, short, persona), ""


def _seg_sec(tr: Transcript, s: dict, persona: Persona) -> float:
    from ..core import timebase as tb

    t = 0.0
    for n, (x, y) in enumerate(s["keeps"]):
        a, b = continuity.in_time(tr, x, persona), continuity.out_time(tr, y, persona)
        if n == 0 and s.get("snap_in"):
            a = float(tb.fraction_from_str(s["snap_in"]))
        if n == len(s["keeps"]) - 1 and s.get("snap_out"):
            b = float(tb.fraction_from_str(s["snap_out"]))
        t += b - a
    return t


def _refresh(tr: Transcript, short: dict, persona: Persona) -> dict:
    """Everything derived from the segments: seconds, overall bounds, flat playback ranges, played length."""
    from ..core import timebase as tb

    segs = [{**s, "start": (a := round(tr.words[s["w_start"]].start, 3)), "end": max(round(tr.words[s["w_end"]].end, 3), round(a + 0.001, 3))} for s in short["segments"]]
    play = tb.float_to_fraction(round(sum(_seg_sec(tr, s, persona) for s in segs), 3))
    return {**short, "segments": segs, "start": min(s["start"] for s in segs), "end": max(s["end"] for s in segs), "w_start": min(s["w_start"] for s in segs),
            "w_end": max(s["w_end"] for s in segs), "keeps": [k for s in segs for k in s["keeps"]], "play_sec": float(play), "duration_sec": f"{play.numerator}/{play.denominator}"}


def check_reel_seams(tr: Transcript, short: dict, block: TopicBlock, shield: list[tuple[int, int]], persona: Persona, cues: Cues, blocked: set[int] = frozenset()) -> dict:
    """Snap or mark every visible cut of a reel; a snap never breaks the overlap, sponsor, topic, length or removed-from-the-episode rules."""
    segs = [dict(s) for s in short["segments"]]
    lo, hi = reel_bounds(persona)
    markers: list[dict] = []

    def moved(i: int, out_w: int, in_w: int) -> list[dict] | None:
        ss = [dict(s) for s in segs]
        a, b = ss[i], ss[i + 1]
        if out_w != a["w_end"]:
            x = a["keeps"][-1][0]
            if out_w < x:
                return None
            a["keeps"], a["w_end"] = [*a["keeps"][:-1], [x, out_w]], out_w
        if in_w != b["w_start"]:
            y = b["keeps"][0][1]
            if in_w > y:
                return None
            b["keeps"], b["w_start"] = [[in_w, y], *b["keeps"][1:]], in_w
        if blocked and any(i in blocked for s in (a, b) for x, y in s["keeps"] for i in range(x, y + 1)):
            return None
        by = sorted((s["w_start"], s["w_end"]) for s in ss)
        if any(q[0] <= p[1] for p, q in zip(by, by[1:])) or by[0][0] < block.w_start or by[-1][1] > block.w_end:
            return None
        if any(x <= q and p <= y for p, q in by for x, y in shield):
            return None
        return ss if lo <= sum(_seg_sec(tr, s, persona) for s in ss) <= hi + REEL_TAIL_SEC else None
    for i in range(len(segs) - 1):
        a, b = segs[i], segs[i + 1]
        if not continuity.visible(tr, a["w_end"], b["w_start"], persona):  # the source simply runs on: no cut to see
            continue
        r = continuity.check_seam(tr, a["w_end"], b["w_start"], cues, persona, lambda o, n, i=i: moved(i, o, n) is not None)
        if r.status == "snapped":
            trial = moved(i, r.out_word, r.in_word)
            trial[i]["snap_out"], trial[i + 1]["snap_in"] = r.snap_out, r.snap_in
            if lo <= sum(_seg_sec(tr, s, persona) for s in trial) <= hi + REEL_TAIL_SEC:
                segs = trial
                continue
        if r.needs_check or r.status == "snapped":
            markers.append({"segment": i + 1, "category": "JUMP_CUT_CHECK", "note": continuity.NOTE_HE})
    for s in segs:
        s["angle_tag"] = continuity.angle_at(cues.angle_tags, (tr.words[s["w_start"]].start + tr.words[s["w_end"]].end) / 2)
    return _refresh(tr, {**short, "segments": segs, "markers": markers}, persona)


def make_reels(tr: Transcript, persona: Persona, client, blocks: list[TopicBlock], shield: list[tuple[int, int]], cues: Cues, check=None,
               thought=None, removed: set[int] = frozenset()) -> tuple[list[dict], list[dict], list[str]]:
    """`removed` = the words the final cut took out; unless `allow_from_dropped`, neither they nor a dropped topic ever reach a Short."""
    sp = persona.shorts
    blocked = frozenset() if sp.allow_from_dropped else removed
    if sp.max_count <= 0:
        return [], [], []
    protected = {i for a, b in shield for i in range(a, b + 1)}
    fillers = ae.cleanup_removals(tr, persona, protected) if sp.apply_cleanup else set()
    ex = reel_examples(persona)
    lo, hi = reel_bounds(persona)
    system = REEL_SYSTEM.replace("{pieces}", f"{REEL_SEGMENTS[0]} עד {REEL_SEGMENTS[1]}").replace("{seconds}", f"{lo:g}-{hi:g}") + "\n\n" + persona_slice(persona, "reel") + _with_guide("reel") + (f"\n\nדוגמאות מהספרייה:\n{ex}" if ex else "")
    cands = sorted((b for b in blocks if not b.is_sponsor and (sp.allow_from_dropped or not b.dropped) and b.end - b.start >= 2 * lo), key=lambda b: (-b.value_score, b.start))[: sp.max_count + 2]
    made: list[dict] = []
    rejected: list[dict] = []
    for b in cands:
        if len(made) >= sp.max_count:
            break
        if check:
            check()
        if thought:
            thought(f"מרכיב רילס מהנושא: {b.topic}")
        loud = ", ".join(ae.mmss(x["start"]) for x in cues.peaks.get("laughter", []) if b.start <= x["start"] <= b.end)[:400]
        plan = _ask(client, "quality", system, f"נושא: {b.topic}\nשיאי צחוק/עוצמה: {loud or '(אין)'}\n{_lines(tr, b.w_start, b.w_end, blocked)}", ReelPlan)
        reel, why = assemble_reel(tr, plan, b, shield, fillers, persona, blocked)
        if reel is None:
            rejected.append({"title_he": plan.title_he or b.topic, "virality": plan.virality, "reason": why})
        else:
            made.append(check_reel_seams(tr, reel, b, shield, persona, cues, blocked))
    made.sort(key=lambda s: -s["virality"])
    good = [s for n, s in enumerate(made) if s["virality"] >= sp.quality_floor or (sp.fill_policy == "fill_flagged" and n < sp.min_count)]
    rejected += [{"title_he": s["title_he"], "virality": s["virality"], "reason": "below_floor"} for s in made if s not in good]
    good.sort(key=lambda s: s["w_start"])
    return [{"id": f"Short_{n:02d}", **s} for n, s in enumerate(good, 1)], rejected[:6], ["W_SHORTS_UNDER_MIN"] if len(good) < sp.min_count else []


# ------------------------------------------------------------------------------------------------ 4. seams
def check_episode_seams(tr: Transcript, dec: Decisions, persona: Persona, cues: Cues, check=None) -> Decisions:
    """The same visual check on every join of the episode. A cut may move only inside its own topic and never into a sponsor or another keep."""
    keeps = list(dec.keeps)
    spons = [(b.w_start, b.w_end) for b in dec.sponsor_blocks]
    topic = lambda w: next((n for n, t in enumerate(dec.topic_map) if t.w_start <= w <= t.w_end), -1)  # noqa: E731
    in_ad = lambda w: any(a <= w <= b for a, b in spons)  # noqa: E731
    markers = list(dec.markers)
    for i in range(len(keeps) - 1):
        a, b = keeps[i], keeps[i + 1]
        if b.glue or not continuity.visible(tr, a.w_end, b.w_start, persona):
            continue
        if check:
            check()

        def allowed(o: int, n: int) -> bool:
            return (a.w_start <= o < n <= b.w_end and (o == a.w_end or (topic(o) == topic(a.w_end) and not in_ad(o) and not in_ad(a.w_end)))
                    and (n == b.w_start or (topic(n) == topic(b.w_start) and not in_ad(n) and not in_ad(b.w_start))))
        r = continuity.check_seam(tr, a.w_end, b.w_start, cues, persona, allowed)
        if r.status == "snapped":
            keeps[i] = a.model_copy(update={"w_end": r.out_word, "snap_out": r.snap_out})
            keeps[i + 1] = b.model_copy(update={"w_start": r.in_word, "snap_in": r.snap_in})
        elif r.needs_check:
            markers.append(MarkerDecision(category="JUMP_CUT_CHECK", at_word=b.w_start, note=continuity.NOTE_HE))
    return dec.model_copy(update={"keeps": keeps, "markers": markers})


def narrative_check(tr: Transcript, dec: Decisions, client) -> tuple[list[dict], list[str]]:
    """One short `paid_economy` call over the text around the stitched cuts. It only flags; nothing is changed."""
    text = lambda a, b: " ".join(w.text for w in tr.words[max(0, a): b + 1])  # noqa: E731
    seams: dict[str, tuple[int, int, str]] = {}
    for s in dec.shorts:
        for n, (a, b) in enumerate(zip(s.get("segments") or [], (s.get("segments") or [])[1:]), 1):
            if b["w_start"] != a["w_end"] + 1:
                seams[f"{s['id']}#{n}"] = (a["w_end"], b["w_start"], s["id"])
    for a, b in zip(dec.keeps, dec.keeps[1:]):
        if b.w_start != a.w_end + 1:
            seams[a.id] = (a.w_end, b.w_start, "episode")
    if not seams:
        return [], []
    lines = [f"{k}: לפני: {text(o - 24, o)} || אחרי: {text(i, i + 24)}" for k, (o, i, _) in ae.spread(list(seams.items()), MAX_SEAM_LINES)]
    try:
        rep = _ask(client, "paid_economy", SEAM_SYSTEM, "\n".join(lines), SeamReport)
    except EngineError as e:
        if e.code == "E_CANCELLED":
            raise
        return [], ["W_SEAM_CHECK_SKIPPED"]
    return [{"where": seams[f.seam_id][2], "at_sec": round(tr.words[seams[f.seam_id][1]].start, 3), "note_he": f.note_he[:200]} for f in rep.flags if f.seam_id in seams], []


def run(tr: Transcript, persona: Persona, client, *, cues: Cues | None = None, progress=None, check=None, thought=None, energy=None) -> tuple[Decisions, list[str]]:
    cues = cues or Cues()
    step = progress or (lambda f: None)
    if check:
        check()
    if thought:
        thought("ממפה את נושאי הפרק...")
    blocks, shield, summaries, warns = topic_map(tr, persona, client, cues)
    step(0.15)
    if check:
        check()
    dec, w = cut_episode(tr, persona, client, blocks, shield, summaries, energy, check, thought)
    warns += w
    step(0.5)
    before, hi = dec, float("inf") if persona.episode.mode == "ai_decides" else persona.episode.max_minutes * 60      # no length limit, no length warnings
    dec, w = ae.coherence_pass(tr, dec, persona, client, check)
    if kept_sec(tr, dec.keeps) > hi >= kept_sec(tr, before.keeps):         # its restored joins may not undo the length limit
        dec = dec.model_copy(update={"keeps": before.keeps, "reordered_blocks": [], "suggested_order": [],
                                     "teaser_options": [t for t in dec.teaser_options if any(k.w_start <= t["w_start"] and t["w_end"] <= k.w_end for k in before.keeps)]})
    warns += w
    dec = check_episode_seams(tr, dec, persona, cues, check)
    if _sec(tr, 0, len(tr.words) - 1) > hi:                                # the length warnings describe the final cut
        total = kept_sec(tr, dec.keeps)
        warns = [x for x in warns if x not in ("W_EPISODE_UNDER_MIN", "W_EPISODE_OVER_TARGET")]
        warns += ["W_EPISODE_UNDER_MIN"] if total < persona.episode.min_minutes * 60 else ["W_EPISODE_OVER_TARGET"] if total > hi else []
    step(0.6)
    shorts, rejected, w = make_reels(tr, persona, client, dec.topic_map, shield, cues, check, thought,
                                    {i for g in gaps_of(dec, len(tr.words)) for i in range(g["w_start"], g["w_end"] + 1)})
    warns += w
    dec = dec.model_copy(update={"shorts": shorts, "rejected_shorts": rejected})
    step(0.9)
    if check:
        check()
    notes, w = narrative_check(tr, dec, client)
    step(1.0)
    return dec.model_copy(update={"seam_notes": notes}), list(dict.fromkeys(warns + w))
