"""M0 spike (b): ivrit-ai turbo CT2 on this machine — compute-type selection, load time, RTF, peak RAM,
text accuracy (CER vs. known script) and word-timestamp error vs. ground-truth line onsets.

Usage:
  python spikes/bench_asr.py --audio <wav> [--truth <truth.json>] --model ivrit-ai/whisper-large-v3-turbo-ct2
        [--beam 1] [--threads N] [--hotwords "סופר-פארם, ההסתדרות"] --out <report.json>
Writes the transcript (words with times) next to the report for the parser spike.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

import subprocess

import numpy as np
import psutil
from rapidfuzz.distance import Levenshtein

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from podcast_engine.core.hardware import profile  # noqa: E402
from podcast_engine.pipeline.rough_cut.hebrew_norm import base_norm  # noqa: E402


class PeakRss:
    def __init__(self) -> None:
        self.proc = psutil.Process()
        self.peak = 0
        self.min_avail = 1 << 62
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.peak = max(self.peak, self.proc.memory_info().rss)
            self.min_avail = min(self.min_avail, psutil.virtual_memory().available)
            time.sleep(0.2)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join()


def load_audio_16k(path: Path) -> np.ndarray:
    """Decode any media to 16 kHz mono float32 with ffmpeg (no PyAV: faster-whisper's own decoder breaks on
    PyAV >= 15, which smartcut requires — M0 finding F6)."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000",
           "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.float32)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", type=Path, required=True)
    ap.add_argument("--truth", type=Path)
    ap.add_argument("--model", default="ivrit-ai/whisper-large-v3-turbo-ct2")
    ap.add_argument("--beam", type=int, default=1)
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--hotwords", default="")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # piped stdout defaults to cp1255 on this machine

    from faster_whisper import WhisperModel

    hw = profile()
    threads = args.threads or hw.cpu_threads
    pf0 = psutil.Process().memory_info().num_page_faults if hasattr(psutil.Process().memory_info(), "num_page_faults") else None

    with PeakRss() as mon:
        t0 = time.perf_counter()
        model = WhisperModel(args.model, device=hw.device, compute_type=hw.compute_type, cpu_threads=threads)
        load_s = time.perf_counter() - t0

        t1 = time.perf_counter()
        segments, info = model.transcribe(
            load_audio_16k(args.audio), language="he", beam_size=args.beam, vad_filter=True,
            word_timestamps=True, condition_on_previous_text=False,
            hotwords=args.hotwords or None,
        )
        words = []
        seg_texts = []
        for s in segments:
            seg_texts.append(s.text.strip())
            for w in s.words or []:
                words.append({"text": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3),
                              "prob": round(w.probability, 3)})
        asr_s = time.perf_counter() - t1

    mi = psutil.Process().memory_info()
    report = {
        "hardware": hw.as_dict(), "threads": threads, "model": args.model, "beam": args.beam,
        "hotwords": args.hotwords, "audio": str(args.audio), "audio_sec": round(info.duration, 2),
        "load_sec": round(load_s, 1), "asr_sec": round(asr_s, 1), "rtf": round(asr_s / info.duration, 3),
        "peak_rss_gb": round(mon.peak / 2**30, 2), "min_system_available_gb": round(mon.min_avail / 2**30, 2),
        "page_faults": (getattr(mi, "num_page_faults", None) - pf0) if pf0 is not None else None,
        "n_words": len(words),
    }

    if args.truth:
        truth = json.loads(args.truth.read_text(encoding="utf-8"))
        ref = base_norm(" ".join(t["text"] for t in truth)).replace(" ", "")
        hyp = base_norm(" ".join(seg_texts)).replace(" ", "")
        report["cer_no_space"] = round(Levenshtein.normalized_distance(ref, hyp), 4)
        # onset error: for each truth line, nearest ASR word start (VAD/TTS lead-in makes this approximate)
        starts = [w["start"] for w in words]
        errs = []
        for t in truth:
            if starts:
                errs.append(min(abs(s - t["start"]) for s in starts))
        errs.sort()
        report["line_onset_err_ms"] = {
            "median": round(1000 * errs[len(errs) // 2], 1) if errs else None,
            "p90": round(1000 * errs[int(len(errs) * 0.9)], 1) if errs else None,
            "max": round(1000 * errs[-1], 1) if errs else None,
        }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    args.out.with_suffix(".words.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
