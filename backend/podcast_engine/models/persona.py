"""`editorial_persona.yaml` (ARCHITECTURE §6.7). Cross-field validation lives HERE and nowhere else."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationError, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .base import Model

EDITOR_PROMPT_MAX = 12000
MIN_FPS_FOR_CHECKS = 24.0   # worst case (longest frame) for the J-cut padding rule when fps is not known yet


class Host(Model):
    id: str
    name: str
    label: str | None = None
    channel: Literal["left", "right", "mono", "auto"] = "auto"


class Show(Model):
    name: str
    language: str = "he"
    hosts: list[Host] = []
    unknown_speaker_label: str = "דובר"


class Asr(Model):
    hotwords: list[str] = []
    beam_size: int = Field(5, ge=1, le=10)         # 5 = best Hebrew accuracy; 1 = fast draft (greedy)


class Subtitles(Model):
    max_chars_per_line: int = Field(42, ge=10, le=100)
    max_lines: int = Field(2, ge=1, le=4)
    max_cps: int = Field(17, ge=5, le=40)
    min_cue_ms: int = 1000
    max_cue_ms: int = 6000
    min_gap_frames: int = 2
    rtl_mode: Literal["rlm", "rle", "rli", "none"] = "rlm"
    bom: bool = True


class Pads(Model):
    before_ms: int = Field(150, ge=0)
    after_ms: int = Field(200, ge=0)


class Cleanup(Model):
    max_silence_ms: int = 700
    target_pause_ms: int = 250
    filler_words: list[str] = []                   # the Hebrew ones are listed in the neutral profile; a non-empty default would outdate the cuts of a persona without this key
    filler_policy: Literal["keep", "trim_isolated", "trim_all"] = "trim_isolated"
    remove_retakes: bool = True
    remove_tangents: bool = True                   # dry small talk (e.g. the warm-up before the first topic); every removal stays restorable in Review
    pads: Pads = Pads()
    jcut_frames: int = Field(2, ge=0, le=12)
    crossfade_ms: int = Field(25, ge=0, le=200)


class CropBox(Model):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class Shorts(Model):
    min_count: int = Field(3, ge=0, le=50)            # 0 = skip Shorts
    episode_title_ideas_count: int = Field(5, ge=0, le=20)   # title ideas for the full episode (0 = none)
    short_title_ideas_count: int = Field(2, ge=0, le=10)     # title ideas per Short (0 = none)
    max_count: int = Field(8, ge=0, le=50)
    min_duration_sec: int = Field(30, ge=5)
    max_duration_sec: int = Field(95, le=180)         # the channel's viral TikTok hits run 55-110 s
    quality_floor: int = Field(60, ge=0, le=100)
    overlap_dedup_threshold: float = Field(0.7, ge=0.5, le=0.9)   # overlapping candidates from adjacent windows collapse above this overlap
    fill_policy: Literal["strict", "fill_flagged"] = "fill_flagged"
    apply_cleanup: bool = True
    allow_from_dropped: bool = False                   # False = a Short never plays anything the episode cut removed
    hook_rules: list[str] = []
    aspect: Literal["16:9"] = "16:9"                   # v1 renders 16:9 only
    crop_9x16: dict[str, CropBox] = {}                 # optional static per-speaker boxes for the NLE files
    export_nle_per_short: bool = True


class Sponsor(Model):
    name: str
    terms: list[str]
    policy: Literal["protect", "protect_allow_internal_cleanup"] = "protect"


class Chapters(Model):
    min_count: int = 3
    min_gap_sec: int = 10
    max_title_chars: int = 60


class GeminiCfg(Model):
    model: str = "gemini-3.8-flash"
    thinking: Literal["off", "low", "medium", "high"] = "low"


class AnthropicCfg(Model):
    model: str = "claude-sonnet-5-5"
    effort: Literal["low", "medium", "high"] = "medium"


class LlmSettings(Model):
    """No `allow_cloud` here: that is per project, in `.studio/project.json` (ARCHITECTURE §6.2a)."""
    provider: Literal["gemini", "anthropic"] = "gemini"
    window_minutes: int = Field(18, ge=4, le=60)       # sliding-window size for full-episode analysis (stride = half)
    gemini: GeminiCfg = GeminiCfg()
    anthropic: AnthropicCfg = AnthropicCfg()


class FewShot(Model):
    """One short-form example the Shorts Hunter is shown. Either `is_good: true|false` or the older `kind: positive|negative`."""
    is_good: bool | None = None
    kind: Literal["positive", "negative"] | None = None
    title: str = ""                                    # the Short's title
    hook: str                                          # the first line a viewer hears
    transcript_excerpt: str = ""                       # a few transcript lines
    excerpt: str = ""                                  # older name of transcript_excerpt
    duration_sec: int | None = Field(None, ge=5, le=180)
    why_it_worked: str = ""                            # required for a good example
    why_it_failed: str = ""                            # required for a bad example
    why_not: str = ""                                  # older name of why_it_failed
    rating: int | None = Field(None, ge=1, le=5)       # the editor's stars (library entries)
    library_id: str | None = None                      # set for entries synced from the global Shorts library (managed automatically)

    @model_validator(mode="after")
    def _normalise(self) -> "FewShot":
        if self.is_good is None and self.kind is None:
            raise ValueError("FEWSHOT_KIND_MISSING|few_shot|יש לציין is_good: true/false")
        good = self.is_good if self.is_good is not None else self.kind == "positive"
        self.is_good, self.kind = good, "positive" if good else "negative"
        self.transcript_excerpt = self.transcript_excerpt or self.excerpt
        self.why_it_failed = self.why_it_failed or self.why_not
        return self


class Episode(Model):
    """Final length of a long episode (auto mode). A recording already at or under `max_minutes` is never compressed.
    `ai_decides` = no length target: only topics the model itself marks for removal go."""
    mode: Literal["range", "ai_decides"] = "range"
    min_minutes: float = Field(55, gt=0)
    target_minutes: float = Field(60, gt=0)
    max_minutes: float = Field(70, gt=0)

    @model_validator(mode="after")
    def _order(self) -> "Episode":
        if not self.min_minutes <= self.target_minutes <= self.max_minutes:
            raise ValueError("EPISODE_RANGE|episode|אורך היעד חייב להיות בין המינימום למקסימום")
        return self


class Continuity(Model):
    """Live-calibration knobs of the seam validator (the word padding `pad_ms` is `cleanup.pads`)."""
    scdet_threshold: float = Field(10.0, gt=0, le=100)          # FFmpeg scdet score of a camera cut
    same_angle_threshold: float = Field(0.12, gt=0, lt=1)       # 64x36 frame distance below this = the same camera angle
    snap_window_sec: float = Field(1.5, ge=0, le=10)            # how far a cut may move to land on a camera cut


class EditorProfile(Model):
    """Who the editor is: free Hebrew guidance injected into every editorial prompt."""
    pacing: str = ""                                   # e.g. "קצב מהיר, בלי הפסקות מתות"
    humor_tolerance: Literal["low", "medium", "high"] = "medium"      # how much banter/jokes to keep
    tangent_strictness: Literal["strict", "balanced", "loose"] = "balanced"   # how hard to cut off-topic tangents
    hook_style: str = ""                               # e.g. "שאלה מפתיעה או טענה חריפה"
    conventions: list[str] = []                        # recurring show conventions ("הפתיחה תמיד עם ...")


class Persona(Model):
    schema_version: int = 1
    show: Show
    asr: Asr = Asr()
    audience: str | None = None
    pacing: Literal["fast", "balanced", "relaxed"] = "balanced"
    subtitles: Subtitles = Subtitles()
    transcript_txt: dict = {}
    cleanup: Cleanup = Cleanup()
    shorts: Shorts = Shorts()
    red_lines: list[str] = []
    sponsors: list[Sponsor] = []
    sponsor_block_gap_sec: int = 300
    chapters: Chapters = Chapters()
    episode: Episode = Episode()
    continuity: Continuity = Continuity()
    editor_profile: EditorProfile = EditorProfile()
    editor_prompt: str = Field("", max_length=EDITOR_PROMPT_MAX)   # the editor's own editorial prompt (free text); replaces the legacy taste fields in the prompt when set
    few_shot: list[FewShot] = []
    llm: LlmSettings = LlmSettings()

    @model_validator(mode="after")
    def _cross_field(self) -> "Persona":
        errs = cross_field_errors(self)
        if errs:
            raise ValueError(";".join(f"{e['code']}|{e['path']}|{e['he_message']}" for e in errs))
        return self


def cross_field_errors(p: Persona, min_fps: float = MIN_FPS_FOR_CHECKS) -> list[dict]:
    s, c = p.shorts, p.cleanup
    out: list[dict] = []
    if s.min_count > s.max_count:
        out.append({"path": "shorts.min_count", "code": "SHORTS_COUNT_RANGE",
                    "he_message": "מספר הקליפים המינימלי גדול מהמקסימלי"})
    if s.max_duration_sec - s.min_duration_sec < 10:
        out.append({"path": "shorts.max_duration_sec", "code": "SHORTS_DURATION_GAP",
                    "he_message": "הפער בין משך הקליפ המקסימלי למינימלי חייב להיות לפחות 10 שניות"})
    need = c.jcut_frames / min_fps * 1000 + c.crossfade_ms / 2
    if c.pads.after_ms < need:
        out.append({"path": "cleanup.pads.after_ms", "code": "PADS_TOO_SHORT",
                    "he_message": f"ריפוד הסיום קצר מדי ל-J-cut ולהצלבה: נדרשים לפחות {need:.0f} מ״ש"})
    for i, ex in enumerate(p.few_shot):
        if ex.is_good and not ex.why_it_worked.strip():
            out.append({"path": f"few_shot[{i}].why_it_worked", "code": "FEWSHOT_WHY_MISSING",
                        "he_message": "בדוגמה חיובית חובה להסביר למה היא עבדה"})
        if not ex.is_good and not ex.why_it_failed.strip():
            out.append({"path": f"few_shot[{i}].why_it_failed", "code": "FEWSHOT_WHY_MISSING",
                        "he_message": "בדוגמה שלילית חובה להסביר למה היא נפסלה"})
    return out


# What the "התאמה אישית של העורכת" form may change. Everything else (grounding ids, JSON schemas, Sponsor Shield, caps) is the engine contract.
EDITABLE_PERSONA_FIELDS = {"editor_prompt", "audience", "pacing", "red_lines", "shorts.hook_rules", "editor_profile.pacing", "editor_profile.humor_tolerance",
                           "editor_profile.tangent_strictness", "editor_profile.hook_style", "editor_profile.conventions",
                           "cleanup.max_silence_ms", "cleanup.target_pause_ms", "cleanup.remove_tangents",
                           "shorts.overlap_dedup_threshold", "shorts.min_duration_sec", "shorts.max_duration_sec", "shorts.min_count", "shorts.max_count",
                           "shorts.episode_title_ideas_count", "shorts.short_title_ideas_count",
                           "episode.mode", "episode.min_minutes", "episode.max_minutes", "show.name", "sponsors",
                           "asr.beam_size", "asr.hotwords"}


def _patch_sponsors(old, names) -> list:
    """Names from the form -> sponsor entries. A sponsor whose name is unchanged keeps its own entry (hand-written terms, policy)."""
    def norm(n) -> str:
        return " ".join(n.split())[:80] if isinstance(n, str) else ""

    have = {norm(s.get("name")): s for s in (old or []) if isinstance(s, dict)}
    clean = [n for n in dict.fromkeys(map(norm, names)) if n]
    return [have.get(n) or {"name": n, "terms": [n]} for n in clean][:40]


def _fit_target(doc: dict) -> None:
    """The form has a range only: a target outside the new range moves to its middle (the same rule as `auto_edit.effective`)."""
    ep, d = doc["episode"], Episode()
    lo, hi, t = (ep.get(k, getattr(d, k)) for k in ("min_minutes", "max_minutes", "target_minutes"))
    if all(isinstance(x, (int, float)) for x in (lo, hi, t)) and lo <= hi and not lo <= t <= hi:
        ep["target_minutes"] = (lo + hi) / 2


def patch_persona_text(text: str, fields: dict) -> str:
    """Round-trip (comments kept) YAML edit of the whitelisted dotted fields; the caller validates the result."""
    import io

    bad = set(fields) - EDITABLE_PERSONA_FIELDS
    if bad:
        raise ValueError(f"not editable: {sorted(bad)}")
    y = YAML()
    y.allow_unicode = True
    y.width = 4096
    doc = y.load(text) or {}
    for dotted, value in fields.items():
        if dotted == "editor_prompt":
            # multi-line free text: keep the line breaks (stored as a readable YAML block), trim only the ends and cap the size
            from ruamel.yaml.scalarstring import LiteralScalarString

            lines_ = [ln.rstrip() for ln in str(value or '').splitlines()]
            text_ = chr(10).join(lines_).strip()
            doc[dotted] = LiteralScalarString(text_[: EDITOR_PROMPT_MAX - 1] + chr(10)) if text_ else ''
            continue
        if dotted == "sponsors":
            if not isinstance(value, list):
                raise ValueError("sponsors must be a list of names")
            doc["sponsors"] = _patch_sponsors(doc.get("sponsors"), value)
            continue
        if dotted.endswith(("red_lines", "hook_rules", "conventions", "hotwords")):
            value = [str(v).strip() for v in (value or []) if str(v).strip()][:40]
        elif isinstance(value, str):
            value = " ".join(value.split())[:200]
        node = doc
        *path, leaf = dotted.split(".")
        for part in path:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        node[leaf] = value
    if any(k.startswith("episode.") for k in fields):
        _fit_target(doc)
    buf = io.StringIO()
    y.dump(doc, buf)
    return buf.getvalue()


LIBRARY_MAX_GOOD, LIBRARY_MAX_BAD = 12, 6


def pick_library_entries(entries: list[dict]) -> list[dict]:
    """What reaches the prompt: 4-5 star and 1-2 star examples only (a 3 is 'meh': no lesson), best/worst first, newest wins ties."""
    ents = [e for e in entries if e.get("rating") != 3]
    good = sorted(reversed([e for e in ents if e.get("is_good")]), key=lambda e: -(e.get("rating") or 5))[:LIBRARY_MAX_GOOD]
    bad = sorted(reversed([e for e in ents if not e.get("is_good")]), key=lambda e: e.get("rating") or 1)[:LIBRARY_MAX_BAD]
    return [*good, *bad]


def sync_library_few_shot(text: str, entries: list[dict]) -> str:
    """Replace every library-managed `few_shot` entry (those with `library_id`) by `entries`, keeping hand-written ones and all comments.
    Newest entries win when the library is larger than the prompt budget (12 good + 6 bad)."""
    import io

    y = YAML()
    y.allow_unicode = True
    y.width = 4096
    doc = y.load(text) or {}
    kept = [e for e in (doc.get("few_shot") or []) if not (isinstance(e, dict) and e.get("library_id"))]
    doc["few_shot"] = [*kept, *pick_library_entries(entries)]
    buf = io.StringIO()
    y.dump(doc, buf)
    return buf.getvalue()


def validate_persona_text(text: str, min_fps: float = MIN_FPS_FOR_CHECKS) -> tuple[Persona | None, list[dict]]:
    """Parse + validate YAML text. Returns (persona, []) or (None, [{path, code, he_message}, ...])."""
    try:
        data = YAML(typ="safe").load(text)
    except YAMLError as e:
        return None, [{"path": "", "code": "YAML_SYNTAX", "he_message": f"שגיאת תחביר ב-YAML: {str(e).splitlines()[0]}"}]
    if not isinstance(data, dict):
        return None, [{"path": "", "code": "YAML_NOT_MAPPING", "he_message": "קובץ הפרסונה חייב להיות אובייקט YAML"}]
    try:
        persona = Persona.model_validate(data)
    except ValidationError as e:
        errors: list[dict] = []
        for err in e.errors():
            msg = err["msg"]
            if err["type"] == "value_error" and "|" in msg:
                for part in msg.removeprefix("Value error, ").split(";"):
                    code, path, he = part.split("|", 2)
                    errors.append({"path": path, "code": code, "he_message": he})
            else:
                errors.append({"path": ".".join(str(x) for x in err["loc"]), "code": err["type"].upper(),
                               "he_message": f"ערך לא תקין: {msg}"})
        return None, errors
    if min_fps != MIN_FPS_FOR_CHECKS:
        errs = cross_field_errors(persona, min_fps)
        if errs:
            return None, errs
    return persona, []


def default_editor_prompt() -> str:
    """What "restore default" brings back: the prompt of this machine's local default profile, else the neutral bundled one."""
    from ..core import paths

    doc = YAML().load(paths.default_profile_file("editorial_persona.yaml").read_text(encoding="utf-8-sig")) or {}
    return str(doc.get("editor_prompt") or "").strip()
