"""NDJSON IPC messages (protocol v1, ARCHITECTURE §6.6). One line = one message = one of these models.

`Command` (UI/Rust -> engine) and `Event` (engine -> UI/Rust) are discriminated unions on `type`; the
generated JSON Schemas of both unions are what the TypeScript types are built from.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import Field, TypeAdapter

from ..hardware import HardwareProfile
from .base import Model
from .state import InputFileInfo, Mode, ProjectMeta, ProjectSummary, RunSettings, Selection, SummaryStage
from .timeline import ShortSegment, TopicBlock
from .transcript import Transcript  # noqa: F401  (re-export for schema bundling)

PROTOCOL = 1
MAX_LINE_BYTES = 16_000_000      # a 2-hour episode review_data (Hebrew cues as ascii escapes) is 2-4 MB; 1 MB silently killed the Review screen


class Msg(Model):
    v: int = PROTOCOL
    id: str | None = None
    job: str | None = None
    ts: str | None = None


# =============================================================================== commands (-> engine)
class AppDirsPayload(Model):
    root: str | None = None
    logs: str | None = None                  # the shell's log folder (engine.log lives there): only used by the sanitized log export


class GeminiKeyEntry(Model):
    id: str
    key: str
    tier: Literal["free", "paid"]
    label: str = ""
    cap_ils: float | None = None             # per-key spend cap in ₪: "free" is forced to 0; "paid" None = legacy (falls back to the global cap)


class Init(Msg):
    type: Literal["init"] = "init"
    gemini_keys: list[GeminiKeyEntry] = []   # dynamic list; empty/absent -> the legacy three fields below are used
    gemini_api_key: str | None = None        # legacy single key: used as the FREE key only while neither gemini_free_api_key nor gemini_paid_api_key is set
    gemini_free_api_key: str | None = None   # no billing: always ₪0
    gemini_paid_api_key: str | None = None   # billing enabled: always the model's paid rate
    anthropic_api_key: str | None = None
    app_dirs: AppDirsPayload | None = None
    locale: str = "he"
    log_level: str = "info"


class SetApiKeys(Msg):
    type: Literal["set_api_keys"] = "set_api_keys"
    gemini_keys: list[GeminiKeyEntry] = []   # dynamic list; empty/absent -> the legacy three fields below are used
    gemini_api_key: str | None = None        # legacy single key -> treated as gemini_free when both new fields are empty
    gemini_free_api_key: str | None = None
    gemini_paid_api_key: str | None = None
    anthropic_api_key: str | None = None


class WorkspaceConnect(Msg):
    type: Literal["workspace_connect"] = "workspace_connect"
    path: str
    expected_workspace_id: str | None = None
    create_marker: bool = False


class WorkspaceLocate(Msg):
    type: Literal["workspace_locate"] = "workspace_locate"
    workspace_id: str
    search_roots: list[str] | None = None


class ListProjects(Msg):
    type: Literal["list_projects"] = "list_projects"
    root: str | None = None


class CreateProject(Msg):
    type: Literal["create_project"] = "create_project"
    root: str | None = None
    display_name: str


class ImportInputVideo(Msg):
    """Pick a raw video from anywhere on the PC: it is copied into <project>/input/ (progress events), then selected."""
    type: Literal["import_input_video"] = "import_input_video"
    project_dir: str
    source: str


class GenerateMoreShorts(Msg):
    """Extra Shorts for a finished episode: reuses the cached transcript + decisions (no ingest / ASR / master render)."""
    type: Literal["generate_more_shorts"] = "generate_more_shorts"
    project_dir: str
    count: int | None = Field(None, ge=1, le=20)
    min_sec: int | None = Field(None, ge=5, le=180)
    max_sec: int | None = Field(None, ge=5, le=180)
    guidance: str | None = Field(None, max_length=600)
    selected_short_example_ids: list[str] | None = None
    render: bool = False                     # False: only find them (pending, shown for approval); True: find and render at once


class RenderMoreShorts(Msg):
    """Render the pending extra Shorts (`ids` = only those; the other pending ones are discarded)."""
    type: Literal["render_more_shorts"] = "render_more_shorts"
    project_dir: str
    ids: list[str] | None = None


class UpdateProjectMeta(Msg):
    type: Literal["update_project_meta"] = "update_project_meta"
    project_dir: str
    display_name: str | None = None
    allow_cloud: bool | None = None
    selected_short_example_ids: list[str] | None = None      # only applied when the field is present (null = all examples active)


class ScanProject(Msg):
    type: Literal["scan_project"] = "scan_project"
    project_dir: str


class CleanProjectCache(Msg):
    type: Literal["clean_project_cache"] = "clean_project_cache"
    project_dir: str


class DeleteProject(Msg):
    """Permanently delete one project folder (input, .studio, output) from the workspace. Refused (`E_BUSY`) while a run uses that project."""
    type: Literal["delete_project"] = "delete_project"
    project_dir: str


class ExportDiagnostics(Msg):
    """Settings -> Diagnostics: a copy of the recent engine log with every API key redacted."""
    type: Literal["export_diagnostics"] = "export_diagnostics"


class CleanPreviewCache(Msg):
    """Delete `.studio/cache/preview` of one project, or of every project of the connected workspaces when `project_dir` is null."""
    type: Literal["clean_preview_cache"] = "clean_preview_cache"
    project_dir: str | None = None


class GetEpisodeMetrics(Msg):
    type: Literal["get_episode_metrics"] = "get_episode_metrics"
    project_dir: str


class DownloadModel(Msg):
    """Fetch the bundled-manifest ASR model into the app models dir (resumable; `cancel` stops it)."""
    type: Literal["download_model"] = "download_model"


class FullAutoSetup(Msg):
    """Settings one-click pipeline: cleanup stale state -> ensure ASR model -> sync playlists -> AI insights."""
    type: Literal["full_auto_setup"] = "full_auto_setup"
    auto_free: bool = True              # Free AI mode as chosen in Settings: False + a budget cap > 0 (or none) lets the insights step use paid models


class GenerateTitles(Msg):
    """Title ideas for a finished auto cut (episode + each Short), without re-running the cut; the Review screen refreshes on `titles_ready`."""
    type: Literal["generate_titles"] = "generate_titles"
    project_dir: str


class GetReview(Msg):
    type: Literal["get_review"] = "get_review"
    project_dir: str


class ListModels(Msg):
    type: Literal["list_models"] = "list_models"
    provider: Literal["gemini", "anthropic"]
    force_refresh: bool = False
    api_key: str | None = None             # a key typed in Settings and not saved yet; else the one from `init`/`set_api_keys`
    project_dir: str | None = None         # when given, that project's allow_cloud=false -> E_LOCAL_ONLY


class TestModel(Msg):
    type: Literal["test_model"] = "test_model"
    provider: Literal["gemini", "anthropic"]
    model_id: str
    api_key: str | None = None
    project_dir: str | None = None


class SelectInputs(Msg):
    type: Literal["select_inputs"] = "select_inputs"
    project_dir: str
    video: list[str] = []
    audio: list[str] = []
    audio_stream: int = 0
    report: str | None = None


class PreviewText(Msg):
    type: Literal["preview_text"] = "preview_text"
    path: str


class GetPersona(Msg):
    type: Literal["get_persona"] = "get_persona"
    scope: str = "app"            # "app" or a project_dir


class ValidatePersona(Msg):
    type: Literal["validate_persona"] = "validate_persona"
    yaml_text: str


class SavePersona(Msg):
    type: Literal["save_persona"] = "save_persona"
    scope: str = "app"
    yaml_text: str


class PatchPersona(Msg):
    """The 'customise the editor' form: only the editable persona fields (EDITABLE_PERSONA_FIELDS); the engine contract is not reachable from here."""
    type: Literal["patch_persona"] = "patch_persona"
    scope: str = "app"
    fields: dict


class ShortSource(Model):
    source: str                                        # https URL, or a local .mp4 path
    rating: int = Field(5, ge=1, le=5)                 # the editor's stars
    is_good: bool | None = None                        # legacy: true -> 5 stars, false -> 2 stars (ignored when `rating` is sent)
    display_name: str | None = None
    reason: str | None = None                          # the editor's short Hebrew explanation
    note: str | None = None                            # legacy name of `reason`


class ListShortExamples(Msg):
    type: Literal["list_short_examples"] = "list_short_examples"


class ImportShortExamples(Msg):
    type: Literal["import_short_examples"] = "import_short_examples"
    items: list[ShortSource]
    analyze_with_ai: bool = False


class GetIntelligenceStatus(Msg):
    type: Literal["get_intelligence_status"] = "get_intelligence_status"


class SavePlaylistSources(Msg):
    type: Literal["save_playlist_sources"] = "save_playlist_sources"
    urls: list[str] | None = None       # None = leave as is
    subtitle_lang: Literal["he", "en"] | None = None        # language of the collected subtitles; None = leave as is


class GetVideoTranscript(Msg):
    type: Literal["get_video_transcript"] = "get_video_transcript"      # the full subtitle text of ONE video, in the current subtitle language
    platform: Literal["youtube", "tiktok", "instagram"]
    video_id: str


class SyncPlaylists(Msg):
    type: Literal["sync_playlists"] = "sync_playlists"
    insights_only: bool = False         # "רענן תובנות": re-run the AI synthesis over the existing catalogs, no scraping
    auto_free: bool = True
    force_refresh_metadata: bool = False  # "רענן מדדים לכל הסרטונים": re-fetch views/likes/comments/dates/duration/thumbnail/comments of EVERY catalog item (no new scraping, no AI)


class GetLearningCatalog(Msg):
    type: Literal["get_learning_catalog"] = "get_learning_catalog"


class RateCatalogVideos(Msg):
    type: Literal["rate_catalog_videos"] = "rate_catalog_videos"      # AI-rates the videos that have no rating yet (budget-capped)
    auto_free: bool = True


class ResetAiRatings(Msg):
    type: Literal["reset_ai_ratings"] = "reset_ai_ratings"      # clears every ai_rating/ai_explanation; editor ratings stay unless asked
    include_editor_overrides: bool = False


class ResetAiInsights(Msg):
    type: Literal["reset_ai_insights"] = "reset_ai_insights"      # clears AI ratings + the three generated guides; raw video metadata, keys, caps and the spend ledger stay


class SaveCatalogRating(Msg):
    type: Literal["save_catalog_rating"] = "save_catalog_rating"
    platform: Literal["youtube", "tiktok", "instagram"]
    video_id: str
    editor_rating: int | None = None    # 1-5; None = leave as is
    editor_note: str | None = None      # None = leave as is; "" clears it


class OpenIntelligenceFolder(Msg):
    type: Literal["open_intelligence_folder"] = "open_intelligence_folder"


class GetBudget(Msg):
    type: Literal["get_budget"] = "get_budget"


class ResetBudgetSpend(Msg):
    type: Literal["reset_budget_spend"] = "reset_budget_spend"
    key: str | None = None              # key fingerprint; None = all keys. Caps and saved keys are never touched


class SetBudget(Msg):
    type: Literal["set_budget"] = "set_budget"
    cap_ils: float | None = None        # None / 0 = unlimited
    usd_to_ils: float | None = None
    reset: bool = False                 # "אפס מונה הוצאות"


class ReadIntelligenceFile(Msg):
    type: Literal["read_intelligence_file"] = "read_intelligence_file"
    name: str                           # a guide name or `catalog`


class UpdateShortExample(Msg):
    type: Literal["update_short_example"] = "update_short_example"
    short_id: str
    fields: dict


class DeleteShortExample(Msg):
    type: Literal["delete_short_example"] = "delete_short_example"
    short_id: str


class GetAssetsMap(Msg):
    type: Literal["get_assets_map"] = "get_assets_map"
    scope: str = "app"


class SaveAssetsMap(Msg):
    type: Literal["save_assets_map"] = "save_assets_map"
    scope: str = "app"
    yaml_text: str


class StartJob(Msg):
    type: Literal["start_job"] = "start_job"
    project_dir: str
    mode: Mode = "rough_cut"
    settings: RunSettings | None = None
    until_stage: Literal["ingest", "transcribe", "decide", "review", "optimize", "export"] | None = None   # run up to and including this stage
    from_stage: Literal["ingest", "transcribe", "decide", "review", "optimize", "export"] | None = None
    force: bool = False                      # ignore cache keys
    fresh_ai: bool = False                   # the explicit "re-run AI decisions" button: ask the model again instead of replaying saved `llm/` replies
    accept_outdated_cut: bool = False        # with from_stage after `decide`: the human chose to export the reviewed cut although its inputs changed since


class SubmitReview(Msg):
    type: Literal["submit_review"] = "submit_review"
    review: dict = {}


class Cancel(Msg):
    type: Literal["cancel"] = "cancel"


class PreviewRequest(Msg):
    type: Literal["preview_request"] = "preview_request"
    project_dir: str
    src_in: float
    src_out: float


class Ping(Msg):
    type: Literal["ping"] = "ping"


class Shutdown(Msg):
    type: Literal["shutdown"] = "shutdown"


Command = Annotated[Union[Init, SetApiKeys, WorkspaceConnect, WorkspaceLocate, ListProjects, CreateProject,
                          ImportInputVideo, GenerateMoreShorts, RenderMoreShorts, GenerateTitles, UpdateProjectMeta, ScanProject, CleanProjectCache, DeleteProject, ExportDiagnostics, CleanPreviewCache, GetEpisodeMetrics, GetReview, DownloadModel, FullAutoSetup, ListModels, TestModel, SelectInputs, PreviewText, GetPersona, ValidatePersona,
                          SavePersona, PatchPersona, GetIntelligenceStatus, SavePlaylistSources, GetVideoTranscript, SyncPlaylists, GetLearningCatalog, RateCatalogVideos, ResetAiRatings, ResetAiInsights, SaveCatalogRating, OpenIntelligenceFolder, GetBudget, SetBudget, ResetBudgetSpend, ReadIntelligenceFile, ListShortExamples, ImportShortExamples, UpdateShortExample, DeleteShortExample, GetAssetsMap, SaveAssetsMap, StartJob, SubmitReview, Cancel, PreviewRequest,
                          Ping, Shutdown], Field(discriminator="type")]
COMMAND_ADAPTER: TypeAdapter = TypeAdapter(Command)


# =============================================================================== events (engine ->)
class Ev(Msg):
    re: str | None = None          # id of the command this answers


class Hello(Ev):
    type: Literal["hello"] = "hello"
    engine_version: str
    protocol: int = PROTOCOL
    pid: int
    capabilities: dict = {}


class Hardware(Ev):
    type: Literal["hardware"] = "hardware"
    ram_total_gb: float
    ram_free_gb: float
    memory_tier: str
    cpu: str | None = None
    gpu: str | None = None
    asr_device: str
    compute_type: str
    est_rtf: float | None = None
    warnings: list[dict] = []


class Ack(Ev):
    type: Literal["ack"] = "ack"


class Pong(Ev):
    type: Literal["pong"] = "pong"


class WorkspaceInfo(Ev):
    type: Literal["workspace_info"] = "workspace_info"
    path: str
    workspace_id: str | None
    marker_present: bool
    created_marker: bool = False
    cloud_sync: str | None = None           # e.g. "OneDrive": the workspace sits inside a syncing folder


class WorkspaceFound(Ev):
    type: Literal["workspace_found"] = "workspace_found"
    path: str
    workspace_id: str


class WorkspaceNotFound(Ev):
    type: Literal["workspace_not_found"] = "workspace_not_found"
    workspace_id: str


class Projects(Ev):
    type: Literal["projects"] = "projects"
    root: str
    items: list[ProjectSummary]


class ProjectCreated(Ev):
    type: Literal["project_created"] = "project_created"
    dir: str
    project_id: str
    meta: ProjectMeta


class ProjectMetaEv(Ev):
    type: Literal["project_meta"] = "project_meta"
    meta: ProjectMeta


class ProjectScan(Ev):
    type: Literal["project_scan"] = "project_scan"
    summary: ProjectSummary


class SourceDurations(Ev):
    """Follows a `project_scan`: only the lengths that were just measured, so it can never undo a newer project state."""
    type: Literal["source_durations"] = "source_durations"
    project_dir: str                      # = ProjectSummary.dir
    inputs: list[InputFileInfo]


class InputCopyProgress(Ev):
    type: Literal["input_copy_progress"] = "input_copy_progress"
    project_dir: str
    name: str
    copied_bytes: int
    total_bytes: int
    phase: Literal["copy", "download"] = "copy"


class InputCopied(Ev):
    type: Literal["input_copied"] = "input_copied"
    project_dir: str
    path: str                                          # project-relative path inside input/
    already_inside: bool
    summary: ProjectSummary


class MoreShortsProgress(Ev):
    type: Literal["more_shorts_progress"] = "more_shorts_progress"
    percent: float
    text_he: str


class MoreShortsReady(Ev):
    type: Literal["more_shorts_ready"] = "more_shorts_ready"
    project_dir: str
    shorts: list[dict]                                 # the new Shorts: id, title_he, w_start/w_end, virality, duration_sec, rationale, pending
    rendered: bool
    summary: ProjectSummary


class TitlesReady(Ev):
    type: Literal["titles_ready"] = "titles_ready"
    project_dir: str
    shorts: list[dict] = []
    rendered: bool = False
    summary: ProjectSummary


class CacheCleaned(Ev):
    type: Literal["cache_cleaned"] = "cache_cleaned"
    freed_bytes: int
    summary: ProjectSummary


class ProjectDeleted(Ev):
    type: Literal["project_deleted"] = "project_deleted"
    project_dir: str
    freed_bytes: int


class DiagnosticsExported(Ev):
    type: Literal["diagnostics_exported"] = "diagnostics_exported"
    path: str
    bytes: int
    in_workspace: bool                       # True: the file sits inside the workspace (the shell can reveal it)


class PreviewCacheCleaned(Ev):
    type: Literal["preview_cache_cleaned"] = "preview_cache_cleaned"
    freed_bytes: int
    projects: int


class ModelDownloadEv(Ev):
    type: Literal["model_download"] = "model_download"
    done_bytes: int
    total_bytes: int
    file: str
    finished: bool = False
    status: str = ""                         # Hebrew retry notice while the connection is re-established; "" once bytes flow again


class WordOpt(Model):
    w: int                     # absolute word index
    t: float                   # the boundary's time (a start edge uses the word's start, an end edge its end)


class ReviewAlt(Model):
    edge: Literal["start", "end"]
    w: int
    t: float
    score: float
    current: bool


class ReviewKeep(Model):
    id: str
    start_sec: float
    end_sec: float
    confidence: Literal["green", "yellow", "red"]
    tags: list[str]
    w_start: int
    w_end: int
    start_opts: list[WordOpt]
    end_opts: list[WordOpt]
    alternatives: list[ReviewAlt]
    needs_review: bool = False
    review_label: str = ""
    score: int = 0                        # narrative-block score 1-10 (0 = not scored)
    category: str = ""
    block_reason: str = ""


class ReviewShort(Model):
    id: str
    title_he: str
    virality: float
    start_sec: float
    end_sec: float
    fit: str
    rationale_line: str
    thumbnail_path: str | None = None     # project-relative still (`.studio/thumbs/short_NN.jpg`), None = not made (older project)
    title_ideas: list[str] = []           # TikTok / Reels title ideas from the decide pass
    archetype: str = ""                   # story | hot_take | dilemma | banter
    hook_quote_he: str = ""               # the exact opening line
    w_start: int = 0
    w_end: int = 0
    start_opts: list[dict] = []           # {w, t}: words around the start / end the UI may trim to (about +-6 s, so -1 s / +1 s steps always exist)
    end_opts: list[dict] = []
    segments: list[ShortSegment] = []     # multi-cut Short: its pieces in playback order ([] = one continuous range)
    keeps: list[list[int]] = []           # the engine's own played word ranges, before the editor's edges (`w_start` / `w_end`) clip them
    play_sec: float = 0.0                 # what really plays (the start-end span of a multi-cut Short is much longer)


class ReviewTopic(TopicBlock):
    keep_ids: list[str] = []              # toggling a topic = dropping these keeps ...
    gap_ids: list[str] = []               # ... or restoring these removed stretches


class ReviewChapter(Model):
    at_sec: float
    title_he: str


class ReviewMarker(Model):
    category: str
    at_sec: float
    note: str


class ReviewSpan(Model):
    start_sec: float
    end_sec: float


class ReviewCue(Model):
    start: float
    end: float
    text: str


class ReviewDataEv(Ev):
    type: Literal["review_data"] = "review_data"
    project_dir: str
    keeps: list[ReviewKeep]
    drop_keeps: list[str]
    drop_shorts: list[str]
    shorts: list[ReviewShort]
    chapters: list[ReviewChapter]
    markers: list[ReviewMarker]
    sponsor_blocks: list[ReviewSpan]
    unresolved_lines: int
    drift_sec: float
    source_duration_sec: float
    cut_ready: bool = True            # `decide` finished: False = the last AI run was cancelled / failed, so these decisions cannot be exported
    warnings: list[str] = []          # stage warning codes worth showing next to the review (e.g. W_AUDIO_SYNC_LOW)
    cues: list[ReviewCue] = []        # transcript sentences: the UI builds the WebVTT subtitle overlay from them
    episode_title_ideas: list[str] = []
    youtube_description: str = ""
    reordered_blocks: list[dict] = []   # the AI's proposal: {block_id (= keep id), role: cold_open|body, reason_he}
    suggested_order: list[str] = []     # the AI's proposed keep order ([] = none); chronological is the default
    teaser_options: list[dict] = []     # cold-open candidates {id, start_s, end_s, angle_he, quote_he, reason_he}; T1 is the default
    gaps: list[dict] = []               # the removed stretches {id: G01.., w_start, w_end, start_sec, end_sec}: listed as 'הוסר' and restorable
    restore_gaps: list[str] = []        # gap ids the human put back (submitted back as review.restore_gaps)
    short_edges: dict = {}              # {short_id: {start?, end?}} trimmed Short boundaries (words)
    exported: dict | None = None        # {order: chrono|ai, teaser: id|None}: what the current Full_Podcast_Clean.mp4 was rendered with (None = never exported)
    order_ids: list[str] = []           # the order the human chose (submitted back as review.order_ids); [] = chronological
    ideas_stale: bool = False         # the style guide / ratings changed since the ideas were made: offer "refresh titles", the cut stays cached
    topic_map: list[ReviewTopic] = []
    seam_notes: list[dict] = []       # {where, at_sec, note_he}: narrative problems the seam check flagged
    edit_sheet: str = ""              # the Hebrew rough-cut sheet (`Edit_Sheet_HE.txt`) for the keeps that are not dropped


class PreviewReady(Ev):
    type: Literal["preview_ready"] = "preview_ready"
    project_dir: str
    path: str                        # absolute path of the 480p preview clip
    src_in: float
    src_out: float


class EpisodeMetricsEv(Ev):
    type: Literal["episode_metrics"] = "episode_metrics"
    project_dir: str
    metrics: dict | None = None      # None until a job has finished export


class ModelItem(Model):
    id: str
    display_name: str
    input_token_limit: int | None = None
    output_token_limit: int | None = None
    generation: float | None = None
    free_tier: bool | None = None
    input_usd: float | None = None
    output_usd: float | None = None
    input_ils: float | None = None
    output_ils: float | None = None


class ModelsEv(Ev):
    type: Literal["models"] = "models"
    provider: str
    items: list[ModelItem]


class ModelTestEv(Ev):
    type: Literal["model_test"] = "model_test"
    provider: str
    model_id: str
    ok: bool
    latency_ms: int | None = None
    error_code: str | None = None
    message_he: str


class InputsSelected(Ev):
    type: Literal["inputs_selected"] = "inputs_selected"
    selection: Selection


class Text(Ev):
    type: Literal["text"] = "text"
    path: str
    content: str


class PersonaEv(Ev):
    type: Literal["persona"] = "persona"
    scope: str
    yaml_text: str
    parsed: dict | None = None
    errors: list[dict] = []
    is_default: bool = False
    source: Literal["saved", "local_default", "neutral"] = "saved"      # neutral = nothing personal was ever entered (a first-run pop-up opens only then)


class PersonaValidation(Ev):
    type: Literal["persona_validation"] = "persona_validation"
    ok: bool
    errors: list[dict] = []


class PersonaSaved(Ev):
    type: Literal["persona_saved"] = "persona_saved"
    path: str
    sha256: str


class ShortExamplesEv(Ev):
    """The whole global library (newest last). `library_dir` lets the player build a /media or asset URL."""
    type: Literal["short_examples"] = "short_examples"
    items: list[dict]
    library_dir: str


class ShortImportProgress(Ev):
    type: Literal["short_import_progress"] = "short_import_progress"
    index: int
    total: int
    text_he: str


class ShortImportDone(Ev):
    type: Literal["short_import_done"] = "short_import_done"
    imported: list[str]
    failed: list[dict]                                 # {source, code, he_message}
    suggested_rules: list[str] = []


class IntelligenceStatusEv(Ev):
    type: Literal["intelligence_status"] = "intelligence_status"
    sources: list[dict]                 # {url, platform, last_count, last_synced_at, seen}
    files: list[dict]                   # {name, exists, mtime}
    youtube_items: int
    tiktok_items: int
    instagram_items: int = 0
    subtitle_lang: Literal["he", "en"] = "he"
    synced_at: str | None = None
    busy: bool = False
    dir: str = ""                       # the self-contained folder (for "פתח תיקיית תובנות")


class LearningCatalogEv(Ev):
    type: Literal["learning_catalog"] = "learning_catalog"
    items: list[dict]                   # slim catalog rows with rel_views / effective ratings and the transcript flags (never its text)
    total: int = 0
    youtube: int = 0
    tiktok: int = 0
    instagram: int = 0
    rated: int = 0


class BudgetStatusEv(Ev):
    type: Literal["budget_status"] = "budget_status"
    cap_ils: float | None = None
    spent_ils: float = 0.0
    usd_to_ils: float = 3.7
    calls: int = 0
    key_spend: dict[str, float] = {}    # per-key accumulated spend ₪ keyed by the safe key id (never the key)
    active_model: str | None = None     # the model of the last Gemini call (live footer / pill)
    active_key_tier: Literal["free", "paid"] | None = None     # tier of the key that call used (free = ₪0, paid = billed)
    active_key_label: str | None = None                        # that key's optional label (never the key)


class IntelligenceProgress(Ev):
    type: Literal["intelligence_progress"] = "intelligence_progress"
    text_he: str
    index: int = 0
    total: int = 0
    current_title: str | None = None    # title of the video being synced (video id until its metadata is fetched)
    model: str | None = None            # the Gemini model in use right now (live)
    item_stage: str | None = None       # Hebrew sub-stage of the current video / step (live, cleared when idle)
    item_percent: int | None = None     # 0-100 progress of the CURRENT video (separate from index/total)
    active_model: str | None = None     # exact model id (local ASR or Gemini) used by the running sub-stage
    active_key_tier: Literal["free", "paid"] | None = None     # key tier of the running Gemini call
    active_key_label: str | None = None


class SyncItemIssue(Model):
    """One video the sync could not read in full: what the yellow warning lists."""
    video_id: str
    title: str
    platform: Literal["youtube", "tiktok", "instagram"]
    reason_code: Literal["video_unavailable", "login_required", "captions_missing", "captions_wrong_language", "captions_unreadable", "rate_limited", "network", "unknown"]
    user_message: str


class VideoTranscriptEv(Ev):
    type: Literal["video_transcript"] = "video_transcript"
    platform: Literal["youtube", "tiktok", "instagram"]
    video_id: str
    target_lang: Literal["he", "en"]
    status: Literal["ok", "missing", "lang_mismatch", "error", "none"]       # none = not checked yet
    lang: str | None = None
    source_kind: Literal["manual", "auto", "embedded", "fallback"] | None = None
    style_only: bool = True
    text: str = ""
    char_count: int = 0
    checked_at: str | None = None


class IntelligenceDone(Ev):
    type: Literal["intelligence_done"] = "intelligence_done"
    he_message: str
    up_to_date: bool = False
    new: int = 0
    failed: int = 0
    written: list[str] = []             # guides regenerated by this run
    warnings: list[str] = []
    errors: list[str] = []
    listing_failed: int = 0             # playlists that could not be read at all (part of `failed`)
    item_issues: list[SyncItemIssue] = []


class IntelligenceFileEv(Ev):
    type: Literal["intelligence_file"] = "intelligence_file"
    name: str
    text: str = ""
    items: list[dict] = []              # `catalog`: {id, platform, title, url, preview, source}
    mtime: float | None = None          # last write of the file (epoch seconds); `catalog` = the newest of the catalogs


AutoSetupStepId = Literal["cleanup", "model", "sync", "insights"]
AutoSetupStepStatus = Literal["pending", "running", "done", "skipped", "error"]


class AutoSetupStepView(Model):
    id: AutoSetupStepId
    label_he: str
    status: AutoSetupStepStatus = "pending"
    detail_he: str = ""


class AutoSetupProgress(Ev):
    type: Literal["auto_setup_progress"] = "auto_setup_progress"
    step: AutoSetupStepId
    step_index: int
    total_steps: int = 4
    text_he: str
    done_bytes: int | None = None
    total_bytes: int | None = None
    done_items: int | None = None
    total_items: int | None = None
    percent: int | None = None
    current_title: str | None = None    # sync step: title of the video being synced
    model: str | None = None            # the Gemini model in use right now (live, AI step)
    item_stage: str | None = None       # Hebrew sub-stage of the current video (live)
    item_percent: int | None = None     # 0-100 progress of the CURRENT video
    active_model: str | None = None     # exact model id (local ASR or Gemini) used by the running sub-stage
    active_key_tier: Literal["free", "paid"] | None = None     # key tier of the running Gemini call
    active_key_label: str | None = None
    steps: list[AutoSetupStepView]


class AutoSetupDone(Ev):
    type: Literal["auto_setup_done"] = "auto_setup_done"
    ok: bool
    he_message: str
    steps: list[AutoSetupStepView]
    cleaned_parts: int = 0
    reset_failures: int = 0
    model_downloaded: bool = False
    synced_new: int = 0
    synced_youtube: int = 0
    synced_tiktok: int = 0
    synced_failed: int = 0
    guides_written: list[str] = []
    rated_count: int = 0
    ai_skipped_no_key: bool = False
    warnings: list[str] = []
    errors: list[str] = []
    item_issues: list[SyncItemIssue] = []


class AssetsMapEv(Ev):
    type: Literal["assets_map"] = "assets_map"
    scope: str
    yaml_text: str
    parsed: dict | None = None
    availability: dict[str, bool] = {}
    errors: list[dict] = []
    is_default: bool = False


class AssetsMapSaved(Ev):
    type: Literal["assets_map_saved"] = "assets_map_saved"
    path: str
    sha256: str


class JobAccepted(Ev):
    type: Literal["job_accepted"] = "job_accepted"
    stages: list[str]
    memory_tier: str
    warnings: list[dict] = []


class StageEv(Ev):
    type: Literal["stage"] = "stage"
    stage: str
    status: Literal["started", "done", "skipped_cached", "failed"]


class Progress(Ev):
    type: Literal["progress"] = "progress"
    stage: str
    percent: float
    eta_sec: int | None = None
    rss_mb: float | None = None
    detail_code: str | None = None
    detail_args: dict = {}
    model: str | None = None                # the active LLM model id while an AI step runs (e.g. a Gemini id)


class LiveThought(Ev):
    """A throttled, human-readable Hebrew sentence about what the engine is doing right now (grey status line)."""
    type: Literal["live_thought"] = "live_thought"
    stage: str
    text_he: str


class Log(Ev):
    type: Literal["log"] = "log"
    level: Literal["info", "warn"] = "info"
    code: str
    args: dict = {}


class Warning_(Ev):
    type: Literal["warning"] = "warning"
    code: str
    args: dict = {}
    severity: Literal["low", "high"] = "low"


class Artifact(Ev):
    type: Literal["artifact"] = "artifact"
    kind: str
    path: str


class JobDone(Ev):
    type: Literal["job_done"] = "job_done"
    outputs: list[dict] = []
    duration_sec: float
    llm_cost_usd: float | None = None


class JobCancelled(Ev):
    type: Literal["job_cancelled"] = "job_cancelled"
    stage: str | None = None


class ErrorEv(Ev):
    type: Literal["error"] = "error"
    code: str
    stage: str | None = None
    retryable: bool = False
    he_message: str
    details: dict = {}
    error_code: str | None = None          # same as `code` (explicit name for the UI's error banner)
    message_he: str | None = None          # same as `he_message`
    technical_detail: str | None = None    # the raw exception / HTTP status, secrets scrubbed (collapsible "technical details")


class Heartbeat(Ev):
    type: Literal["heartbeat"] = "heartbeat"
    rss_mb: float
    ram_free_gb: float | None = None      # live free RAM of the machine (the Processing telemetry; `hardware` is only sent once)
    cpu_threads: int | None = None
    gpu: HardwareProfile | None = None   # the verified GPU / encoder profile (None until the one-time probe has finished)
    encoder: str | None = None            # the H.264 encoder FFmpeg will really use (for example h264_mf), None until probed


Event = Annotated[Union[Hello, Hardware, Ack, Pong, WorkspaceInfo, WorkspaceFound, WorkspaceNotFound, Projects,
                        ProjectCreated, ProjectMetaEv, ProjectScan, SourceDurations, CacheCleaned, ProjectDeleted, DiagnosticsExported, PreviewCacheCleaned, EpisodeMetricsEv, ReviewDataEv, PreviewReady, ModelDownloadEv, ModelsEv, ModelTestEv, InputsSelected, Text, PersonaEv,
                        PersonaValidation, PersonaSaved, InputCopyProgress, InputCopied, MoreShortsProgress, MoreShortsReady, TitlesReady, ShortExamplesEv, ShortImportProgress, ShortImportDone, IntelligenceStatusEv, LearningCatalogEv, BudgetStatusEv, IntelligenceProgress, IntelligenceDone, IntelligenceFileEv, VideoTranscriptEv, AutoSetupProgress, AutoSetupDone, AssetsMapEv, AssetsMapSaved, JobAccepted, StageEv,
                        Progress, LiveThought, Log, Warning_, Artifact, JobDone, JobCancelled, ErrorEv, Heartbeat],
                  Field(discriminator="type")]
EVENT_ADAPTER: TypeAdapter = TypeAdapter(Event)
