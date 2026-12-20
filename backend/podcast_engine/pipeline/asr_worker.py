"""ASR child process (ARCHITECTURE §7.2). Isolated so a native crash or OOM never takes the engine down.

    python -m podcast_engine.pipeline.asr_worker --model DIR --wav audio_16k.wav --plan plan.json --out DIR

Audio is read with soundfile as float32 and handed to faster-whisper as a numpy array — faster-whisper's own
PyAV decoder is never used (smartcut pins av==16.0.1). Every finished chunk is written atomically as
chunk_NNN.json; chunks already present are skipped, which is what makes resume cheap.
stdout protocol: `POS <abs_sec>` and `TXT <json sentence>` while decoding, `DONE <idx>` after each chunk, `FIN` at the very end.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


def chunk_path(out: Path, idx: int) -> Path:
    return out / f"chunk_{idx:03d}.json"


def cpu_threads_for(device: str, requested: int) -> int:
    """CPU mode leaves two logical CPUs free (Windows stays responsive); GPU mode is passed through untouched."""
    if device == "cpu":
        return max(1, min(requested, (os.cpu_count() or 2) - 2))
    return requested


def _say(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    for st in (sys.stdout, sys.stderr):                  # also when run standalone without PYTHONUTF8
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--wav", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--compute-type", default="int8")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--lang", default="he")
    ap.add_argument("--beam", type=int, default=5)
    ap.add_argument("--hotwords-file", default=None)
    a = ap.parse_args(argv)

    import numpy as np
    import soundfile as sf

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from podcast_engine.core.atomic import write_json_atomic

    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    todo = [c for c in plan["chunks"] if not chunk_path(out, c["idx"]).exists()]
    if not todo:
        _say("FIN")
        return 0

    os.environ.setdefault("HF_HUB_OFFLINE", "1")            # local model only: block fallback HF downloads (e.g. tokenizer)
    from faster_whisper import WhisperModel

    model = WhisperModel(a.model, device=a.device, compute_type=a.compute_type, cpu_threads=cpu_threads_for(a.device, a.threads), num_workers=1,
                       local_files_only=True)
    hot = None
    if a.hotwords_file:
        words = json.loads(Path(a.hotwords_file).read_text(encoding="utf-8"))
        hot = " ".join(str(x) for x in words) or None
    delay = float(os.environ.get("PODCASTSTUDIO_ASR_CHUNK_DELAY", "0") or 0)
    with sf.SoundFile(a.wav) as f:
        sr = f.samplerate
        for c in todo:
            f.seek(int(round(c["dec_start"] * sr)))
            audio = f.read(int(round((c["dec_end"] - c["dec_start"]) * sr)), dtype="float32", always_2d=False)
            if audio.ndim > 1:
                audio = audio.mean(axis=1)
            audio = np.ascontiguousarray(audio, dtype=np.float32)
            segments, _info = model.transcribe(audio, language=a.lang, beam_size=a.beam, word_timestamps=True,
                                               condition_on_previous_text=False, vad_filter=False, hotwords=hot)
            words = []
            for seg in segments:
                for w in seg.words or []:
                    words.append({"text": w.word.strip(), "start": round(c["dec_start"] + w.start, 3),
                                  "end": round(c["dec_start"] + w.end, 3),
                                  "prob": round(float(w.probability), 3) if w.probability is not None else None})
                _say(f"POS {c['dec_start'] + seg.end:.2f}")
                if seg.text.strip():
                    _say("TXT " + json.dumps(seg.text.strip()[:160], ensure_ascii=True))      # pure ASCII on the pipe: no code page can corrupt Hebrew
            words = [w for w in words if w["text"]]
            write_json_atomic(chunk_path(out, c["idx"]), {"idx": c["idx"], "key": c["key"], "words": words}, keep_bak=False)
            _say(f"DONE {c['idx']}")
            if delay:
                time.sleep(delay)          # test hook: makes "kill mid-ASR" deterministic
    _say("FIN")
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)     # CTranslate2 can crash during interpreter teardown; results are already on disk
