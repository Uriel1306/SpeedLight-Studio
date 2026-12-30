"""`decisions.json` (§6.4) and `offset_map.json` (§6.5). Report times are exact Fractions stored as "num/den"."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from .base import Model

Confidence = Literal["green", "yellow", "red"]


# ------------------------------------------------------------------------------ decisions
class Provenance(Model):
    source: str = "report"
    lines: list[int] = []


class Keep(Model):
    id: str
    w_start: int
    w_end: int                                   # inclusive word index
    confidence: Confidence
    provenance: list[Provenance] = []
    tags: list[str] = []
    needs_review: bool = False                   # a borderline pause / small-talk block split out on purpose: the editor unchecks it in one click
    review_label: str = ""
    glue: bool = False                           # split from the previous keep at a topic edge only: nothing was removed, so no pause is lost there
    snap_in: str | None = None                   # exact "num/den" seconds: the picture starts on a camera cut (inside the gap before the first word)
    snap_out: str | None = None                  # ... and ends on one (inside the gap after the last word)


class InsertDecision(Model):
    asset: str
    mode: Literal["insert_external", "source_segment"] = "insert_external"
    position: str = "after_keep"                 # at_start | after_keep | before_keep
    after_keep: str | None = None
    slot_report: list[str] | None = None         # ["num/den", "num/den"]
    line: int | None = None


class MarkerDecision(Model):
    category: Literal["CAM", "NOTE", "SPONSOR", "BEAT", "JUMP_CUT_CHECK"]
    at_word: int | None
    note: str
    line: int | None = None


class SponsorBlock(Model):
    w_start: int
    w_end: int
    lines: list[int] = []


class SnapRecord(Model):
    anchor: str
    quote: str
    word: int | None
    time: float | None
    score: float
    margin: float
    dt: float | None
    confidence: Confidence
    alternatives: list[dict] = []
    notes: list[str] = []


class Drift(Model):
    drift_sec: float = 0.0
    samples: int = 0


class ShortSegment(Model):
    """One piece of a multi-cut Short. The list is in PLAYBACK order; the words are what is rendered, the seconds describe them."""
    start: float
    end: float
    role: Literal["hook", "setup", "escalation", "punchline"]
    angle_tag: str = ""
    w_start: int = 0
    w_end: int = 0
    keeps: list[list[int]] = []                  # the word ranges that really play (fillers / long pauses cut)
    snap_in: str | None = None
    snap_out: str | None = None

    @model_validator(mode="after")
    def _ordered(self) -> "ShortSegment":
        if self.end <= self.start:
            raise ValueError("segment end must be after its start")
        return self


class TopicBlock(Model):
    id: str
    start: float
    end: float
    topic: str = ""
    value_score: float = 5.0                     # 0-10
    is_sponsor: bool = False
    cut_priority: int = 5                        # 1-10, higher = dropped earlier
    dropped: bool = False
    drop_reason: str = ""
    w_start: int = 0
    w_end: int = 0


def short_spans(short: dict) -> list[tuple[int, int]]:
    """The word ranges a Short covers, in playback order: its segments, or its one range."""
    segs = short.get("segments")
    return [(int(s["w_start"]), int(s["w_end"])) for s in segs] if segs else [(int(short["w_start"]), int(short["w_end"]))]


class Decisions(Model):
    schema_version: int = 1
    mode: Literal["auto", "rough_cut"] = "rough_cut"
    semantics: str = "keep-list"
    keeps: list[Keep]
    inserts: list[InsertDecision] = []
    markers: list[MarkerDecision] = []
    sponsor_blocks: list[SponsorBlock] = []
    audio_patches: list[dict] = []
    chapters: list[dict] = []
    shorts: list[dict] = []
    rejected_shorts: list[dict] = []             # top rejected candidates {title_he, virality, reason} for Shorts_Rationale.md
    cut_reasons: dict[str, int] = {}             # auto mode: removals by reason (dead_silence, retake, filler, ...)
    snaps: list[SnapRecord] = []
    drift: Drift = Drift()
    unresolved_lines: list[int] = []
    episode_title_ideas: list[str] = []          # N provocative Hebrew title ideas for the full episode (Channel Style Intelligence)
    youtube_description: str = ""                # ready-to-paste description in the channel's own template
    reordered_blocks: list[dict] = []            # AI proposal {block_id (= keep id), role: cold_open|body, reason_he}; chronological order stays the default
    suggested_order: list[str] = []              # the proposal as a full keep-id order ([] = no change worth proposing)
    ordered_block_ids: list[str] = []            # the ACTIVE export order (from the Review screen); [] = chronological
    removed_spans: list[dict] = []               # {w_start, w_end, reason}: what the cut really removed and why (one of the 4 allowed reasons)
    blocks: list[dict] = []                      # scored narrative blocks {w_start, w_end, score 1-10, category, action, reason_he}
    teaser_options: list[dict] = []              # 2-3 cold-open candidates {id T1.., start_s, end_s, w_start, w_end, angle_he, quote_he, reason_he}
    ideas_key: str = ""                          # `channel_style.ideas_stamp()` the ideas were made from: a mismatch = "ideas out of date", never a re-cut
    topic_map: list[TopicBlock] = []             # the whole episode as contiguous topics (long auto episodes); [] = not mapped
    seam_notes: list[dict] = []                  # Narrative Seam Check flags {where, at_sec, note_he}: shown to the editor, never applied

    @field_validator("shorts")
    @classmethod
    def _multi_cut(cls, shorts: list[dict]) -> list[dict]:
        """Multi-cut Shorts: valid non-overlapping segments (order untouched) and top-level bounds that always cover them."""
        out = []
        for s in shorts:
            if s.get("segments"):
                segs = [ShortSegment.model_validate(x) for x in s["segments"]]
                by = sorted(segs, key=lambda x: x.start)
                words = any(x.w_end for x in segs)            # the words are what is rendered; the times of two neighbouring words may overlap slightly
                byw = sorted(segs, key=lambda x: x.w_start)
                if any(b.w_start <= a.w_end for a, b in zip(byw, byw[1:])) if words else any(b.start < a.end for a, b in zip(by, by[1:])):
                    raise ValueError(f"overlapping segments in {s.get('id', '')}")
                s = {**s, "segments": [x.model_dump() for x in segs], "start": by[0].start, "end": max(x.end for x in segs)}
                if words:
                    s.update(w_start=min(x.w_start for x in segs), w_end=max(x.w_end for x in segs))
            out.append(s)
        return out


# ------------------------------------------------------------------------------ offset map
class Rate(Model):
    num: int = Field(gt=0)
    den: int = Field(1, gt=0)


class TimelineSource(Model):
    id: str
    kind: Literal["video", "audio"]
    path: str                                    # project-relative
    stream: int = 0
    offset_samples: int = 0
    sync: dict = {}


class Segment(Model):
    kind: Literal["source", "asset"]
    master_in: int
    keep: str | None = None
    video: str | None = None
    audio: str | None = None
    src_in: int | None = None                    # half-open source frame range (source segments)
    src_out: int | None = None
    audio_lead_frames: int = 0                   # J-cut
    crossfade_ms: int = 25
    asset: str | None = None
    asset_path: str | None = None                # conformed video-only file (same fps/size/pix_fmt as the master)
    asset_audio_path: str | None = None          # conformed 48 kHz PCM, loudness-matched; None = the asset has no sound
    frames: int | None = None                    # asset length in master frames
    gain_db: float = 0.0

    @property
    def length(self) -> int:
        return (self.src_out - self.src_in) if self.kind == "source" else int(self.frames or 0)


class OffsetMap(Model):
    schema_version: int = 1
    fps: Rate
    sample_rate: int = 48000
    sources: list[TimelineSource]
    segments: list[Segment]
    master_frames: int
    markers: list[dict] = []                     # {category, master_frame, note}
    audio_patches: list[dict] = []               # {master_in, frames}: mute + room tone, picture untouched
    roomtone_path: str | None = None


def gaps_of(dec: Decisions, n: int) -> list[dict]:
    """The stretches of words the cut removed (before, between and after the keeps), in order: `G01`.. = what the Review list shows as 'הוסר'."""
    spans, prev = [], -1
    for k in sorted(dec.keeps, key=lambda k: k.w_start):
        if k.w_start > prev + 1:
            spans.append((prev + 1, k.w_start - 1))
        prev = max(prev, k.w_end)
    if n and prev < n - 1:
        spans.append((prev + 1, n - 1))
    edges = [t.w_start for t in dec.topic_map]                       # a mapped episode: a gap never spans two topics, so one topic can be put back alone
    if edges:
        spans = [(x, y - 1) for a, b in spans for cuts in [[a, *[e for e in edges if a < e <= b], b + 1]] for x, y in zip(cuts, cuts[1:])]
    return [{"id": f"G{i:02d}", "w_start": a, "w_end": b} for i, (a, b) in enumerate(spans, 1)]
