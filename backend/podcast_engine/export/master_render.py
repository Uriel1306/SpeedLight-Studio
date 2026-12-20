"""Master render (ARCHITECTURE §7.3): smartcut (in-process, exact Fraction times) for picture, one continuous
48 kHz PCM render for sound, ffmpeg for assets and the final mux. Source media is only ever read.

Picture: source runs are cut with smartcut (re-encodes only boundary GOPs). With asset inserts the runs and the
conformed assets are joined by one ffmpeg re-encode (stream-copy joins around assets are an M3 optimisation).
Sound: never stream-copied; segment audio is placed from ABSOLUTE sample indices (no accumulated drift) with an
equal-power crossfade at every cut and J-cuts expressed in frames.
"""
from __future__ import annotations

import os
import shutil
from fractions import Fraction
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

from ..core import offsets as off
from ..core import timebase as tb
from ..core.atomic import replace_with_retry
from ..core.encoders import h264_args
from ..core.errors import Cancelled, EngineError
from ..core.procs import CancelToken, ffprobe_json, run_ffmpeg, vsync_flag
from ..models.timeline import OffsetMap, Segment

Progress = Callable[[float], None]


# ============================================================================================== picture
def _frame_times(mc) -> list[Fraction]:
    return [Fraction(t) for t in mc.video_frame_times]


def smartcut_frames(src: Path, ranges: list[tuple[int, int]], out: Path, cancel: CancelToken,
                    on_progress: Progress | None = None) -> None:
    """Cut half-open frame ranges [a, b) from `src` into a video-only file. Frame -> exact Fraction time."""
    from smartcut.cut_video import (AudioExportInfo, CancelObject, VideoExportMode, VideoExportQuality, VideoSettings,
                                    smart_cut)
    from smartcut.media_container import MediaContainer

    mc = MediaContainer(str(src))
    try:
        ft, start = _frame_times(mc), mc.video_frame_times[0] * 0 + mc.start_time
        n = len(ft)
        segs = [(ft[a] - start, (ft[b] - start) if b < n else mc.duration) for a, b in ranges]
        co = CancelObject()
        state = {"total": 0, "done": 0}

        class Prog:
            def emit(self, value: int) -> None:
                if not state["total"]:
                    state["total"] = max(1, value)
                else:
                    state["done"] += 1
                    if on_progress:
                        on_progress(min(1.0, state["done"] / state["total"]))
                if cancel.is_set():
                    co.cancelled = True

        exc = smart_cut(mc, segs, str(out), audio_export_info=AudioExportInfo(output_tracks=[]),
                        video_settings=VideoSettings(VideoExportMode.SMARTCUT, VideoExportQuality.NORMAL, "copy"),
                        progress=Prog(), cancel_object=co)
    finally:
        mc.close()
    cancel.check("export")
    if exc is not None:
        raise exc


def reencode_frames(src: Path, ranges: list[tuple[int, int]], out: Path, rate: tb.Rate, duration: float,
                    cancel: CancelToken, on_progress: Progress | None = None) -> None:
    """Fallback: select frames by number and re-encode (slow, always works)."""
    sel = "+".join(f"between(n\\,{a}\\,{b - 1})" for a, b in ranges)
    run_ffmpeg(["-i", str(src), "-an", "-vf", f"select='{sel}',setpts=N/({rate.num}/{rate.den})/TB", vsync_flag(), "passthrough",
                "-r", f"{rate.num}/{rate.den}", *h264_args("master"), "-pix_fmt", "yuv420p",
                str(out)], duration_sec=duration, cancel=cancel, stage="export", on_progress=on_progress)


def render_video(omap: OffsetMap, project_dir: Path, work: Path, cancel: CancelToken, warn: Callable[..., None],
                 on_progress: Progress | None = None) -> Path:
    rate = off.rate_of(omap)
    src = project_dir / Path(next(s.path for s in omap.sources if s.id == "V1"))
    info = ffprobe_json(src)
    vs = next(s for s in info["streams"] if s["codec_type"] == "video")
    duration = float(info.get("format", {}).get("duration") or 0)

    # group consecutive source segments into runs; an asset closes a run
    parts: list[tuple[str, object]] = []
    run_: list[tuple[int, int]] = []
    for s in omap.segments:
        if s.kind == "source":
            if run_ and s.src_in < run_[-1][1]:               # a re-ordered cut jumps backwards: frame selection is chronological, so start a new run
                parts.append(("src", run_))
                run_ = []
            run_.append((s.src_in, s.src_out))
        else:
            if run_:
                parts.append(("src", run_))
                run_ = []
            parts.append(("asset", s))
    if run_:
        parts.append(("src", run_))

    def cut(ranges: list[tuple[int, int]], out: Path, prog: Progress | None) -> None:
        try:
            smartcut_frames(src, ranges, out, cancel, prog)
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001 - smartcut is a library; any failure falls back to a full re-encode
            warn("E_SMARTCUT_FALLBACK", reason=f"{type(e).__name__}: {str(e)[:120]}")
            reencode_frames(src, ranges, out, rate, duration, cancel, prog)

    if len(parts) == 1:
        out = work / "video_master.mp4"
        cut(parts[0][1], out, on_progress)       # type: ignore[arg-type]
        return out
    files: list[Path] = []
    for i, (kind, payload) in enumerate(parts):
        f = work / f"part_{i:03d}.mp4"
        if kind == "src":
            raw = work / f"raw_{i:03d}.mp4"
            cut(payload, raw, None)               # type: ignore[arg-type]
            # smartcut flags its final packet as 'discard'; a stream-copy remux clears it so every frame survives
            run_ffmpeg(["-i", str(raw), "-c", "copy", str(f)], cancel=cancel, stage="export")
        else:
            seg: Segment = payload                # type: ignore[assignment]
            f = Path(project_dir) / str(seg.asset_path)       # already conformed (assets_conform), nothing to do here
        files.append(f)
        cancel.check("export")
        if on_progress:
            on_progress((i + 1) / len(parts))
    expected = sum(s.length for s in omap.segments)
    out = work / "video_master.mp4"
    if not join_copy(files, out, expected, cancel):
        warn("W_JOIN_REENCODED")
        lst = work / "concat.txt"
        lst.write_text("".join(concat_line(p) for p in files), encoding="utf-8")
        run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), *h264_args("master"),
                    "-pix_fmt", "yuv420p", "-r", f"{rate.num}/{rate.den}", str(out)], cancel=cancel, stage="export")
    return out


def concat_line(p: Path) -> str:
    """One ffconcat `file` line; a single quote inside the path must be written as quote-backslash-quote-quote or the demuxer misreads it."""
    return "file '" + p.as_posix().replace("'", "'" + chr(92) + "''") + "'" + chr(10)


def move_into_place(tmp: Path, out: Path) -> None:
    """Atomic when `tmp` is on the same volume; when the cache was redirected to another drive, copy to a `.partial`
    sibling of `out` first (os.replace cannot cross volumes) and rename inside the output volume."""
    try:
        replace_with_retry(tmp, out)
        return
    except PermissionError as e:
        raise EngineError("E_OUTPUT_LOCKED", details={"path": str(out)}) from e
    except OSError:
        pass
    part = out.with_name(f".{out.name}.partial")
    try:
        shutil.copyfile(tmp, part)
        replace_with_retry(part, out)
    except PermissionError as e:
        raise EngineError("E_OUTPUT_LOCKED", details={"path": str(out)}) from e
    finally:
        part.unlink(missing_ok=True)
    tmp.unlink(missing_ok=True)


def count_frames(path: Path) -> int:
    from ..core.procs import run, find_tool

    r = run([find_tool("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
             "stream=nb_read_frames", "-of", "csv=p=0", str(path)], check=False)
    try:
        return int(r.text.strip().rstrip(","))
    except ValueError:
        return -1


def join_copy(files: list[Path], out: Path, expected_frames: int, cancel: CancelToken) -> bool:
    """Stream-copy join: every part -> MPEG-TS (parameter sets in-band) -> concat demuxer -> mp4. Valid only if the
    result has exactly `expected_frames` frames; otherwise the caller re-encodes. Parts must share codec and size
    (assets are conformed to the source's, see assets_conform)."""
    try:
        codec = next(s["codec_name"] for s in ffprobe_json(files[0])["streams"] if s["codec_type"] == "video")
        bsf = {"h264": "h264_mp4toannexb", "hevc": "hevc_mp4toannexb"}.get(codec)
        if bsf is None:
            return False
        tss = []
        for i, f in enumerate(files):
            ts = out.parent / f"join_{i:03d}.ts"
            run_ffmpeg(["-i", str(f), "-map", "0:v:0", "-c", "copy", "-bsf:v", bsf, "-f", "mpegts", str(ts)], cancel=cancel, stage="export")
            tss.append(ts)
        lst = out.parent / "join.txt"
        lst.write_text("".join(concat_line(p) for p in tss), encoding="utf-8")
        run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-bsf:a", "aac_adtstoasc", str(out)], cancel=cancel, stage="export")
        return count_frames(out) == expected_frames
    except Cancelled:
        raise
    except EngineError:
        return False


# ============================================================================================== sound
class _Src:
    """Zero-padded random access to a PCM file as float32 (n, channels)."""

    def __init__(self, path: Path, channels: int):
        self.f = sf.SoundFile(str(path))
        self.ch = channels

    def read(self, start: int, n: int) -> np.ndarray:
        out = np.zeros((n, self.ch), np.float32)
        lo, hi = max(0, start), min(self.f.frames, start + n)
        if hi > lo:
            self.f.seek(lo)
            data = self.f.read(hi - lo, dtype="float32", always_2d=True)
            if data.shape[1] != self.ch:
                data = np.repeat(data[:, :1], self.ch, axis=1) if data.shape[1] == 1 else data[:, : self.ch]
            out[lo - start: lo - start + len(data)] = data
        return out

    def close(self) -> None:
        self.f.close()


def plan_audio(omap: OffsetMap) -> list[dict]:
    """Per segment: c (master sample where its audio takes over), src0 (source sample at c), h (half crossfade)."""
    rate, sr = off.rate_of(omap), omap.sample_rate
    segs, plan = omap.segments, []
    for i, s in enumerate(segs):
        lead = s.audio_lead_frames if i > 0 else 0
        c = 0 if i == 0 else tb.frame_to_sample(s.master_in - lead, rate, sr)
        src0 = tb.frame_to_sample(s.src_in - lead, rate, sr) if s.kind == "source" else (c - tb.frame_to_sample(s.master_in, rate, sr))
        plan.append({"seg": s, "c": c, "src0": src0, "x": int(round(s.crossfade_ms * sr / 1000))})
    total = tb.frame_to_sample(omap.master_frames, rate, sr)
    for i, p in enumerate(plan):
        prev_c = plan[i - 1]["c"] if i else None
        next_c = plan[i + 1]["c"] if i + 1 < len(plan) else total
        h = p["x"] // 2 if i else 0
        if prev_c is not None:
            h = min(h, (p["c"] - prev_c) // 2)
        h = min(h, (next_c - p["c"]) // 2)
        p["h"] = max(0, h)
    return plan


PATCH_FADE_SEC = 0.010


def render_audio(omap: OffsetMap, project_dir: Path, audio_wav: Path, out_wav: Path, cancel: CancelToken,
                 block_sec: int = 10, asset_wavs: dict[str, Path] | None = None, on_progress: Progress | None = None,
                 roomtone: Path | None = None) -> int:
    """Write the master PCM (float32 -> PCM_24). Returns the number of samples written."""
    sr = omap.sample_rate
    rate = off.rate_of(omap)
    with sf.SoundFile(str(audio_wav)) as f:
        ch = f.channels
    plan = plan_audio(omap)
    total = tb.frame_to_sample(omap.master_frames, rate, sr)
    block = max(sr, block_sec * sr)
    main = _Src(audio_wav, ch)
    assets: dict[str, _Src] = {}
    tone: np.ndarray | None = None
    if roomtone is not None and Path(roomtone).exists():
        tone, _ = sf.read(str(roomtone), dtype="float32", always_2d=True)
        tone = np.repeat(tone[:, :1], ch, axis=1) if tone.shape[1] != ch else tone
    fade = max(1, int(PATCH_FADE_SEC * sr))
    patches = [(tb.frame_to_sample(p["master_in"], rate, sr), tb.frame_to_sample(p["master_in"] + p["frames"], rate, sr))
               for p in omap.audio_patches]

    def fill(lo: int, hi: int) -> np.ndarray:
        """Room tone by ABSOLUTE index (block-size independent); digital silence only if the project has none."""
        if tone is None or len(tone) == 0:
            return np.zeros((hi - lo, ch), np.float32)
        return tone[np.arange(lo, hi) % len(tone)]

    def reader(p: dict) -> tuple[_Src, float]:
        s: Segment = p["seg"]
        if s.kind == "source":
            return main, 1.0
        key = s.asset or ""
        if key not in assets and asset_wavs and key in asset_wavs:
            assets[key] = _Src(asset_wavs[key], ch)
        return assets.get(key) or main, 10 ** (s.gain_db / 20)

    def samples(p: dict, lo: int, hi: int) -> np.ndarray:
        s: Segment = p["seg"]
        if s.kind == "asset" and not (asset_wavs and (s.asset or "") in asset_wavs):
            x = fill(lo, hi)                                       # asset without sound: room tone of the right length
        else:
            src, g = reader(p)
            x = src.read(p["src0"] + (lo - p["c"]), hi - lo) * np.float32(g)
        for s0, s1 in patches:                                     # AUDIO_PATCH: mute + room tone, 10 ms edges
            a, b = max(lo, s0), min(hi, s1)
            if b > a:
                idx = np.arange(a, b)
                w = np.clip(np.minimum(idx - s0 + 1, s1 - idx) / fade, 0, 1).astype(np.float32)[:, None]
                x[a - lo: b - lo] = x[a - lo: b - lo] * (1 - w) + fill(a, b) * w
        return x

    written = 0
    try:
        with sf.SoundFile(str(out_wav), "w", samplerate=sr, channels=ch, subtype="PCM_24") as out:
            def emit_range(p: dict, lo: int, hi: int) -> None:
                nonlocal written
                for a in range(lo, hi, block):
                    cancel.check("export")
                    out.write(samples(p, a, min(hi, a + block)))
                written += max(0, hi - lo)

            for i, p in enumerate(plan):
                lo = 0 if i == 0 else p["c"] + p["h"]
                nxt = plan[i + 1] if i + 1 < len(plan) else None
                hi = total if nxt is None else nxt["c"] - nxt["h"]
                emit_range(p, lo, hi)
                if nxt is not None and nxt["h"] > 0:                 # equal-power crossfade centred on the cut
                    a, b = nxt["c"] - nxt["h"], nxt["c"] + nxt["h"]
                    t = (np.arange(b - a, dtype=np.float64) + 0.5) / (b - a) * (np.pi / 2)
                    fade_out, fade_in = np.cos(t)[:, None].astype(np.float32), np.sin(t)[:, None].astype(np.float32)
                    out.write(samples(p, a, b) * fade_out + samples(nxt, a, b) * fade_in)
                    written += b - a
                if on_progress:
                    on_progress((i + 1) / len(plan))
    finally:
        main.close()
        for a_ in assets.values():
            a_.close()
    if written != total:
        raise EngineError("E_RENDER_FAILED", details={"samples": written, "expected": total})
    return written


def asset_audio_wavs(omap: OffsetMap, project_dir: Path) -> dict[str, Path]:
    """Conformed asset sound (48 kHz, programme channels, loudness-matched, room-tone padded) from the conform cache."""
    return {s.asset: Path(project_dir) / s.asset_audio_path for s in omap.segments
            if s.kind == "asset" and s.asset and s.asset_audio_path}


# ============================================================================================== orchestration
def mux(video: Path, audio: Path, out: Path, cancel: CancelToken) -> None:
    run_ffmpeg(["-i", str(video), "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
                "-ar", "48000", "-movflags", "+faststart", str(out)], cancel=cancel, stage="export")


def render_master(omap: OffsetMap, project_dir: Path, audio_wav: Path, out: Path, work: Path, cancel: CancelToken,
                  warn: Callable[..., None], block_sec: int = 10, on_progress: Progress | None = None) -> Path:
    """Render the whole master to `out` (atomic: temp file in `work`, then os.replace)."""
    work.mkdir(parents=True, exist_ok=True)
    p = lambda lo, hi: (lambda f: on_progress and on_progress(lo + (hi - lo) * f))  # noqa: E731
    video = render_video(omap, project_dir, work, cancel, warn, p(0, 0.55))
    wavs = asset_audio_wavs(omap, project_dir)
    master_wav = work / "audio_master.wav"
    tone = Path(project_dir) / omap.roomtone_path if omap.roomtone_path else None
    render_audio(omap, project_dir, audio_wav, master_wav, cancel, block_sec, wavs, p(0.55, 0.85), roomtone=tone)
    tmp = work / "master_tmp.mp4"
    mux(video, master_wav, tmp, cancel)
    out.parent.mkdir(parents=True, exist_ok=True)
    move_into_place(tmp, out)
    if on_progress:
        on_progress(1.0)
    return out
