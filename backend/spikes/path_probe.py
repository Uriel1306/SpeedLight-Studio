"""M0 spike (a): does every native component accept non-ASCII (Hebrew) Windows paths?

Each probe runs the same operation against a Hebrew path and an ASCII path and reports PASS/FAIL.
Probes: soundfile read/write, ffmpeg + ffprobe CLI args, ffmpeg concat list file, PyAV open
(faster_whisper.decode_audio), onnxruntime Silero VAD (model shipped inside the venv, itself under a
Hebrew path here), CTranslate2 model load + tiny transcription, GetShortPathNameW availability.

Usage: python spikes/path_probe.py --audio <wav> --tiny-model <ct2 dir> [--ascii-root C:/ProgramData/PodcastStudioDev]
Writes a JSON report next to this file.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import platform
import shutil
import subprocess
import sys
import traceback
from ctypes import wintypes
from pathlib import Path

HEBREW_DIR_NAME = "בדיקת נתיב עברי"


def short_path(p: Path) -> str | None:
    if platform.system() != "Windows":
        return None
    fn = ctypes.windll.kernel32.GetShortPathNameW
    fn.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    fn.restype = wintypes.DWORD
    buf = ctypes.create_unicode_buffer(1024)
    n = fn(str(p), buf, 1024)
    return buf.value if n else None


def run_probe(name: str, fn, results: list[dict], **ctx) -> None:
    try:
        detail = fn()
        results.append({"probe": name, "ok": True, "detail": detail, **ctx})
    except Exception as e:  # noqa: BLE001 - spike: record every failure
        results.append({"probe": name, "ok": False, "error": f"{type(e).__name__}: {e}",
                        "trace": traceback.format_exc(limit=3), **ctx})


def probes_for(root: Path, audio_src: Path, tiny_model_src: Path, results: list[dict]) -> None:
    label = "hebrew" if any(ord(c) > 127 for c in str(root)) else "ascii"
    work = root / ("קבצים" if label == "hebrew" else "files")
    work.mkdir(parents=True, exist_ok=True)
    wav = work / ("פרק_81_אודיו.wav" if label == "hebrew" else "ep81_audio.wav")
    shutil.copyfile(audio_src, wav)
    ctx = {"path_kind": label, "root": str(root)}

    def p_soundfile():
        import numpy as np
        import soundfile as sf
        info = sf.info(str(wav))
        with sf.SoundFile(str(wav)) as f:  # windowed read like optimizer.py will do
            f.seek(int(info.samplerate * 10))
            block = f.read(int(info.samplerate * 0.5), dtype="float32")
        out = work / ("כתיבה.wav" if label == "hebrew" else "write.wav")
        sf.write(str(out), np.zeros(4800, dtype="float32"), 48000)
        return {"sr": info.samplerate, "frames": info.frames, "block": len(block), "write_ok": out.exists()}

    def p_ffprobe():
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(wav)],
                           capture_output=True, check=True)
        return json.loads(r.stdout.decode("utf-8"))["format"]

    def p_ffmpeg_transcode():
        out = work / ("פלט.m4a" if label == "hebrew" else "out.m4a")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-t", "5", "-c:a", "aac", str(out)],
                       capture_output=True, check=True)
        return {"bytes": out.stat().st_size}

    def p_ffmpeg_concat_list():
        lst = work / "concat.txt"
        esc = str(wav).replace("\\", "/").replace("'", "'\\''")
        lst.write_text(f"file '{esc}'\nfile '{esc}'\n", encoding="utf-8")
        out = work / ("חיבור.wav" if label == "hebrew" else "concat.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)],
                       capture_output=True, check=True)
        return {"bytes": out.stat().st_size}

    def p_pyav_decode():
        from faster_whisper.audio import decode_audio
        a = decode_audio(str(wav), sampling_rate=16000)
        return {"samples_16k": int(a.shape[0])}

    def p_silero_vad():
        import faster_whisper
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        a = decode_audio(str(wav), sampling_rate=16000)
        ts = get_speech_timestamps(a, VadOptions())
        return {"speech_segments": len(ts), "faster_whisper_pkg": str(Path(faster_whisper.__file__).parent)}

    def p_ct2_load_and_transcribe():
        from faster_whisper import WhisperModel
        mdir = root / ("מודלים" if label == "hebrew" else "models") / "tiny"
        if not mdir.exists():
            shutil.copytree(tiny_model_src, mdir)
        m = WhisperModel(str(mdir), device="cpu", compute_type="int8", cpu_threads=2)
        segs, info = m.transcribe(str(wav), language="he", beam_size=1, vad_filter=True)
        n = sum(1 for _ in segs)
        return {"model_dir": str(mdir), "segments": n, "duration": info.duration}

    def p_short_path():
        sp = short_path(wav)
        return {"short": sp, "short_is_ascii": (sp is not None and all(ord(c) < 128 for c in sp))}

    for name, fn in [("soundfile_rw_windowed", p_soundfile), ("ffprobe_cli", p_ffprobe),
                     ("ffmpeg_transcode", p_ffmpeg_transcode), ("ffmpeg_concat_list", p_ffmpeg_concat_list),
                     ("pyav_decode_audio", p_pyav_decode), ("onnx_silero_vad", p_silero_vad),
                     ("ct2_load_transcribe_tiny", p_ct2_load_and_transcribe), ("GetShortPathNameW", p_short_path)]:
        run_probe(name, fn, results, **ctx)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", type=Path, required=True)
    ap.add_argument("--tiny-model", type=Path, required=True)
    ap.add_argument("--ascii-root", type=Path, default=Path("C:/ProgramData/PodcastStudioDev/pathprobe"))
    args = ap.parse_args()

    here = Path(__file__).resolve().parent
    hebrew_root = here / "out" / HEBREW_DIR_NAME
    results: list[dict] = []
    meta = {"python": sys.version, "exe": sys.executable, "cwd_has_hebrew": any(ord(c) > 127 for c in str(Path.cwd())),
            "fs_encoding": sys.getfilesystemencoding(), "stdout_encoding": sys.stdout.encoding,
            "ansi_codepage": ctypes.windll.kernel32.GetACP() if platform.system() == "Windows" else None}
    for root in (hebrew_root, args.ascii_root):
        probes_for(root, args.audio, args.tiny_model, results)

    report = {"meta": meta, "results": results}
    out = here / "out" / "path_probe_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in results:
        status = "PASS" if r["ok"] else "FAIL"
        print(f"{status:4} {r['path_kind']:6} {r['probe']:26} {r.get('detail') if r['ok'] else r['error']}")
    print("meta:", json.dumps(meta, ensure_ascii=True))


if __name__ == "__main__":
    main()
