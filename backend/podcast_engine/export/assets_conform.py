"""Asset conform cache (ARCHITECTURE §6.8): every `insert_external` asset is conformed ONCE into
`.studio/cache/conform/` to the master's format, so inserts never cause format mismatches or sync drift.

Output per asset: `<key>.v.mp4` (video only, same fps / size / pix_fmt / profile, exact frame count) and
`<key>.a.wav` (48 kHz, programme channel count, RMS-matched to the programme, room-tone padded to the video length).
`key = sha256(asset bytes + target format)`; nothing is re-encoded when the key is unchanged.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from ..core import timebase as tb
from ..core.atomic import write_json_atomic
from ..core.encoders import h264_args
from ..core.procs import CancelToken, ffprobe_json, run_ffmpeg

MAX_LOUDNESS_GAIN_DB = 12.0
SILENCE_FLOOR_DB = -50.0
VERSION = "1"


@dataclass(frozen=True)
class Target:
    rate: tb.Rate
    width: int
    height: int
    channels: int
    sample_rate: int = 48000
    profile: str = "high"
    programme_rms_db: float = -20.0       # RMS of the programme's non-silent frames, dBFS


@dataclass
class Conformed:
    video: Path
    audio: Path | None
    frames: int
    gain_db: float                         # loudness gain baked into the wav
    key: str


def file_sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def conform_key(asset_sha: str, t: Target) -> str:
    return hashlib.sha256(json.dumps([VERSION, asset_sha, t.rate.num, t.rate.den, t.width, t.height, t.channels, t.sample_rate,
                                      t.profile, round(t.programme_rms_db, 1)]).encode()).hexdigest()[:24]


def rms_db(x: np.ndarray, floor_db: float = SILENCE_FLOOR_DB) -> float | None:
    """RMS in dBFS over the non-silent 10 ms frames (so pauses do not drag the level down). None = all silence."""
    mono = x.mean(axis=1) if x.ndim > 1 else x
    n = len(mono) // 480
    if n == 0:
        return None
    fr = np.sqrt(np.mean(mono[: n * 480].reshape(n, 480).astype(np.float64) ** 2, axis=1))
    live = fr[fr > 10 ** (floor_db / 20)]
    if len(live) == 0:
        return None
    return float(20 * np.log10(np.sqrt(np.mean(live ** 2))))


def programme_rms_db(envelope: np.ndarray, floor_db: float = SILENCE_FLOOR_DB) -> float:
    live = envelope[envelope > 10 ** (floor_db / 20)]
    return float(20 * np.log10(np.sqrt(np.mean(live.astype(np.float64) ** 2)))) if len(live) else -20.0


def loudness_gain(asset_db: float | None, programme_db: float) -> float:
    if asset_db is None:
        return 0.0
    return float(np.clip(programme_db - asset_db, -MAX_LOUDNESS_GAIN_DB, MAX_LOUDNESS_GAIN_DB))


def conform_asset(src: Path, out_dir: Path, t: Target, cancel: CancelToken, roomtone: Path | None = None) -> Conformed:
    out_dir.mkdir(parents=True, exist_ok=True)
    key = conform_key(file_sha256(src), t)
    v, a, meta = out_dir / f"{key}.v.mp4", out_dir / f"{key}.a.wav", out_dir / f"{key}.json"
    if v.exists() and meta.exists():
        m = json.loads(meta.read_text(encoding="utf-8"))
        return Conformed(v, a if m["has_audio"] else None, m["frames"], m["gain_db"], key)
    info = ffprobe_json(src)
    dur = float(info.get("format", {}).get("duration") or 0)
    frames = max(1, tb.time_to_frame(tb.float_to_fraction(dur), t.rate, "round"))
    fps = f"{t.rate.num}/{t.rate.den}"
    tmp_v = out_dir / f"{key}.part.mp4"
    run_ffmpeg(["-i", str(src), "-map", "0:v:0", "-an", "-vf",
                f"scale={t.width}:{t.height}:force_original_aspect_ratio=decrease,pad={t.width}:{t.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}",
                "-frames:v", str(frames), *h264_args("master"), "-profile:v", t.profile,
                "-pix_fmt", "yuv420p", "-g", str(max(1, round(t.rate.num / t.rate.den))), "-sc_threshold", "0", str(tmp_v)],
               cancel=cancel, stage="optimize")
    has_audio = any(s["codec_type"] == "audio" for s in info.get("streams", []))
    gain = 0.0
    if has_audio:
        tmp_a = out_dir / f"{key}.raw.wav"
        run_ffmpeg(["-i", str(src), "-vn", "-ac", str(t.channels), "-ar", str(t.sample_rate), "-c:a", "pcm_f32le", str(tmp_a)],
                   cancel=cancel, stage="optimize")
        x, sr = sf.read(str(tmp_a), dtype="float32", always_2d=True)
        gain = loudness_gain(rms_db(x), t.programme_rms_db)
        x = x * np.float32(10 ** (gain / 20))
        want = tb.frame_to_sample(frames, t.rate, sr)
        if len(x) < want:                                   # asset sound shorter than its picture: room tone, not digital silence
            pad = np.zeros((want - len(x), x.shape[1]), np.float32)
            if roomtone is not None and roomtone.exists():
                rt, _ = sf.read(str(roomtone), dtype="float32", always_2d=True)
                if rt.shape[1] != x.shape[1]:
                    rt = np.repeat(rt[:, :1], x.shape[1], axis=1)
                pad = np.resize(rt, (len(pad), x.shape[1])).astype(np.float32)
            x = np.concatenate([x, pad])
        sf.write(str(tmp_a.with_name(f"{key}.a.part.wav")), x[:want], sr, subtype="FLOAT")
        tmp_a.unlink(missing_ok=True)
        tmp_a.with_name(f"{key}.a.part.wav").replace(a)
    tmp_v.replace(v)
    write_json_atomic(meta, {"frames": frames, "gain_db": round(gain, 2), "has_audio": has_audio, "source_sha": key}, keep_bak=False)
    return Conformed(v, a if has_audio else None, frames, gain, key)
