"""NDJSON IPC messages (protocol v1, ARCHITECTURE §6.6). One line = one message = one of these models.

`Command` (UI/Rust -> engine) and `Event` (engine -> UI/Rust) are discriminated unions on `type`; the
generated JSON Schemas of both unions are what the TypeScript types are built from.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import Field, TypeAdapter

from .base import Model
from .state import Mode, ProjectMeta, ProjectSummary, RunSettings, Selection, SummaryStage
from .transcript import Transcript  # noqa: F401  (re-export for schema bundling)

PROTOCOL = 1
MAX_LINE_BYTES = 1_000_000


class Msg(Model):
    v: int = PROTOCOL
    id: str | None = None
    job: str | None = None
    ts: str | None = None


# =============================================================================== commands (-> engine)
class AppDirsPayload(Model):
    root: str | None = None


class Init(Msg):
    type: Literal["init"] = "init"
    gemini_api_key: str | None = None
    anthropic_api_key: str | None = None
    app_dirs: AppDirsPayload | None = None
    locale: str = "he"
    log_level: str = "info"


class SetApiKeys(Msg):
    type: Literal["set_api_keys"] = "set_api_keys"
    gemini_api_key: str | None = None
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


class UpdateProjectMeta(Msg):
    type: Literal["update_project_meta"] = "update_project_meta"
    project_dir: str
    display_name: str | None = None
    allow_cloud: bool | None = None


class ScanProject(Msg):
    type: Literal["scan_project"] = "scan_project"
    project_dir: str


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
    until_stage: str | None = None           # run up to and including this stage (M1: transcribe)
    from_stage: str | None = None
    force: bool = False                      # ignore cache keys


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
                          UpdateProjectMeta, ScanProject, SelectInputs, PreviewText, GetPersona, ValidatePersona,
                          SavePersona, GetAssetsMap, SaveAssetsMap, StartJob, SubmitReview, Cancel, PreviewRequest,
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


class PersonaValidation(Ev):
    type: Literal["persona_validation"] = "persona_validation"
    ok: bool
    errors: list[dict] = []


class PersonaSaved(Ev):
    type: Literal["persona_saved"] = "persona_saved"
    path: str
    sha256: str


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


class Heartbeat(Ev):
    type: Literal["heartbeat"] = "heartbeat"
    rss_mb: float


Event = Annotated[Union[Hello, Hardware, Ack, Pong, WorkspaceInfo, WorkspaceFound, WorkspaceNotFound, Projects,
                        ProjectCreated, ProjectMetaEv, ProjectScan, InputsSelected, Text, PersonaEv,
                        PersonaValidation, PersonaSaved, AssetsMapEv, AssetsMapSaved, JobAccepted, StageEv,
                        Progress, Log, Warning_, Artifact, JobDone, JobCancelled, ErrorEv, Heartbeat],
                  Field(discriminator="type")]
EVENT_ADAPTER: TypeAdapter = TypeAdapter(Event)
