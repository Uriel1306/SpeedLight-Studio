"""Command dispatcher. One `Engine` per process; the IPC read loop calls `handle` for every command.

Rules: the dispatcher thread never blocks on slow work. `start_job` returns an Ack immediately and the job
(including its preflight) runs in a worker thread; `cancel`, `ping` and everything else stay responsive.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

import psutil

from ..core import hardware, paths
from ..core.atomic import write_bytes_atomic
from ..core.errors import Cancelled, EngineError
from ..core.log import log, register_secret, technical
from ..core.procs import CancelToken
from ..models import ipc as m
from ..models.assets import validate_assets_text
from ..models.persona import validate_persona_text
from ..models.state import ProjectSummary, Selection
from ..pipeline import jobs
from ..pipeline.rough_cut.lexer import load_report
from ..workspace import profiles, projects, root as ws

ENGINE_VERSION = jobs.ENGINE_VERSION
PERSONA_FILE, ASSETS_FILE = "editorial_persona.yaml", "assets_map.yaml"
TEXT_SUFFIXES = {".txt", ".md", ".docx", ".yaml", ".yml", ".json", ".srt"}
MAX_PREVIEW_CHARS = 200_000


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Engine:
    def __init__(self, send: Callable[[dict], None]):
        self._send = send
        from ..intelligence import budget as _budget

        _budget.set_listener(self._emit_budget)
        self.keys: dict[str, str | None] = {"gemini": None, "gemini_free": None, "gemini_paid": None, "anthropic": None}   # memory only, never persisted/logged
        self.gemini_entries: list[dict[str, str]] = []                      # typed `gemini_keys` list (empty = legacy slots above are in use)
        self.roots: list[Path] = []
        self.log_dir: Path | None = None                    # the shell's log folder, from `init.app_dirs.logs`
        self.connected: list[Path] = []                     # ONLY workspace_connect adds here: the read-only file viewer is scoped to it
        self.workspace_id: str | None = None
        self._job_lock = threading.Lock()
        self._beat = time.monotonic()
        self.stall_sec = 600.0                               # a background intelligence job with no progress for this long is declared stuck
        self.watch_poll_sec = 5.0
        self._preview_tok: CancelToken | None = None         # latest preview wins; older ffmpeg is killed
        self._cleaning: set[str] = set()                     # projects whose cache is being deleted (same-process exclusion)
        self._download: tuple[CancelToken, threading.Thread] | None = None
        self._import: tuple[CancelToken, threading.Thread] | None = None      # Shorts-library import
        self._job: tuple[str, CancelToken, threading.Thread] | None = None
        self._job_dir: str | None = None                     # project of the run in `_job` (delete_project refuses it)
        self.shutting_down = threading.Event()

    # ---------------------------------------------------------------- plumbing
    def emit(self, type_: str, re: str | None = None, job: str | None = None, **fields: Any) -> None:
        if type_ in ("intelligence_progress", "auto_setup_progress", "model_download"):
            self._beat = time.monotonic()                   # heartbeat the stall watchdog reads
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
            if e.code != "E_CANCELLED":
                log("ipc", f"command {cmd.type} failed: {e.code}", level="ERROR", exc=e, details=e.details.get("technical") or e.details)
            self.emit("error", re=cmd.id, **e.to_payload())
        except Exception as e:  # noqa: BLE001 - the dispatcher must survive any handler bug
            log("ipc", f"command {cmd.type} crashed", level="ERROR", exc=e)
            err = EngineError("E_INTERNAL", details={"type": type(e).__name__, "message": self._scrub(str(e))[:300], "technical": technical(e)})
            self.emit("error", re=cmd.id, **err.to_payload())

    def _scrub(self, text: str) -> str:
        """Never let a key reach stderr or a UI error: an SDK exception can echo a request that carried one."""
        for k in (*self.keys.values(), *(e["key"] for e in self.gemini_entries)):
            if k and len(k) >= 8:
                text = text.replace(k, "***")
        return text

    def ack(self, cmd: m.Msg, **kw: Any) -> None:
        self.emit("ack", re=cmd.id, **kw)

    def _root(self, root: str | None) -> Path:
        if root:
            p = ws.normalize_path(root)
        elif self.roots:
            p = self.roots[-1]
        else:
            raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": None})
        ws.ensure_dir(p)
        if p not in self.roots:
            self.roots.append(p)
        return p

    def _project(self, project_dir: str) -> Path:
        p = ws.normalize_path(project_dir)
        if not (p / ".studio" / "project.json").exists() and not ws.is_accessible_dir(p / "input"):
            raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": project_dir})
        return p

    # ---------------------------------------------------------------- lifecycle
    def on_init(self, c: m.Init) -> None:
        if c.app_dirs and c.app_dirs.root:
            os.environ["PODCASTSTUDIO_HOME"] = c.app_dirs.root
        if c.app_dirs and c.app_dirs.logs:
            self.log_dir = Path(c.app_dirs.logs)
        paths.inject_truststore()
        self.keys.update(gemini=c.gemini_api_key, gemini_free=c.gemini_free_api_key, gemini_paid=c.gemini_paid_api_key, anthropic=c.anthropic_api_key)
        if c.gemini_keys:
            self._set_gemini_entries(self._clean_entries(c.gemini_keys))
        self._register_secrets()
        paths.app_dirs().ensure()
        prof, plan = hardware.profile(), hardware.current_plan()
        self.emit("hardware", re=c.id, ram_total_gb=prof.ram_total_gb, ram_free_gb=round(plan.ram_free_gb, 2),
                  memory_tier=plan.tier.value, cpu=platform.processor() or None, gpu=None, asr_device=prof.device,
                  compute_type=prof.compute_type,
                  warnings=[{"code": w, "args": {"ram_free_gb": round(plan.ram_free_gb, 2)}} for w in plan.warnings])

    def on_set_api_keys(self, c: m.SetApiKeys) -> None:
        from ..intelligence.llm_client import gemini_keys, invalidate_model_cache

        clean = lambda v: (v or "").strip() or None                  # noqa: E731
        entries = self._clean_entries(c.gemini_keys)                 # raises on an empty key
        free, paid = gemini_keys({"gemini": clean(c.gemini_api_key), "gemini_free": clean(c.gemini_free_api_key), "gemini_paid": clean(c.gemini_paid_api_key)})
        if not entries and not free and not paid and not clean(c.anthropic_api_key):
            raise EngineError("E_INVALID_ARGUMENT", he_message="יש להזין לפחות מפתח Gemini אחד: חינמי (ללא חיוב) או בתשלום (עם חיוב)",
                              details={"field": "gemini_free_api_key"})
        old = {e["key"] for e in self.active_gemini_keys()}
        if entries:
            self._set_gemini_entries(entries)
            self.keys["anthropic"] = c.anthropic_api_key
        else:
            self.gemini_entries = []
            new_typed = clean(c.gemini_free_api_key) or clean(c.gemini_paid_api_key)
            self.keys.update(gemini=None if new_typed else free, gemini_free=clean(c.gemini_free_api_key), gemini_paid=clean(c.gemini_paid_api_key),
                             anthropic=c.anthropic_api_key)        # a lone legacy key stays in its own slot (untyped, as before); typed keys retire it
        self._register_secrets()
        new = list(dict.fromkeys(e["key"] for e in self.active_gemini_keys()))   # one entry per distinct key fingerprint
        for o in old - set(new):
            invalidate_model_cache("gemini", key=o)                 # only the changed key's list: the other keys keep their own 30-minute cache
        self._discover_models_async([k for k in new if k not in old])
        self.ack(c)

    def _register_secrets(self) -> None:
        """Every loaded/received key goes into the global log scrubber right away (typed list, legacy slots, anthropic)."""
        for k in (*(e["key"] for e in self.gemini_entries), *self.keys.values()):
            register_secret(k)

    @staticmethod
    def _clean_entries(entries: list[m.GeminiKeyEntry]) -> list[dict[str, str]]:
        from ..intelligence import budget as _budget

        out = []
        for i, e in enumerate(entries):
            if not e.key.strip():
                raise EngineError("E_INVALID_ARGUMENT", he_message="מפתח Gemini ריק: מלאו את המפתח או הסירו את השורה",
                                  details={"field": f"gemini_keys[{i}].key"})
            out.append({"id": e.id, "key": e.key.strip(), "tier": e.tier, "label": e.label,
                        "cap_ils": _budget.normalize_key_cap(e.tier, e.cap_ils, f"gemini_keys[{i}].cap_ils")})
        return out

    def _set_gemini_entries(self, entries: list[dict[str, str]]) -> None:
        """Typed list is the source of truth; the legacy slots mirror the first free / paid entry until runtime rotation uses the list."""
        self.gemini_entries = entries
        first = lambda t: next((e["key"] for e in entries if e["tier"] == t), None)     # noqa: E731
        self.keys.update(gemini=None, gemini_free=first("free"), gemini_paid=first("paid"))

    def active_gemini_keys(self) -> list[dict[str, str]]:
        """The typed list, else one entry per saved legacy key (`gemini_api_key` stays untyped: `legacy: "1"`, billed by model name as before)."""
        if self.gemini_entries:
            return list(self.gemini_entries)
        out = [{"id": f"legacy-{t}", "key": k, "tier": t, "label": ""} for t, k in (("free", self.keys.get("gemini_free")), ("paid", self.keys.get("gemini_paid"))) if k]
        if self.keys.get("gemini"):
            out.append({"id": "legacy", "key": self.keys["gemini"], "tier": "free", "label": "", "legacy": "1"})
        return out

    def _client_keys(self) -> dict:
        """A copy of the keys for a client/job: the legacy slots plus the typed `gemini_keys` list (what key rotation walks)."""
        return {**self.keys, "gemini_keys": list(self.gemini_entries)}

    def gemini_key_status(self) -> list[dict[str, str]]:
        """Masked metadata only: never the raw key."""
        return [{"id": e["id"], "tier": e["tier"], "label": e["label"], "last4": e["key"][-4:], "cap_ils": e.get("cap_ils")} for e in self.active_gemini_keys()]

    def _discover_models_async(self, new_keys: list[str]) -> None:
        """Warm the live model list of each new Gemini key (one list call, no user data); failures are silent: the first real call re-discovers."""
        if not new_keys:
            return

        def run() -> None:
            from ..intelligence.llm_client import make_client

            for key in new_keys:
                try:
                    make_client("gemini", "list", allow_cloud=True, keys={"gemini_free": key}, cache_dir=None).list_models()
                except Exception as e:  # noqa: BLE001
                    log("ipc", f"background model discovery skipped: {getattr(e, 'code', type(e).__name__)}", level="WARN")
        threading.Thread(target=run, name="discover_models", daemon=True).start()

    def on_ping(self, c: m.Ping) -> None:
        self.emit("pong", re=c.id)

    def on_shutdown(self, c: m.Shutdown) -> None:
        self.cancel_active()
        if self._preview_tok is not None:
            self._preview_tok.cancel()
        if self._download is not None:
            self._download[0].cancel()
        imp = self._import
        if imp is not None:
            imp[0].cancel()
        self.ack(c)
        self.shutting_down.set()

    # ---------------------------------------------------------------- workspace / projects
    def on_workspace_connect(self, c: m.WorkspaceConnect) -> None:
        info = ws.connect(c.path, c.expected_workspace_id, c.create_marker)
        self.roots = [r for r in self.roots if r != info.path] + [info.path]
        self.connected = [r for r in self.connected if r != info.path] + [info.path]
        self.workspace_id = info.workspace_id
        self.emit("workspace_info", re=c.id, path=str(info.path), workspace_id=info.workspace_id,
                  marker_present=info.marker_present, created_marker=info.created_marker,
                  cloud_sync=ws.cloud_sync_provider(info.path))

    def on_workspace_locate(self, c: m.WorkspaceLocate) -> None:
        found = ws.locate(c.workspace_id, [Path(r) for r in c.search_roots] if c.search_roots else None)
        if found is None:
            self.emit("workspace_not_found", re=c.id, workspace_id=c.workspace_id)
        else:
            self.emit("workspace_found", re=c.id, path=str(found), workspace_id=c.workspace_id)

    def on_list_projects(self, c: m.ListProjects) -> None:
        if not c.root and not self.roots:                    # app boot, before any workspace is connected: an empty list, not an error
            self.emit("projects", re=c.id, root="", items=[])
            return
        root = self._root(c.root)
        self.emit("projects", re=c.id, root=str(root),
                  items=[s.model_dump(mode="json") for s in projects.list_projects(root)])

    def on_create_project(self, c: m.CreateProject) -> None:
        root = self._root(c.root)
        pdir, meta = projects.create_project(root, c.display_name, ws.read_marker(root) and ws.read_marker(root)["workspace_id"])
        self.emit("project_created", re=c.id, dir=str(pdir), project_id=meta.project_id, meta=meta.model_dump(mode="json"))

    def on_import_input_video(self, c: m.ImportInputVideo) -> None:
        pdir = self._project(c.project_dir)
        url_mode = projects.is_url(c.source)
        if url_mode:
            projects.parse_youtube_video_url(c.source)       # fail fast, on the dispatcher thread
        else:
            src = Path(c.source)
            if not src.is_absolute() or not src.is_file():
                raise EngineError("E_SOURCE_NOT_FOUND", details={"path": c.source})
        phase = "download" if url_mode else "copy"
        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or self._cleaning or (self._import is not None and self._import[1].is_alive()):
                raise EngineError("E_BUSY")
            token = CancelToken()

            def work() -> None:
                last = [0.0]

                def prog(done: int, total: int, name: str) -> None:
                    if time.monotonic() - last[0] > 0.2 or (total > 0 and done >= total) or done == 0:
                        last[0] = time.monotonic()
                        self.emit("input_copy_progress", re=c.id, project_dir=str(pdir), name=name, copied_bytes=done, total_bytes=total, phase=phase)
                rel, inside = projects.import_input_video(pdir, c.source, progress=prog, cancel=token)      # the slot is judged by is_alive(), never nulled (cancel/shutdown read it from another thread)
                self.emit("input_copied", re=c.id, project_dir=str(pdir), path=rel, already_inside=inside,
                          summary=projects.summarize(pdir).model_dump(mode="json"))
            work.cmd_id = c.id                              # type: ignore[attr-defined]
            t = threading.Thread(target=lambda: self._run_guarded(work), name="input-copy", daemon=True)
            self._import = (token, t)
            t.start()
        self.ack(c)

    def _more_shorts(self, c: Any, pdir: Path, body: Callable[[Any], tuple[list[dict], bool]], event: str = "more_shorts_ready") -> None:
        """Runs in the job slot (excludes start_job / clean-cache / imports; `cancel` stops it) but emits its own events only."""
        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or self._cleaning or (self._import is not None and self._import[1].is_alive()):
                raise EngineError("E_BUSY")
            if self._download is not None and self._download[1].is_alive():
                raise EngineError("E_BUSY", details={"reason": "model_download"})
            lock = jobs.lock_for(pdir)
            lock.acquire()
            token = CancelToken()
            job_id = c.id or f"more-{os.getpid()}-{int(threading.get_ident())}"

            def work() -> None:
                try:
                    ctx = jobs.open_context(pdir, job_id=job_id, emit=lambda t, **kw: self.emit(t, re=c.id, **kw), cancel=token, keys=self._client_keys())
                    shorts, rendered = body(ctx)
                    self.emit(event, re=c.id, project_dir=str(pdir), shorts=shorts, rendered=rendered,
                              summary=projects.summarize(pdir).model_dump(mode="json"))
                finally:
                    lock.release()
            work.cmd_id = c.id                              # type: ignore[attr-defined]
            try:
                self._job = (job_id, token, jobs.run_in_thread(lambda: self._run_guarded(work)))
                self._job_dir = str(pdir)
            except BaseException:
                lock.release()                              # the worker never started: it cannot release the lock itself
                raise
        self.ack(c)

    def on_generate_more_shorts(self, c: m.GenerateMoreShorts) -> None:
        from ..pipeline import more_shorts as ms

        pdir = self._project(c.project_dir)
        if c.min_sec is not None and c.max_sec is not None and c.min_sec > c.max_sec:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "shorts_duration"})
        pick = "selected_short_example_ids" in c.model_fields_set

        def body(ctx: Any) -> tuple[list[dict], bool]:
            if pick:                                         # only once the job slot and the project lock are ours
                projects.update_meta(pdir, None, None, c.selected_short_example_ids)
            new = ms.run_hunt(ctx, count=c.count, min_sec=c.min_sec, max_sec=c.max_sec, guidance=c.guidance or "")
            if c.render and new:
                ms.run_render(ctx, [s["id"] for s in new])
                new = [{k: v for k, v in s.items() if k != "pending"} for s in new]
            return new, bool(c.render and new)
        self._more_shorts(c, pdir, body)

    def on_generate_titles(self, c: m.GenerateTitles) -> None:
        from ..pipeline import titles

        pdir = self._project(c.project_dir)

        def body(ctx: Any) -> tuple[list[dict], bool]:
            titles.regenerate(ctx)
            return [], False
        self._more_shorts(c, pdir, body, event="titles_ready")

    def on_render_more_shorts(self, c: m.RenderMoreShorts) -> None:
        from ..pipeline import more_shorts as ms

        pdir = self._project(c.project_dir)

        def body(ctx: Any) -> tuple[list[dict], bool]:
            done = set(ms.run_render(ctx, c.ids))
            _, dec, _ = ms.load_ready(ctx)
            return [s for s in dec.shorts if s["id"] in done], True
        self._more_shorts(c, pdir, body)

    def on_update_project_meta(self, c: m.UpdateProjectMeta) -> None:
        sel = {"selected_short_example_ids": c.selected_short_example_ids} if "selected_short_example_ids" in c.model_fields_set else {}
        meta = projects.update_meta(self._project(c.project_dir), c.display_name, c.allow_cloud, **sel)
        self.emit("project_meta", re=c.id, meta=meta.model_dump(mode="json"))

    def on_scan_project(self, c: m.ScanProject) -> None:
        pdir = self._project(c.project_dir)
        s: ProjectSummary = projects.summarize(pdir)
        self.emit("project_scan", re=c.id, summary=s.model_dump(mode="json"))

        def work() -> None:                                  # the source length follows in its own event, only when a video was not measured before
            if found := projects.probe_durations(pdir, s.inputs):
                self.emit("source_durations", re=c.id, project_dir=s.dir, inputs=[i.model_dump(mode="json") for i in found])
        work.cmd_id = c.id                                                              # type: ignore[attr-defined]
        if any(i.kind == "video" and i.settled and i.duration_sec is None for i in s.inputs):
            self._in_thread("probe_duration", work)

    def on_clean_project_cache(self, c: m.CleanProjectCache) -> None:
        pdir = self._project(c.project_dir)
        key = str(pdir)
        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or self._cleaning or (self._import is not None and self._import[1].is_alive()):
                raise EngineError("E_BUSY")
            self._cleaning.add(key)                          # start_job refuses while this is set; ProjectLock alone is re-entrant per pid

        def work() -> None:                                  # GBs of rmtree: never on the dispatcher thread (ping/cancel stay live)
            try:
                lock = jobs.lock_for(pdir)
                lock.acquire()                               # another process running this project -> E_PROJECT_LOCKED
                try:
                    freed = projects.clean_cache(pdir)
                finally:
                    lock.release()
            finally:
                with self._job_lock:
                    self._cleaning.discard(key)
            self.emit("cache_cleaned", re=c.id, freed_bytes=freed, summary=projects.summarize(pdir).model_dump(mode="json"))
        work.cmd_id = c.id                                                              # type: ignore[attr-defined]
        self._in_thread("clean_cache", work)

    def on_delete_project(self, c: m.DeleteProject) -> None:
        """Delete a whole project folder (a direct child of a connected workspace only). Refused while a run or a cache cleanup uses it."""
        pdir = self._project(c.project_dir)
        if not any(pdir.parent == r for r in self.roots):
            raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": c.project_dir})      # never delete outside a connected workspace
        key = str(pdir)
        with self._job_lock:
            job_alive = self._job is not None and self._job[2].is_alive()
            if (job_alive and self._job_dir in (None, key)) or key in self._cleaning:
                raise EngineError("E_BUSY", details={"reason": "project_running", "project_dir": key})
            if self._import is not None and self._import[1].is_alive():
                raise EngineError("E_BUSY")                  # an import/copy may be writing into this project
            lock = jobs.lock_for(pdir)
            lock.acquire()                                   # another process running it -> E_PROJECT_LOCKED
            lock.release()                                   # the lock file lives inside the folder about to be removed
            self._cleaning.add(key)                          # start_job refuses while this is set

        def work() -> None:
            try:
                freed = projects.delete_project(pdir)
            finally:
                with self._job_lock:
                    self._cleaning.discard(key)
            self.emit("project_deleted", re=c.id, project_dir=key, freed_bytes=freed)
            root = pdir.parent
            self.emit("projects", re=c.id, root=str(root), items=[s.model_dump(mode="json") for s in projects.list_projects(root)])
        work.cmd_id = c.id                                                              # type: ignore[attr-defined]
        self._in_thread("delete_project", work)

    def on_export_diagnostics(self, c: m.ExportDiagnostics) -> None:
        """The last ~512 KB of engine.log, scrubbed of every key shape, saved in the workspace (`_diagnostics/`) or the app folder."""
        from ..core.log import scrub

        src = self.log_dir / "engine.log" if self.log_dir else None
        text = ""
        if src is not None and src.is_file():
            with src.open("rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 512 * 1024))
                text = f.read().decode("utf-8", errors="replace")
        text = scrub(text or "(no engine log available)", (*self.keys.values(), *(e["key"] for e in self.gemini_entries)))
        in_ws = bool(self.connected)
        out_dir = (self.connected[-1] / "_diagnostics") if in_ws else paths.app_dirs().root / "diagnostics"
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / f"engine-log-{time.strftime('%Y%m%d-%H%M%S')}.txt"
        dest.write_text(text, encoding="utf-8")
        self.emit("diagnostics_exported", re=c.id, path=str(dest), bytes=dest.stat().st_size, in_workspace=in_ws)

    def on_clean_preview_cache(self, c: m.CleanPreviewCache) -> None:
        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or self._cleaning or (self._import is not None and self._import[1].is_alive()):
                raise EngineError("E_BUSY")
        dirs = [self._project(c.project_dir)] if c.project_dir else [Path(s.dir) for r in self.connected for s in projects.list_projects(r)]

        def work() -> None:                                  # rmtree of GBs: never on the dispatcher thread
            freed = sum(projects.clean_preview_cache(d) for d in dirs)
            self.emit("preview_cache_cleaned", re=c.id, freed_bytes=freed, projects=len(dirs))
        work.cmd_id = c.id                                                              # type: ignore[attr-defined]
        self._in_thread("clean_preview", work)

    def on_get_episode_metrics(self, c: m.GetEpisodeMetrics) -> None:
        pdir = self._project(c.project_dir)
        p = projects.studio(pdir) / "Episode_Metrics.json"
        data = None
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
        self.emit("episode_metrics", re=c.id, project_dir=str(pdir), metrics=data)

    def _model_client(self, provider: str, model: str, api_key: str | None, project_dir: str | None):
        from ..intelligence.llm_client import MODEL_ID_RE, make_client

        if not MODEL_ID_RE.match(model):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "model_id"})
        allow = True
        if project_dir:
            allow = projects.load_meta(self._project(project_dir)).allow_cloud
        keys = {**self._client_keys(), provider: api_key or self.keys.get(provider)}
        if provider == "gemini" and api_key:
            keys = {"gemini": api_key}                              # a typed (not yet saved) key is tested alone
        return make_client(provider, model, allow_cloud=allow, keys=keys, cache_dir=None)

    def _in_thread(self, name: str, fn) -> None:
        """Provider calls can take a minute (retries); the dispatcher must keep answering ping/cancel meanwhile."""
        def run() -> None:
            try:
                fn()
            except EngineError as e:
                log("ipc", f"{name} failed: {e.code}", level="ERROR", exc=e)
                self.emit("error", re=fn.cmd_id, **e.to_payload())      # type: ignore[attr-defined]
            except Exception as e:  # noqa: BLE001
                log("ipc", f"{name} crashed", level="ERROR", exc=e)
                err = EngineError("E_INTERNAL", details={"type": type(e).__name__, "technical": technical(e)})
                self.emit("error", re=fn.cmd_id, **err.to_payload())    # type: ignore[attr-defined]
        threading.Thread(target=run, name=name, daemon=True).start()

    def on_list_models(self, c: m.ListModels) -> None:
        client = self._model_client(c.provider, "list", c.api_key, c.project_dir)       # validates the model id; privacy + key are enforced by the client before any network

        def work() -> None:
            from ..intelligence import budget

            items = client.list_models(force_refresh=c.force_refresh)
            self.emit("models", re=c.id, provider=c.provider, items=[i.model_dump() for i in items])
            if c.provider == "gemini" and budget.refresh_live_pricing(force=c.force_refresh):          # prices arrive after the list (never blocks a generate call)
                self.emit("models", re=c.id, provider=c.provider, items=[i.model_dump() for i in client.list_models()])
        work.cmd_id = c.id                                                              # type: ignore[attr-defined]
        self._in_thread("list_models", work)

    def on_test_model(self, c: m.TestModel) -> None:
        from ..intelligence.llm_client import verify_model

        client = self._model_client(c.provider, c.model_id, c.api_key, c.project_dir)

        def work() -> None:
            r = verify_model(client)
            self.emit("model_test", re=c.id, provider=c.provider, model_id=c.model_id, **r.model_dump())
        work.cmd_id = c.id                                                              # type: ignore[attr-defined]
        self._in_thread("test_model", work)

    def on_select_inputs(self, c: m.SelectInputs) -> None:
        with self._job_lock:
            if self._job is not None and self._job[2].is_alive():
                raise EngineError("E_BUSY")                      # the job thread owns state.json; a concurrent write would be lost
        sel = projects.select_inputs(self._project(c.project_dir),
                                     Selection(video=c.video, audio=c.audio, audio_stream=c.audio_stream, report=c.report))
        self.emit("inputs_selected", re=c.id, selection=sel.model_dump(mode="json"))

    def on_preview_text(self, c: m.PreviewText) -> None:
        p = Path(c.path).resolve()
        if not any(_inside(p, r.resolve()) for r in self.connected) or p.suffix.lower() not in TEXT_SUFFIXES or not p.is_file():
            raise EngineError("E_PATH_POLICY", details={"path": c.path})
        text = load_report(p) if p.suffix.lower() == ".docx" else p.read_text(encoding="utf-8-sig", errors="replace")
        self.emit("text", re=c.id, path=str(p), content=text[:MAX_PREVIEW_CHARS])

    # ---------------------------------------------------------------- persona / assets
    def _profile_path(self, scope: str, name: str) -> Path:
        if scope == "app":
            return paths.profile_dir() / name
        return projects.studio(self._project(scope)) / name

    def _read_profile(self, scope: str, name: str) -> tuple[str, bool, str]:
        """-> (text, is it something else than this scope's own file?, where it came from: see `profiles.locate`)."""
        f, source = profiles.locate(name, None if scope == "app" else self._project(scope))
        return f.read_text(encoding="utf-8-sig"), f != self._profile_path(scope, name), source

    def on_get_persona(self, c: m.GetPersona) -> None:
        text, default, source = self._read_profile(c.scope, PERSONA_FILE)      # a read never writes: an old persona keeps working until the editor saves a prompt
        persona, errors = validate_persona_text(text)
        self.emit("persona", re=c.id, scope=c.scope, yaml_text=text, is_default=default, source=source, errors=errors,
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

    def on_patch_persona(self, c: m.PatchPersona) -> None:
        from ..models.persona import patch_persona_text

        text = self._read_profile(c.scope, PERSONA_FILE)[0]
        fields = dict(c.fields)
        if "editor_prompt" in fields and fields["editor_prompt"] is None:      # "restore the default"
            from ..models.persona import default_editor_prompt

            fields["editor_prompt"] = default_editor_prompt()
        try:
            new = patch_persona_text(text, fields)
        except ValueError:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "fields"}) from None
        persona, errors = validate_persona_text(new)
        if persona is None or errors:
            raise EngineError("E_PERSONA_INVALID", details={"errors": errors})
        data = new.encode("utf-8")
        p = self._profile_path(c.scope, PERSONA_FILE)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_bytes_atomic(p, data)
        self.emit("persona_saved", re=c.id, path=str(p), sha256=_sha(data))
        self.emit("persona", re=c.id, scope=c.scope, yaml_text=new, is_default=False, errors=[], parsed=persona.model_dump(mode="json"))

    # ---------------------------------------------------------------- global Shorts library (shared by all projects)
    def _emit_library(self, c: m.Msg) -> None:
        from ..workspace import shorts_library as lib

        self.emit("short_examples", re=c.id, items=lib.read_items(), library_dir=str(lib.lib_dir()))

    def _sync_library_persona(self) -> None:
        from ..workspace import shorts_library as lib

        def default() -> str:
            return self._read_profile("app", PERSONA_FILE)[0]
        if not lib.sync_persona(self._profile_path("app", PERSONA_FILE), default):
            self.emit("warning", code="W_PERSONA_SYNC_FAILED", args={}, severity="high")

    # ---------------------------------------------------------------- channel style intelligence (playlists -> guides)
    def _emit_intelligence(self, c) -> None:
        from ..intelligence import channel as ch

        st = ch.read_state()
        stamps = [v.get("last_synced_at") for v in st.values() if isinstance(v, dict) and v.get("last_synced_at")]
        busy = self._import is not None and self._import[1].is_alive()
        try:
            sources = ch.sources_view()
        except EngineError as e:                                # an unreadable list is reported, never replaced by another one
            sources = []
            self.emit("error", re=getattr(c, "id", None), **e.to_payload())
        self.emit("intelligence_status", re=getattr(c, "id", None), sources=sources, files=ch.file_status(), youtube_items=len(ch.read_catalog("youtube")),
                  tiktok_items=len(ch.read_catalog("tiktok")), instagram_items=len(ch.read_catalog("instagram")), subtitle_lang=ch.subtitle_lang(), synced_at=max(stamps) if stamps else None, busy=busy, dir=str(ch.ci_dir()))

    def _emit_budget(self, c=None) -> None:
        from ..intelligence import budget

        from ..intelligence.llm_client import key_fingerprint

        self.emit("budget_status", re=getattr(c, "id", None), **budget.status({e["id"]: key_fingerprint(e["key"]) for e in self.active_gemini_keys() if e["tier"] == "paid"}))

    CATALOG_KEYS = ("id", "platform", "url", "title", "thumbnail_url", "upload_date", "duration_sec", "view_count", "like_count", "comment_count", "share_count", "engagement_rate",
                    "rel_views", "age_days", "views_per_day", "is_new", "ai_rating", "ai_explanation", "editor_rating", "editor_note")

    def _emit_catalog(self, c=None) -> None:
        from ..intelligence import channel as ch
        from ..intelligence import transcripts

        items = ch.catalog_all(tuple(ch.CATALOGS))
        flags = transcripts.flags(ch.subtitle_lang())
        none = {"has_transcript": False, "transcript_status": None, "transcript_lang": None, "transcript_kind": None, "char_count": 0}
        slim = [{**{k: i.get(k) for k in self.CATALOG_KEYS}, **flags.get((i["platform"], str(i.get("id"))), none)} for i in items]
        self.emit("learning_catalog", re=getattr(c, "id", None), items=slim, total=len(items), youtube=sum(1 for i in items if i["platform"] == "youtube"),
                  tiktok=sum(1 for i in items if i["platform"] == "tiktok"), instagram=sum(1 for i in items if i["platform"] == "instagram"), rated=sum(1 for i in items if ch.effective_rating(i) is not None))

    def on_get_learning_catalog(self, c: m.GetLearningCatalog) -> None:
        self._emit_catalog(c)

    def on_save_catalog_rating(self, c: m.SaveCatalogRating) -> None:
        from ..intelligence import channel as ch

        if not ch.set_editor_rating(c.platform, c.video_id, c.editor_rating, c.editor_note, set_note=c.editor_note is not None):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "video_id"})
        self._emit_catalog(c)

    def on_rate_catalog_videos(self, c: m.RateCatalogVideos) -> None:
        from ..intelligence import channel_style

        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or (self._import is not None and self._import[1].is_alive()) or self._cleaning:
                raise EngineError("E_BUSY")
            client = self._intel_client(c.auto_free)
            if client is None:
                raise EngineError("E_API_KEY_MISSING", details={"provider": "gemini"})
            token = CancelToken()

            def work() -> None:
                try:
                    if hasattr(client, "set_sleep"):
                        client.set_sleep(token.sleep)
                    if hasattr(client, "on_wait"):
                        client.on_wait = lambda t: self.emit("intelligence_progress", re=c.id, text_he=t, index=0, total=0)
                    res = channel_style.rate_catalog(client, lambda t: self.emit("intelligence_progress", re=c.id, text_he=t, index=0, total=0), cancel=token)
                    self._emit_catalog(c)
                    msg = (f"אין סרטונים לדירוג כרגע: {res['waiting']} סרטונים חדשים (פחות מ-7 ימים) ידורגו כשיתבגרו"
                           if res["rated"] == 0 and not res["remaining"] and res.get("waiting") else f"דורגו {res['rated']} סרטונים" + (f" ({res['remaining']} נותרו)" if res["remaining"] else ""))
                    self.emit("intelligence_done", re=c.id, he_message=msg,
                              up_to_date=False, new=int(res["rated"]), failed=0, written=[], warnings=[], errors=[])
                finally:                                        # a budget stop keeps every batch rated so far
                    self._emit_catalog(c)
                    self._emit_budget(c)
            work.cmd_id = c.id                              # type: ignore[attr-defined]
            t = threading.Thread(target=lambda: self._run_guarded(work), name="catalog-rating", daemon=True)
            self._import = (token, t)
            t.start()
            self._watch(c, token, t)
        self.ack(c)

    def on_reset_ai_ratings(self, c: m.ResetAiRatings) -> None:
        from ..intelligence import channel_style

        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or (self._import is not None and self._import[1].is_alive()) or self._cleaning:
                raise EngineError("E_BUSY")
            n = channel_style.reset_ai_ratings(c.include_editor_overrides)
        log("ipc", f"AI ratings reset ({n} items)", editor=c.include_editor_overrides)
        self._emit_catalog(c)
        self.ack(c)

    def on_reset_ai_insights(self, c: m.ResetAiInsights) -> None:
        from ..intelligence import channel as ch

        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or (self._import is not None and self._import[1].is_alive()) or self._cleaning:
                raise EngineError("E_BUSY")
            res = ch.reset_ai_insights()
        log("ipc", f"AI insights reset ({res['ratings']} ratings, {res['guides']} guides)")
        self._emit_catalog(c)
        self._emit_intelligence(c)
        self.ack(c)

    def on_get_budget(self, c: m.GetBudget) -> None:
        self._emit_budget(c)

    def on_reset_budget_spend(self, c: m.ResetBudgetSpend) -> None:
        from ..intelligence import budget

        budget.reset_spend(c.key)                                   # spend only: the cap and every saved key / per-key cap_ils stay as they are
        self._emit_budget(c)

    def on_set_budget(self, c: m.SetBudget) -> None:
        from ..intelligence import budget

        if (c.cap_ils is not None and (c.cap_ils < 0 or c.cap_ils > 1_000_000)) or (c.usd_to_ils is not None and not 0.5 <= c.usd_to_ils <= 50):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "budget"})
        if c.reset:
            budget.reset()
        was_free = not budget.paid_allowed(False, self.gemini_entries)
        budget.set_cap(c.cap_ils, c.usd_to_ils)
        if was_free and budget.paid_allowed(False, self.gemini_entries):
            from ..intelligence.llm_client import invalidate_model_cache

            invalidate_model_cache("gemini")                        # ₪0 -> paid: rediscover the full (non free-tier) list
        self._emit_budget(c)

    def on_open_intelligence_folder(self, c: m.OpenIntelligenceFolder) -> None:
        """Explorer on the self-contained folder (created first), so it can be copied to the editor as is."""
        import os
        import subprocess
        import sys

        from ..intelligence import channel as ch

        d = ch.ci_dir()
        if sys.platform == "win32":
            os.startfile(str(d))                            # noqa: S606 — a folder we own, never user input
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(d)])
        else:
            subprocess.Popen(["xdg-open", str(d)])
        self.ack(c)

    def on_get_intelligence_status(self, c: m.GetIntelligenceStatus) -> None:
        self._emit_intelligence(c)

    def on_save_playlist_sources(self, c: m.SavePlaylistSources) -> None:
        from ..intelligence import channel as ch

        ch.ci_dir()                                         # the dedicated folder exists before anything is read or written
        if c.urls is not None:
            ch.save_sources(c.urls)
        changed = c.subtitle_lang is not None and c.subtitle_lang != ch.subtitle_lang()
        if changed:
            ch.set_subtitle_lang(c.subtitle_lang)
        self._emit_intelligence(c)
        if changed:                                         # the subtitle flags of every row belong to the old language
            self._emit_catalog(c)

    def on_get_video_transcript(self, c: m.GetVideoTranscript) -> None:
        """Always the record of the CURRENT subtitle language, whatever the list showed when it was drawn. Damaged = an `error` status, not a failure."""
        from ..intelligence import channel as ch
        from ..intelligence import transcripts

        lang = ch.subtitle_lang()
        try:
            rec = transcripts.load(c.platform, c.video_id, lang)
        except EngineError as e:
            if e.code != "E_STATE_CORRUPT":
                raise
            log("intelligence", "transcript file unreadable", level="WARN", exc=e, platform=c.platform, video=c.video_id)
            rec = {"status": "error"}
        fields = {k: rec[k] for k in ("lang", "source_kind", "style_only", "text", "char_count", "checked_at") if k in rec} if rec else {}
        self.emit("video_transcript", re=c.id, platform=c.platform, video_id=c.video_id, target_lang=lang, status=rec["status"] if rec else "none", **fields)

    def on_read_intelligence_file(self, c: m.ReadIntelligenceFile) -> None:
        from ..intelligence import channel as ch

        self.emit("intelligence_file", re=c.id, **ch.read_file(c.name))

    def _intel_client(self, auto_free: bool = True):
        """The Gemini client for the synthesis (None + a warning when no key is set: the catalogs still sync). Paid routing only when `auto_free` is off AND the budget allows paid calls."""
        from ..intelligence import budget
        from ..intelligence.llm_client import fallback_chain, gemini_keys, make_client, require_free_key, resolve_model

        persona, _ = validate_persona_text(self._read_profile("app", PERSONA_FILE)[0])
        model = persona.llm.gemini.model if persona else ""                       # unset -> the highest-ranked live model (resolve_model)
        if not any(gemini_keys(self.keys)):
            self.emit("warning", code="W_AI_SKIPPED_NO_KEY", args={"provider": "gemini"}, severity="low")
            return None
        require_free_key(self.keys, auto_free)                                    # Free AI / ₪0 need gemini_free: a paid-only setup is refused with a clear message
        client = make_client("gemini", model, allow_cloud=True, keys=self._client_keys(), cache_dir=None, key_slot="free" if auto_free else None, explicit_model=False)      # explicit_model=False: set_tier() may re-pick the key AND the model
        client.configure_routing(budget.paid_allowed(auto_free, self.gemini_entries))                   # both keys: paid budget -> gemini_paid, else gemini_free
        paid = client.paid_routing
        try:                                                # the chain comes from the key's LIVE model list (cached per session), never from a fixed list
            model = client.model = resolve_model("", client)       # the persona default never overrides the top ranked live model (strongest free-tier one when Free AI is on)
            client.fallback_models = fallback_chain(client.list_models(), model, paid=paid, tier=client.tier)
        except EngineError as e:
            log("intelligence", f"no live fallback chain: {e.code}", level="WARN")
        return client

    def on_sync_playlists(self, c: m.SyncPlaylists) -> None:
        from ..intelligence import channel as ch
        from ..intelligence import channel_scrape, channel_style

        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or (self._import is not None and self._import[1].is_alive()) or self._cleaning:
                raise EngineError("E_BUSY")
            if self._download is not None and self._download[1].is_alive():
                raise EngineError("E_BUSY", details={"reason": "model_download"})
            token = CancelToken()

            from ..intelligence import budget

            cur_title = {"v": ""}
            live: dict = {"stage": None, "pct": None, "model": None, "last": ("", 0, 0)}

            def on_title(t: str) -> None:
                cur_title["v"] = t

            def progress(text: str, i: int = 0, n: int = 0) -> None:
                live["last"] = (text, i, n)
                self.emit("intelligence_progress", re=c.id, text_he=text, index=i, total=n, current_title=cur_title["v"] or None,
                          model=budget.active_model(), item_stage=live["stage"], item_percent=live["pct"], active_model=live["model"], **budget.active_key_fields())

            def on_item(stage: str, pct: int, mdl: str | None) -> None:
                """Per-video sub-stage (separate from the playlist counter); re-emits the last overall line with the live fields."""
                live.update(stage=stage or None, pct=pct if stage else None, model=mdl)
                progress(*live["last"])

            def on_ai(t: str) -> None:
                mdl = budget.active_model()
                live.update(stage="מנתח סגנון", pct=None, model=mdl)
                progress(t)

            ch.ci_dir()                                     # auto-create `profiles/channel_intelligence/` before the sync touches it

            def work() -> None:
                res = {"up_to_date": False, "new": 0, "failed": 0, "errors": [], "he_message": ""}
                written: list[str] = []
                warns: list[str] = []
                try:
                    if c.force_refresh_metadata:
                        n = channel_scrape.backfill_metadata(force=True, cancel=token, on_progress=progress, on_title=on_title, on_item=on_item)
                        self._emit_catalog(c)
                        self.emit("intelligence_done", re=c.id, he_message=f"רועננו נתוני {n} סרטונים", up_to_date=False, new=0, failed=0, written=[], warnings=[], errors=[])
                        return
                    if not c.insights_only:
                        res = channel_scrape.sync(cancel=token, on_progress=progress, on_title=on_title, on_item=on_item)
                        channel_scrape.backfill_metadata(cancel=token, on_progress=progress, on_title=on_title, on_item=on_item)      # completes items scraped before the current metadata version
                    if c.insights_only or res["new"] > 0:
                        client = self._intel_client(c.auto_free)
                        if client is None:
                            warns.append("W_AI_SKIPPED_NO_KEY")
                        else:
                            if hasattr(client, "set_sleep"):
                                client.set_sleep(token.sleep)
                            if hasattr(client, "on_wait"):
                                client.on_wait = lambda t: on_ai(t)
                            budget.set_active_model(getattr(client, "model", None) or None)
                            if hasattr(client, "on_switch"):
                                client.on_switch = lambda mdl: (budget.set_active_model(mdl), progress(f"עובר למודל {mdl}"))
                            try:
                                written = channel_style.synthesize(client, on_ai, cancel=token)
                            except Cancelled:
                                raise
                            except EngineError as e:                   # the scraped data is safe; only the guides are stale
                                log("intelligence", f"synthesis failed: {e.code}", level="ERROR", exc=e)
                                warns.append(e.code if e.code in ("E_BUDGET_CAP_REACHED", "E_API_DAILY_QUOTA", "E_API_AUTH") else "W_INSIGHTS_FAILED")
                                self.emit("warning", code="W_INSIGHTS_FAILED", args={"reason": e.code, "technical": e.to_payload()["technical_detail"]}, severity="low")
                    self._emit_intelligence(c)
                    msg = res["he_message"] or ("התובנות עודכנו" if written else ("עדכון התובנות נכשל (הסרטונים נשארו שמורים)" if warns else "אין עדיין סרטונים שנסרקו"))
                    self.emit("intelligence_done", re=c.id, he_message=msg, up_to_date=bool(res.get("up_to_date")), new=int(res["new"]), failed=int(res["failed"]),
                              written=written, warnings=warns, errors=list(res.get("errors") or []), listing_failed=int(res.get("listing_failed") or 0), item_issues=list(res.get("item_issues") or []))
                finally:
                    live.update(stage=None, pct=None, model=None)
                    self._emit_intelligence(c)
                    self._emit_budget(c)
                    self._emit_catalog(c)
            work.cmd_id = c.id                              # type: ignore[attr-defined]
            t = threading.Thread(target=lambda: self._run_guarded(work), name="intelligence-sync", daemon=True)
            self._import = (token, t)
            t.start()
            self._watch(c, token, t)
        self.ack(c)

    def on_full_auto_setup(self, c: m.FullAutoSetup) -> None:
        """One-click pipeline: 1) cleanup stale .part & failed counters -> 2) ensure ASR model -> 3) sync playlists -> 4) AI insights."""
        from ..core import model_download as md
        from ..intelligence import channel as ch
        from ..intelligence import channel_scrape, channel_style

        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or (self._import is not None and self._import[1].is_alive()) or self._cleaning:
                raise EngineError("E_BUSY")
            if self._download is not None and self._download[1].is_alive():
                raise EngineError("E_BUSY", details={"reason": "model_download"})
            token = CancelToken()
            steps: list[dict[str, str]] = [
                {"id": "cleanup", "label_he": "ניקוי קבצים זמניים ואיפוס מצב סנכרון", "status": "pending", "detail_he": ""},
                {"id": "model", "label_he": "הורדת מודל תמלול", "status": "pending", "detail_he": ""},
                {"id": "sync", "label_he": "סנכרון פלייליסטים מ-YouTube ו-TikTok", "status": "pending", "detail_he": ""},
                {"id": "insights", "label_he": "הפקת תובנות AI", "status": "pending", "detail_he": ""},
            ]

            def step_ref(sid: str) -> dict[str, str]:
                return next(s for s in steps if s["id"] == sid)

            def snap() -> list[dict[str, str]]:
                return [dict(s) for s in steps]

            def emit_step(sid: str, idx: int, text_he: str, done_bytes: int | None = None, total_bytes: int | None = None,
                          done_items: int | None = None, total_items: int | None = None, percent: int | None = None,
                          current_title: str | None = None, item_stage: str | None = None, item_percent: int | None = None,
                          active_model: str | None = None) -> None:
                from ..intelligence import budget as _budget

                self.emit("auto_setup_progress", re=c.id, step=sid, step_index=idx, total_steps=len(steps),
                          text_he=text_he, done_bytes=done_bytes, total_bytes=total_bytes,
                          done_items=done_items, total_items=total_items, percent=percent, current_title=current_title or None,
                          model=_budget.active_model() if sid == "insights" else None,
                          item_stage=item_stage, item_percent=item_percent, active_model=active_model, steps=snap(), **(_budget.active_key_fields() if sid == "insights" else {}))

            ch.ci_dir()

            def work() -> None:
                cleaned_parts = 0
                reset_failures = 0
                model_downloaded = False
                synced_new = 0
                synced_youtube = 0
                synced_tiktok = 0
                synced_failed = 0
                written: list[str] = []
                rated_count = 0
                ai_skipped_no_key = False
                warns: list[str] = []
                errors: list[str] = []
                item_issues: list[dict] = []
                cur = threading.current_thread()
                try:
                    paths.inject_truststore()

                    # 1. Cleanup stale .part downloads and reset failure counters in sync_state.json
                    token.check("auto_setup")
                    s1 = step_ref("cleanup")
                    s1["status"] = "running"
                    emit_step("cleanup", 1, "מנקה קבצים חלקיים ומאפס שגיאות סנכרון ישנות…")
                    keep_man = keep_dest = None
                    _mp = paths.bundled_profiles_dir() / "asr_model_manifest.json"
                    if _mp.is_file():                                # a valid partial download of the active model survives: a re-run resumes
                        keep_man = md.load_manifest(_mp)
                        keep_dest = paths.app_dirs().models / keep_man.name.replace("/", "--")
                    cleaned_parts, _ = md.clean_incomplete_parts(paths.app_dirs().models, keep_man, keep_dest)
                    ch.ci_dir()
                    reset_failures = ch.reset_failed_counts()
                    s1["status"] = "done"
                    if cleaned_parts or reset_failures:
                        s1["detail_he"] = f"נוקו {cleaned_parts} קבצים זמניים · אופסו {reset_failures} שגיאות סנכרון"
                    else:
                        s1["detail_he"] = "הסביבה נקייה — לא נמצאו שאריות"
                    emit_step("cleanup", 1, s1["detail_he"])

                    # 2. Ensure recommended ASR model is present and complete
                    token.check("auto_setup")
                    s2 = step_ref("model")
                    s2["status"] = "running"
                    emit_step("model", 2, "בודק את מוכנות מודל התמלול…")
                    man_path = paths.bundled_profiles_dir() / "asr_model_manifest.json"
                    if man_path.is_file():
                        man = md.load_manifest(man_path)
                        dest = paths.app_dirs().models / man.name.replace("/", "--")
                        existing = paths.resolve_asr_model(man.name)
                        already_valid = (
                            existing is not None
                            and not (existing / md.INCOMPLETE).exists()
                            and md.is_complete(existing, man, verify_hash=False)
                        )
                        if already_valid:
                            s2["status"] = "done"
                            s2["detail_he"] = "מודל התמלול כבר מותקן ומוכן"
                            emit_step("model", 2, s2["detail_he"])
                        else:
                            last = [0.0]

                            def prog(done_b: int, total_b: int, fname: str) -> None:
                                if time.monotonic() - last[0] > 0.25 or done_b >= total_b:
                                    last[0] = time.monotonic()
                                    pct = int(round((done_b / total_b) * 100)) if total_b > 0 else 0
                                    self.emit("model_download", re=c.id, done_bytes=done_b, total_bytes=total_b, file=fname)
                                    emit_step("model", 2, f"מוריד מודל תמלול ({pct}%)…", done_bytes=done_b, total_bytes=total_b)

                            def note(t: str) -> None:        # retry notice ("החיבור נקטע...") until bytes flow again
                                if t:
                                    emit_step("model", 2, t)

                            md.download_model(man, dest, progress=prog, cancel=token, status=note)
                            self.emit("model_download", re=c.id, done_bytes=man.total_bytes, total_bytes=man.total_bytes, file="", finished=True)
                            model_downloaded = True
                            s2["status"] = "done"
                            s2["detail_he"] = "מודל התמלול הורד ואומת בהצלחה"
                            emit_step("model", 2, s2["detail_he"])
                    else:
                        if paths.resolve_asr_model() is not None:
                            s2["status"] = "done"
                            s2["detail_he"] = "מודל התמלול כבר מותקן ומוכן"
                            emit_step("model", 2, s2["detail_he"])
                        else:
                            raise EngineError("E_MODEL_MISSING", details={"reason": "no_manifest"})

                    # 3. Sync all saved YouTube & TikTok playlists
                    token.check("auto_setup")
                    s3 = step_ref("sync")
                    s3["status"] = "running"
                    emit_step("sync", 3, "מסנכרן פלייליסטים מ-YouTube ו-TikTok…", percent=0)
                    try:
                        sources = ch.read_sources()
                    except EngineError as e:                    # an unreadable list fails this step only, like any other sync error
                        sources = None
                        s3["status"], s3["detail_he"] = "error", e.he_message
                        synced_failed += 1
                        errors.append(f"{e.code}: {e.he_message}")
                        warns.append(e.code)
                        emit_step("sync", 3, e.he_message)
                    if sources is None:
                        pass
                    elif not sources:
                        s3["status"] = "skipped"
                        s3["detail_he"] = "לא הוגדרו פלייליסטים לסנכרון"
                        emit_step("sync", 3, s3["detail_he"])
                    else:
                        sync_title = {"v": ""}
                        sync_live: dict = {"stage": None, "pct": None, "model": None, "last": ("", 0, 0)}

                        def on_sync_title(t: str) -> None:
                            sync_title["v"] = t

                        def on_sync_prog(t: str, i: int = 0, n: int = 0) -> None:
                            sync_live["last"] = (t, i, n)
                            pct = min(100, max(0, round(i * 100 / n))) if n > 0 else 0
                            s3["detail_he"] = t
                            emit_step("sync", 3, t, done_items=i if n > 0 else None, total_items=n if n > 0 else None, percent=pct, current_title=sync_title["v"],
                                      item_stage=sync_live["stage"], item_percent=sync_live["pct"], active_model=sync_live["model"])

                        def on_sync_item(stage: str, pct: int, mdl: str | None) -> None:
                            sync_live.update(stage=stage or None, pct=pct if stage else None, model=mdl)
                            on_sync_prog(*sync_live["last"])

                        try:
                            sync_res = channel_scrape.sync(cancel=token, on_progress=on_sync_prog, on_title=on_sync_title, on_item=on_sync_item)
                            channel_scrape.backfill_metadata(cancel=token, on_progress=on_sync_prog, on_title=on_sync_title, on_item=on_sync_item)
                            synced_new = int(sync_res.get("new", 0))
                            synced_youtube = int(sync_res.get("youtube", 0))
                            synced_tiktok = int(sync_res.get("tiktok", 0))
                            synced_failed = int(sync_res.get("failed", 0))
                            errors.extend(list(sync_res.get("errors") or []))
                            item_issues.extend(sync_res.get("item_issues") or [])
                            s3["detail_he"] = str(sync_res.get("he_message") or "")
                            fatal = int(sync_res.get("listing_failed", synced_failed))       # unreadable playlists are failures; skipped/blocked videos only warn
                            s3["status"] = "error" if (fatal > 0 and synced_new == 0) else "done"
                            if synced_failed > fatal and synced_new == 0:
                                warns.append("W_SYNC_SKIPPED")
                        except Cancelled:
                            raise
                        except EngineError as e:
                            log("auto-setup", f"playlist sync failed: {e.code}", level="ERROR", exc=e)
                            s3["status"] = "error"
                            s3["detail_he"] = e.he_message
                            synced_failed += 1
                            errors.append(f"{e.code}: {e.he_message}")
                            warns.append(e.code)
                        self._emit_intelligence(c)
                        self._emit_catalog(c)
                        emit_step("sync", 3, s3["detail_he"], percent=100 if s3["status"] == "done" else None)

                    # 4. Generate / refresh AI insights & catalog rating
                    token.check("auto_setup")
                    s4 = step_ref("insights")
                    s4["status"] = "running"
                    emit_step("insights", 4, "מפיק תובנות AI ומדרג סרטונים…")
                    has_catalog = bool(ch.read_catalog("youtube") or ch.read_catalog("tiktok"))
                    client = self._intel_client(c.auto_free)
                    if client is None:
                        ai_skipped_no_key = True
                        warns.append("W_AI_SKIPPED_NO_KEY")
                        s4["status"] = "skipped"
                        s4["detail_he"] = "דולג — לא הוזן מפתח Gemini API בהגדרות"
                    elif not has_catalog:
                        s4["status"] = "skipped"
                        s4["detail_he"] = "אין עדיין סרטונים שנסרקו להפקת תובנות AI"
                    else:
                        ai_err: EngineError | None = None
                        if hasattr(client, "set_sleep"):
                            client.set_sleep(token.sleep)
                        from ..intelligence import budget as _bd

                        def ai_emit(t: str) -> None:           # every AI line carries the sub-stage + the exact active model id
                            emit_step("insights", 4, t, item_stage="מנתח סגנון", active_model=_bd.active_model())

                        if hasattr(client, "on_wait"):
                            client.on_wait = ai_emit

                        _bd.set_active_model(getattr(client, "model", None) or None)
                        if hasattr(client, "on_switch"):
                            client.on_switch = lambda mdl: (_bd.set_active_model(mdl), ai_emit(f"עובר למודל {mdl}"))
                        try:
                            written = channel_style.synthesize(client, ai_emit, cancel=token)
                        except Cancelled:
                            raise
                        except EngineError as e:
                            ai_err = e
                            log("auto-setup", f"synthesis failed: {e.code}", level="ERROR", exc=e)
                            wcode = e.code if e.code in ("E_BUDGET_CAP_REACHED", "E_API_DAILY_QUOTA", "E_API_AUTH") else "W_INSIGHTS_FAILED"
                            if wcode not in warns:
                                warns.append(wcode)
                            if wcode == "W_INSIGHTS_FAILED":
                                errors.append(e.he_message)
                            self.emit("warning", code="W_INSIGHTS_FAILED", args={"reason": e.code, "technical": e.to_payload()["technical_detail"]}, severity="low")
                        if ai_err is None or ai_err.code not in ("E_BUDGET_CAP_REACHED", "E_LOCAL_ONLY", "E_API_KEY_MISSING", "E_API_AUTH", "E_API_DAILY_QUOTA"):
                            token.check("auto_setup")
                            try:
                                rate_res = channel_style.rate_catalog(client, ai_emit, cancel=token)
                                rated_count = int(rate_res.get("rated", 0))
                            except Cancelled:
                                raise
                            except EngineError as e:
                                if ai_err is None:
                                    ai_err = e
                                log("auto-setup", f"catalog rating failed: {e.code}", level="ERROR", exc=e)
                                wcode = e.code if e.code in ("E_BUDGET_CAP_REACHED", "E_API_DAILY_QUOTA", "E_API_AUTH") else "W_INSIGHTS_FAILED"
                                if wcode not in warns:
                                    warns.append(wcode)
                                if wcode == "W_INSIGHTS_FAILED":
                                    errors.append(e.he_message)
                                self.emit("warning", code="W_INSIGHTS_FAILED", args={"reason": e.code, "technical": e.to_payload()["technical_detail"]}, severity="low")
                        if ai_err is not None and (
                            ai_err.code in ("E_BUDGET_CAP_REACHED", "E_API_DAILY_QUOTA", "E_API_AUTH", "E_LOCAL_ONLY", "E_API_KEY_MISSING")
                            or (not written and rated_count == 0)
                        ):
                            s4["status"] = "error"
                            s4["detail_he"] = ai_err.he_message
                        else:
                            s4["status"] = "done"
                            if rated_count > 0:
                                s4["detail_he"] = f"התובנות עודכנו ודורגו {rated_count} סרטונים"
                            elif written:
                                s4["detail_he"] = "מדריכי הסגנון עודכנו"
                            else:
                                s4["detail_he"] = "כל התובנות והדירוגים כבר מעודכנים"

                    if ai_skipped_no_key:
                        he_msg = "ההגדרה והסנכרון הושלמו (שלבים 1–3). הפקת תובנות AI דולגה עד להזנת מפתח Gemini."
                    elif any(s["status"] == "error" for s in steps):
                        he_msg = "ההגדרה והסנכרון הסתיימו עם שגיאות בחלק מהשלבים."
                    else:
                        he_msg = "ההגדרה והסנכרון האוטומטי הושלמו בהצלחה!"

                    with self._job_lock:
                        if self._import is not None and self._import[1] is cur:
                            self._import = None
                        if self._download is not None and self._download[1] is cur:
                            self._download = None
                    self._emit_intelligence(c)
                    self._emit_budget(c)
                    self._emit_catalog(c)
                    self.emit(
                        "auto_setup_done",
                        re=c.id,
                        ok=not any(s["status"] == "error" for s in steps),
                        he_message=he_msg,
                        steps=snap(),
                        cleaned_parts=cleaned_parts,
                        reset_failures=reset_failures,
                        model_downloaded=model_downloaded,
                        synced_new=synced_new,
                        synced_youtube=synced_youtube,
                        synced_tiktok=synced_tiktok,
                        synced_failed=synced_failed,
                        guides_written=written,
                        rated_count=rated_count,
                        ai_skipped_no_key=ai_skipped_no_key,
                        warnings=warns,
                        errors=errors[:10],
                        item_issues=item_issues,
                    )
                finally:
                    cleared = False
                    with self._job_lock:
                        if self._import is not None and self._import[1] is cur:
                            self._import = None
                            cleared = True
                        if self._download is not None and self._download[1] is cur:
                            self._download = None
                            cleared = True
                    if cleared:
                        self._emit_intelligence(c)
                        self._emit_budget(c)
                        self._emit_catalog(c)

            work.cmd_id = c.id                              # type: ignore[attr-defined]
            t = threading.Thread(target=lambda: self._run_guarded(work), name="auto-setup", daemon=True)
            self._import = (token, t)
            self._download = (token, t)
            t.start()
            self._watch(c, token, t)
        self.ack(c)

    def on_list_short_examples(self, c: m.ListShortExamples) -> None:
        self._emit_library(c)

    def on_update_short_example(self, c: m.UpdateShortExample) -> None:
        from ..workspace import shorts_library as lib

        try:
            lib.update_item(c.short_id, c.fields)
        except Exception:
            self._emit_library(c)   # the card must snap back to the saved name when a rename is refused
            raise
        self._sync_library_persona()
        self._emit_library(c)

    def on_delete_short_example(self, c: m.DeleteShortExample) -> None:
        from ..workspace import shorts_library as lib

        lib.delete_item(c.short_id)
        self._sync_library_persona()
        self._emit_library(c)

    def _library_ai(self, want: bool, auto_free: bool = True):
        """-> fn(transcript, is_good, note) | None. One structured call per item; skipped (not failed) when no key is set."""
        if not want:
            return None
        from ..intelligence.llm_client import make_client, resolve_model
        from ..workspace import shorts_library as lib

        persona, _ = validate_persona_text(self._read_profile("app", PERSONA_FILE)[0])
        prov = persona.llm.provider if persona else "gemini"
        model = (persona.llm.gemini.model if prov == "gemini" else persona.llm.anthropic.model) if persona else ""
        from ..intelligence.llm_client import gemini_keys

        if not (any(gemini_keys(self.keys)) if prov == "gemini" else self.keys.get(prov)):
            self.emit("warning", code="W_AI_SKIPPED_NO_KEY", args={"provider": prov}, severity="low")
            return None
        client = make_client(prov, model, allow_cloud=True, keys=self._client_keys(), cache_dir=None, key_slot="free", explicit_model=False)      # a light library call: the free key when there is one
        if prov == "gemini":
            from ..intelligence import budget

            client.configure_routing(budget.paid_allowed(auto_free, self.gemini_entries))       # same gate as the insights client: Free AI / a ₪0 budget = free key only
        try:
            client.model = resolve_model(model, client)
        except EngineError as e:
            log("ipc", f"no live model for the Shorts library: {e.code}", level="WARN")

        def ai(text: str, good: bool, note: str):
            try:
                return lib.distill(client, text, good, note)
            except EngineError as e:                       # AI is a bonus: a provider hiccup never loses the imported Short
                self.emit("warning", code="W_AI_SKIPPED", args={"reason": e.code}, severity="low")
                return None
        return ai

    def on_import_short_examples(self, c: m.ImportShortExamples) -> None:
        from ..workspace import shorts_library as lib

        if not c.items or len(c.items) > 20:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "items"})
        for it in c.items:                                 # validate everything BEFORE any download starts
            lib.classify_source(it.source)
        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or (self._import is not None and self._import[1].is_alive()) or self._cleaning:
                raise EngineError("E_BUSY")
            if self._download is not None and self._download[1].is_alive():
                raise EngineError("E_BUSY", details={"reason": "model_download"})
            token = CancelToken()
            ai = self._library_ai(c.analyze_with_ai)

            def work() -> None:
                done: list[str] = []
                failed: list[dict] = []
                rules: list[str] = []
                total = len(c.items)
                cancelled: Cancelled | None = None
                for i, it in enumerate(c.items):
                    try:
                        token.check("shorts_library")
                    except Cancelled as e:
                        cancelled = e
                        break
                    self.emit("short_import_progress", re=c.id, index=i + 1, total=total, text_he=f"מייבא שורט {i + 1} מתוך {total}…")
                    try:
                        meta = lib.import_one(it.model_dump(exclude_unset=True), cancel=token, ai=ai)
                        done.append(meta["id"])
                        rules.extend(meta.get("suggested_rules") or [])
                        self.emit("short_import_progress", re=c.id, index=i + 1, total=total, text_he=f"נשמר בספרייה: ״{meta['display_name']}״")
                    except Cancelled as e:
                        cancelled = e
                        break
                    except EngineError as e:
                        log("shorts-library", f"import failed: {e.code}", level="ERROR", exc=e, source=it.source)
                        failed.append({"source": it.source, "code": e.code, "he_message": e.he_message, "technical_detail": e.to_payload()["technical_detail"]})
                if done:                                    # what was saved before a cancel is real: keep the persona and the UI in sync
                    self._sync_library_persona()
                self._emit_library(c)
                self.emit("short_import_done", re=c.id, imported=done, failed=failed, suggested_rules=list(dict.fromkeys(rules))[:8])
                if cancelled is not None:
                    raise cancelled
            work.cmd_id = c.id                              # type: ignore[attr-defined]
            t = threading.Thread(target=lambda: self._run_guarded(work), name="shorts-import", daemon=True)
            self._import = (token, t)
            t.start()
        self.ack(c)

    def _assets_base(self, scope: str) -> Path:
        return paths.app_dirs().root if scope == "app" else Path(scope)

    def on_get_assets_map(self, c: m.GetAssetsMap) -> None:
        text, default, _ = self._read_profile(c.scope, ASSETS_FILE)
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
            if (self._job is not None and self._job[2].is_alive()) or self._cleaning or (self._import is not None and self._import[1].is_alive()):
                raise EngineError("E_BUSY")
            if self._download is not None and self._download[1].is_alive():
                raise EngineError("E_BUSY", details={"reason": "model_download"})        # the model dir is being written
            lock = jobs.lock_for(pdir)
            lock.acquire()                                   # E_PROJECT_LOCKED if another process owns it
            job_id = c.id or f"job-{os.getpid()}-{int(threading.get_ident())}"
            token = CancelToken()

            def work() -> None:
                try:
                    jobs.execute_job(pdir, job_id=job_id, cancel=token, mode=c.mode, settings=c.settings,
                                     until=c.until_stage, from_stage=c.from_stage, force=c.force, fresh_ai=c.fresh_ai, accept_outdated_cut=c.accept_outdated_cut, keys=self._client_keys(),
                                     emit=lambda t, **kw: self.emit(t, job=job_id, re=c.id, **kw))
                finally:
                    lock.release()

            self._job = (job_id, token, jobs.run_in_thread(work))
            self._job_dir = str(pdir)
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
        if self._download is not None:
            self._download[0].cancel()
        imp = self._import
        if imp is not None:
            imp[0].cancel()
        self.ack(c)

    def _decisions(self, pdir: Path):
        from ..models.timeline import Decisions

        f = projects.studio(pdir) / "decisions.json"
        if not f.is_file():
            raise EngineError("E_INTERNAL", "אין החלטות לבדיקה עדיין")
        return Decisions.model_validate_json(f.read_text(encoding="utf-8"))

    def on_download_model(self, c: m.DownloadModel) -> None:
        from ..core import model_download as md

        with self._job_lock:
            if (self._job is not None and self._job[2].is_alive()) or (self._import is not None and self._import[1].is_alive()) or self._cleaning:
                raise EngineError("E_BUSY")
            if self._download is not None and self._download[1].is_alive():
                raise EngineError("E_BUSY")
            token = CancelToken()
            man_path = paths.bundled_profiles_dir() / "asr_model_manifest.json"
            if not man_path.is_file():
                raise EngineError("E_MODEL_MISSING", details={"reason": "no_manifest"})
            man = md.load_manifest(man_path)
            dest = paths.app_dirs().models / man.name.replace("/", "--")

            def work() -> None:
                last = [0.0]
                cur: list = [0, 0, ""]           # last (done, total, file): a status-only event must not reset the progress bar

                def prog(done: int, total: int, f: str) -> None:
                    cur[:] = [done, total, f]
                    if time.monotonic() - last[0] > 0.25 or done >= total:
                        last[0] = time.monotonic()
                        self.emit("model_download", re=c.id, done_bytes=done, total_bytes=total, file=f)

                def note(t: str) -> None:        # retry notice ("החיבור נקטע...") until bytes flow again; "" clears it
                    self.emit("model_download", re=c.id, done_bytes=cur[0], total_bytes=cur[1], file=cur[2], status=t or "")

                md.download_model(man, dest, progress=prog, cancel=token, status=note)
                self.emit("model_download", re=c.id, done_bytes=man.total_bytes, total_bytes=man.total_bytes, file="", finished=True)
            work.cmd_id = c.id                                                          # type: ignore[attr-defined]
            t = threading.Thread(target=lambda: self._run_guarded(work), name="model-download", daemon=True)
            self._download = (token, t)
            t.start()

    def _watch(self, c, token: CancelToken, t: threading.Thread) -> None:
        """Stall watchdog for a background intelligence job: no progress heartbeat for `stall_sec` -> cancel it, free the job slot (so the user can
        retry at once, even though a hung socket thread may linger as a daemon) and report `E_JOB_STALLED`."""
        self._beat = time.monotonic()

        def run() -> None:
            while t.is_alive():
                time.sleep(self.watch_poll_sec)
                if t.is_alive() and time.monotonic() - self._beat > self.stall_sec:
                    token.cancel()
                    with self._job_lock:
                        if self._import is not None and self._import[1] is t:
                            self._import = None
                        if self._download is not None and self._download[1] is t:
                            self._download = None
                    log("ipc", "background job stalled; slot released", level="ERROR", job=t.name)
                    self.emit("error", re=c.id, **EngineError("E_JOB_STALLED", details={"job": t.name, "stall_sec": self.stall_sec}).to_payload())
                    return

        threading.Thread(target=run, name="job-watchdog", daemon=True).start()

    def _run_guarded(self, fn) -> None:
        try:
            fn()
        except Cancelled:
            self.emit("error", re=fn.cmd_id, code="E_CANCELLED", he_message=EngineError("E_CANCELLED").he_message)
        except EngineError as e:
            log("ipc", f"background command failed: {e.code}", level="ERROR", exc=e)
            self.emit("error", re=fn.cmd_id, **e.to_payload())
        except Exception as e:  # noqa: BLE001
            log("ipc", "background command crashed", level="ERROR", exc=e)
            self.emit("error", re=fn.cmd_id, **EngineError("E_INTERNAL", details={"type": type(e).__name__, "technical": technical(e)}).to_payload())

    def on_get_review(self, c: m.GetReview) -> None:
        from ..models.transcript import Transcript
        from ..pipeline import review_data

        pdir = self._project(c.project_dir)
        state = projects.load_state(pdir)
        rel = state.stages["transcribe"].artifacts.get("transcript")
        if not rel:
            raise EngineError("E_INTERNAL", "חסר תמלול")
        tr = Transcript.model_validate_json(projects.resolve_path(pdir, rel).read_text(encoding="utf-8"))
        original = self._decisions(pdir)
        ov = review_data.read_overrides(projects.studio(pdir), state.stages["decide"].cache_key)
        from ..export import thumbs

        data = review_data.build(review_data.apply(original, ov, drops=False), tr, original, ov)
        for s in data["shorts"]:
            s["thumbnail_path"] = thumbs.short_thumb_rel(pdir, s["id"])
        from ..export import edit_sheet
        from ..pipeline.export import cold_open_clip

        try:
            applied_kept = review_data.apply(original, ov, drops=True)
            kept = applied_kept.keeps
            teaser = cold_open_clip(applied_kept)
        except EngineError:                                   # everything dropped: no sheet until the human restores a segment
            kept = []
            teaser = None
        sheet = edit_sheet.render(projects.load_meta(pdir).display_name, kept, tr, teaser=teaser)
        from ..intelligence import channel_style

        try:
            exported = json.loads((projects.studio(pdir) / "export_info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            exported = None
        self.emit("review_data", re=c.id, project_dir=str(pdir), edit_sheet=sheet, exported=exported, **data,
                  cut_ready=state.stages["decide"].status == "done",
                  ideas_stale=bool(original.ideas_key) and original.ideas_key != channel_style.ideas_stamp(),
                  warnings=sorted({w for st in state.stages.values() for w in st.warnings if isinstance(w, str)}))

    def on_submit_review(self, c: m.SubmitReview) -> None:
        """Stores the human's drops; the UI then re-runs `from_stage=review` (cache keys include the overrides)."""
        from ..models.transcript import Transcript
        from ..pipeline import review_data

        if not c.review.get("project_dir"):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "project_dir"})
        pdir = self._project(str(c.review["project_dir"]))
        with self._job_lock:
            if self._job is not None and self._job[2].is_alive():
                raise EngineError("E_BUSY")
        state = projects.load_state(pdir)
        if state.stages["decide"].status != "done":           # the export run would re-decide first and set these edits aside
            raise EngineError("E_INVALID_ARGUMENT", "הרצת ה-AI האחרונה לא הושלמה. יש להריץ מחדש את החלטות ה-AI לפני הייצוא", details={"reason": "decide_not_done"})
        rel = state.stages["transcribe"].artifacts.get("transcript")
        n_words = len(Transcript.model_validate_json(projects.resolve_path(pdir, rel).read_text(encoding="utf-8")).words) if rel else None
        studio, key = projects.studio(pdir), state.stages["decide"].cache_key
        before = review_data.read_overrides(studio, key)
        review_data.write_overrides(studio, c.review, self._decisions(pdir), key, n_words)
        if state.stages["export"].status == "done" and review_data.read_overrides(studio, key) != before:
            state.stages["export"].status = "stale"           # the files on disk no longer show these edits, also when the export run is refused or never starts
            projects.save_state(pdir, state)
        self.ack(c)

    def on_preview_request(self, c: m.PreviewRequest) -> None:
        from ..export.preview import preview_clip

        pdir = self._project(c.project_dir)
        with self._job_lock:
            if self._cleaning:
                raise EngineError("E_BUSY")                     # the preview cache is being deleted
            if self._preview_tok is not None:
                self._preview_tok.cancel()                      # scrubbing: only the newest range is worth rendering
            tok = self._preview_tok = CancelToken()

        def work() -> None:
            try:
                path, a, b = preview_clip(pdir, c.src_in, c.src_out, tok)
            except Cancelled:
                return                                          # superseded or shutting down: no reply, the UI already moved on
            self.emit("preview_ready", re=c.id, project_dir=str(pdir), path=str(path), src_in=a, src_out=b)
        work.cmd_id = c.id                                                              # type: ignore[attr-defined]
        self._in_thread("preview", work)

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
