"""`decisions.json` (§6.4) and `offset_map.json` (§6.5). Report times are exact Fractions stored as "num/den"."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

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


class InsertDecision(Model):
    asset: str
    mode: Literal["insert_external", "source_segment"] = "insert_external"
    position: str = "after_keep"                 # at_start | after_keep | before_keep
    after_keep: str | None = None
    slot_report: list[str] | None = None         # ["num/den", "num/den"]
    line: int | None = None


class MarkerDecision(Model):
    category: Literal["CAM", "NOTE", "SPONSOR", "BEAT"]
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
