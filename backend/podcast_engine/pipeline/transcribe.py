"""Stage `transcribe`: chunk planning on silence valleys, child-process ASR, merge, sentences (§5.2, §7.2)."""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from ..core import hardware, paths
from ..core.atomic import read_json, write_json_atomic
from ..core.errors import EngineError
from ..core.procs import run
from ..models.transcript import Sentence, Transcript, Word
from . import jobs
from .asr_worker import chunk_path

VERSION = "2"
SEARCH_SEC = 15.0
VALLEY_WIN = 30                 # 30 × 10 ms envelope samples = 300 ms
QUIET_DBFS = -45.0
OVERLAP_SEC = 1.5
MAX_LAST_FACTOR = 1.25
SENT_GAP_SEC = 0.8
SENT_MAX_WORDS = 45
TERMINATORS = (".", "?", "!", "…")
BACKEND_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Chunk:
    idx: int
    core_start: float
    core_end: float
    dec_start: float
    dec_end: float
    overlap: bool = False
    key: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Plan:
    chunks: list[Chunk] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _valley(env: np.ndarray, lo: int, hi: int) -> tuple[int, float]:
    """Index (10 ms units) of the quietest 300 ms window centre in [lo, hi) and its level in dBFS."""
    lo, hi = max(0, lo), min(len(env), hi)
    if hi - lo <= VALLEY_WIN:
        i = (lo + hi) // 2
        return i, float(20 * np.log10(max(float(env[lo:hi].mean()) if hi > lo else 1e-9, 1e-9)))
    cum = np.concatenate([[0.0], np.cumsum(env[lo:hi].astype(np.float64))])
    means = (cum[VALLEY_WIN:] - cum[:-VALLEY_WIN]) / VALLEY_WIN
    j = int(np.argmin(means))
    return lo + j + VALLEY_WIN // 2, float(20 * np.log10(max(means[j], 1e-9)))


def plan_chunks(env: np.ndarray, total_sec: float, chunk_sec: float, *, start_sec: float = 0.0, first_idx: int = 0,
                prev_overlap: bool = False) -> Plan:
    """Chunk cores tile [start_sec, total_sec). Each boundary is snapped to the quietest 300 ms valley within
    ±SEARCH_SEC of the nominal one; a boundary that is not quiet gets OVERLAP_SEC of decode overlap each side."""
    if chunk_sec < 30 or total_sec <= 0:
        raise EngineError("E_CHUNK_PLAN", details={"chunk_sec": chunk_sec, "total_sec": total_sec})
    plan = Plan()
    pos, idx = start_sec, first_idx
    while pos < total_sec - 1e-6:
        remaining = total_sec - pos
        if remaining <= chunk_sec * MAX_LAST_FACTOR:
            end, overlap_end = total_sec, False
        else:
            nominal = pos + chunk_sec
            lo = int((nominal - SEARCH_SEC) * 100)
            hi = int((nominal + SEARCH_SEC) * 100)
            lo = max(lo, int((pos + chunk_sec * 0.5) * 100))
            i, level = _valley(env, lo, hi)
            end = i / 100.0
            overlap_end = level > QUIET_DBFS
            if overlap_end and "W_CHUNK_NO_SILENCE" not in plan.warnings:
                plan.warnings.append("W_CHUNK_NO_SILENCE")
        ov_start = plan.chunks[-1].overlap if plan.chunks else prev_overlap     # a resumed plan continues the kept prefix
        plan.chunks.append(Chunk(idx, pos, end,
                                 max(0.0, pos - OVERLAP_SEC) if ov_start else pos,
                                 min(total_sec, end + OVERLAP_SEC) if overlap_end else end,
                                 overlap=overlap_end))
        pos, idx = end, idx + 1
    return plan


def merge_words(chunk_words: list[tuple[Chunk, list[dict]]]) -> list[dict]:
    """A word belongs to the chunk whose core region contains its midpoint (drops overlap duplicates)."""
    out: list[dict] = []
    last_core = len(chunk_words) - 1
    for n, (c, words) in enumerate(chunk_words):
        for w in words:
            mid = (w["start"] + w["end"]) / 2
            if c.core_start <= mid < c.core_end or (n == last_core and mid >= c.core_end):
                out.append(w)
    out.sort(key=lambda w: (w["start"], w["end"]))
    return out


def build_sentences(words: list[Word]) -> list[Sentence]:
    sents: list[Sentence] = []
    cur: list[Word] = []

    def flush() -> None:
        if cur:
            sents.append(Sentence(id=f"U{len(sents) + 1:04d}", speaker=cur[0].speaker, w0=cur[0].id, w1=cur[-1].id,
                                  start=cur[0].start, end=cur[-1].end, text=" ".join(w.text for w in cur)))
            cur.clear()

    for w in words:
        if cur and (w.start - cur[-1].end > SENT_GAP_SEC or len(cur) >= SENT_MAX_WORDS):
            flush()
        cur.append(w)
        if w.text.endswith(TERMINATORS):
            flush()
    flush()
    return sents


# ---------------------------------------------------------------------------------------- stage
MAX_HOTWORDS = 40


def hotwords_of(ctx: jobs.JobContext) -> list[str]:
    """Persona names/terms that bias the decoder. A missing or broken persona simply means no hotwords (decide reports it)."""
    from ..workspace import profiles

    if os.environ.get("PODCASTSTUDIO_NO_HOTWORDS"):             # test hook: the tiny CI model is not meant to be biased
        return []
    try:
        words = profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path).persona.asr.hotwords
    except EngineError:
        return []
    return [w.strip() for w in words if isinstance(w, str) and w.strip()][:MAX_HOTWORDS]


def beam_size_of(ctx: jobs.JobContext) -> int:
    from ..workspace import profiles

    try:
        return int(profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path).persona.asr.beam_size)
    except EngineError:
        return 5


def cache_key(ctx: jobs.JobContext) -> str:
    ing = ctx.state.stages["ingest"]
    return jobs.sha("transcribe", VERSION, ing.cache_key, paths.MODEL_NAME, paths.MODEL_REVISION,
                    hardware.profile().compute_type, hotwords_of(ctx), beam_size_of(ctx))


def _chunk_key(stage_key: str, c: Chunk) -> str:
    return jobs.sha(stage_key, round(c.dec_start, 3), round(c.dec_end, 3))


def _load_chunk(path: Path, key: str) -> list[dict] | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d["words"] if d.get("key") == key else None


def _done_prefix(asr_dir: Path, plan_chunks_: list[Chunk]) -> list[Chunk]:
    keep: list[Chunk] = []
    for c in plan_chunks_:
        if _load_chunk(chunk_path(asr_dir, c.idx), c.key) is None:
            break
        keep.append(c)
    return keep


def make_plan(ctx: jobs.JobContext, stage_key: str, env: np.ndarray, total: float, asr_dir: Path) -> Plan:
    chunk_sec = float(ctx.state.settings.asr_chunk_sec or ctx.plan.asr_chunk_min * 60)
    plan_file = asr_dir / "plan.json"
    kept: list[Chunk] = []
    warnings: list[str] = []
    if plan_file.exists() and not ctx.force:
        try:
            old = json.loads(plan_file.read_text(encoding="utf-8"))
            if old.get("stage_key") == stage_key:
                kept = _done_prefix(asr_dir, [Chunk(**c) for c in old["chunks"]])
                warnings = list(old.get("warnings", []))
        except (OSError, ValueError, TypeError, KeyError):
            kept = []
    # anything beyond the kept prefix is stale (different tier / interrupted): drop its files, re-plan the rest
    for p in asr_dir.glob("chunk_*.json"):
        try:
            n = int(p.stem.split("_")[1])
        except ValueError:
            continue
        if n >= len(kept):
            p.unlink(missing_ok=True)
    start = kept[-1].core_end if kept else 0.0
    rest = plan_chunks(env, total, chunk_sec, start_sec=start, first_idx=len(kept),
                       prev_overlap=bool(kept and kept[-1].overlap)) if start < total - 1e-6 else Plan()
    for c in rest.chunks:
        c.key = _chunk_key(stage_key, c)
    for w in rest.warnings:
        if w not in warnings:
            warnings.append(w)
    plan = Plan(kept + rest.chunks, warnings)
    write_json_atomic(plan_file, {"stage_key": stage_key, "chunks": [c.as_dict() for c in plan.chunks],
                                  "warnings": plan.warnings}, keep_bak=False)
    return plan


def run_transcribe(ctx: jobs.JobContext) -> dict[str, str]:
    stage = "transcribe"
    st = ctx.state.stages[stage]
    arts_in = ctx.state.stages["ingest"].artifacts
    wav16, env_path = ctx.abs(arts_in["audio_16k"]), ctx.abs(arts_in["envelope"])
    env = np.load(env_path)
    total = sf.info(str(wav16)).duration
    asr_dir = ctx.studio / "asr"
    asr_dir.mkdir(parents=True, exist_ok=True)
    assert st.cache_key is not None
    plan = make_plan(ctx, st.cache_key, env, total, asr_dir)
    for w in plan.warnings:
        st.warnings.append(w)
        ctx.warn(w)
    ctx.check_cancel(stage)

    prof = hardware.profile()
    done_before = sum(1 for c in plan.chunks if chunk_path(asr_dir, c.idx).exists())
    t0, base_sec = time.monotonic(), (plan.chunks[done_before - 1].core_end if done_before else 0.0)
    state = {"pos": base_sec}

    def on_line(line: str) -> None:
        if line.startswith("TXT "):
            try:
                text = json.loads(line[4:])
            except ValueError:
                return
            cur = min(len(plan.chunks), 1 + sum(1 for c in plan.chunks if c.core_end <= state["pos"]))
            ctx.thought(stage, f"מתמלל (חתיכה {cur}/{len(plan.chunks)}): ״{text}״")
        elif line.startswith("POS "):
            try:
                state["pos"] = max(state["pos"], float(line[4:]))
            except ValueError:
                return
            el = time.monotonic() - t0
            rate = (state["pos"] - base_sec) / el if el > 1 else 0.0       # audio seconds per wall second
            eta = int((total - state["pos"]) / rate * ctx.plan.eta_pessimism) if rate > 0 else None
            n_chunks = len(plan.chunks)
            cur = min(n_chunks, 1 + sum(1 for c in plan.chunks if c.core_end <= state["pos"]))
            ctx.progress(stage, 100 * state["pos"] / total, eta_sec=eta, detail_code="asr_chunk",
                         rtf=round(1 / rate, 2) if rate else 0, chunk=cur, chunks=n_chunks)

    if done_before < len(plan.chunks):
        plan_file = asr_dir / "plan.json"
        cmd = [sys.executable, *(["asr-worker"] if getattr(sys, "frozen", False) else ["-m", "podcast_engine.pipeline.asr_worker"]), "--model", str(ctx.asr_model),
               "--wav", str(wav16), "--plan", str(plan_file), "--out", str(asr_dir), "--threads", str(ctx.plan.cpu_threads),
               "--compute-type", prof.compute_type, "--device", prof.device, "--beam", str(beam_size_of(ctx))]
        hot = hotwords_of(ctx)
        if hot:
            hot_file = asr_dir / "hotwords.json"
            hot_file.write_text(json.dumps(hot, ensure_ascii=False), encoding="utf-8")
            cmd += ["--hotwords-file", str(hot_file)]
        res = run(cmd, cancel=ctx.cancel, cwd=BACKEND_ROOT, on_stdout_line=on_line, check=False, stage=stage)
        if res.returncode != 0 or not all(chunk_path(asr_dir, c.idx).exists() for c in plan.chunks):
            tail = res.stderr.decode("utf-8", "replace")[-400:]
            raise EngineError("E_ASR_CRASH", details={"returncode": res.returncode, "stderr": tail}, stage=stage)

    loaded: list[tuple[Chunk, list[dict]]] = []
    for c in plan.chunks:
        words = _load_chunk(chunk_path(asr_dir, c.idx), c.key)
        if words is None:
            raise EngineError("E_ASR_CRASH", details={"chunk": c.idx}, stage=stage)
        loaded.append((c, words))
    merged = merge_words(loaded)
    words = [Word(id=i + 1, text=w["text"], start=w["start"], end=w["end"], prob=w.get("prob")) for i, w in enumerate(merged)]
    tr = Transcript(model=f"{paths.MODEL_NAME}@{paths.MODEL_REVISION[:8]}", compute_type=prof.compute_type,
                    audio_sec=round(total, 3), words=words, sentences=build_sentences(words))
    out = ctx.studio / "transcript.json"
    write_json_atomic(out, json.loads(tr.model_dump_json()), keep_bak=True)
    return {"transcript": ctx.rel(out), "asr_plan": ctx.rel(asr_dir / "plan.json")}


IMPL = jobs.StageImpl(VERSION, cache_key, run_transcribe)
