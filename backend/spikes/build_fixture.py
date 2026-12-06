"""Build a synthetic Hebrew 'episode' from per-line TTS WAVs with known ground-truth timing.

Output (next to the lines dir):
  episode_synth_48k.wav   48 kHz mono 16-bit, lines separated by random pauses over a low room-noise bed
  episode_synth_truth.json  [{line, text, start, end}] in seconds
Optional --repeat N concatenates the script N times (for longer RTF benchmarks).
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48_000


def load_resampled(path: Path) -> np.ndarray:
    # ffmpeg does the resampling; we pass the Hebrew path as a list argument (no shell).
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(out, dtype=np.float32)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lines-dir", type=Path, required=True)
    ap.add_argument("--script", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--seed", type=int, default=81)
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    texts = [t.strip() for t in args.script.read_text(encoding="utf-8").splitlines() if t.strip()]
    wavs = sorted(args.lines_dir.glob("line_*.wav"))
    assert len(wavs) == len(texts), (len(wavs), len(texts))
    clips = [load_resampled(w) for w in wavs]

    pieces: list[np.ndarray] = []
    truth = []
    t = 0.0
    lead = np.zeros(int(1.0 * SR), dtype=np.float32)
    pieces.append(lead)
    t += len(lead) / SR
    for rep in range(args.repeat):
        for i, (clip, text) in enumerate(zip(clips, texts), start=1):
            truth.append({"rep": rep, "line": i, "text": text, "start": round(t, 4), "end": round(t + len(clip) / SR, 4)})
            pieces.append(clip.astype(np.float32))
            t += len(clip) / SR
            gap = np.zeros(int(rng.uniform(0.35, 1.3) * SR), dtype=np.float32)
            pieces.append(gap)
            t += len(gap) / SR

    audio = np.concatenate(pieces)
    # room-noise bed at about -58 dBFS so VAD/energy logic sees a realistic floor, not digital silence
    noise = rng.standard_normal(len(audio)).astype(np.float32)
    noise = np.convolve(noise, np.ones(8, dtype=np.float32) / 8, mode="same")
    noise *= 10 ** (-58 / 20) / (np.sqrt(np.mean(noise**2)) + 1e-12)
    audio = np.clip(audio * 0.8 + noise, -1.0, 1.0)

    args.out.mkdir(parents=True, exist_ok=True)
    suffix = "" if args.repeat == 1 else f"_x{args.repeat}"
    wav_path = args.out / f"episode_synth{suffix}_48k.wav"
    sf.write(str(wav_path), audio, SR, subtype="PCM_16")
    (args.out / f"episode_synth{suffix}_truth.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {wav_path} duration={len(audio)/SR:.1f}s lines={len(truth)}")


if __name__ == "__main__":
    main()
