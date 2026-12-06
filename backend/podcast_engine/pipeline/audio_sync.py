"""External-recorder sync: where does the camera's sound sit inside the recorder file?

Cross-correlation of 8 kHz mono copies (FFT, first minutes of each). The result is the offset to apply to the
recorder audio so that it lies on the VIDEO's clock: positive = delay it, negative = trim its head.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

SYNC_SR = 8000
MAX_SEC = 600
MIN_CONFIDENCE = 9.0              # peak height in standard deviations of the rest; chance maxima of noise stay near 5


def estimate_offset(cam: np.ndarray, rec: np.ndarray, sr: int = SYNC_SR) -> tuple[float, float]:
    """-> (offset_sec for the recorder audio, confidence). recorder[t + k] ~ camera[t]  =>  offset = -k / sr."""
    cam = np.asarray(cam, dtype=np.float64)
    rec = np.asarray(rec, dtype=np.float64)
    if len(cam) < sr or len(rec) < sr:
        return 0.0, 0.0
    cam = cam - cam.mean()
    rec = rec - rec.mean()
    n = 1 << int(np.ceil(np.log2(len(cam) + len(rec))))
    corr = np.fft.irfft(np.fft.rfft(rec, n) * np.conj(np.fft.rfft(cam, n)), n)
    lags = np.concatenate([np.arange(0, len(rec)), np.arange(-len(cam) + 1, 0)])       # lag k for each circular index
    valid = np.concatenate([corr[: len(rec)], corr[n - len(cam) + 1:]])
    mag = np.abs(valid)
    i = int(np.argmax(mag))
    peak = float(mag[i])
    keep = np.ones(len(mag), dtype=bool)
    keep[max(i - sr // 2, 0): i + sr // 2] = False                 # sidelobes of the peak itself are not "noise"
    level = float(np.std(valid[keep])) if keep.any() else 0.0
    level = level or 1e-12
    k = int(lags[i]) if i < len(rec) else int(-len(cam) + 1 + (i - len(rec)))
    return round(-k / sr, 6), peak / level


def _load(path: Path, sr: int) -> np.ndarray:
    with sf.SoundFile(str(path)) as f:
        data = f.read(frames=min(f.frames, sr * MAX_SEC), dtype="float32", always_2d=True)
    return data.mean(axis=1)


def estimate_from_files(cam_wav: Path, rec_wav: Path) -> tuple[float, float]:
    return estimate_offset(_load(cam_wav, SYNC_SR), _load(rec_wav, SYNC_SR))
