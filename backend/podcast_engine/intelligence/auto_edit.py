"""AI Auto-Edit (call A) + Shorts Hunter (call B) -> `Decisions` (ARCHITECTURE §9 M5).

The LLM sees only sentence ids + text and answers in sentence ids. Everything that touches the timeline is deterministic:
  * removals are clipped by the Sponsor Shield (persona terms + LLM-flagged sponsor spans are never cut),
  * deterministic cleanup (fillers, silences longer than `cleanup.max_silence_ms`) runs with or without the LLM,
  * Shorts go through `guardrails.fit`.
With `allow_cloud: false` no client is ever built: the plan is the deterministic cleanup alone and Shorts are skipped.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from ..core.errors import EngineError
from ..workspace import projects

from ..models.base import Model
from ..models.persona import Persona
from ..models.timeline import Decisions, Keep, Provenance, SponsorBlock
from ..models.transcript import Transcript
from ..pipeline.rough_cut.hebrew_norm import collapse
from . import budget as budget_mod, guardrails, windows
from .llm_client import LlmClient


# ------------------------------------------------------------------------------------------------ LLM contracts
class Removal(Model):
    from_id: str
    to_id: str
    reason: str                                 # one of ALLOWED_REASONS (or borderline_small_talk); anything else is rejected in Python


class ChapterOut(Model):
    at_id: str
    title_he: str = Field(max_length=120)


class SponsorOut(Model):
    from_id: str
    to_id: str
    name: str = ""


class ScoredBlock(Model):
    """A contiguous narrative block (30 s - 4 min) the model scored: 8-10 keep intact, 5-7 trim only the rambling edges, 1-4 remove whole."""
    from_id: str
    to_id: str
    score: int = Field(5, ge=1, le=10)                # a missing score is 'middle', never a failed window
    category: Literal["hook", "story", "banter", "tangent", "housekeeping", "sponsor"] = "story"
    action: Literal["keep", "trim_edges", "remove_block"] = "keep"
    reason_he: str = ""


class AutoEditPlan(Model):
    blocks: list[ScoredBlock] = []
    removals: list[Removal] = []
    chapters: list[ChapterOut] = []
    sponsors: list[SponsorOut] = []


class ShortOut(Model):
    from_id: str
    to_id: str
    virality: int = Field(ge=0, le=100)
    title_he: str
    hook: str = ""
    why_he: str = ""                  # one Hebrew line: why this moment (payoff, persona fit)
    archetype: Literal["story", "hot_take", "dilemma", "banter"] = "story"
    hook_quote_he: str = ""           # the exact opening line of the clip


class ShortsPlan(Model):
    shorts: list[ShortOut] = []


# ------------------------------------------------------------------------------------------------ prompts
def transcript_block(tr: Transcript) -> str:
    """`U0001 [00:00:12] text` — the only transcript form the model sees (ids make its answers verifiable)."""
    def ts(t: float) -> str:
        s = int(t)
        return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"
    return "\n".join(f"{s.id} [{ts(s.start)}] {s.text}" for s in tr.sentences)


HUMOR = {"low": "נמוכה — לקצץ בדיחות צדדיות", "medium": "בינונית", "high": "גבוהה — לשמור שיחה קלילה והומור"}
TANGENT = {"strict": "קפדנית — לחתוך כל סטייה", "balanced": "מאוזנת", "loose": "רפויה — לשמור סטיות מעניינות"}


LENGTH_RULE = "היעד הזה גובר על כל אורך אחר שמופיע בהנחיות."      # the run's own numbers win over a length written in the free-text editor prompt


PRIORITY_RULE = ("<priority_rule>הנחיות העורך (editor_prompt), הפרופיל והקווים האדומים גוברים תמיד על הקשר הערוץ שלהלן. "
                 "הקשר הערוץ הוא השראה סגנונית בלבד: כשיש סתירה, העורך קובע ולא הקשר הערוץ.</priority_rule>")


def few_shot_text(ex) -> str:
    stars = f" (דירוג העורכת: {ex.rating} מתוך 5)" if ex.rating else ""
    head = f"דוגמה {'טובה' if ex.is_good else 'רעה'}{stars} לקליפ: " + (f'כותרת="{ex.title}" ' if ex.title else "") + f'הוק="{ex.hook}"'
    if ex.duration_sec:
        head += f" ({ex.duration_sec} שנ׳)"
    if ex.transcript_excerpt:
        head += f"\n  קטע: {ex.transcript_excerpt}"
    return f"{head}\n  {'למה עבד' if ex.is_good else 'למה נכשל'}: {ex.why_it_worked if ex.is_good else ex.why_it_failed}"


def persona_block(p: Persona, tr: Transcript | None = None, selected: list[str] | None = None, *, channel: bool = True) -> str:
    if p.editor_prompt.strip():
        # The editor's own prompt replaces the legacy taste fields (they would only contradict it); hand-written lists still apply.
        L = [p.editor_prompt.strip()] + ([f"תוכנית: {p.show.name.strip()}"] if p.show.name.strip() else [])
        if p.red_lines:
            L.append("קווים אדומים נוספים (לעולם לא לכלול):\n" + "\n".join(f"- {r}" for r in p.red_lines))
        if p.shorts.hook_rules:
            L.append("כללי הוק נוספים לקליפים:\n" + "\n".join(f"- {r}" for r in p.shorts.hook_rules))
    else:
        L = [f"תוכנית: {p.show.name}", f"קהל יעד: {p.audience or '-'}", f"קצב: {p.pacing}"]
        if p.red_lines:
            L.append("קווים אדומים (לעולם לא לכלול):\n" + "\n".join(f"- {r}" for r in p.red_lines))
        if p.shorts.hook_rules:
            L.append("כללי הוק לקליפים:\n" + "\n".join(f"- {r}" for r in p.shorts.hook_rules))
        ep = p.editor_profile
        prof = [x for x in (f"קצב: {ep.pacing}" if ep.pacing else "", f"סבלנות להומור ובדיחות: {HUMOR[ep.humor_tolerance]}",
                            f"קפדנות בחיתוך סטיות מהנושא: {TANGENT[ep.tangent_strictness]}",
                            f"סגנון הוק: {ep.hook_style}" if ep.hook_style else "") if x]
        L.append("פרופיל העורך:\n" + "\n".join(f"- {x}" for x in prof + [f"מוסכמת תוכנית: {c}" for c in ep.conventions]))
    for ex in p.few_shot:
        L.append(few_shot_text(ex))
    if not channel:
        return "\n".join(L)
    from .channel_style import channel_context

    if ctx := channel_context(" ".join(s.text for s in tr.sentences) if tr else "", selected, {e.library_id for e in p.few_shot if e.library_id}):
        L.append(PRIORITY_RULE + "\n<channel_context>\n" + ctx + "\n</channel_context>")
    return "\n".join(L)


AUTO_SYSTEM = ("אתה עורך וידאו מנוסה לפודקאסט בעברית. קבל תמלול מחולק למשפטים עם מזהים (U0001...). החזר JSON בלבד: "
               "removals = טווחי משפטים להסרה (שתיקה מתה, טייק חוזר, סטייה מהנושא, מילות מילוי), chapters = פרקים (מזהה משפט + כותרת קצרה), "
               "sponsors = טווחי משפטים של חסות/פרסומת. אל תמציא מזהים. אל תסיר תוכן ענייני.")
SHORTS_SYSTEM = ("אתה מפיק קליפים קצרים (Shorts) מפודקאסט בעברית. בחר קטעים שלמים (מזהי משפט) עם הוק חזק בפתיחה וסגירה טבעית. "
                 "החזר JSON בלבד: shorts = [{from_id,to_id,virality(0-100),title_he,hook,why_he (שורה אחת בעברית: למה הרגע הזה)}].")


# ------------------------------------------------------------------------------------------------ deterministic parts
def sentence_ranges(tr: Transcript) -> dict[str, tuple[int, int]]:
    """sentence id -> 0-based inclusive word range."""
    n = len(tr.words)
    return {s.id: (max(0, s.w0 - 1), min(n - 1, s.w1 - 1)) for s in tr.sentences}


def sponsor_spans(tr: Transcript, persona: Persona, llm: list[SponsorOut], ranges: dict[str, tuple[int, int]]) -> list[tuple[int, int]]:
    """Persona sponsor terms matched on normalised sentence text + sentences the LLM flagged, merged within the gap."""
    terms = [collapse(t) for s in persona.sponsors for t in s.terms if t.strip()]
    spans: list[tuple[int, int]] = []
    for s in tr.sentences:
        norm = collapse(s.text)
        if any(t and t in norm for t in terms):
            spans.append(ranges[s.id])
    for o in llm:
        a, b = ranges.get(o.from_id), ranges.get(o.to_id)
        if a and b and a[0] <= b[1]:
            spans.append((a[0], b[1]))
    spans.sort()
    gap = persona.sponsor_block_gap_sec
    merged: list[list[int]] = []
    for a, b in spans:
        if merged and tr.words[a].start - tr.words[merged[-1][1]].end <= gap:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


MAX_LLM_REMOVED_FRACTION = 0.5


CAP_ORDER = ("sponsor_mistake", "major_stutter_retake", "long_dead_air", "dry_small_talk")      # what goes first when not everything may go


def removed_words(tr: Transcript, plan: AutoEditPlan, ranges: dict[str, tuple[int, int]], shield: list[tuple[int, int]],
                  unknown: list[str], dropped: set[int] = frozenset()) -> tuple[set[int], list[Removal]]:
    """-> (words that go, the removals that were accepted, in the plan's order). A hallucinated / injected plan must not gut the episode: removals are
    accepted by `CAP_ORDER`, the longer first, while they take at most half of what plays (`dropped` = whole topics already out); the rest are skipped."""
    def sec(words) -> float:
        return sum(max(0.0, tr.words[i].end - tr.words[i].start) for i in words)
    safe = {i for x, y in shield for i in range(x, y + 1)}      # Sponsor Shield: LLM removals never touch a protected block
    asked: list[tuple[int, Removal, set[int]]] = []
    for n, r in enumerate(plan.removals):
        a, b = ranges.get(r.from_id), ranges.get(r.to_id)
        if a is None or b is None or a[0] > b[1]:
            unknown.append(f"{r.from_id}-{r.to_id}")
            continue
        asked.append((n, r, set(range(a[0], b[1] + 1)) - safe))
    limit = MAX_LLM_REMOVED_FRACTION * sec(i for i in range(len(tr.words)) if i not in dropped)
    rank = {r: n for n, r in enumerate(CAP_ORDER)}
    gone: set[int] = set()
    used, accepted = 0.0, []
    for n, r, words in sorted(asked, key=lambda x: (rank.get(x[1].reason, len(rank)), -sec(x[2]), x[0])):
        extra = sec(words - gone - dropped)
        if used + extra > limit + 1e-6:
            unknown.append("removal_cap_exceeded")
            continue
        used += extra
        gone |= words
        accepted.append((n, r))
    return gone, [r for _, r in sorted(accepted, key=lambda x: x[0])]


def cleanup_removals(tr: Transcript, persona: Persona, protected: set[int]) -> set[int]:
    """Fillers from the persona list; silences are handled by splitting keeps at long gaps (see `to_keeps`)."""
    if persona.cleanup.filler_policy == "keep":
        return set()
    fillers = {collapse(f) for f in persona.cleanup.filler_words if f.strip()}
    hits = {i for i, w in enumerate(tr.words) if i not in protected and collapse(w.text) in fillers}
    if persona.cleanup.filler_policy == "trim_all":
        return hits
    # trim_isolated: only a hesitation standing alone — a pause (>= target_pause_ms) on one side, or at a sentence edge.
    # A filler glued into fluent speech ("כאילו" used as a real word) stays.
    pause = persona.cleanup.target_pause_ms / 1000
    edges = {x for s in tr.sentences for x in (s.w0 - 1, s.w1 - 1)}
    out: set[int] = set()
    for i in hits:
        before = tr.words[i].start - tr.words[i - 1].end if i > 0 else pause
        after = tr.words[i + 1].start - tr.words[i].end if i + 1 < len(tr.words) else pause
        if (i - 1 not in hits and i + 1 not in hits) and (before >= pause or after >= pause or i in edges):
            out.add(i)
    return out


def to_keeps(tr: Transcript, gone: set[int], max_silence_sec: float, lo: int = 0, hi: int | None = None) -> list[tuple[int, int]]:
    """Word ranges that survive; a gap longer than `max_silence_sec` between two kept words starts a new keep."""
    keeps: list[tuple[int, int]] = []
    start = prev = None
    for i in range(lo, len(tr.words) if hi is None else hi + 1):
        if i in gone:
            continue
        if start is None:
            start = prev = i
        elif i == prev + 1 and tr.words[i].start - tr.words[prev].end <= max_silence_sec:
            prev = i
        else:
            keeps.append((start, prev))
            start = prev = i
    if start is not None:
        keeps.append((start, prev))
    return keeps


ALLOWED_REASONS = ("dry_small_talk", "long_dead_air", "major_stutter_retake", "sponsor_mistake")
REASON_ALIAS = {"dead_silence": "long_dead_air", "retake": "major_stutter_retake", "tangent": "dry_small_talk", "off_topic": "dry_small_talk"}
MIN_BY_REASON = {"major_stutter_retake": 2.5, "sponsor_mistake": 2.5}      # a stutter shorter than this is a hesitation: never cut
LAUGH_DB = -45.0                                                            # a "dead air" span with any 50 ms window at or above this is studio sound, not silence
LAUGH_RE = re.compile(r"צחוק|צוחק|חח|laugh", re.I)                          # transcript cues: "צחוק", "צוחקת", "חחח", "[laughter]"
LAUGH_LABEL = "לבדיקה · צחוק / תגובה"
PAUSE_REVIEW_SEC = 2.0                                                      # pauses up to this stay as they are; 2.0-4.5 s become a review block
MIN_CUT_SECONDS = 8.0          # a removal shorter than this is a jump cut in the middle of a conversation: never made ...
DEAD_AIR_SEC = 4.5             # dead air is only cut above this; a shorter pause (>= 2.0 s) is split out as a review block


def wav_energy(path: Path) -> Callable[[float, float], float | None]:
    """`(t0, t1) -> loudest 50 ms RMS window in dBFS` of a 16-bit PCM WAV; None when the file cannot be read (then the guard stays silent)."""
    import wave

    import numpy as np

    def peak_db(t0: float, t1: float) -> float | None:
        try:
            with wave.open(str(path), "rb") as w:
                sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
                if sw != 2 or t1 <= t0:
                    return None
                w.setpos(max(0, int(t0 * sr)))
                raw = w.readframes(int((t1 - t0) * sr))
        except (OSError, EOFError, wave.Error):
            return None
        x = np.frombuffer(raw[: len(raw) // (2 * ch) * 2 * ch], dtype="<i2").astype(np.float32) / 32768.0
        if ch > 1:
            x = x.reshape(-1, ch).mean(axis=1)
        n = max(1, int(0.05 * sr))
        m = len(x) // n
        if m == 0:
            return None
        rms = np.sqrt((x[: m * n].reshape(m, n) ** 2).mean(axis=1))
        return float(20 * np.log10(max(float(rms.max()), 1e-9)))
    return peak_db


def audible(tr: Transcript, a: int, b: int, t0: float, t1: float, energy: Callable[[float, float], float | None] | None) -> bool:
    """Is the span words[a..b] / [t0, t1] really laughter or a reaction? A laughter cue within 3 words, or audio at or above LAUGH_DB."""
    if any(LAUGH_RE.search(tr.words[i].text) for i in range(max(0, a - 3), min(len(tr.words) - 1, b + 3) + 1)):
        return True
    db = energy(t0, t1) if energy is not None else None
    return db is not None and db >= LAUGH_DB


def _floor(reason: str | None) -> float:
    if reason == "long_dead_air":
        return DEAD_AIR_SEC
    return MIN_BY_REASON.get(reason, MIN_CUT_SECONDS) if reason else MIN_CUT_SECONDS      # dry_small_talk / unreasoned cleanup (fillers): the 8 s floor


def enforce_min_cut(tr: Transcript, gone: set[int], plan: AutoEditPlan, ranges: dict[str, tuple[int, int]]) -> set[int]:
    """Deterministic guard: a run of removed words is put back when it is shorter than its category's floor (small talk 8 s, dead air 4.5 s, stutter /
    sponsor mistake 2.5 s; cleanup with no category, e.g. a filler word, 8 s)."""
    reason: dict[int, str] = {}
    for r in plan.removals:
        a, b = ranges.get(r.from_id), ranges.get(r.to_id)
        if a and b:
            for i in range(a[0], b[1] + 1):
                reason.setdefault(i, REASON_ALIAS.get(r.reason, r.reason))
    out, run = set(gone), []
    for i in [*sorted(gone), None]:
        if run and (i is None or i != run[-1] + 1):
            dur = tr.words[run[-1]].end - tr.words[run[0]].start
            if dur < min(_floor(reason.get(x)) for x in run):
                out.difference_update(run)
            run = []
        if i is not None:
            run.append(i)
    return out


def carve(kept: list[tuple[int, int]], spans: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """Split the keeps so each review span becomes its own keep `(a, b, label)`; everything else keeps label ''. Touching spans with one label join."""
    out: list[tuple[int, int, str]] = [(a, b, "") for a, b in kept]
    for x, y, label in sorted(spans):
        res: list[tuple[int, int, str]] = []
        for a, b, l in out:
            lo, hi = max(a, x), min(b, y)
            if l or lo > hi:
                res.append((a, b, l))
                continue
            if lo > a:
                res.append((a, lo - 1, ""))
            res.append((lo, hi, label))
            if hi < b:
                res.append((hi + 1, b, ""))
        out = res
    joined: list[tuple[int, int, str]] = []
    for a, b, l in out:
        if joined and l and joined[-1][2] == l and joined[-1][1] + 1 == a:
            joined[-1] = (joined[-1][0], b, l)
        else:
            joined.append((a, b, l))
    return joined


def merge_contiguous(tr: Transcript, kept: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Keeps with no removed word between them (only a trimmed pause) are one block again while the pause is at most `PAUSE_REVIEW_SEC`."""
    out: list[tuple[int, int]] = []
    for a, b in kept:
        if out and a == out[-1][1] + 1 and tr.words[a].start - tr.words[out[-1][1]].end <= PAUSE_REVIEW_SEC:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def build(tr: Transcript, persona: Persona, plan: AutoEditPlan | None, shorts: ShortsPlan | None,
          extra_rejected: list[dict] | None = None, energy: Callable[[float, float], float | None] | None = None,
          drop_spans: list[tuple[int, int]] = ()) -> tuple[Decisions, list[str]]:
    """Pure: model answers (None = no LLM) -> Decisions with `mode="auto"`. `energy` = the audio-level probe of the laughter guard.
    `drop_spans` = whole topics the Episode Cutter removed (word ranges): not subject to the removal cap, still never a sponsor."""
    warns: list[str] = []
    ranges = sentence_ranges(tr)
    plan = plan or AutoEditPlan()
    unknown: list[str] = []
    clean_removals: list[Removal] = []
    review_spans: list[tuple[int, int, str]] = []
    for r in plan.removals:                                   # only the 4 categories may remove anything; borderline small talk is split out for review
        n = REASON_ALIAS.get(r.reason, r.reason)
        a, b = ranges.get(r.from_id), ranges.get(r.to_id)
        if n == "borderline_small_talk" and a and b and a[0] <= b[1]:
            review_spans.append((a[0], b[1], "לבדיקה · סמול טוק"))
        elif n == "long_dead_air" and a and b and a[0] <= b[1] and audible(tr, a[0], b[1], tr.words[a[0]].start, tr.words[b[1]].end, energy):
            review_spans.append((a[0], b[1], LAUGH_LABEL))      # laughter / a reaction after a punchline: never "dead air"
        elif n in ALLOWED_REASONS:
            clean_removals.append(r.model_copy(update={"reason": n}))
        else:
            unknown.append(f"reason:{r.reason}")
    plan = plan.model_copy(update={"removals": clean_removals})
    skip = {r for r, on in (("major_stutter_retake", persona.cleanup.remove_retakes), ("dry_small_talk", persona.cleanup.remove_tangents)) if not on}
    if skip:
        plan = plan.model_copy(update={"removals": [r for r in plan.removals if r.reason not in skip]})
    shield = sponsor_spans(tr, persona, plan.sponsors, ranges)
    protected = {i for a, b in shield for i in range(a, b + 1)}
    topic_gone = {i for a, b in drop_spans for i in range(a, b + 1)} - protected
    gone, accepted = removed_words(tr, plan, ranges, shield, unknown, topic_gone)
    plan = plan.model_copy(update={"removals": accepted})
    strong = [(ranges[b.from_id][0], ranges[b.to_id][1]) for b in plan.blocks if b.score >= 8 and b.action == "keep" and b.from_id in ranges and b.to_id in ranges]
    for x, y in strong:                                   # a block scored 8-10 stays 100% intact
        gone.difference_update(range(x, y + 1))
    fillers = cleanup_removals(tr, persona, protected | gone)
    gone |= fillers
    gone = enforce_min_cut(tr, gone, plan, ranges)          # the 8 s floor runs AFTER every cleanup: a 0.6 s "אה" must not slice the episode
    gone |= topic_gone
    if "removal_cap_exceeded" in unknown:
        warns.append("W_LLM_REMOVAL_CAP")
    if [u for u in unknown if u != "removal_cap_exceeded"]:
        warns.append("W_LLM_UNKNOWN_ID")
    kept = to_keeps(tr, gone, persona.cleanup.max_silence_ms / 1000)
    if MIN_CUT_SECONDS > 0:
        kept = merge_contiguous(tr, kept)
    spans = [(x, y, l) for x, y, l in review_spans if not any(x <= q and y >= p for p, q in shield)]
    laugh: set[int] = set()
    for (a, b), (c, d) in zip(kept, kept[1:]):
        if c == b + 1 and tr.words[c].start - tr.words[b].end > DEAD_AIR_SEC and audible(tr, b, c, tr.words[b].end, tr.words[c].start, energy):
            laugh.add(b)
    if laugh:                                                 # join across the loud pause and show it as a 2-word review block
        joined: list[tuple[int, int]] = []
        for a, b in kept:
            if joined and joined[-1][1] in laugh and a == joined[-1][1] + 1:
                spans.append((joined[-1][1], a, LAUGH_LABEL))
                joined[-1] = (joined[-1][0], b)
            else:
                joined.append((a, b))
        kept = joined
    if MIN_CUT_SECONDS > 0:                               # 2.0-4.5 s pauses are not cut: split out as a block the editor can drop with one click
        for (a, b), (c, d) in zip(kept, kept[1:]):
            if c == b + 1 and PAUSE_REVIEW_SEC < tr.words[c].start - tr.words[b].end <= DEAD_AIR_SEC and not any(p <= b and c <= q for p, q in shield):
                spans.append((b, c, "לבדיקה · שתיקה קצרה"))
    keeps = [Keep(id=f"K{i + 1:02d}", w_start=a, w_end=b, confidence="yellow" if label else ("green" if plan.removals or not shield else "yellow"),
                  provenance=[Provenance(source="auto")], tags=["sponsor"] if any(a <= y and b >= x for x, y in shield) else [],
                  needs_review=bool(label), review_label=label)
             for i, (a, b, label) in enumerate(carve(kept, spans))]
    chapters = []
    for c in plan.chapters:
        r = ranges.get(c.at_id)
        if r:
            chapters.append({"at_word": r[0], "title_he": " ".join(c.title_he.split())[:persona.chapters.max_title_chars]})
    chapters.sort(key=lambda c: c["at_word"])
    sp = persona.shorts
    out_shorts: list[dict] = []
    rejected_out: list[dict] = []
    if shorts and sp.max_count > 0:
        cands = []
        blocked = set() if sp.allow_from_dropped else gone       # a Short never plays what the episode removed
        lost: list[dict] = []
        for s in shorts.shorts:
            a, b = ranges.get(s.from_id), ranges.get(s.to_id)
            if a and b and a[0] <= b[1] and blocked:
                left = [i for i in range(a[0], b[1] + 1) if i not in blocked]
                if not left:
                    lost.append({"title_he": s.title_he, "virality": s.virality, "reason": "removed_from_episode"})
                    continue
                a, b = (left[0], left[0]), (left[-1], left[-1])
            if a and b and a[0] <= b[1] and (s.virality >= sp.quality_floor or sp.fill_policy == "fill_flagged"):
                cands.append(guardrails.Candidate(a[0], b[1], s.virality, s.title_he, meta={"hook": s.hook, "why_he": s.why_he, "archetype": s.archetype,
                                                                                   "hook_quote_he": s.hook_quote_he, "from": s.from_id}))
        short_gone = (fillers if sp.apply_cleanup else set()) | blocked
        max_gap = persona.cleanup.max_silence_ms / 1000
        res = guardrails.fit(tr, cands, min_count=sp.min_count, max_count=sp.max_count, min_sec=sp.min_duration_sec,
                             max_sec=sp.max_duration_sec, sponsor_blocks=shield, floor=sp.quality_floor,
                             clean=lambda a, b: to_keeps(tr, short_gone, max_gap, a, b))
        for s in res.shorts:
            d = s.as_dict()
            d["archetype"], d["hook_quote_he"] = s.meta.get("archetype", "story"), s.meta.get("hook_quote_he", "")
            hook, why = s.meta.get("hook", ""), s.meta.get("why_he", "")
            inside = [i for i in range(s.w_start, s.w_end + 1) if i not in blocked]
            d["w_start"], d["w_end"] = inside[0], inside[-1]
            opening = next((x for x in tr.sentences if x.w0 - 1 <= inside[0] <= x.w1 - 1), None)
            if opening is not None and opening.id != s.meta.get("from"):         # the opening moved: the old quote is no longer what the Short starts with
                d["hook_quote_he"] = opening.text
            sk = to_keeps(tr, short_gone, max_gap, d["w_start"], d["w_end"])
            d["keeps"] = [[x, y] for x, y in sk]                     # what the Short really plays (fillers/long pauses cut)
            d["rationale"] = {"hook": hook, "why_he": why,
                              "trimmed_fillers": sum(1 for i in range(d["w_start"], d["w_end"] + 1) if i in fillers) if sp.apply_cleanup else 0,
                              "trimmed_pauses": max(0, len(sk) - 1), "fit": s.fit,
                              "flagged_below_floor": s.virality < sp.quality_floor}
            out_shorts.append(d)
        rejected = sorted(res.dropped + lost, key=lambda r: -int(r.get("virality", 0)))[:3]
        rejected_out = [{"title_he": r.get("title_he", ""), "virality": r.get("virality", 0), "reason": r["reason"]} for r in rejected]
        rejected_out += list(extra_rejected or [])
        warns += res.warnings
    reasons: dict[str, int] = {}
    for r in plan.removals:
        reasons[r.reason] = reasons.get(r.reason, 0) + 1
    if fillers & gone:
        reasons["filler"] = len(fillers & gone)
    silence_cuts = sum(1 for (x, y), (x2, y2) in zip(kept, kept[1:]) if x2 == y + 1)
    if silence_cuts:
        reasons["long_pause"] = silence_cuts
    if topic_gone:
        reasons["topic_drop"] = len(drop_spans)
    dec = Decisions(mode="auto", semantics="keep-list", keeps=keeps, sponsor_blocks=[SponsorBlock(w_start=a, w_end=b) for a, b in shield],
                    chapters=chapters, shorts=out_shorts, cut_reasons=reasons, rejected_shorts=rejected_out,
                    removed_spans=[{"w_start": a, "w_end": b, "reason": "topic_drop"} for a, b in drop_spans] + [{"w_start": ranges[r.from_id][0], "w_end": ranges[r.to_id][1], "reason": r.reason} for r in plan.removals
                                   if r.from_id in ranges and r.to_id in ranges and any(i in gone for i in range(ranges[r.from_id][0], ranges[r.to_id][1] + 1))],
                    blocks=[{"w_start": ranges[b.from_id][0], "w_end": ranges[b.to_id][1], "score": b.score, "category": b.category, "action": b.action,
                             "reason_he": b.reason_he[:200]} for b in plan.blocks if b.from_id in ranges and b.to_id in ranges])
    return dec, warns


# ------------------------------------------------------------------------------------------------ map-reduce orchestration
class WindowPlan(Model):
    """Pass 1 answer for ONE window: decisions on sentence ids, local Short candidates, a 2-sentence summary."""
    removals: list[Removal] = []
    blocks: list[ScoredBlock] = []
    sponsors: list[SponsorOut] = []
    chapters: list[ChapterOut] = []          # only asked for when the episode is a single window
    shorts: list[ShortOut] = []
    summary: str = ""


class PoolPick(Model):
    cid: str
    start_id: str = ""                # tightened boundaries (inside the candidate's own range); empty = unchanged
    end_id: str = ""
    score: int = Field(ge=0, le=100)
    why_he: str = ""


class PoolReject(Model):
    cid: str
    reason_he: str = ""


class GlobalPlan(Model):
    """Pass 2 answer: global ranking over the deduplicated pool + episode-wide chapters."""
    selected: list[PoolPick] = []
    rejected: list[PoolReject] = []
    chapters: list[ChapterOut] = []


SHORT_EDGE_RULES = ("הידוק גבולות חובה: (1) פתיחה תוך חצי שנייה: זרוק מבוא שיחתי (למשל ״אז מה שקרה זה ש...״) כך שההתחלה נוחתת ישר על הטענה הפרובוקטיבית, "
                    "השאלה הישירה או שיא העימות; (2) עצמאי בלי הקשר: אל תתחיל במשפט שנשען על כינוי גוף לא מפורש (״ואז הוא אמר לה על זה״): דחה את ההתחלה; "
                    "(3) סיום שמעורר תגובות: הקליפ נגמר על הפאנץ', שיא הצחוק או הדעה המקוטבת. הפאנץ' והתגובה אליו תמיד בפנים, במשפט שלם; אל תחתוך לפניהם, ואל תוסיף אחריהם ריכוך או סיכום. "
                    "גוון את הארכיטיפים ואת מיקומם בפרק (לא כמה קליפים בטווח של 5 דקות).")


MAP_SYSTEM = ("אתה עורך וידאו מנוסה לפודקאסט בעברית. אתה מקבל חלון אחד מתוך פרק ארוך: משפטים עם מזהים (U0001...). "
              "החזר JSON בלבד: removals = שמור הכול כברירת מחדל (כימיה בין הדוברים, בדיחות, התגרות, תגובות שלא נראות בתמלול). הסרה אוטומטית רק עם reason אחד מארבעה: "
              "dry_small_talk (סמול טוק יבש: לוגיסטיקת אולפן, בדיקת טלפון, פטפוט חסר הומור; בלוק שלם של 8 שניות ומעלה), "
              "long_dead_air (שתיקה מתה אמיתית מעל 4.5 שניות בלבד; שתיקה של 4.5-7 שניות מיד אחרי בדיחה או פאנץ׳ היא צחוק באולפן: להשאיר, לא להסיר), major_stutter_retake (פתיחה כושלת/התחלה מחדש או גמגום ממושך של 2.5 שניות ומעלה, לעולם לא היסוס של מילה אחת), "
              "sponsor_mistake (טייק פגום של פרסומת או פטפוט הכנה לחסות; הקריאה הנקייה של החסות נשארת שלמה). "
              "רגע גבולי (פטפוט אישי לא חד-משמעי): reason=borderline_small_talk, הוא לא יוסר אלא יסומן לבדיקה. כל reason אחר נדחה. "
              "sponsors = טווחי משפטים של חסות/פרסומת, shorts = מועמדים לקליפים קצרים (מזהי משפט, virality 0-100, title_he, hook, why_he בשורה אחת, archetype: story|hot_take|dilemma|banter, "
              "hook_quote_he = משפט הפתיחה המדויק). קליפים רק מבלוקים בציון 7-10 (לעולם לא מסטייה/ניהול/חסות), עם " + SHORT_EDGE_RULES + " "
              "summary = שני משפטים בעברית שמסכמים את החלון. השתמש רק במזהים שמופיעים בחלון. אל תסיר תוכן ענייני. "
              "blocks = חלוקת החלון כולו לבלוקים נרטיביים רציפים (30 שניות עד 4 דקות): {from_id,to_id,score 1-10,category (hook|story|banter|tangent|housekeeping|sponsor),"
              "action (keep|trim_edges|remove_block),reason_he}. ציון 8-10 = להשאיר שלם לגמרי (כולל כ-2 שניות זנב תגובה אחרי פאנץ'/צחוק); "
              "5-7 = לקצץ רק פתיחה מגומגמת או סיכום חוזר; 1-4 = להסיר בלוק שלם של סטייה/ענייני ניהול חלשים (remove_block).")
REDUCE_SYSTEM = ("אתה מפיק ראשי של פודקאסט בעברית. שמור הכול כברירת מחדל (כימיה, בדיחות, התגרות); רק ארבע סיבות הסרה מותרות (dry_small_talk, long_dead_air, major_stutter_retake, sponsor_mistake). שתיקה של 4.5-7 שניות מיד אחרי בדיחה או פאנץ׳ היא צחוק באולפן: להשאיר, לא long_dead_air. אתה מקבל סיכומי חלונות של פרק שלם ומאגר מועמדי קליפים (C01...) לאחר הסרת כפילויות. "
                 "החזר JSON בלבד: selected = הקליפים הטובים ביותר לכל הפרק (cid, score 0-100, why_he בשורה אחת) כשהם מפוזרים לאורך הפרק ולא מקובצים; "
                 "לכל קליפ שבחרת אפשר להחזיר start_id/end_id מהודקים (בתוך טווח המועמד). " + SHORT_EDGE_RULES + " "
                 "rejected = מועמדים חזקים שנדחו עם reason_he קצר; chapters = פרקי יוטיוב לכל הפרק (at_id ממזהי המשפטים בסיכומים, title_he קצר).")


class JoinVerdict(Model):
    after_keep: str
    verdict: Literal["ok", "restore"] = "ok"
    reason_he: str = ""


class BlockRole(Model):
    block_id: str
    role: Literal["cold_open", "body"] = "body"
    reason_he: str = ""


class TeaserOut(Model):
    start_s: float
    end_s: float
    angle_he: str = ""
    quote_he: str = ""
    reason_he: str = ""


class BoundaryPlan(Model):
    """The ONE compact coherence pass: a verdict per cut join, plus an optional proposal to reorder blocks and 2-3 cold-open teasers."""
    joins: list[JoinVerdict] = []
    reordered_blocks: list[BlockRole] = []
    teaser_options: list[TeaserOut] = []


BOUNDARY_SYSTEM = ("אתה עורך וידאו מנוסה. לכל חיבור בין שני קטעים שנשארו (אחרי חיתוך) קיבלת שני משפטים לפני החיתוך ושני משפטים אחריו. "
                   "החזר JSON בלבד: joins = לכל חיבור {after_keep, verdict: ok או restore, reason_he}. restore רק כשהחיתוך שובר רצף: כינוי גוף יתום, "
                   "חצי משפט, או תשובה בלי שאלה. אחרת ok. "
                   "teaser_options = חובה 2-3 מועמדי פתיח (cold open) שונים ולא חופפים בכל פרק מעל 3 דקות, כל אחד 12-22 שניות (start_s,end_s בשניות המקור, בגבולות משפט), רק מרגעים בציון 8-10: "
                   "(1) טענה פרובוקטיבית או וידוי, (2) שיא קומי או חילוקי דעות (אם יש יותר מדובר אחד), (3) שאלה פתוחה: חתוך רגע לפני התשובה/הפאנץ'. "
                   "לכל אחד angle_he קצר, quote_he ציטוט קצר מהקטע, reason_he. "
                   "reordered_blocks: כשיש 3 בלוקים או יותר חובה לבנות קשת שימור צופים חזקה יותר מהסדר הכרונולוגי ולא להחזיר אותו כמו שהוא: "
                   "[{block_id, role: body, reason_he}] של 1-2 בלוקי שיא (8-10) מסוף הפרק שכדאי להקדים, ובלוקים של אותו נושא שפוזרו ושכדאי לקבץ יחד, "
                   "לפי הסדר שאתה מציע. בלוק נשאר שלם (לא לפצל באמצע משפט). אסור לגעת בבלוקי חסות.")
MAX_JOINS, MAX_BLOCKS, MAX_RESTORES, MAX_STRONG = 200, 300, 30, 20      # sized for a 3 h episode; anything above is thinned evenly, never cut off at the end


def spread(items: list, most: int) -> list:
    """At most `most` items, evenly over the whole list (first and last included), in order."""
    if len(items) <= most:
        return items
    return [items[round(i * (len(items) - 1) / (most - 1))] for i in range(most)]
COLD_OPEN_SEC = (10.0, 30.0)


def _teasers(tr: Transcript, dec: Decisions, keeps: list[Keep], raw: list[TeaserOut]) -> list[dict]:
    """Validate the model's cold-open candidates: snapped to whole sentences, 10-25 s, inside ONE kept non-sponsor block (and, when blocks are scored,
    in a block of 8+), no two overlapping. At most 3."""
    S, out = tr.sentences, []
    for t in raw:
        a = next((j for j, s in enumerate(S) if s.end > t.start_s), None)
        b = next((j for j in range(len(S) - 1, -1, -1) if S[j].start < t.end_s), None)
        if a is None or b is None or b < a:
            continue
        ws, we = S[a].w0 - 1, S[b].w1 - 1
        if not 10.0 <= tr.words[we].end - tr.words[ws].start <= 25.0:
            continue
        if not any(k.w_start <= ws and we <= k.w_end and "sponsor" not in k.tags for k in keeps):
            continue
        if dec.blocks and not any(x["w_start"] <= ws <= x["w_end"] and x["score"] >= 8 for x in dec.blocks):
            continue
        if any(o["w_start"] <= we and ws <= o["w_end"] for o in out):
            continue
        out.append({"id": f"T{len(out) + 1}", "start_s": round(tr.words[ws].start, 2), "end_s": round(tr.words[we].end, 2), "w_start": ws, "w_end": we,
                    "angle_he": t.angle_he[:80], "quote_he": t.quote_he[:160], "reason_he": t.reason_he[:200]})
        if len(out) == 3:
            break
    return out


LONG_EPISODE_SEC = 180.0         # from 3 minutes on a cold open is expected: the model's picks are topped up to 2 deterministically


def _auto_teasers(tr: Transcript, dec: Decisions, keeps: list[Keep], have: list[dict], want: int = 2) -> list[dict]:
    """Top up to `want` teasers from the strongest kept blocks: whole sentences, 12-22 s, never over a sponsor or an existing teaser."""
    S, out = tr.sentences, list(have)

    def score(k: Keep) -> int:
        return next((x["score"] for x in dec.blocks if x["w_start"] <= k.w_start <= x["w_end"]), 0)
    for k in sorted((k for k in keeps if "sponsor" not in k.tags), key=lambda k: (-score(k), k.w_start)):
        if len(out) >= want:
            break
        inside = [s for s in S if s.w0 - 1 >= k.w_start and s.w1 - 1 <= k.w_end]
        for i in range(len(inside)):
            j = next((j for j in range(i, len(inside)) if inside[j].end - inside[i].start >= 12.0), None)
            if j is None:
                break
            ws, we = inside[i].w0 - 1, inside[j].w1 - 1
            if tr.words[we].end - tr.words[ws].start <= 22.0 and not any(o["w_start"] <= we and ws <= o["w_end"] for o in out):
                out.append({"id": "", "start_s": round(tr.words[ws].start, 2), "end_s": round(tr.words[we].end, 2), "w_start": ws, "w_end": we,
                            "angle_he": "קטע חזק מהפרק", "quote_he": inside[i].text[:120], "reason_he": "נבחר אוטומטית מבלוק חזק"})
                break
    for n, t in enumerate(out, 1):
        t["id"] = f"T{n}"
    return out


def coherence_pass(tr: Transcript, dec: Decisions, persona: Persona, client: LlmClient, check=None) -> tuple[Decisions, list[str]]:
    """After the reduce stage: ONE call that sees only 2 sentences either side of each cut join. Cuts that break the flow are undone (the two keeps are
    re-joined), and an optional block order is proposed (`suggested_order`; never applied unless the human picks it on the Review screen)."""
    import bisect

    keeps = list(dec.keeps)
    long_ep = bool(tr.words) and tr.words[-1].end >= LONG_EPISODE_SEC
    if len(keeps) < 2 and not long_ep:
        return dec, []
    S = tr.sentences
    ends, starts = [s.w1 - 1 for s in S], [s.w0 - 1 for s in S]
    sponsor = [(b.w_start, b.w_end) for b in dec.sponsor_blocks]
    joins: list[str] = []
    edges = [t.w_start for t in dec.topic_map]
    locked = {a.id for a, b in zip(keeps, keeps[1:]) if any(a.w_end < e <= b.w_start for e in edges)}      # never re-join across a topic edge / a dropped topic
    for a, b in zip(keeps, keeps[1:]):
        if a.id in locked:
            continue
        if b.w_start <= a.w_end + 1 or any(x <= b.w_start - 1 and y >= a.w_end + 1 for x, y in sponsor):     # nothing removed / a sponsor sits in the gap
            continue
        i = min(bisect.bisect_left(ends, a.w_end), len(S) - 1)
        j = max(0, bisect.bisect_right(starts, b.w_start) - 1)
        joins.append(f"{a.id}: לפני החיתוך: {' '.join(s.text for s in S[max(0, i - 1):i + 1])} || אחרי החיתוך: {' '.join(s.text for s in S[j:j + 2])}")
    joins = spread(joins, MAX_JOINS)
    blocks: list[str] = []
    if len(keeps) >= 3:
        for k in spread(keeps, MAX_BLOCKS):
            j = max(0, bisect.bisect_right(starts, k.w_start) - 1)
            dur = tr.words[k.w_end].end - tr.words[k.w_start].start
            sc = next((x for x in dec.blocks if x["w_start"] <= k.w_start <= x["w_end"]), None)
            star = f" ★{sc['score']}" if sc else ""
            blocks.append(f"{k.id} [{mmss(tr.words[k.w_start].start)}] {dur:.0f}s{star}{' [חסות]' if 'sponsor' in k.tags else ''}: {S[j].text[:70]}")
    strong = [f"[{mmss(tr.words[x['w_start']].start)}-{mmss(tr.words[x['w_end']].end)}] ★{x['score']} {x['category']}: {x.get('reason_he', '')[:60]}"
              for x in sorted(dec.blocks, key=lambda x: -x["score"]) if x["score"] >= 8][:MAX_STRONG]
    if not joins and not blocks and not long_ep:
        return dec, []
    if check:
        check()
    head = (persona.editor_prompt.strip()[:1200] + "\n\n") if persona.editor_prompt.strip() else ""
    try:
        getattr(client, "set_tier", lambda _t: None)("quality")      # coherence pass: explicit, never inherited
        plan = client.generate(BOUNDARY_SYSTEM + ("\n\nהנחיות העורך:\n" + head if head else ""),
                               "חיבורים:\n" + ("\n".join(joins) or "(אין)") + "\n\nבלוקים:\n" + ("\n".join(blocks) or "(אין)")
                               + ("\n\nרגעים חזקים (8-10):\n" + "\n".join(strong) if strong else ""), BoundaryPlan)
    except EngineError as e:
        if e.code == "E_CANCELLED":
            raise
        return dec, ["W_BOUNDARY_SKIPPED"]
    if not isinstance(plan, BoundaryPlan):
        return dec, []
    ok_ids = {k.id for k in keeps}
    restore = {v.after_keep for v in plan.joins if v.verdict == "restore" and v.after_keep in ok_ids and v.after_keep not in locked}
    restore = set(spread([k.id for k in keeps if k.id in restore], MAX_RESTORES))      # in episode order, not by id text ("K100" < "K11")
    out: list[Keep] = []
    i = 0
    while i < len(keeps):
        k, last = keeps[i], keeps[i].id
        while last in restore and i + 1 < len(keeps):
            n = keeps[i + 1]
            k = k.model_copy(update={"w_end": n.w_end, "tags": list(dict.fromkeys([*k.tags, *n.tags]))})
            last, i = n.id, i + 1
        out.append(k)
        i += 1
    byid = {k.id: k for k in out}

    def dur(kid: str) -> float:
        k = byid[kid]
        return tr.words[k.w_end].end - tr.words[k.w_start].start
    roles = [r for r in plan.reordered_blocks if r.block_id in byid and "sponsor" not in byid[r.block_id].tags]
    teasers = _teasers(tr, dec, out, plan.teaser_options)
    if long_ep and len(teasers) < 2:
        teasers = _auto_teasers(tr, dec, out, teasers)
    cold = teasers[0]["id"] if teasers else None                      # the default pick is option #1 (the UI can switch or drop it)
    body = [b for b in dict.fromkeys(r.block_id for r in roles if r.role == "body")]
    chron = [k.id for k in out]
    pulled = None
    if not body and len(chron) >= 3:
        def _sc(kid: str) -> int:
            return next((x["score"] for x in dec.blocks if x["w_start"] <= byid[kid].w_start <= x["w_end"]), 0)
        late = [kid for kid in chron[len(chron) // 2:] if "sponsor" not in byid[kid].tags]
        best = max(late, key=_sc, default=None)
        if best and _sc(best) >= 8 and best != chron[0] and chron.index(best) > 1:
            pulled = best                                  # a late 8-10 climax moves up right behind the opening block
    moving = set(body) | ({cold} if cold else set())
    order: list[str] = [cold] if cold else []
    placed = False
    for kid in chron:
        if kid in moving:
            if body and not placed and kid in body:
                order += body
                placed = True
            continue
        order.append(kid)
    if pulled:
        order = ([cold] if cold else []) + [chron[0], pulled] + [k for k in chron[1:] if k != pulled]
        body = [pulled]
    keep_roles = [{"block_id": r.block_id, "role": "body", "reason_he": r.reason_he[:200]} for r in roles if r.block_id in body]
    if pulled:
        keep_roles.append({"block_id": pulled, "role": "body", "reason_he": "קטע שיא מאוחר הוקדם לשימור צופים"})
    if cold:
        keep_roles.insert(0, {"block_id": cold, "role": "cold_open", "reason_he": teasers[0]["reason_he"]})
    body_ok = (len(body) >= 2 or bool(pulled)) and len(order) - (1 if cold else 0) == len(chron)
    return dec.model_copy(update={"keeps": out, "teaser_options": teasers, "reordered_blocks": keep_roles if (body_ok or cold) else [],
                                  "suggested_order": order if (body_ok or cold) and (order != chron) and len(order) - (1 if cold else 0) == len(chron) else []}), []


def _mmss(t: float) -> str:
    s = int(t)
    return f"{s // 60:02d}:{s % 60:02d}"


def window_block(tr: Transcript, w, n: int) -> str:
    head = f"חלון {w.index + 1}/{n} ({_mmss(w.t0)}–{_mmss(w.t1)})\n"
    return head + transcript_block(tr.model_copy(update={"sentences": tr.sentences[w.s0:w.s1 + 1]}))


def mmss(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


SHORT_SPREAD_SEC = 300.0         # no two Shorts from the same 5-minute window (unless the minimum count needs them)


def diversify(S, picked: list[dict], max_count: int, min_count: int) -> list[dict]:
    """Greedy by virality: a Short is skipped when another one already starts within 5 minutes of it, or when its archetype already fills its share
    (ceil(max/4)). Skipped ones come back, best first, only to reach `min_count`."""
    cap = max(1, -(-max_count // 4)) if len({c.get("archetype", "story") for c in picked}) > 1 else max_count     # untagged: nothing to diversify
    spread = SHORT_SPREAD_SEC if S and S[-1].end > 2 * SHORT_SPREAD_SEC else 0.0                                   # a short episode cannot be spread out
    out: list[dict] = []
    used: dict[str, int] = {}
    rest: list[dict] = []
    for c in sorted(picked, key=lambda c: -c["virality"]):
        arch = c.get("archetype", "story")
        near = any(abs(S[c["a"]].start - S[o["a"]].start) < spread for o in out)
        if len(out) < max_count and not near and used.get(arch, 0) < cap:
            out.append(c)
            used[arch] = used.get(arch, 0) + 1
        else:
            rest.append(c)
    out += rest[:max(0, min_count - len(out))]
    return sorted(out, key=lambda c: c["a"])


def map_reduce(tr: Transcript, persona: Persona, client: LlmClient, progress=None, check=None, thought=None, extra_ask: str = "",
               selected: list[str] | None = None) -> tuple[AutoEditPlan, ShortsPlan | None, list[dict], list[str]]:
    """-> (merged cut plan, selected Shorts, LLM-rejected candidates, warnings)."""
    S = tr.sentences
    idx = {s.id: j for j, s in enumerate(S)}
    wins = windows.make_windows(tr, persona.llm.window_minutes)
    single = len(wins) == 1
    want_shorts = persona.shorts.max_count > 0
    ask = f"\nבקש עד {max(3, persona.shorts.max_count) if single else 3} מועמדי קליפים." if want_shorts else "\nאל תחזיר קליפים (shorts ריק)."
    ask += "\nהחזר גם chapters." if single else "\nאל תחזיר chapters."
    total_sec = tr.words[-1].end if tr.words else 0.0
    ep = persona.episode
    if want_shorts:
        ask += f"\nאורך כל קליפ: {persona.shorts.min_duration_sec}-{persona.shorts.max_duration_sec} שניות."
    if ep.mode == "range" and total_sec > ep.max_minutes * 60:
        ask += (f"\nיעד אורך סופי: {ep.min_minutes:g}-{ep.max_minutes:g} דקות (קיצוץ של כ-{100 * (1 - ep.target_minutes * 60 / total_sec):.0f}%) "
                "באמצעות הסרת בלוקים שלמים וחלשים של dry_small_talk בלבד. " + LENGTH_RULE)
    elif total_sec < 1800:
        ask += "\nקליפ קצר: אל תכריח קיצוץ. הסר רק מקרים ברורים מארבע הסיבות, והשאר את השאר."
    ask += extra_ask
    plans: list[WindowPlan] = []
    pblock = persona_block(persona, tr, selected)                               # once: the contrastive pack is ranked against THIS transcript
    for w in wins:
        if check:
            check()
        if thought:
            thought(f"סורק חלון {w.index + 1}/{len(wins)} ({mmss(w.t0)}–{mmss(w.t1)})...")
        getattr(client, "set_tier", lambda _t: None)("quality")      # multi-window shorts scan: paid keys first (free fallback via W_BUDGET_FALLBACK_FREE when capped)
        plans.append(client.generate(MAP_SYSTEM + ask + "\n\n" + pblock, window_block(tr, w, len(wins)), WindowPlan))
        if thought:
            p = plans[-1]
            thought(f"חלון {w.index + 1}/{len(wins)} ({mmss(w.t0)}–{mmss(w.t1)}) — נמצאו {len(p.shorts)} מועמדים לשורט ו-"
                    f"{sum(1 for r in p.removals if r.reason == 'retake')} טייקים חוזרים")
        if progress:
            progress((w.index + 1) / (len(wins) + (0 if single else 1)))
    warns: list[str] = []
    unknown = 0

    def span(w, a_id, b_id):
        nonlocal unknown
        a, b = idx.get(a_id), idx.get(b_id)
        if a is None or b is None or a > b or a < w.s0 or b > w.s1:
            unknown += 1
            return None
        return a, b

    own = windows.owners(tr, wins)
    marks: dict[int, str] = {}
    sponsors: list[SponsorOut] = []
    pool: list[dict] = []
    bspans: list[tuple[int, int, int, str]] = []
    blocks_out: list[ScoredBlock] = []                 # initialised before any window loop: an empty or block-less window must never leave it unbound
    for w, p in zip(wins, plans):
        for r in p.removals:
            sp = span(w, r.from_id, r.to_id)
            if sp:
                for j in range(sp[0], sp[1] + 1):
                    if own[j] == w.index:
                        marks.setdefault(j, REASON_ALIAS.get(r.reason, r.reason))
        for b in p.blocks:
            sp = span(w, b.from_id, b.to_id)
            if sp:
                blocks_out.append(b)
                bspans.append((sp[0], sp[1], b.score, b.category))
                if b.action == "remove_block" and b.score <= 4 and b.category in ("tangent", "housekeeping"):       # only dry small talk goes, whole
                    for j in range(sp[0], sp[1] + 1):
                        if own[j] == w.index:
                            marks.setdefault(j, "dry_small_talk")
        for o in p.sponsors:
            if span(w, o.from_id, o.to_id):
                sponsors.append(o)
        for c in p.shorts if want_shorts else []:
            sp = span(w, c.from_id, c.to_id)
            blk = next((x for x in bspans if sp and x[0] <= sp[0] <= x[1]), None)
            if blk and (blk[2] < 7 or blk[3] in ("tangent", "housekeeping", "sponsor")):      # Shorts come from strong narrative blocks only
                continue
            if sp:
                pool.append({"a": sp[0], "b": sp[1], "virality": c.virality, "title_he": c.title_he, "hook": c.hook, "why_he": c.why_he,
                             "archetype": c.archetype, "hook_quote_he": c.hook_quote_he,
                             "window": w.index, "edge": int(sp[0] == w.s0 or sp[1] == w.s1) if not single else 0,
                             "off": abs((sp[0] + sp[1]) / 2 - w.center)})
    removals: list[Removal] = []
    for j in sorted(marks):
        if removals and idx[removals[-1].to_id] == j - 1 and removals[-1].reason == marks[j]:
            removals[-1] = removals[-1].model_copy(update={"to_id": S[j].id})
        else:
            removals.append(Removal(from_id=S[j].id, to_id=S[j].id, reason=marks[j]))
    pool = windows.dedup(pool, persona.shorts.overlap_dedup_threshold)
    chapters: list[ChapterOut] = plans[0].chapters if single else []
    picked: list[dict] = []
    rejected: list[dict] = []
    if single:
        picked = [{**c, "why_he": c["why_he"]} for c in pool]
    else:
        for n, c in enumerate(pool, 1):
            c["cid"] = f"C{n:02d}"
        lines = [f"חלון {w.index + 1} [{_mmss(w.t0)}–{_mmss(w.t1)}] {S[w.s0].id}..{S[w.s1].id}: {p.summary}" for w, p in zip(wins, plans)]
        cl = [f"{c['cid']} [{_mmss(S[c['a']].start)}–{_mmss(S[c['b']].end)}] {S[c['a']].id}..{S[c['b']].id} ציון={c['virality']} {c['title_he']} | {c['hook']}"
              for c in pool]
        if check:
            check()
        getattr(client, "set_tier", lambda _t: None)("quality")      # final heavy decision: strongest model
        g = client.generate(REDUCE_SYSTEM + "\n\n" + pblock,
                            "סיכומי חלונות:\n" + "\n".join(lines) + "\n\nמאגר מועמדים:\n" + ("\n".join(cl) or "(ריק)"), GlobalPlan)
        if progress:
            progress(1.0)
        by = {c["cid"]: c for c in pool}
        for pk in g.selected:
            c = by.pop(pk.cid, None)
            if c is None:
                unknown += 1
                continue
            a, b = idx.get(pk.start_id), idx.get(pk.end_id)
            if a is not None and b is not None and c["a"] <= a <= b <= c["b"]:                 # the reduce step's tightened edges (only ever inside the candidate)
                c = {**c, "a": a, "b": b}
            picked.append({**c, "virality": pk.score, "why_he": pk.why_he or c["why_he"]})
        for rj in g.rejected:
            c = next((x for x in pool if x["cid"] == rj.cid), None)
            if c is not None:
                rejected.append({"title_he": c["title_he"], "virality": c["virality"], "reason": "llm_not_selected", "why_he": rj.reason_he})
        missing = persona.shorts.min_count - len(picked)
        for c in sorted(by.values(), key=lambda c: -c["virality"])[:max(0, missing)]:      # never end below the minimum if the pool has more
            picked.append(c)
        chapters = g.chapters
    if unknown:
        warns.append("W_LLM_UNKNOWN_ID")
    picked = diversify(S, picked, persona.shorts.max_count, persona.shorts.min_count)
    shorts = ShortsPlan(shorts=[ShortOut(from_id=S[c["a"]].id, to_id=S[c["b"]].id, virality=c["virality"], title_he=c["title_he"],
                                         hook=c["hook"], why_he=c["why_he"], archetype=c.get("archetype", "story"), hook_quote_he=c.get("hook_quote_he", ""))
                                for c in picked]) if want_shorts else None
    return AutoEditPlan(removals=removals, chapters=chapters, sponsors=sponsors, blocks=blocks_out), shorts, rejected, warns


TOPIC_PIPELINE_MIN_SEC = 18 * 60.0      # above this an episode goes through the topic map -> cutter -> reels pipeline; a clip keeps the window pass


def uses_topic_pipeline(end_sec: float, persona: Persona) -> bool:
    """Which pipeline cuts this episode: the topic pipeline from 18 minutes on, or as soon as the recording is longer than the chosen maximum."""
    ep = persona.episode
    return end_sec > TOPIC_PIPELINE_MIN_SEC or (ep.mode == "range" and end_sec > ep.max_minutes * 60)


def run(tr: Transcript, persona: Persona, client: LlmClient | None, progress=None, check=None, thought=None, energy=None,
        selected: list[str] | None = None, cues=None) -> tuple[Decisions, list[str]]:
    """`client=None` = local-only: deterministic cleanup, no Shorts."""
    if client is None:
        dec, warns = build(tr, persona, None, None, energy=energy)
        return dec, warns + ["W_AUTO_LOCAL_ONLY"]
    if tr.words and uses_topic_pipeline(tr.words[-1].end, persona):
        from . import topic_pipeline

        return topic_pipeline.run(tr, persona, client, cues=cues, progress=progress, check=check, thought=thought, energy=energy)
    plan, shorts, rejected, warns = map_reduce(tr, persona, client, progress, check, thought, selected=selected)
    dec, w2 = build(tr, persona, plan, shorts, extra_rejected=rejected, energy=energy)
    dec, w3 = coherence_pass(tr, dec, persona, client, check)
    return dec, list(dict.fromkeys(warns + w2 + w3))


def effective(persona: Persona, settings) -> Persona:
    """The persona with this run's overrides (Setup screen: Shorts range, episode length, provider/model) applied: the ONE object every stage reads."""
    upd: dict = {}
    if settings.shorts is not None:
        try:
            merged = type(persona.shorts).model_validate({**persona.shorts.model_dump(), **settings.shorts.model_dump(exclude_none=True)})
            if merged.min_count > merged.max_count or merged.min_duration_sec > merged.max_duration_sec:
                raise ValueError("min exceeds max")
            upd["shorts"] = merged
        except ValidationError as e:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "shorts", "error": str(e)[:200]}) from None
    want = getattr(settings, "episode", None)
    if want is not None:
        ep = persona.episode
        lo, hi = ep.min_minutes if want.min_min is None else want.min_min, ep.max_minutes if want.max_min is None else want.max_min
        if lo > hi:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "episode", "error": "min exceeds max"})
        target = ep.target_minutes if lo < ep.target_minutes < hi else (lo + hi) / 2
        upd["episode"] = type(ep)(mode=want.mode, min_minutes=lo, target_minutes=target, max_minutes=hi)
    if settings.llm is not None:
        llm = persona.llm.model_copy(update={"provider": settings.llm.provider})
        sub = "gemini" if settings.llm.provider == "gemini" else "anthropic"
        if settings.llm.model:
            llm = llm.model_copy(update={sub: getattr(llm, sub).model_copy(update={"model": settings.llm.model})})
        upd["llm"] = llm
    return persona.model_copy(update=upd) if upd else persona


def client_for(ctx, persona: Persona) -> LlmClient | None:
    """The one place a client is built from a job. `None` = local-only (the project's `allow_cloud` is false)."""
    from .llm_client import make_client, require_free_key

    if not ctx.state.settings.allow_cloud or not projects.load_meta(ctx.project_dir).allow_cloud:
        return None
    fresh = bool(getattr(ctx, "fresh_ai", False))
    prov = persona.llm.provider
    if prov == "gemini" and ctx.llm_factory is None:
        require_free_key(ctx.keys, ctx.state.settings.auto_free)           # Free AI / ₪0 need gemini_free: refuse a paid-only setup up front
    model = persona.llm.gemini.model if prov == "gemini" else persona.llm.anthropic.model
    if ctx.state.settings.auto_free and ctx.llm_factory is None:
        from .llm_client import FreeAutoClient

        def one(m: str) -> LlmClient:
            c = make_client("gemini", m, allow_cloud=lambda: projects.load_meta(ctx.project_dir).allow_cloud, keys=ctx.keys,
                            cache_dir=ctx.studio / "llm", key_slot="free")
            c.fresh = fresh
            return c

        auto = FreeAutoClient(one, seed_model=persona.llm.gemini.model,
                              on_model=lambda m: (setattr(ctx, "active_model", m), ctx.emit("log", level="info", code="I_AUTO_MODEL", args={"model": m, **budget_mod.active_key_fields()})))
        auto.set_sleep(ctx.cancel.sleep)
        return auto
    if ctx.llm_factory is not None:
        return ctx.llm_factory(prov, model)
    explicit = bool(getattr(getattr(ctx.state.settings, "llm", None), "model", None))
    client = make_client(prov, model, allow_cloud=lambda: projects.load_meta(ctx.project_dir).allow_cloud, keys=ctx.keys,
                         cache_dir=ctx.studio / "llm", auto_resolve=(prov == "gemini"), explicit_model=explicit)
    client.fresh = fresh
    client.set_sleep(ctx.cancel.sleep)
    if prov == "gemini":
        from . import budget

        client.configure_routing(budget.paid_allowed(False, (ctx.keys or {}).get("gemini_keys")))   # auto_free is off on this branch: a positive/unlimited cap opens every live model (both keys: tiers pick the key)
        client.on_switch = lambda m: (setattr(ctx, "active_model", m), ctx.emit("log", level="info", code="I_AUTO_MODEL", args={"model": m, **budget_mod.active_key_fields()}))
        client.on_notice = lambda text, m: ctx.emit("warning", code="W_BUDGET_FALLBACK_FREE", args={"model": m, "text": text}, severity="low")
    return client
