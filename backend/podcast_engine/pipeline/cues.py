"""Visual and audio cues for the seam validator: camera cuts, angle tags, loudness peaks (FFmpeg + numpy only).

`.studio/scene_cuts.json` [{ts, score}], `.studio/angle_tags.json` [{start, end, tag}], `.studio/audio_peaks.json`.
Best effort: any failure except a cancel writes empty files and a warning. They are not stage artifacts, so a project ingested before
they existed gets them lazily from `ensure` without a new ingest (which would re-transcribe it).
Cuts are detected at 2 fps (cheap); `refine_cut` finds the exact frame only for the few cuts that are really used.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from ..core.atomic import write_json_atomic
from ..core.errors import EngineError
from ..core.log import log
from ..core.procs import CancelToken, Cancelled, find_tool, run

FPS, W, H = 2, 64, 36
FILES = ("scene_cuts.json", "angle_tags.json", "audio_peaks.json")
INFO = "cues_info.json"                 # the thresholds of the last good scan; missing = scan again
EMPTY_PEAKS: dict = {"spikes": [], "laughter": [], "silences": []}
MAX_PEAKS = 500
_TS = re.compile(r"lavfi\.scd\.time=([\d.]+)")
_SCORE = re.compile(r"lavfi\.scd\.score=([\d.]+)")


@dataclass
class Cues:
    scene_cuts: list[dict] = field(default_factory=list)
    angle_tags: list[dict] = field(default_factory=list)
    peaks: dict = field(default_factory=lambda: dict(EMPTY_PEAKS))
    grab: Callable[[float], np.ndarray | None] = lambda t: None       # seconds -> 64x36 gray frame
    refine: Callable[[float], float] = lambda t: t                    # 2 fps cut time -> exact cut time


# ------------------------------------------------------------------------------------------------ pure parts
def frame_distance(a: np.ndarray, b: np.ndarray) -> float:
    """0..1: mean of the pixel difference and the 16-bin histogram difference."""
    x, y = a.astype(np.float32).ravel(), b.astype(np.float32).ravel()
    ha, hb = (np.histogram(v, bins=16, range=(0, 256))[0] / v.size for v in (x, y))
    return float(0.5 * np.abs(x - y).mean() / 255 + 0.25 * np.abs(ha - hb).sum())


def parse_scdet(text: str) -> list[dict]:
    """`metadata=print` output: every frame carries a score, only a detected cut also carries a time."""
    out: list[dict] = []
    score = 0.0
    for line in text.splitlines():
        if line.startswith("frame:"):
            score = 0.0
        elif m := _SCORE.search(line):
            score = float(m.group(1))
        elif m := _TS.search(line):
            out.append({"ts": round(float(m.group(1)), 3), "score": round(score, 2)})
    return out


def tag_angles(cuts: list[dict], frames: np.ndarray, threshold: float) -> list[dict]:
    """One mid-shot frame per shot, clustered greedily; the two angles with the most screen time are A and B, the others Wide."""
    if not len(frames):
        return []
    end = len(frames) / FPS
    edges = [0.0, *[c["ts"] for c in cuts if 0 < c["ts"] < end], end]
    reps: list[np.ndarray] = []
    total: list[float] = []
    shots: list[tuple[float, float, int]] = []
    for a, b in zip(edges, edges[1:]):
        if b <= a:
            continue
        f = frames[min(len(frames) - 1, int((a + b) / 2 * FPS))]
        d = [frame_distance(f, r) for r in reps]
        k = int(np.argmin(d)) if d and min(d) < threshold else len(reps)
        if k == len(reps):
            reps.append(f)
            total.append(0.0)
        total[k] += b - a
        shots.append((a, b, k))
    if len(reps) < 2:
        return [{"start": 0.0, "end": round(end, 3), "tag": "single_cam"}]
    names = {k: ("A", "B")[n] if n < 2 else "Wide" for n, k in enumerate(sorted(range(len(reps)), key=lambda k: -total[k]))}
    return [{"start": round(a, 3), "end": round(b, 3), "tag": names[k]} for a, b, k in shots]


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))


def audio_peaks(env: np.ndarray) -> dict:
    """From the 10 ms RMS envelope. `laughter` = a sustained loud burst: a candidate only (loudness cannot tell laughter from shouting)."""
    if len(env) < 100:
        return dict(EMPTY_PEAKS)
    db = 20 * np.log10(np.maximum(np.convolve(env, np.ones(20) / 20, mode="same"), 1e-9))
    speech = float(np.percentile(db, 75))
    top = lambda a, b: round(float(db[a:b].max()), 1)  # noqa: E731
    loud = [(a, b) for a, b in _runs(db > speech + 4) if b - a >= 10]
    return {"spikes": [{"ts": round((a + int(db[a:b].argmax())) / 100, 2), "db": top(a, b)} for a, b in loud if top(a, b) > speech + 8][:MAX_PEAKS],
            "laughter": [{"start": a / 100, "end": b / 100, "db": top(a, b)} for a, b in loud if 80 <= b - a <= 600][:MAX_PEAKS],
            "silences": [{"start": a / 100, "end": b / 100} for a, b in _runs(db < speech - 25) if b - a >= 200][:MAX_PEAKS]}


# ------------------------------------------------------------------------------------------------ FFmpeg
def scan_video(video: Path, work: Path, threshold: float, cancel: CancelToken | None = None) -> tuple[list[dict], np.ndarray]:
    """One decode at 2 fps: camera cuts + 64x36 fingerprints. Hardware decoding first, the CPU when that fails."""
    work.mkdir(parents=True, exist_ok=True)
    meta, raw = work / "scdet.txt", work / "fingerprints.gray"
    graph = (f"[0:v:0]setpts=PTS-STARTPTS,fps={FPS},scale=320:-1,split[a][b];[a]scdet=threshold={threshold:g},metadata=print:file={meta.name}[cuts];"
             f"[b]scale={W}:{H},format=gray[fp]")
    t0 = time.monotonic()
    try:
        for hw in (["-hwaccel", "auto"], []):
            cmd = [find_tool("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y", *hw, "-i", Path(video).resolve(), "-filter_complex", graph,
                   "-map", "[cuts]", "-f", "null", "-", "-map", "[fp]", "-f", "rawvideo", raw.name]
            try:
                run(cmd, cancel=cancel, cwd=work, stage="ingest")            # relative file names: no Windows path inside a filter graph
                break
            except Cancelled:
                raise
            except EngineError:
                if not hw:
                    raise
                log("ingest", "scene scan: hardware decoding failed, using the CPU", level="WARN")
        data = np.fromfile(raw, dtype=np.uint8)
        frames = data[: len(data) // (W * H) * W * H].reshape(-1, H, W)
        cuts = parse_scdet(meta.read_text(encoding="utf-8", errors="replace")) if meta.is_file() else []
        log("ingest", f"scene scan: {len(cuts)} cuts, {len(frames)} frames in {time.monotonic() - t0:.1f} s ({'hwaccel auto' if hw else 'cpu'})")
        return cuts, frames
    finally:
        meta.unlink(missing_ok=True)
        raw.unlink(missing_ok=True)


def _gray(video: Path, t: float, extra: list[str], cancel: CancelToken | None) -> np.ndarray:
    res = run([find_tool("ffmpeg"), "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", video, "-map", "0:v:0", "-an", *extra,
               "-vf", f"scale={W}:{H},format=gray", "-f", "rawvideo", "pipe:1"], cancel=cancel, timeout=60)
    return np.frombuffer(res.stdout[: len(res.stdout) // (W * H) * W * H], dtype=np.uint8).reshape(-1, H, W)


def grab_frame(video: Path, t: float, cancel: CancelToken | None = None) -> np.ndarray | None:
    try:
        f = _gray(video, t, ["-frames:v", "1"], cancel)
        return f[0] if len(f) else None
    except Cancelled:
        raise
    except (EngineError, OSError):
        return None


def refine_cut(video: Path, ts: float, fps: float, cancel: CancelToken | None = None) -> float:
    """The exact first frame of the new shot near a 2 fps detection (the detection itself is up to half a second late)."""
    if fps <= 0:
        return ts
    k0 = max(0, int((ts - 0.8) * fps))                                       # seek half a frame early, so the first frame read is exactly k0
    try:
        f = _gray(video, (k0 - 0.5) / fps, ["-t", "1.3"], cancel)
    except Cancelled:
        raise
    except (EngineError, OSError):
        return ts
    if len(f) < 2:
        return ts
    return round((k0 + int(np.argmax([frame_distance(a, b) for a, b in zip(f, f[1:])])) + 1) / fps, 4)


# ------------------------------------------------------------------------------------------------ job side
def _thresholds(ctx) -> dict:
    from ..workspace import profiles

    c = profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path).persona.continuity
    return {"scdet_threshold": c.scdet_threshold, "same_angle_threshold": c.same_angle_threshold}


def build(ctx, video: Path, env: np.ndarray) -> bool:
    """Write the three cue files. Never fails the stage; False = the scan failed (empty files, tried again by the next `ensure`)."""
    info: dict = {}
    cuts: list[dict] = []
    tags: list[dict] = []
    peaks = dict(EMPTY_PEAKS)
    try:
        c = _thresholds(ctx)
        peaks = audio_peaks(env)
        cuts, frames = scan_video(video, ctx.cache_dir / "cues", c["scdet_threshold"], ctx.cancel)
        tags = tag_angles(cuts, frames, c["same_angle_threshold"])
        info = c
    except Cancelled:
        raise
    except Exception as e:  # noqa: BLE001 - cues are a bonus: an ingest must never fail because of them
        log("ingest", "visual/audio cues failed", level="WARN", exc=e)
        ctx.warn("W_CUES_FAILED")
    for name, data in zip((*FILES, INFO), (cuts, tags, peaks, info)):
        try:
            write_json_atomic(ctx.studio / name, data, keep_bak=False)
        except OSError as e:
            log("ingest", f"cue file not written: {name}", level="WARN", exc=e)
    return bool(info)


def _load(p: Path, default):
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def ensure(ctx) -> Cues:
    """The project's cues, made now when an older ingest did not."""
    from .optimize import load_media_info, master_video

    try:
        info = load_media_info(ctx)
        video = ctx.abs(master_video(ctx, info))
        fps = info.video.fps_num / info.video.fps_den if info.video else 0.0
    except (EngineError, OSError, ValueError, KeyError) as e:
        log("decide", "media info unreadable: no visual/audio cues", level="WARN", exc=e)
        ctx.state.stages["decide"].warnings.append("W_CUES_FAILED")
        ctx.warn("W_CUES_FAILED")
        return Cues()
    try:
        want = _thresholds(ctx)
    except (EngineError, OSError, ValueError):
        want = {}
    if info.video is not None and (not all((ctx.studio / n).is_file() for n in FILES) or _load(ctx.studio / INFO, {}) != want):
        env = ctx.state.stages["ingest"].artifacts.get("envelope")
        ok = build(ctx, video, np.load(ctx.abs(env)) if env and ctx.abs(env).is_file() else np.zeros(0, np.float32))
        ing = ctx.state.stages["ingest"]
        ing.warnings = [w for w in ing.warnings if w != "W_CUES_FAILED"]              # superseded by this attempt
        if not ok:
            ctx.state.stages["decide"].warnings.append("W_CUES_FAILED")
    cuts, tags, peaks = (_load(ctx.studio / n, d) for n, d in zip(FILES, ([], [], dict(EMPTY_PEAKS))))
    return Cues(cuts, tags, {**EMPTY_PEAKS, **peaks}, lambda t: grab_frame(video, t, ctx.cancel), lambda t: refine_cut(video, t, fps, ctx.cancel))
