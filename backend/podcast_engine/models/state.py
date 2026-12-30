"""`.studio/project.json` (ProjectMeta) and `.studio/state.json` (ProjectState) — ARCHITECTURE §6.2, §6.2a."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from .base import Model

SCHEMA_VERSION = 1
STAGES = ("ingest", "transcribe", "decide", "review", "optimize", "export")
Mode = Literal["auto", "rough_cut"]
StageStatus = Literal["pending", "running", "done", "failed", "stale", "approved"]
SummaryStage = Literal["awaiting_input", "ready", "ingest", "transcribe", "transcribed", "decide", "awaiting_review",
                       "optimize", "export", "done", "failed", "adoptable"]


class ProjectMeta(Model):
    """Immutable identity + the one persistent privacy flag. `allow_cloud` lives ONLY here."""
    schema_version: int = SCHEMA_VERSION
    project_id: str = Field(pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")
    display_name: str
    created_at: str
    workspace_id: str | None = None
    allow_cloud: bool = True
    selected_short_example_ids: list[str] | None = None      # None = every Shorts-library example is active for this project


class FileFingerprint(Model):
    size: int
    mtime_ns: int
    head_tail_sha256: str


class SourceFile(Model):
    path: str                       # relative to the project dir when inside it, forward slashes
    fingerprint: FileFingerprint | None = None
    role: Literal["main", "extra"] = "main"


class ReportRef(Model):
    path: str
    sha256: str | None = None


class Inputs(Model):
    video: list[SourceFile] = []
    audio: list[SourceFile] = []    # external recorders; [] = use the video's own audio
    audio_stream: int = 0
    report: ReportRef | None = None


class ShortsRange(Model):
    """Per-run override of `Persona.shorts`. None = the persona's value: the defaults live in `models/persona.py` and nowhere else."""
    min_count: int | None = Field(None, ge=0, le=50)
    max_count: int | None = Field(None, ge=0, le=50)
    min_duration_sec: int | None = Field(None, ge=5, le=180)
    max_duration_sec: int | None = Field(None, ge=5, le=180)
    episode_title_ideas_count: int | None = Field(None, ge=0, le=20)
    short_title_ideas_count: int | None = Field(None, ge=0, le=10)

    @model_validator(mode="after")
    def _ordered(self) -> "ShortsRange":
        for lo, hi in ((self.min_count, self.max_count), (self.min_duration_sec, self.max_duration_sec)):
            if lo is not None and hi is not None and lo > hi:
                raise ValueError("min must not exceed max")
        return self


class EpisodeTarget(Model):
    """Per-project final length of the episode, in minutes. None = the persona's `episode` value."""
    mode: Literal["range", "ai_decides"] = "range"
    min_min: float | None = Field(None, gt=0, le=600)
    max_min: float | None = Field(None, gt=0, le=600)

    @model_validator(mode="after")
    def _ordered(self) -> "EpisodeTarget":
        if self.min_min is not None and self.max_min is not None and self.min_min > self.max_min:
            raise ValueError("min must not exceed max")
        return self


class LlmRef(Model):
    provider: Literal["gemini", "anthropic"]
    model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")     # any id from the live list or a custom one

    @field_validator("model")
    @classmethod
    def _no_dotdot(cls, v: str | None) -> str | None:
        if v and ".." in v:
            raise ValueError("model id must not contain '..'")
        return v


class RunSettings(Model):
    persona_path: str | None = None
    persona_sha256: str | None = None
    assets_map_path: str | None = None
    assets_map_sha256: str | None = None
    shorts: ShortsRange | None = None      # per-run override of the persona's Shorts range (None = use the persona)
    episode: EpisodeTarget | None = None   # per-project episode length (None = use the persona)
    outputs: list[str] = ["master", "srt_full", "transcript_txt", "xmeml", "fcpxml", "otio", "edl_markers", "report", "shorts"]
    allow_cloud: bool = True        # SNAPSHOT of project.json at job start; never the source of truth
    llm: LlmRef | None = None
    auto_free: bool = True          # Free AI (auto, the default): Gemini Flash / Flash-Lite only, automatic fallback, paced calls
    # advanced / test overrides
    asr_chunk_sec: float | None = Field(None, gt=1)
    preflight_settle_sec: float = Field(5.0, ge=0)


class WorkspaceRef(Model):
    workspace_id: str | None = None
    scratch_dir: str | None = None  # set when cache is redirected off a full volume


class HardwareState(Model):
    asr_device: str | None = None
    compute_type: str | None = None
    memory_tier: str | None = None
    cpu_threads: int | None = None
    asr_chunk_min: float | None = None
    measured_rtf: float | None = None


class StageState(Model):
    status: StageStatus = "pending"
    cache_key: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    artifacts: dict[str, str] = {}
    warnings: list[str] = []
    progress: dict[str, float] | None = None
    items: dict[str, str] | None = None


class LastError(Model):
    code: str
    stage: str | None = None
    at: str
    details: dict = {}


class ProjectState(Model):
    schema_version: int = SCHEMA_VERSION
    engine_version: str = "0.1.0"
    project_id: str
    mode: Mode = "rough_cut"
    workspace: WorkspaceRef = WorkspaceRef()
    inputs: Inputs = Inputs()
    settings: RunSettings = RunSettings()
    hardware: HardwareState = HardwareState()
    stages: dict[str, StageState] = Field(default_factory=lambda: {s: StageState() for s in STAGES})
    last_error: LastError | None = None


class Selection(Model):
    """`.studio/selection.json`: which input/ files the user chose in Setup."""
    schema_version: int = SCHEMA_VERSION
    video: list[str] = []
    audio: list[str] = []
    audio_stream: int = 0
    report: str | None = None


# ----------------------------------------------------------------------------- scan / list results
class InputFileInfo(Model):
    name: str
    path: str
    size: int
    mtime: float
    settled: bool
    kind: Literal["video", "audio", "report", "insert", "other"]
    duration_sec: float | None = None      # videos only, once an opened project was probed (None = not known)


class OutputFileInfo(Model):
    name: str
    path: str
    size: int
    mtime: float
    kind: str


class ProjectSummary(Model):
    dir: str
    display_name: str
    project_id: str | None = None
    created_at: str | None = None
    allow_cloud: bool = True
    selected_short_example_ids: list[str] | None = None
    stage: SummaryStage = "awaiting_input"
    stage_percent: float | None = None
    last_error_code: str | None = None
    inputs: list[InputFileInfo] = []
    outputs: list[OutputFileInfo] = []
    locked_by: dict | None = None
    total_bytes: int = 0             # whole project folder
    missing_assets: list[str] = []   # report mentions these insert assets but no file exists
    shorts_count: int = 0            # exported Short videos (`output/Shorts/*.mp4`): the number on the project card
    cache_bytes: int = 0             # `.studio/cache/` scratch that `clean_project_cache` can free
    thumbnail_path: str | None = None    # project-relative card still (`.studio/thumb.jpg`); None = an older project (UI placeholder)
