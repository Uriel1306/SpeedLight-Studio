"""Stage `ingest`: probe, CFR check, audio_48k.wav + audio_16k.wav, 10 ms envelope, room tone (ARCHITECTURE §5.2)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import soundfile as sf

from ..core.atomic import replace_with_retry, write_json_atomic
from ..core.encoders import h264_args
from ..core.errors import EngineError
from ..core.procs import ffprobe_json, find_tool, run, run_ffmpeg, vsync_flag
from ..models.media import AudioStream, MediaInfo, VideoStream
from . import jobs

VERSION = "3"
HOP = 480                      # 10 ms at 48 kHz
ROOM_TONE_SEC = 3.0
ROOM_TONE_MAX_DBFS = -40.0


def _frac(s: str | None) -> tuple[int, int]:
    n, _, d = (s or "0/1").partition("/")
    return int(n or 0), int(d or 1) or 1


def probe(path: Path, check_cfr: bool = True, cancel=None) -> MediaInfo:
    info = ffprobe_json(path)
    fmt = info.get("format", {})
    video = audio = None
    audios: list[AudioStream] = []
    for s in info.get("streams", []):
        if s["codec_type"] == "video" and video is None and not s.get("disposition", {}).get("attached_pic"):
            n, d = _frac(s.get("avg_frame_rate") if s.get("avg_frame_rate", "0/0") != "0/0" else s.get("r_frame_rate"))
            video = VideoStream(index=s["index"], codec=s["codec_name"], profile=s.get("profile"), width=s["width"],
                                height=s["height"], pix_fmt=s.get("pix_fmt"), fps_num=n, fps_den=d,
                                frames=int(s["nb_frames"]) if s.get("nb_frames", "").isdigit() else None,
                                duration_sec=float(s["duration"]) if s.get("duration") else None)
        elif s["codec_type"] == "audio":
            audios.append(AudioStream(index=s["index"], codec=s.get("codec_name", "?"), sample_rate=int(s.get("sample_rate", 0)),
                                      channels=int(s.get("channels", 0)),
                                      duration_sec=float(s["duration"]) if s.get("duration") else None))
    if video is None and not audios:
        raise EngineError("E_UNSUPPORTED_MEDIA", details={"path": str(path)})
    duration = float(fmt.get("duration") or (video.duration_sec if video else None) or audios[0].duration_sec or 0.0)
    if video is not None and check_cfr:
        video.is_cfr = verify_cfr(path, video, cancel)
    return MediaInfo(path=str(path), size=int(fmt.get("size", path.stat().st_size)), duration_sec=duration,
                     container=fmt.get("format_name"), video=video, audio=audios)


def verify_cfr(path: Path, video: VideoStream, cancel=None) -> bool:
    """Constant frame rate iff all packet pts deltas are equal (±1 tick for rounding)."""
    res = run([find_tool("ffprobe"), "-v", "error", "-select_streams", f"v:{0}", "-show_entries", "packet=pts",
               "-of", "csv=p=0", str(path)], cancel=cancel, stage="ingest")
    pts = np.array([int(x) for x in res.text.split() if x.lstrip("-").isdigit()], dtype=np.int64)
    if len(pts) < 3:
        return True
    d = np.diff(np.sort(pts))
    return bool(d.max() - d.min() <= 1)


def audio_source(ctx: jobs.JobContext, info: MediaInfo) -> tuple[Path, int]:
    """(file, n-th audio stream) — an external recorder wins over the video's own track."""
    st = ctx.state
    if st.inputs.audio:
        return ctx.abs(st.inputs.audio[0].path), 0
    n = st.inputs.audio_stream
    if n >= len(info.audio):
        raise EngineError("E_NO_AUDIO", details={"audio_stream": n, "streams": len(info.audio)})
    return ctx.abs(st.inputs.video[0].path), n


def compute_envelope(wav: Path, on_progress=None, cancel=None) -> tuple[np.ndarray, np.ndarray | None]:
    """RMS per 10 ms: mono mix (n,), and per-channel (n,2) when stereo. Streams the file in 60 s blocks."""
    mono: list[np.ndarray] = []
    lr: list[np.ndarray] = []
    with sf.SoundFile(str(wav)) as f:
        total = f.frames
        carry = np.zeros((0, f.channels), dtype=np.float32)
        done = 0
        while True:
            if cancel:
                cancel.check("ingest")
            block = f.read(HOP * 6000, dtype="float32", always_2d=True)
            if len(block) == 0:
                break
            done += len(block)
            data = np.concatenate([carry, block])
            n = len(data) // HOP
            carry = data[n * HOP:]
            if n:
                x = data[: n * HOP].reshape(n, HOP, -1)
                mono.append(np.sqrt(np.mean(np.mean(x, axis=2) ** 2, axis=1)))
                if f.channels >= 2:
                    lr.append(np.sqrt(np.mean(x[:, :, :2] ** 2, axis=1)))
            if on_progress:
                on_progress(done / max(1, total))
        if len(carry):
            pad = np.zeros((HOP - len(carry), f.channels), dtype=np.float32)
            x = np.concatenate([carry, pad]).reshape(1, HOP, -1)
            mono.append(np.sqrt(np.mean(np.mean(x, axis=2) ** 2, axis=1)))
            if f.channels >= 2:
                lr.append(np.sqrt(np.mean(x[:, :, :2] ** 2, axis=1)))
    env = np.concatenate(mono).astype(np.float32) if mono else np.zeros(0, np.float32)
    return env, (np.concatenate(lr).astype(np.float32) if lr else None)


def stream_start_times(path: Path) -> tuple[float, float]:
    """(video start, audio start) seconds from the container; missing -> 0."""
    info = ffprobe_json(path)
    v = a = 0.0
    seen_v = seen_a = False
    for s in info.get("streams", []):
        t = float(s.get("start_time") or 0.0)
        if s["codec_type"] == "video" and not seen_v:
            v, seen_v = t, True
        elif s["codec_type"] == "audio" and not seen_a:
            a, seen_a = t, True
    return v, a


def target_rate(video: VideoStream) -> tuple[int, int]:
    """Nearest broadcast rate to the stream's average frame rate (what a VFR file 'means')."""
    from ..core.timebase import Rate

    avg = video.fps_num / video.fps_den
    for n, d in ((24000, 1001), (30000, 1001), (60000, 1001), (120000, 1001)):       # NTSC family: within 0.3 %
        if abs(avg - n / d) / (n / d) < 0.003:
            return n, d
    if abs(avg - round(avg)) / max(1, round(avg)) < 0.005:                           # 40.008 -> 40: never an odd grid
        return round(avg), 1
    r = Rate.parse(avg)
    return r.num, r.den


def conform_cfr(src: Path, video: VideoStream, dst: Path, duration: float, ctx: "jobs.JobContext") -> VideoStream:
    """VFR -> CFR: one ffmpeg pass that re-times frames onto the grid (drop/duplicate, never stretch), video only.
    Timestamps start at 0 = the first original video frame, so the audio offset math in `run_ingest` stays valid.
    Keyframe every second keeps the result friendly to smartcut."""
    num, den = target_rate(video)
    gop = max(1, round(num / den))
    tmp = dst.with_suffix(".part.mp4")
    run_ffmpeg(["-i", str(src), "-map", "0:v:0", "-an", "-vf", f"setpts=PTS-STARTPTS,fps={num}/{den}:round=near",
                vsync_flag(), "cfr", *h264_args("master"), "-pix_fmt", "yuv420p",
                "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0", "-movflags", "+faststart", str(tmp)],
               duration_sec=duration, cancel=ctx.cancel, stage="ingest",
               on_progress=lambda f: ctx.progress("ingest", 5 + 25 * f))
    replace_with_retry(tmp, dst)
    out = probe(dst, check_cfr=True, cancel=ctx.cancel).video
    if out is None or out.is_cfr is False:
        raise EngineError("E_UNSUPPORTED_MEDIA", details={"reason": "CFR conform failed"})
    return out


def extract_room_tone(wav48: Path, env: np.ndarray, out: Path) -> float:
    """Quietest `ROOM_TONE_SEC` of the programme (minimum moving-average of the envelope) → roomtone.wav.
    Returns its level in dBFS."""
    win = min(int(ROOM_TONE_SEC * 100), len(env))
    if win < 10:
        raise EngineError("E_UNSUPPORTED_MEDIA", "ההקלטה קצרה מדי")
    cum = np.concatenate([[0.0], np.cumsum(env.astype(np.float64))])
    means = (cum[win:] - cum[:-win]) / win
    i = int(np.argmin(means))
    level = float(20 * np.log10(max(means[i], 1e-9)))
    with sf.SoundFile(str(wav48)) as f:
        f.seek(i * HOP)
        data = f.read(win * HOP, dtype="float32", always_2d=True)
        ch, sr = f.channels, f.samplerate
    fade = int(0.02 * sr)
    ramp = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
    data[:fade] *= ramp
    data[-fade:] *= ramp[::-1]
    sf.write(str(out), data, sr, subtype="PCM_16")
    return level


# ---------------------------------------------------------------------------------------- stage
def cache_key(ctx: jobs.JobContext) -> str:
    st = ctx.state
    return jobs.sha("ingest", VERSION, [(s.path, s.fingerprint.head_tail_sha256 if s.fingerprint else None)
                                         for s in (*st.inputs.video, *st.inputs.audio)], st.inputs.audio_stream)


def run_ingest(ctx: jobs.JobContext) -> dict[str, str]:
    stage = "ingest"
    video_path = ctx.abs(ctx.state.inputs.video[0].path)
    info = probe(video_path, cancel=ctx.cancel)
    notes: list[str] = []
    if info.video is not None:                    # the project card still (best effort, one decoded frame)
        from ..export import thumbs

        thumbs.project_thumb(ctx.studio, video_path, info.duration_sec, ctx.cancel)
    if info.video is not None and info.video.is_cfr is False:
        notes.append("W_VFR_DETECTED")
        ctx.warn("W_VFR_DETECTED")           # conformed to CFR below
    ctx.progress(stage, 5)
    cache = ctx.cache_dir
    conformed: Path | None = None
    if info.video is not None and info.video.is_cfr is False:
        conformed = cache / "video_cfr.mp4"
        info.source_was_vfr = True
        info.video = conform_cfr(video_path, info.video, conformed, info.duration_sec, ctx)
        info.conformed_path = ctx.rel(conformed)
        ctx.warn("W_VFR_CONFORMED")
        notes.append("W_VFR_CONFORMED")
    v_start, a_start = stream_start_times(video_path) if src_is_video(ctx) else (0.0, 0.0)
    info.audio_offset_sec = round(a_start - v_start, 6)
    if not src_is_video(ctx):
        info.audio_offset_sec, info.audio_sync_confidence = _sync_external(ctx, video_path, audio_path_of(ctx), info, notes)
        info.audio_sync_method = "xcorr"
    src, n = audio_source(ctx, info if src_is_video(ctx) else probe(audio_path_of(ctx), check_cfr=False))
    a48, a16 = cache / "audio_48k.wav", cache / "audio_16k.wav"
    channels = 2 if _channels(ctx, src, n, info) >= 2 else 1
    fix = _audio_offset_filter(info.audio_offset_sec)
    run_ffmpeg(["-i", str(src), "-map", f"0:a:{n}", *fix, "-ac", str(channels), "-ar", "48000", "-c:a", "pcm_s16le", str(a48),
                "-map", f"0:a:{n}", *fix, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(a16)],
               duration_sec=info.duration_sec, cancel=ctx.cancel, stage=stage,
               on_progress=lambda f: ctx.progress(stage, 30 + 45 * f))
    ctx.check_cancel(stage)
    env, env_lr = compute_envelope(a48, lambda f: ctx.progress(stage, 75 + 15 * f), ctx.cancel)
    np.save(cache / "envelope_10ms.npy", env)
    arts = {"audio_48k": ctx.rel(a48), "audio_16k": ctx.rel(a16), "envelope": ctx.rel(cache / "envelope_10ms.npy")}
    if conformed is not None:
        arts["video_cfr"] = ctx.rel(conformed)
    if env_lr is not None:
        np.save(cache / "envelope_lr_10ms.npy", env_lr)
        arts["envelope_lr"] = ctx.rel(cache / "envelope_lr_10ms.npy")
    ctx.progress(stage, 92)
    tone = ctx.studio / "roomtone.wav"
    level = extract_room_tone(a48, env, tone)
    if level > ROOM_TONE_MAX_DBFS:
        notes.append("W_NO_ROOM_TONE")
        ctx.warn("W_NO_ROOM_TONE", level_dbfs=round(level, 1))
    arts["roomtone"] = ctx.rel(tone)
    mi = cache / "media_info.json"
    write_json_atomic(mi, json.loads(info.model_dump_json()), keep_bak=False)
    arts["media_info"] = ctx.rel(mi)
    if info.video is not None:
        from . import cues

        ctx.progress(stage, 94)
        if not cues.build(ctx, conformed or video_path, env):
            notes.append("W_CUES_FAILED")                     # non-fatal: camera cuts, angles, loudness peaks (`.studio/*.json`)
    ctx.state.stages[stage].warnings = notes
    return arts


def _sync_external(ctx: jobs.JobContext, video: Path, recorder: Path, info: MediaInfo, notes: list[str]) -> tuple[float, float]:
    """A separately started recorder: find where the camera's own sound sits in it (cross-correlation)."""
    from . import audio_sync

    cache = ctx.cache_dir
    cam, rec = cache / "sync_cam_8k.wav", cache / "sync_rec_8k.wav"
    sec = str(audio_sync.MAX_SEC)
    run_ffmpeg(["-i", str(video), "-map", f"0:a:{min(ctx.state.inputs.audio_stream, max(len(info.audio) - 1, 0))}", "-t", sec,
                "-ac", "1", "-ar", str(audio_sync.SYNC_SR), "-c:a", "pcm_s16le", str(cam)], cancel=ctx.cancel, stage="ingest")
    run_ffmpeg(["-i", str(recorder), "-map", "0:a:0", "-t", sec, "-ac", "1", "-ar", str(audio_sync.SYNC_SR), "-c:a", "pcm_s16le", str(rec)],
               cancel=ctx.cancel, stage="ingest")
    offset, conf = audio_sync.estimate_from_files(cam, rec)
    cam.unlink(missing_ok=True)
    rec.unlink(missing_ok=True)
    if conf < audio_sync.MIN_CONFIDENCE:
        notes.append("W_AUDIO_SYNC_LOW")
        ctx.warn("W_AUDIO_SYNC_LOW", confidence=round(conf, 1))
        return 0.0, conf
    return offset, conf


def _audio_offset_filter(offset: float) -> list[str]:
    """Put the extracted audio on the VIDEO's clock: audio that starts late is delayed, early audio is trimmed."""
    if abs(offset) < 0.0005:
        return []
    if offset > 0:
        ms = round(offset * 1000)
        return ["-af", f"adelay={ms}:all=1"]
    return ["-af", f"atrim=start={-offset:.6f},asetpts=PTS-STARTPTS"]


def src_is_video(ctx: jobs.JobContext) -> bool:
    return not ctx.state.inputs.audio


def audio_path_of(ctx: jobs.JobContext) -> Path:
    return ctx.abs(ctx.state.inputs.audio[0].path)


def _channels(ctx: jobs.JobContext, src: Path, n: int, info: MediaInfo) -> int:
    streams = info.audio if src_is_video(ctx) else probe(src, check_cfr=False).audio
    return streams[n].channels if n < len(streams) else 1


IMPL = jobs.StageImpl(VERSION, cache_key, run_ingest)
