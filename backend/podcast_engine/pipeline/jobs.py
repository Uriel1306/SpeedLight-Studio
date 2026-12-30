"""Job orchestrator: stage list, cache keys, resume, cooperative cancel (ARCHITECTURE §5.2–§5.4).

`execute_job` runs in the JOB WORKER THREAD (never on the IPC dispatcher). The caller holds the project
lock. Stages are plain functions registered in `registry()`; this module is the only orchestrator.
"""
from __future__ import annotations

import hashlib
import json
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core import hardware, paths, procs
from ..core.atomic import ProjectLock
from ..core.errors import Cancelled, EngineError
from ..core.log import log, technical
from ..core.hardware import TierPlan
from ..core.procs import CancelToken
from ..models.state import LastError, ProjectMeta, ProjectState, RunSettings, STAGES, StageState
from ..workspace import projects

ENGINE_VERSION = "0.1.0"
Emit = Callable[..., None]


def sha(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


@dataclass
class JobContext:
    project_dir: Path
    job_id: str
    state: ProjectState
    meta: ProjectMeta
    plan: TierPlan
    cancel: CancelToken
    emit: Emit
    asr_model: Path | None = None
    force: bool = False
    force_from: int = len(STAGES)          # stages with index >= this are re-run regardless of cache keys
    fresh_ai: bool = False                 # this run's LLM clients never read saved replies (they still write new ones)
    cache_override: Path | None = None
    ram_probe: Callable[[], float | None] | None = None   # tests: free-RAM source; None = psutil / env
    keys: dict = field(default_factory=dict, repr=False)      # API keys: memory only, never logged or persisted
    llm_factory: Callable | None = None                     # tests inject a fake client; None = real providers
    cached_stages: list = field(default_factory=list)
    _last_save: float = 0.0
    _last_progress: float = 0.0
    _last_thought: float = 0.0
    _t0: float = field(default_factory=time.monotonic)
    active_model: str | None = None                         # the LLM model in use right now (Gemini id), sent with every progress event

    # ---- locations
    @property
    def studio(self) -> Path:
        return projects.studio(self.project_dir)

    @property
    def cache_dir(self) -> Path:
        d = self.cache_override or (Path(self.state.workspace.scratch_dir) / self.meta.project_id
                                    if self.state.workspace.scratch_dir else self.studio / "cache")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def rel(self, p: Path) -> str:
        return projects.rel_path(self.project_dir, p)

    def abs(self, rel: str) -> Path:
        return projects.resolve_path(self.project_dir, rel)

    # ---- state / events
    def save(self) -> None:
        projects.save_state(self.project_dir, self.state)
        self._last_save = time.monotonic()

    def progress(self, stage: str, percent: float, *, eta_sec: int | None = None, detail_code: str | None = None,
                 **detail_args: Any) -> None:
        """≤ 4 Hz to the UI, ≤ 1 Hz to state.json."""
        now = time.monotonic()
        if percent < 100 and now - self._last_progress < 0.25:
            return
        self._last_progress = now
        st = self.state.stages[stage]
        st.progress = {**(st.progress or {}), "percent": round(percent, 1), **{k: v for k, v in detail_args.items()
                                                                          if isinstance(v, (int, float))}}
        if now - self._last_save > 1.0:
            self.save()
        import psutil

        self.emit("progress", stage=stage, percent=round(percent, 1), eta_sec=eta_sec, detail_code=detail_code,
                  detail_args=detail_args, rss_mb=round(psutil.Process().memory_info().rss / 2**20, 1), model=self.active_model)

    def thought(self, stage: str, text_he: str, *, every: float = 0.7) -> None:
        """`live_thought` event, at most ~1.4/s. Text only: never keys, never raw paths."""
        now = time.monotonic()
        if now - self._last_thought < every:
            return
        self._last_thought = now
        self.emit("live_thought", stage=stage, text_he=" ".join(text_he.split())[:220])

    def warn(self, code: str, **args: Any) -> None:
        self.emit("warning", code=code, args=args, severity="low")

    def check_cancel(self, stage: str | None = None) -> None:
        self.cancel.check(stage)


@dataclass
class StageImpl:
    version: str
    cache_key: Callable[[JobContext], str]
    run: Callable[[JobContext], dict[str, str]]
    artifacts_exist: Callable[[JobContext, dict[str, str]], bool] = lambda ctx, a: all(ctx.abs(p).exists() for p in a.values())


def registry() -> dict[str, StageImpl]:
    from . import decide, export, ingest, optimize, transcribe

    return {"ingest": ingest.IMPL, "transcribe": transcribe.IMPL, "decide": decide.IMPL, "review": decide.REVIEW_IMPL,
            "optimize": optimize.IMPL, "export": export.IMPL}


IMPLEMENTED = ("ingest", "transcribe", "decide", "review", "optimize", "export")


def reevaluate_tier(ctx: "JobContext", stage: str) -> None:
    """Called ONLY at a stage boundary (never inside a stage / mid-chunk). A tier change alters throughput and
    memory use only; the plan is stored in state.hardware so a resumed job knows what it was planned with."""
    new = hardware.current_plan(ctx.ram_probe() if ctx.ram_probe else None)
    old = ctx.plan
    ctx.plan = new
    hw = ctx.state.hardware
    hw.memory_tier, hw.cpu_threads = new.tier.value, new.cpu_threads
    procs.set_ffmpeg_threads(hardware.ffmpeg_threads_for(new))
    hw.asr_chunk_min = (ctx.state.settings.asr_chunk_sec or new.asr_chunk_min * 60) / 60
    if new.tier != old.tier:
        ctx.emit("log", level="info", code="W_TIER_CHANGED",
                 args={"stage": stage, "from": old.tier.value, "to": new.tier.value, "ram_free_gb": round(new.ram_free_gb, 2)})
        for w in new.warnings:
            ctx.warn(w, ram_free_gb=round(new.ram_free_gb, 2))


# ------------------------------------------------------------------------------------------- run
def _now() -> str:
    return projects.now_iso()


def _llm_key_present(keys: dict | None, provider: str) -> bool:
    """Gemini: any usable key (legacy slot or typed `gemini_keys` list), same logic as the insights client. Other providers: their single key."""
    keys = keys or {}
    if provider != "gemini":
        return bool(keys.get(provider))
    from ..intelligence.llm_client import gemini_keys

    return any(gemini_keys(keys)) or any((e or {}).get("key") for e in (keys.get("gemini_keys") or []))


def _prepare_inputs(ctx: JobContext) -> list[Path]:
    srcs = []
    for s in (*ctx.state.inputs.video, *ctx.state.inputs.audio):
        src = ctx.abs(s.path)
        if not src.exists():
            raise EngineError("E_SOURCE_NOT_FOUND", details={"path": s.path})
        srcs.append(src)
    return srcs


def _refresh_fingerprints(ctx: JobContext, force: bool) -> None:
    """E_SOURCE_CHANGED if a source differs from what a finished stage was computed from (unless forced)."""
    changed = False
    for s in (*ctx.state.inputs.video, *ctx.state.inputs.audio):
        fp = projects.fingerprint(ctx.abs(s.path))
        if s.fingerprint is not None and s.fingerprint.head_tail_sha256 != fp.head_tail_sha256:
            changed = True
        s.fingerprint = fp
    if changed and not force and any(ctx.state.stages[n].status == "done" for n in STAGES):
        raise EngineError("E_SOURCE_CHANGED")


CUT = STAGES.index("decide")


def _same_source(ctx: JobContext, st: StageState, key: str) -> bool:
    """Ingest runs again only because its scratch files were cleaned: every source has a verified fingerprint and the key made of them is unchanged."""
    srcs = (*ctx.state.inputs.video, *ctx.state.inputs.audio)
    return st.cache_key == key and bool(srcs) and all(s.fingerprint is not None for s in srcs)


def _reviewed_input(ctx: JobContext, stage: str, impl: StageImpl, key: str, accept: bool) -> bool:
    """A pinned run at a stage up to `decide`: True = use what the review was made from, False = ingest must re-extract its cleaned files. Anything
    else stops the run before a file is touched: re-running these stages would replace the reviewed cut and set the edits aside."""
    st = ctx.state.stages[stage]
    if stage == "ingest":
        if st.cache_key != key:                         # another video: the word times of the cut mean nothing on it
            raise EngineError("E_CUT_OUTDATED", details={"reason": "source"})
        return st.status == "done" and impl.artifacts_exist(ctx, st.artifacts)
    if st.status != "done" or not st.cache_key or not impl.artifacts_exist(ctx, st.artifacts):
        raise EngineError("E_CUT_OUTDATED", details={"reason": "not_ready"})
    if st.cache_key != key and not accept:
        raise EngineError("E_CUT_OUTDATED", details={"reason": "inputs", "can_accept": True})
    return True                                         # accepted: the stored key stays, so the saved edits still match their cut


def execute_job(project_dir: Path, *, job_id: str, emit: Emit, cancel: CancelToken, mode: str | None = None,
                settings: RunSettings | None = None, until: str | None = None, from_stage: str | None = None,
                force: bool = False, fresh_ai: bool = False, accept_outdated_cut: bool = False, keys: dict[str, str | None] | None = None,
                ram_probe: Callable[[], float | None] | None = None, llm_factory: Callable | None = None) -> str:
    """-> 'done' | 'cancelled' | 'failed'. Never raises (everything becomes an event)."""
    project_dir = Path(project_dir)
    stage_name: str | None = None
    ctx: JobContext | None = None
    t0 = time.monotonic()
    try:
        meta = projects.load_meta(project_dir)
        state = projects.load_state(project_dir)
        if not state.inputs.video:             # nothing selected yet: take the first video found in input/
            sel = projects.auto_select_inputs(project_dir)
            if sel is None:
                raise EngineError("E_SOURCE_NOT_FOUND", "לא נמצא קובץ וידאו בתיקיית input")
            projects.select_inputs(project_dir, sel)
            state = projects.load_state(project_dir)
        if state.inputs.report is None:          # a report dropped into input/ after the video was selected
            auto = projects.auto_select_inputs(project_dir)
            if auto is not None and auto.report:
                cur = projects.Selection(video=[v.path for v in state.inputs.video], audio=[a.path for a in state.inputs.audio],
                                         audio_stream=state.inputs.audio_stream, report=auto.report)
                projects.select_inputs(project_dir, cur)
                state = projects.load_state(project_dir)
        # A run that starts after `decide` exports THE cut the human reviewed: the settings that made it stay, whatever Setup says by now.
        pinned = from_stage in STAGES and STAGES.index(from_stage) > CUT and not force
        if pinned:
            if state.stages["decide"].status != "done" or state.stages["transcribe"].status != "done":
                raise EngineError("E_CUT_OUTDATED", details={"reason": "not_ready"})
            if settings is not None:
                state.settings = state.settings.model_copy(update={"outputs": settings.outputs})
        else:
            if mode:
                state.mode = mode  # type: ignore[assignment]
            if settings is not None:
                state.settings = settings
        state.settings = state.settings.model_copy(update={"allow_cloud": meta.allow_cloud})
        for name, st in state.stages.items():   # a "running" stage from a dead run is stale
            if st.status == "running":
                st.status = "stale"
        if until is not None and until not in STAGES:
            raise EngineError("E_PROTOCOL", f"שלב לא מוכר: {until}")
        if until is not None and until not in IMPLEMENTED:
            raise EngineError("E_NOT_IMPLEMENTED", details={"stage": until})
        ctx = JobContext(project_dir, job_id, state, meta, hardware.current_plan(), cancel, emit, force=force, fresh_ai=fresh_ai,
                         keys=dict(keys or {}), llm_factory=llm_factory)
        if from_stage:
            ctx.force_from = STAGES.index(from_stage)

        # ---- preflight (slow: settle wait, fingerprints, disk, RAM, model) — worker thread only
        srcs = _prepare_inputs(ctx)
        asr_model = paths.resolve_asr_model()
        media_info = ctx.cache_dir / "media_info.json"
        duration = None
        if media_info.exists():
            try:
                duration = float(json.loads(media_info.read_text(encoding="utf-8")).get("duration_sec"))
            except (ValueError, OSError, TypeError):
                duration = None
        ctx.ram_probe = ram_probe
        needs_llm = ctx.state.mode == "auto" and meta.allow_cloud     # no key -> fail BEFORE hours of ASR; local-only auto needs no LLM
        eff_provider = ctx.state.settings.llm.provider if ctx.state.settings.llm else "gemini"
        pre = hardware.preflight(project_dir=project_dir, sources=srcs, duration_sec=duration, needs_llm=needs_llm,
                                 provider=eff_provider, llm_key_present=_llm_key_present(keys, eff_provider),
                                 allow_cloud=meta.allow_cloud, asr_model=asr_model,
                                 ram_free_gb=ram_probe() if ram_probe else None,
                                 stable_sec=ctx.state.settings.preflight_settle_sec,
                                 check_model=(until is None or STAGES.index(until) >= 1))
        _refresh_fingerprints(ctx, force)
        ctx.plan, ctx.asr_model = pre.plan, asr_model
        if pre.scratch_dir:
            ctx.state.workspace.scratch_dir = str(pre.scratch_dir)
        prof = hardware.profile()
        ctx.state.hardware.asr_device, ctx.state.hardware.compute_type = prof.device, prof.compute_type
        ctx.state.hardware.memory_tier = pre.plan.tier.value
        ctx.state.hardware.cpu_threads = pre.plan.cpu_threads
        procs.set_ffmpeg_threads(hardware.ffmpeg_threads_for(pre.plan))
        ctx.state.hardware.asr_chunk_min = (ctx.state.settings.asr_chunk_sec or pre.plan.asr_chunk_min * 60) / 60
        ctx.state.last_error = None
        ctx.save()
        cancel.check()
        emit("job_accepted", stages=list(STAGES), memory_tier=pre.plan.tier.value, warnings=pre.warnings)
        for w in pre.warnings:
            emit("warning", code=w["code"], args=w["args"], severity="low")

        # ---- stages
        reg = registry()
        last = STAGES.index(until) if until else len(STAGES) - 1
        for i, stage_name in enumerate(STAGES):
            if i > last:
                break
            if stage_name not in reg:
                emit("warning", code="W_STAGE_NOT_IMPLEMENTED", args={"stage": stage_name}, severity="low")
                break
            if i > 0:
                reevaluate_tier(ctx, stage_name)
            impl = reg[stage_name]
            st = ctx.state.stages[stage_name]
            key = impl.cache_key(ctx)
            forced = force or i >= ctx.force_from
            if pinned and i <= CUT and _reviewed_input(ctx, stage_name, impl, key, accept_outdated_cut):
                emit("stage", stage=stage_name, status="skipped_cached")
                ctx.cached_stages.append(stage_name)
                continue
            if (not forced and st.status == "done" and st.cache_key == key and impl.artifacts_exist(ctx, st.artifacts)):
                emit("stage", stage=stage_name, status="skipped_cached")
                ctx.cached_stages.append(stage_name)
                continue
            if i > 0 and ctx.state.stages[STAGES[i - 1]].status not in ("done", "approved"):
                raise EngineError("E_INTERNAL", f"שלב קודם לא הושלם: {STAGES[i - 1]}")
            rebuilt = stage_name == "ingest" and not forced and _same_source(ctx, st, key)
            for later in STAGES[i + 1:]:        # an upstream re-run invalidates everything after it, except audio re-extracted from the very same video
                if not rebuilt and ctx.state.stages[later].status in ("done", "approved"):
                    ctx.state.stages[later].status = "stale"
            st.status, st.cache_key, st.started_at, st.finished_at = "running", key, _now(), None
            st.warnings, st.progress = [], {"percent": 0.0}
            ctx.save()
            emit("stage", stage=stage_name, status="started")
            log(stage_name, "stage started", job=ctx.job_id)
            st.artifacts = impl.run(ctx)
            log(stage_name, "stage done", job=ctx.job_id)
            st.status, st.finished_at = "done", _now()
            st.progress = {"percent": 100.0}
            ctx.save()
            emit("stage", stage=stage_name, status="done")
            for p in st.artifacts.values():
                emit("artifact", kind=stage_name, path=p)
        outputs = []
        if ctx.state.stages["transcribe"].status == "done":
            outputs.append({"kind": "transcript", "path": ctx.state.stages["transcribe"].artifacts.get("transcript", "")})
        if ctx.state.stages["export"].status == "done":
            outputs += [{"kind": k, "path": p} for k, p in ctx.state.stages["export"].artifacts.items()]
        if ctx.state.stages["export"].status == "done":
            from ..intelligence import metrics
            try:                                              # best effort: a finished export must not fail on a statistics file
                out = metrics.write(ctx, round(time.monotonic() - t0, 2))
                outputs.append({"kind": "episode_metrics", "path": ctx.rel(out)})
            except Exception as e:  # noqa: BLE001
                emit("log", level="info", code="I_METRICS_SKIPPED", args={"error": type(e).__name__})
        emit("job_done", outputs=outputs, duration_sec=round(time.monotonic() - t0, 2))
        return "done"
    except Cancelled as e:
        _mark(ctx, stage_name, None)
        emit("job_cancelled", stage=stage_name or e.stage)
        return "cancelled"
    except EngineError as e:
        e.stage = e.stage or stage_name
        if e.stage and not e.he_message.startswith("שלב "):               # say WHICH step failed, then why
            e.he_message = f"שלב {_STAGE_HE.get(e.stage, e.stage)} נכשל: {e.he_message}"
        log(e.stage or "job", f"stage failed: {e.code}", level="ERROR", exc=e, details=e.details.get("technical"))
        _mark(ctx, stage_name, e)
        emit("error", **e.to_payload())
        return "failed"
    except Exception as e:  # noqa: BLE001 - last line of defence: the dispatcher must survive
        log(stage_name or "job", "unexpected exception", level="ERROR", exc=e)
        err = EngineError("E_INTERNAL", he_message=f"שלב {_STAGE_HE.get(stage_name or '', stage_name or 'לא ידוע')} נכשל בשגיאה פנימית ({type(e).__name__})",
                          details={"type": type(e).__name__, "message": str(e)[:300], "technical": technical(e)}, stage=stage_name)
        _mark(ctx, stage_name, err)
        emit("error", **err.to_payload())
        return "failed"


_STAGE_HE = {"ingest": "קליטת הווידאו", "transcribe": "תמלול", "decide": "קבלת החלטות עריכה", "review": "בדיקה", "optimize": "אופטימיזציה", "export": "ייצוא"}


def open_context(project_dir: Path, *, job_id: str, emit: Emit, cancel: CancelToken, keys: dict | None = None,
                 llm_factory: Callable | None = None) -> JobContext:
    """A context over a finished project's saved state (no preflight, no stages): for the post-run tools such as extra Shorts."""
    project_dir = Path(project_dir)
    meta = projects.load_meta(project_dir)
    state = projects.load_state(project_dir)
    state.settings = state.settings.model_copy(update={"allow_cloud": meta.allow_cloud})
    return JobContext(project_dir, job_id, state, meta, hardware.current_plan(), cancel, emit, keys=dict(keys or {}), llm_factory=llm_factory)


def _mark(ctx: JobContext | None, stage: str | None, err: EngineError | None) -> None:
    """Persist how a stage ended. Cancel keeps partial progress and just returns the stage to `pending`."""
    if ctx is None:
        return
    try:
        if stage and ctx.state.stages[stage].status == "running":
            ctx.state.stages[stage].status = "failed" if err else "pending"
        if err and err.code != "E_CUT_OUTDATED":          # nothing ran and nothing failed: the project stays where it was, waiting in Review
            ctx.state.last_error = LastError(code=err.code, stage=stage, at=_now(), details=err.details)
        ctx.save()
    except Exception:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)


def run_in_thread(target: Callable[[], None]) -> threading.Thread:
    t = threading.Thread(target=target, name="job-worker", daemon=True)
    t.start()
    return t


def lock_for(project_dir: Path) -> ProjectLock:
    return ProjectLock(projects.studio(project_dir) / ".lock")
