"""Project scaffolding, state files, input discovery and output inventory (ARCHITECTURE §3, §6.2)."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from ..core import paths
from ..core.atomic import ProjectLock, read_json, write_json_atomic
from ..core.errors import EngineError
from ..core.ids import new_ulid
from ..models.state import (FileFingerprint, InputFileInfo, OutputFileInfo, ProjectMeta, ProjectState, ProjectSummary,
                            Selection, SourceFile, STAGES)

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".m4v", ".avi", ".webm", ".mxf"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".aif", ".aiff", ".ogg"}
REPORT_EXT = {".docx", ".txt", ".rtf"}
OUTPUT_KINDS = {
    "Full_Podcast_Clean.mp4": "master", "Full_Podcast_Clean.srt": "srt_full",
    "Full_Podcast_Transcript.txt": "transcript_txt", "Edit_Timeline_Premiere.xml": "xmeml",
    "Edit_Timeline.fcpxml": "fcpxml", "Edit_Timeline.otio": "otio", "Markers_Resolve.edl": "edl_markers",
    "timecodes_report.txt": "report",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def studio(project_dir: Path) -> Path:
    return Path(project_dir) / ".studio"


def now_utc_iso() -> str:
    return now_iso()


# ----------------------------------------------------------------------------- meta / state files
def load_meta(project_dir: Path) -> ProjectMeta:
    try:
        return ProjectMeta.model_validate(read_json(studio(project_dir) / "project.json"))
    except FileNotFoundError as e:
        raise EngineError("E_SOURCE_NOT_FOUND", "תיקיית הפרויקט אינה פרויקט תקין", details={"dir": str(project_dir)}) from e


def save_meta(project_dir: Path, meta: ProjectMeta) -> None:
    write_json_atomic(studio(project_dir) / "project.json", meta.model_dump(mode="json"))


def load_state(project_dir: Path) -> ProjectState:
    path = studio(project_dir) / "state.json"
    try:
        state = ProjectState.model_validate(read_json(path))
    except FileNotFoundError:
        state = ProjectState(project_id=load_meta(project_dir).project_id)
    meta = load_meta(project_dir)
    if state.project_id != meta.project_id:
        raise EngineError("E_STATE_CORRUPT", details={"reason": "project_id mismatch"})
    return state


def save_state(project_dir: Path, state: ProjectState) -> None:
    write_json_atomic(studio(project_dir) / "state.json", state.model_dump(mode="json"))


# ----------------------------------------------------------------------------- create / adopt
def create_project(root: Path, display_name: str, workspace_id: str | None = None) -> tuple[Path, ProjectMeta]:
    root = Path(root)
    if not root.is_dir():
        raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": str(root)})
    pdir = paths.unique_dir(root, paths.sanitize_project_name(display_name))
    try:
        for sub in ("input", "input/inserts", "output", ".studio", ".studio/logs", ".studio/cache"):
            (pdir / sub).mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise EngineError("E_WORKSPACE_NOT_WRITABLE", details={"path": str(root)}) from e
    meta = ProjectMeta(project_id=new_ulid(), display_name=display_name.strip() or pdir.name, created_at=now_iso(),
                       workspace_id=workspace_id)
    save_meta(pdir, meta)
    state = ProjectState(project_id=meta.project_id)
    state.workspace.workspace_id = workspace_id
    save_state(pdir, state)
    paths.set_hidden(studio(pdir))
    return pdir, meta


def update_meta(project_dir: Path, display_name: str | None, allow_cloud: bool | None) -> ProjectMeta:
    meta = load_meta(project_dir)
    if display_name is not None and display_name.strip():
        meta = meta.model_copy(update={"display_name": display_name.strip()})
    if allow_cloud is not None:
        meta = meta.model_copy(update={"allow_cloud": allow_cloud})
    save_meta(project_dir, meta)
    return meta


# ----------------------------------------------------------------------------- fingerprints / selection
def fingerprint(path: Path, chunk: int = 16 * 2**20) -> FileFingerprint:
    st = path.stat()
    h = hashlib.sha256()
    h.update(str(st.st_size).encode())
    with open(path, "rb") as f:
        h.update(f.read(chunk))
        if st.st_size > chunk:
            f.seek(max(chunk, st.st_size - chunk))
            h.update(f.read(chunk))
    return FileFingerprint(size=st.st_size, mtime_ns=st.st_mtime_ns, head_tail_sha256=h.hexdigest())


def rel_path(project_dir: Path, p: Path) -> str:
    try:
        return p.resolve().relative_to(Path(project_dir).resolve()).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def resolve_path(project_dir: Path, p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else Path(project_dir) / q


def classify_input(p: Path, project_dir: Path) -> str:
    ext = p.suffix.lower()
    try:
        rel = p.relative_to(Path(project_dir) / "input")
    except ValueError:
        rel = p
    if "inserts" in rel.parts[:-1]:
        return "insert"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in REPORT_EXT:
        return "report"
    return "other"


def list_inputs(project_dir: Path, min_age_sec: float = 5.0) -> list[InputFileInfo]:
    base = Path(project_dir) / "input"
    out: list[InputFileInfo] = []
    if not base.is_dir():
        return out
    for p in sorted(base.rglob("*")):
        if not p.is_file() or paths.is_junk(p.name):
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        out.append(InputFileInfo(name=p.name, path=rel_path(project_dir, p), size=st.st_size, mtime=st.st_mtime,
                                 settled=paths.looks_settled(p, min_age_sec), kind=classify_input(p, project_dir)))  # type: ignore[arg-type]
    return out


def list_outputs(project_dir: Path) -> list[OutputFileInfo]:
    base = Path(project_dir) / "output"
    out: list[OutputFileInfo] = []
    if not base.is_dir():
        return out
    for p in sorted(base.rglob("*")):
        if not p.is_file() or paths.is_junk(p.name) or p.name.endswith(".partial") or p.name.startswith("."):
            continue
        st = p.stat()
        rel = p.relative_to(base)
        kind = "short" if rel.parts[0] == "Shorts" else OUTPUT_KINDS.get(p.name, "other")
        out.append(OutputFileInfo(name=p.name, path=rel_path(project_dir, p), size=st.st_size, mtime=st.st_mtime, kind=kind))
    return out


def select_inputs(project_dir: Path, sel: Selection) -> Selection:
    state = load_state(project_dir)
    for rel in [*sel.video, *sel.audio, *([sel.report] if sel.report else [])]:
        if not resolve_path(project_dir, rel).is_file():
            raise EngineError("E_SOURCE_NOT_FOUND", details={"path": rel})
    write_json_atomic(studio(project_dir) / "selection.json", sel.model_dump(mode="json"))
    state.inputs.video = [SourceFile(path=v, fingerprint=fingerprint(resolve_path(project_dir, v))) for v in sel.video]
    state.inputs.audio = [SourceFile(path=a, fingerprint=fingerprint(resolve_path(project_dir, a))) for a in sel.audio]
    state.inputs.audio_stream = sel.audio_stream
    from ..models.state import ReportRef

    state.inputs.report = ReportRef(path=sel.report) if sel.report else None
    save_state(project_dir, state)
    return sel


def auto_select_inputs(project_dir: Path) -> Selection | None:
    """Pick the first settled video (and report) from input/ when the user has not selected anything."""
    infos = [i for i in list_inputs(project_dir, 0.0) if i.kind in ("video", "report")]
    vids = [i.path for i in infos if i.kind == "video"]
    if not vids:
        return None
    reports = [i.path for i in infos if i.kind == "report"]
    return Selection(video=vids[:1], report=reports[0] if reports else None)


# ----------------------------------------------------------------------------- summaries
def derive_stage(state: ProjectState | None, has_video: bool) -> tuple[str, float | None]:
    if state is None:
        return ("ready" if has_video else "awaiting_input"), None
    if state.last_error is not None and any(s.status == "failed" for s in state.stages.values()):
        return "failed", None
    for name in STAGES:
        st = state.stages[name]
        if st.status == "running":
            pct = (st.progress or {}).get("percent")
            return name, pct
    if state.stages["export"].status == "done":
        return "done", None
    if state.stages["decide"].status == "done" and state.stages["review"].status != "approved":
        return "awaiting_review", None
    if state.stages["transcribe"].status == "done" and state.stages["decide"].status != "done":
        return "transcribed", None
    if any(state.stages[s].status == "done" for s in STAGES):
        last = max((i for i, s in enumerate(STAGES) if state.stages[s].status in ("done", "approved")), default=-1)
        return STAGES[min(last + 1, len(STAGES) - 1)], None
    return ("ready" if has_video else "awaiting_input"), None


def summarize(project_dir: Path) -> ProjectSummary:
    project_dir = Path(project_dir)
    inputs = list_inputs(project_dir)
    outputs = list_outputs(project_dir)
    has_video = any(i.kind == "video" for i in inputs)
    if not (studio(project_dir) / "project.json").exists():
        return ProjectSummary(dir=str(project_dir), display_name=project_dir.name, stage="adoptable",
                              inputs=inputs, outputs=outputs)
    meta = load_meta(project_dir)
    try:
        state: ProjectState | None = load_state(project_dir)
    except EngineError:
        state = None
    stage, pct = derive_stage(state, has_video)
    locked = ProjectLock(studio(project_dir) / ".lock").read()
    if locked and not ProjectLock._owner_alive(locked):
        locked = None
    return ProjectSummary(dir=str(project_dir), display_name=meta.display_name, project_id=meta.project_id,
                          created_at=meta.created_at, allow_cloud=meta.allow_cloud, stage=stage,  # type: ignore[arg-type]
                          stage_percent=pct, last_error_code=state.last_error.code if state and state.last_error else None,
                          inputs=inputs, outputs=outputs, locked_by=locked)


def list_projects(root: Path) -> list[ProjectSummary]:
    root = Path(root)
    if not root.is_dir():
        raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": str(root)})
    items = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith(".") or paths.is_junk(child.name):
            continue
        if (child / ".studio" / "project.json").exists() or (child / "input").is_dir():
            items.append(summarize(child))
    return items
