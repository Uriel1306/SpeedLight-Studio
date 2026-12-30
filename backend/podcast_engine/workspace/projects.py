"""Project scaffolding, state files, input discovery and output inventory (ARCHITECTURE §3, §6.2)."""
from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import stat
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import root as ws
from ..core import paths, procs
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
    "timecodes_report.txt": "report", "Edit_Sheet_HE.txt": "edit_sheet", "YouTube_Titles_And_Description.txt": "titles", "Shorts_Rationale.md": "shorts_rationale",
    "ColdOpen.mp4": "cold_open", "ColdOpen.srt": "cold_open_srt", "ColdOpen.ass": "cold_open_ass",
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
    root = ws.normalize_path(root)
    ws.ensure_dir(root)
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


_UNSET: Any = object()


def update_meta(project_dir: Path, display_name: str | None, allow_cloud: bool | None, selected_short_example_ids: Any = _UNSET) -> ProjectMeta:
    meta = load_meta(project_dir)
    if display_name is not None and display_name.strip():
        meta = meta.model_copy(update={"display_name": display_name.strip()})
    if allow_cloud is not None:
        meta = meta.model_copy(update={"allow_cloud": allow_cloud})
    if selected_short_example_ids is not _UNSET:
        ids = None if selected_short_example_ids is None else sorted({str(x) for x in selected_short_example_ids})[:200]
        meta = meta.model_copy(update={"selected_short_example_ids": ids})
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


COPY_CHUNK = 8 * 2**20
COPY_HEADROOM = 256 * 2**20                  # never fill the disk to the last byte: ffmpeg caches need room too
YT_VIDEO_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_YT_VID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_URL_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]+:")
_NO_SPACE = ("no space left", "disk full", "not enough space", "there is not enough space")


def is_url(source: str) -> bool:
    """True for URLs (`http://...`); false for local paths including Windows drives (`C:\\...`)."""
    return bool(_URL_SCHEME_RE.match((source or "").strip().strip('"')))


def parse_youtube_video_url(raw: str) -> tuple[str, str]:
    """Validate a single YouTube video URL (even when copied with `&list=...`) -> (video_id, canonical watch URL)."""
    s = (raw or "").strip().strip('"')
    if not s or len(s) > 2048 or any(ord(c) < 32 or c == "\x7f" or c.isspace() for c in s):
        raise EngineError("E_INVALID_ARGUMENT", "קישור ה-YouTube אינו תקין", details={"field": "source"})
    try:
        u = urlparse(s)
        host = (u.hostname or "").lower().rstrip(".")
    except ValueError as e:
        raise EngineError("E_INVALID_ARGUMENT", "קישור ה-YouTube אינו תקין", details={"field": "source"}) from e
    if u.scheme not in ("http", "https") or u.username or u.password or host not in YT_VIDEO_HOSTS:
        raise EngineError("E_INVALID_ARGUMENT", "נתמכים רק קישורים לסרטוני YouTube", details={"field": "source"})
    parts = [p for p in u.path.split("/") if p]
    qs = parse_qs(u.query)
    vid = ""
    if host == "youtu.be":
        vid = parts[0] if parts else ""
    elif parts and parts[0] == "watch":
        vid = (qs.get("v") or [""])[0]
    elif len(parts) >= 2 and parts[0] in ("shorts", "live", "embed"):
        vid = parts[1]
    elif not parts and "v" in qs:
        vid = (qs.get("v") or [""])[0]
    if not _YT_VID_RE.match(vid):
        if (parts and parts[0] == "playlist") or "list" in qs:
            raise EngineError("E_INVALID_ARGUMENT", "יש להדביק קישור לסרטון YouTube בודד (לא לפלייליסט שלם)", details={"field": "source"})
        raise EngineError("E_INVALID_ARGUMENT", "לא נמצא מזהה סרטון תקין בקישור ה-YouTube", details={"field": "source"})
    return vid, f"https://www.youtube.com/watch?v={vid}"


def inside_input(project_dir: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to((Path(project_dir) / "input").resolve())
        return True
    except ValueError:
        return False


def _safe_video_stem(raw_stem: str, fallback: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', " ", raw_stem).strip().lstrip("._~ ").rstrip(". ")
    return paths.sanitize_project_name(cleaned) if cleaned else fallback


def _unique_input_dest(dest_dir: Path, stem: str, suffix: str) -> Path:
    dest = dest_dir / f"{stem}{suffix}"
    i = 2
    while dest.exists():                                     # never overwrite what is already there
        dest = dest_dir / f"{stem} ({i}){suffix}"
        i += 1
    return dest


def import_youtube_video(project_dir: Path, url: str, progress: Any = None, cancel: Any = None, runner: Any = None) -> tuple[str, bool]:
    """Download a single YouTube video (never a whole playlist) as MP4 into `<project>/input/`."""
    from ..core import procs
    from .shorts_library import ytdlp_cmd

    pdir = Path(project_dir)
    vid, canonical = parse_youtube_video_url(url)
    dest_dir = pdir / "input"
    dest_dir.mkdir(parents=True, exist_ok=True)
    free = paths.free_bytes(dest_dir)
    if free < COPY_HEADROOM:
        raise EngineError("E_DISK_SPACE", details={"needed": COPY_HEADROOM, "free": free})
    base = ytdlp_cmd()
    try:
        ffdir = str(Path(procs.find_tool("ffmpeg")).parent)
    except EngineError:
        ffdir = None
    work_dir = studio(pdir) / "cache" / f".yt_{os.getpid()}_{threading.get_ident()}"
    work_dir.mkdir(parents=True, exist_ok=True)
    label = f"YouTube ({vid})"
    if progress is not None:
        progress(0, 0, label)

    def on_line(line: str) -> None:
        if progress is None or not line.startswith("PS_PROG "):
            return
        parts = line.split()
        if len(parts) < 4:
            return
        nums: list[int | None] = []
        for tok in parts[1:4]:
            try:
                val = float(tok)
                nums.append(int(val) if math.isfinite(val) and val >= 0 else None)
            except ValueError:
                nums.append(None)
        dl, tot, est = nums
        if dl is not None:
            progress(dl, tot or est or 0, label)

    fmt_args = ["-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best", "--merge-output-format", "mp4"] if ffdir else ["-f", "best[ext=mp4]/best"]
    cmd = [
        *base,
        "--no-playlist",
        "--no-warnings",
        "--no-config",
        "--newline",
        "--progress",
        "--progress-template",
        "download:PS_PROG %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s",
        "--socket-timeout", "20",
        "--retries", "3",
        *(["--ffmpeg-location", ffdir] if ffdir else []),
        *fmt_args,
        "-o", str(work_dir / "%(title).80s.%(ext)s"),
        "--", canonical,
    ]
    run_fn = runner or procs.run
    try:
        res = run_fn(cmd, cancel=cancel, timeout=3600, check=False, stage="input_copy",
                     on_stdout_line=on_line, on_stderr_line=on_line)
        if res.returncode != 0:
            tail = res.stderr.decode("utf-8", "replace")[-400:]
            if any(m in tail.lower() for m in _NO_SPACE):
                raise EngineError("E_DISK_SPACE", details={"stderr": tail, "technical": tail})
            raise EngineError("E_DOWNLOAD_BLOCKED", details={"returncode": res.returncode, "stderr": tail, "technical": tail})
        files = [p for p in work_dir.iterdir() if p.is_file() and not p.name.endswith((".part", ".ytdl", ".temp"))]
        found = next((p for p in files if p.suffix.lower() == ".mp4"), None) or next((p for p in files if p.suffix.lower() in VIDEO_EXT), None)
        if found is None:
            raise EngineError("E_DOWNLOAD_BLOCKED", details={"reason": "no_file"})
        size = found.stat().st_size
        if size == 0:
            raise EngineError("E_EMPTY_INPUT", details={"path": canonical})
        stem = _safe_video_stem(found.stem, f"youtube_{vid}")
        dest = _unique_input_dest(dest_dir, stem, found.suffix.lower())
        settled_ts = time.time() - 10
        os.utime(found, (settled_ts, settled_ts))
        try:
            os.replace(found, dest)
        except OSError as e:
            raise EngineError("E_DISK_SPACE" if getattr(e, "errno", None) == 28 else "E_WORKSPACE_NOT_WRITABLE", details={"path": str(dest_dir)}) from e
        if progress is not None:
            progress(size, size, dest.name)
        return rel_path(pdir, dest), False
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def import_input_video(project_dir: Path, source: str, progress: Any = None, cancel: Any = None) -> tuple[str, bool]:
    """Make `source` (a local video or a single YouTube video URL) part of `<project>/input/`.
    -> (project-relative path, already_inside). The original local file is never touched."""
    if is_url(source):
        return import_youtube_video(Path(project_dir), source, progress=progress, cancel=cancel)
    pdir = Path(project_dir)
    src = Path(source)
    if not src.is_absolute() or not src.is_file():
        raise EngineError("E_SOURCE_NOT_FOUND", details={"path": source})
    if src.suffix.lower() not in VIDEO_EXT:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "source", "reason": "not_a_video"})
    if inside_input(pdir, src):
        return rel_path(pdir, src), True
    try:
        st0 = src.stat()
    except OSError as e:
        raise EngineError("E_SOURCE_NOT_FOUND", details={"path": source}) from e
    size = st0.st_size
    for ex in (pdir / "input").glob("*"):                    # the same recording picked twice is not copied twice (the copy keeps size + mtime)
        try:
            s2 = ex.stat()
        except OSError:
            continue
        if ex.is_file() and ex.suffix.lower() == src.suffix.lower() and s2.st_size == size and s2.st_mtime_ns == st0.st_mtime_ns:
            return rel_path(pdir, ex), True
    if size == 0:
        raise EngineError("E_EMPTY_INPUT", details={"path": source})
    free = paths.free_bytes(pdir / "input")
    if free < size + COPY_HEADROOM:
        raise EngineError("E_DISK_SPACE", details={"needed": size + COPY_HEADROOM, "free": free})
    dest_dir = pdir / "input"
    name = _safe_video_stem(src.stem, "video")
    dest = _unique_input_dest(dest_dir, name, src.suffix.lower())
    tmp = studio(pdir) / "cache" / (dest.name + ".partial")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    done = 0
    try:
        try:
            fi = open(src, "rb")
        except OSError as e:                                  # locked by a recorder, dropped share, no permission
            raise EngineError("E_SOURCE_NOT_FOUND", details={"path": source, "reason": "unreadable"}) from e
        with fi, open(tmp, "wb") as fo:
            while True:
                if cancel is not None:
                    cancel.check("input_copy")
                buf = fi.read(COPY_CHUNK)
                if not buf:
                    break
                fo.write(buf)
                done += len(buf)
                if progress is not None:
                    progress(done, size, dest.name)
        if done != size:
            raise EngineError("E_EMPTY_INPUT", details={"path": source, "reason": "source_changed"})
        st = src.stat()
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))      # keep the original date (it also counts as "settled" at once)
        os.replace(tmp, dest)
    except OSError as e:
        raise EngineError("E_DISK_SPACE" if getattr(e, "errno", None) == 28 else "E_WORKSPACE_NOT_WRITABLE", details={"path": str(dest_dir)}) from e
    finally:
        tmp.unlink(missing_ok=True)
    return rel_path(pdir, dest), False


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
                                 settled=paths.looks_settled(p, min_age_sec), kind=classify_input(p, project_dir),  # type: ignore[arg-type]
                                 duration_sec=_durations.get((str(p), st.st_size, st.st_mtime))))
    return out


_durations: dict[tuple[str, int, float], float | None] = {}      # (path, size, mtime) -> seconds, None = could not be read


def probe_durations(project_dir: Path, inputs: list[InputFileInfo]) -> list[InputFileInfo]:
    """Read the length of every settled video that was not probed yet (ffprobe: slow, never on the dispatcher thread). -> the inputs whose length is new."""
    found: list[InputFileInfo] = []
    for i in inputs:
        key = (str(resolve_path(project_dir, i.path)), i.size, i.mtime)
        if i.kind != "video" or not i.settled or key in _durations:
            continue
        try:
            sec = float(procs.ffprobe_json(key[0])["format"]["duration"])
        except (EngineError, KeyError, TypeError, ValueError):
            sec = 0.0
        _durations[key] = sec if math.isfinite(sec) and sec > 0 else None
        if _durations[key] is not None:
            found.append(i.model_copy(update={"duration_sec": _durations[key]}))
    return found


def shorts_exported(project_dir: Path) -> int:
    """Exported Short videos only: the .mp4 files of `output/Shorts/`, not their .srt/.ass/.jpg sidecars."""
    d = Path(project_dir) / "output" / "Shorts"
    return len([f for f in d.glob("*.mp4") if f.is_file()]) if d.is_dir() else 0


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
    from ..export import thumbs

    project_dir = Path(project_dir)
    inputs = list_inputs(project_dir)
    outputs = list_outputs(project_dir)
    has_video = any(i.kind == "video" for i in inputs)
    total, cache_b = storage(project_dir)
    if not (studio(project_dir) / "project.json").exists():
        return ProjectSummary(dir=str(project_dir), display_name=project_dir.name, stage="adoptable",
                              inputs=inputs, outputs=outputs, total_bytes=total, cache_bytes=cache_b, shorts_count=shorts_exported(project_dir))
    meta = load_meta(project_dir)
    try:
        state: ProjectState | None = load_state(project_dir)
    except EngineError:
        state = None
    stage, pct = derive_stage(state, has_video)
    locked = ProjectLock(studio(project_dir) / ".lock").read()
    if locked and not ProjectLock._owner_alive(locked):
        locked = None
    missing: list[str] = []
    if state is not None and state.inputs.report is not None and stage in ("ready", "awaiting_input", "transcribed"):
        from ..pipeline import review_data

        missing = review_data.missing_assets(project_dir, state)
    return ProjectSummary(dir=str(project_dir), display_name=meta.display_name, project_id=meta.project_id,
                          missing_assets=missing, created_at=meta.created_at, allow_cloud=meta.allow_cloud, selected_short_example_ids=meta.selected_short_example_ids, stage=stage,  # type: ignore[arg-type]
                          stage_percent=pct, last_error_code=state.last_error.code if state and state.last_error else None,
                          inputs=inputs, outputs=outputs, locked_by=locked,
                          total_bytes=total, cache_bytes=cache_b, thumbnail_path=thumbs.project_thumb_rel(project_dir),
                          shorts_count=shorts_exported(project_dir))


# ----------------------------------------------------------------------------- storage / cache cleanup
def _is_link(p: Path) -> bool:
    """Symlink or Windows junction/reparse point: never followed, never counted, removed as a link only."""
    try:
        st = p.lstat()
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def dir_bytes(root: Path) -> int:
    total = 0
    stack = [Path(root)]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    p = Path(e.path)
                    if _is_link(p):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(p)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


def cache_dir_of(project_dir: Path) -> Path:
    return studio(project_dir) / "cache"


def storage(project_dir: Path) -> tuple[int, int]:
    """(total project bytes, bytes of the scratch cache `.studio/cache/`)."""
    return dir_bytes(Path(project_dir)), dir_bytes(cache_dir_of(project_dir))


# The NLE timelines (xmeml/fcpxml/otio) point at these two files as their A1/V1 media: deleting them would leave the
# editor offline, so cleaning keeps them (they are the only sizeable files that are also deliverable references).
NLE_REFERENCED = frozenset({"audio_48k.wav", "video_cfr.mp4"})


def clean_cache(project_dir: Path) -> int:
    """Delete the heavy scratch in `.studio/cache/` ONLY (conformed video, 48k/16k audio, render work, asset conform).
    `transcript.json`, project metadata, decisions/offset map, reports and `output/` are never touched: the next run
    re-creates whatever a stage needs because its artifacts no longer exist. Returns the bytes freed."""
    cache = cache_dir_of(project_dir)
    if not cache.is_dir() or _is_link(cache):
        return 0
    freed = dir_bytes(cache)
    for child in cache.iterdir():
        if child.name in NLE_REFERENCED and child.is_file() and not _is_link(child):
            freed -= child.stat().st_size
            continue
        try:
            if _is_link(child) or child.is_file():
                child.unlink()
            else:
                shutil.rmtree(child)
        except OSError as e:
            raise EngineError("E_OUTPUT_LOCKED", details={"path": str(child), "message": str(e)[:200]}) from e
    return freed


def delete_project(project_dir: Path) -> int:
    """Remove the whole project folder (a link/junction is unlinked, never followed). Returns the bytes freed."""
    if _is_link(project_dir):
        try:
            os.rmdir(project_dir)
        except OSError:
            project_dir.unlink()
        return 0
    freed = dir_bytes(project_dir)

    def _writable(func, path, _exc):                         # a read-only file (copied media) must not block the delete
        try:
            os.chmod(path, 0o700)
            func(path)
        except OSError as e:
            raise EngineError("E_OUTPUT_LOCKED", details={"path": str(path), "message": str(e)[:200]}) from e
    try:
        shutil.rmtree(project_dir, onerror=_writable)
    except OSError as e:
        raise EngineError("E_OUTPUT_LOCKED", details={"path": str(project_dir), "message": str(e)[:200]}) from e
    return freed


def clean_preview_cache(project_dir: Path) -> int:
    """Delete `.studio/cache/preview` (the rendered preview clips; they are re-made on demand). Returns the bytes freed; a file in use is skipped."""
    d = cache_dir_of(project_dir) / "preview"
    if not d.is_dir() or _is_link(d):
        return 0
    freed = 0
    for f in sorted(d.rglob("*"), reverse=True):
        try:
            if f.is_file() and not _is_link(f):
                n = f.stat().st_size
                f.unlink()
                freed += n
            elif f.is_dir() and not _is_link(f):
                f.rmdir()
        except OSError:
            continue                                         # being played right now: leave it, the next clean gets it
    return freed


def list_projects(root: Path) -> list[ProjectSummary]:
    root = ws.normalize_path(root)
    ws.ensure_dir(root)
    items = []
    for child in sorted(root.iterdir()):
        try:
            if child.name.startswith(".") or paths.is_junk(child.name) or not ws.is_accessible_dir(child):
                continue
            if (child / ".studio" / "project.json").exists() or ws.is_accessible_dir(child / "input"):
                items.append(summarize(child))
        except OSError:
            continue                                         # unreadable junction/cloud placeholder subfolder: keep listing the rest
    return items
