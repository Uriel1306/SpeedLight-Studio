"""Command dispatcher. One `Engine` per process; the IPC read loop calls `handle` for every command.

Rules: the dispatcher thread never blocks on slow work. `start_job` returns an Ack immediately and the job
(including its preflight) runs in a worker thread; `cancel`, `ping` and everything else stay responsive.
"""
from __future__ import annotations

import hashlib
import os
import platform
import sys
import threading
import traceback
from pathlib import Path
from typing import Any, Callable

import psutil

from ..core import hardware, paths
from ..core.atomic import write_bytes_atomic
from ..core.errors import EngineError
from ..core.procs import CancelToken
from ..models import ipc as m
from ..models.assets import validate_assets_text
from ..models.persona import validate_persona_text
from ..models.state import ProjectSummary, Selection
from ..pipeline import jobs
from ..pipeline.rough_cut.lexer import load_report
from ..workspace import projects, root as ws

ENGINE_VERSION = jobs.ENGINE_VERSION
PERSONA_FILE, ASSETS_FILE = "editorial_persona.yaml", "assets_map.yaml"
TEXT_SUFFIXES = {".txt", ".md", ".docx", ".yaml", ".yml", ".json", ".srt"}
MAX_PREVIEW_CHARS = 200_000


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Engine:
    def __init__(self, send: Callable[[dict], None]):
        self._send = send
        self.keys: dict[str, str | None] = {"gemini": None, "anthropic": None}   # memory only, never persisted/logged
        self.roots: list[Path] = []
        self.workspace_id: str | None = None
        self._job_lock = threading.Lock()
        self._job: tuple[str, CancelToken, threading.Thread] | None = None
        self.shutting_down = threading.Event()

    # ---------------------------------------------------------------- plumbing
    def emit(self, type_: str, re: str | None = None, job: str | None = None, **fields: Any) -> None:
        self._send({"type": type_, "re": re, "job": job, **fields})

    def hello(self) -> None:
        self.emit("hello", engine_version=ENGINE_VERSION, pid=os.getpid(),
                  capabilities={"stages": list(jobs.IMPLEMENTED), "protocol": m.PROTOCOL})

    def handle(self, cmd: m.Msg) -> None:
        fn = getattr(self, f"on_{cmd.type}", None)  # type: ignore[attr-defined]
        try:
            if fn is None:
                raise EngineError("E_NOT_IMPLEMENTED", details={"command": cmd.type})  # type: ignore[attr-defined]
            fn(cmd)
        except EngineError as e:
            self.emit("error", re=cmd.id, **e.to_payload())
        except Exception as e:  # noqa: BLE001 - the dispatcher must survive any handler bug
            traceback.print_exc(file=sys.stderr)
            err = EngineError("E_INTERNAL", details={"type": type(e).__name__, "message": str(e)[:300]})
            self.emit("error", re=cmd.id, **err.to_payload())

    def ack(self, cmd: m.Msg, **kw: Any) -> None:
        self.emit("ack", re=cmd.id, **kw)

    def _root(self, root: str | None) -> Path:
        if root:
            p = Path(root)
        elif self.roots:
            p = self.roots[-1]
        else:
            raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": None})
        if not p.is_dir():
            raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": str(p)})
        if p not in self.roots:
            self.roots.append(p)
        return p

    def _project(self, project_dir: str) -> Path:
        p = Path(project_dir)
        if not (p / ".studio" / "project.json").exists() and not (p / "input").is_dir():
            raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": project_dir})
        return p

    # ---------------------------------------------------------------- lifecycle
    def on_init(self, c: m.Init) -> None:
        if c.app_dirs and c.app_dirs.root:
            os.environ["PODCASTSTUDIO_HOME"] = c.app_dirs.root
        paths.inject_truststore()
        self.keys.update(gemini=c.gemini_api_key, anthropic=c.anthropic_api_key)
        paths.app_dirs().ensure()
        prof, plan = hardware.profile(), hardware.current_plan()
        self.emit("hardware", re=c.id, ram_total_gb=prof.ram_total_gb, ram_free_gb=round(plan.ram_free_gb, 2),
                  memory_tier=plan.tier.value, cpu=platform.processor() or None, gpu=None, asr_device=prof.device,
                  compute_type=prof.compute_type,
                  warnings=[{"code": w, "args": {"ram_free_gb": round(plan.ram_free_gb, 2)}} for w in plan.warnings])

    def on_set_api_keys(self, c: m.SetApiKeys) -> None:
        self.keys.update(gemini=c.gemini_api_key, anthropic=c.anthropic_api_key)
        self.ack(c)

    def on_ping(self, c: m.Ping) -> None:
        self.emit("pong", re=c.id)

    def on_shutdown(self, c: m.Shutdown) -> None:
        self.cancel_active()
        self.ack(c)
        self.shutting_down.set()

    # ---------------------------------------------------------------- workspace / projects
    def on_workspace_connect(self, c: m.WorkspaceConnect) -> None:
        info = ws.connect(c.path, c.expected_workspace_id, c.create_marker)
        self.roots = [r for r in self.roots if r != info.path] + [info.path]
        self.workspace_id = info.workspace_id
        self.emit("workspace_info", re=c.id, path=str(info.path), workspace_id=info.workspace_id,
                  marker_present=info.marker_present, created_marker=info.created_marker)

    def on_workspace_locate(self, c: m.WorkspaceLocate) -> None:
        found = ws.locate(c.workspace_id, [Path(r) for r in c.search_roots] if c.search_roots else None)
        if found is None:
            self.emit("workspace_not_found", re=c.id, workspace_id=c.workspace_id)
        else:
            self.emit("workspace_found", re=c.id, path=str(found), workspace_id=c.workspace_id)

    def on_list_projects(self, c: m.ListProjects) -> None:
        root = self._root(c.root)
        self.emit("projects", re=c.id, root=str(root),
                  items=[s.model_dump(mode="json") for s in projects.list_projects(root)])

    def on_create_project(self, c: m.CreateProject) -> None:
        root = self._root(c.root)
        pdir, meta = projects.create_project(root, c.display_name, ws.read_marker(root) and ws.read_marker(root)["workspace_id"])
        self.emit("project_created", re=c.id, dir=str(pdir), project_id=meta.project_id, meta=meta.model_dump(mode="json"))

    def on_update_project_meta(self, c: m.UpdateProjectMeta) -> None:
        meta = projects.update_meta(self._project(c.project_dir), c.display_name, c.allow_cloud)
        self.emit("project_meta", re=c.id, meta=meta.model_dump(mode="json"))

    def on_scan_project(self, c: m.ScanProject) -> None:
        s: ProjectSummary = projects.summarize(self._project(c.project_dir))
        self.emit("project_scan", re=c.id, summary=s.model_dump(mode="json"))

    def on_select_inputs(self, c: m.SelectInputs) -> None:
        sel = projects.select_inputs(self._project(c.project_dir),
                                     Selection(video=c.video, audio=c.audio, audio_stream=c.audio_stream, report=c.report))
        self.emit("inputs_selected", re=c.id, selection=sel.model_dump(mode="json"))

    def on_preview_text(self, c: m.PreviewText) -> None:
        p = Path(c.path).resolve()
        if not any(_inside(p, r.resolve()) for r in self.roots) or p.suffix.lower() not in TEXT_SUFFIXES or not p.is_file():
            raise EngineError("E_PATH_POLICY", details={"path": c.path})
        text = load_report(p) if p.suffix.lower() == ".docx" else p.read_text(encoding="utf-8-sig", errors="replace")
        self.emit("text", re=c.id, path=str(p), content=text[:MAX_PREVIEW_CHARS])

    # ---------------------------------------------------------------- persona / assets
    def _profile_path(self, scope: str, name: str) -> Path:
        if scope == "app":
            return paths.app_dirs().profiles / name
        return projects.studio(self._project(scope)) / name

    def _read_profile(self, scope: str, name: str) -> tuple[str, bool]:
        p = self._profile_path(scope, name)
        if p.exists():
            return p.read_text(encoding="utf-8-sig"), False
        example = paths.bundled_profiles_dir() / name.replace(".yaml", ".example.yaml")
        return example.read_text(encoding="utf-8-sig"), True

    def on_get_persona(self, c: m.GetPersona) -> None:
        text, default = self._read_profile(c.scope, PERSONA_FILE)
        persona, errors = validate_persona_text(text)
        self.emit("persona", re=c.id, scope=c.scope, yaml_text=text, is_default=default, errors=errors,
                  parsed=persona.model_dump(mode="json") if persona else None)

    def on_validate_persona(self, c: m.ValidatePersona) -> None:
        persona, errors = validate_persona_text(c.yaml_text)
        self.emit("persona_validation", re=c.id, ok=persona is not None and not errors, errors=errors)

    def on_save_persona(self, c: m.SavePersona) -> None:
        persona, errors = validate_persona_text(c.yaml_text)
        if persona is None or errors:
            raise EngineError("E_PERSONA_INVALID", details={"errors": errors})
        data = c.yaml_text.encode("utf-8")
        p = self._profile_path(c.scope, PERSONA_FILE)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_bytes_atomic(p, data)
        self.emit("persona_saved", re=c.id, path=str(p), sha256=_sha(data))

    def _assets_base(self, scope: str) -> Path:
        return paths.app_dirs().root if scope == "app" else Path(scope)

    def on_get_assets_map(self, c: m.GetAssetsMap) -> None:
        text, default = self._read_profile(c.scope, ASSETS_FILE)
        amap, errors, avail = validate_assets_text(text, self._assets_base(c.scope))
        self.emit("assets_map", re=c.id, scope=c.scope, yaml_text=text, is_default=default, errors=errors,
                  availability=avail, parsed=amap.model_dump(mode="json") if amap else None)

    def on_save_assets_map(self, c: m.SaveAssetsMap) -> None:
        amap, errors, _ = validate_assets_text(c.yaml_text, self._assets_base(c.scope))
        if amap is None or errors:
            raise EngineError("E_ASSETS_INVALID", details={"errors": errors})
        data = c.yaml_text.encode("utf-8")
        p = self._profile_path(c.scope, ASSETS_FILE)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_bytes_atomic(p, data)
        self.emit("assets_map_saved", re=c.id, path=str(p), sha256=_sha(data))

    # ---------------------------------------------------------------- jobs
    def on_start_job(self, c: m.StartJob) -> None:
        pdir = self._project(c.project_dir)
        with self._job_lock:
            if self._job is not None and self._job[2].is_alive():
                raise EngineError("E_BUSY")
            lock = jobs.lock_for(pdir)
            lock.acquire()                                   # E_PROJECT_LOCKED if another process owns it
            job_id = c.id or f"job-{os.getpid()}-{int(threading.get_ident())}"
            token = CancelToken()

            def work() -> None:
                try:
                    jobs.execute_job(pdir, job_id=job_id, cancel=token, mode=c.mode, settings=c.settings,
                                     until=c.until_stage, from_stage=c.from_stage, force=c.force, keys=dict(self.keys),
                                     emit=lambda t, **kw: self.emit(t, job=job_id, re=c.id, **kw))
                finally:
                    lock.release()

            self._job = (job_id, token, jobs.run_in_thread(work))
        self.emit("ack", re=c.id, job=job_id)

    def cancel_active(self) -> bool:
        with self._job_lock:
            job = self._job
        if job and job[2].is_alive():
            job[1].cancel()
            return True
        return False

    def on_cancel(self, c: m.Cancel) -> None:
        self.cancel_active()
        self.ack(c)

    def on_submit_review(self, c: m.SubmitReview) -> None:
        raise EngineError("E_NOT_IMPLEMENTED", details={"command": "submit_review"})

    def on_preview_request(self, c: m.PreviewRequest) -> None:
        raise EngineError("E_NOT_IMPLEMENTED", details={"command": "preview_request"})

    def join_job(self, timeout: float | None = None) -> None:
        job = self._job
        if job:
            job[2].join(timeout)


def _inside(p: Path, root: Path) -> bool:
    try:
        p.relative_to(root)
        return True
    except ValueError:
        return False
