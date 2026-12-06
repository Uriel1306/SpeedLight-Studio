"""M0: smartcut frame accuracy at non-keyframe cut points, on the real sample video, from a Hebrew path.

Method (exact, no visual guessing): stamp every source frame with its own frame number as a 16-bit barcode in
the top strip (ffmpeg geq), re-encode with the SAME GOP structure as the source (H.264, CFR, fixed GOP),
smartcut it with --frames at chosen boundaries, then decode the output and read back the barcode of every
frame. Pass = the output frame sequence is exactly the concatenation of the requested ranges.
Also checks: the untouched GOPs are stream-copied (bit-identical packets), A/V duration agreement, and timing.

  python spikes/smartcut_verify.py --video <sample.mp4> --work <dir, may be Hebrew>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

BITS, STRIP = 16, 24


def run(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, check=True, text=True, encoding="utf-8").stdout


def probe(path: Path) -> dict:
    return json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))


def stamp(src: Path, dst: Path, gop: int, fps: str) -> None:
    w = int(next(s for s in probe(src)["streams"] if s["codec_type"] == "video")["width"])
    cell = w // BITS
    lum = (f"if(lt(Y,{STRIP}),if(lt(X,{cell * BITS}),255*mod(floor(N/pow(2,floor(X/{cell}))),2),0),lum(X,Y))")
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vf", f"geq=lum='{lum}':cb='cb(X,Y)':cr='cr(X,Y)'",
         "-c:v", "libx264", "-profile:v", "baseline", "-preset", "veryfast", "-crf", "18", "-g", str(gop),
         "-keyint_min", str(gop), "-sc_threshold", "0", "-r", fps, "-c:a", "copy", str(dst)])


def read_codes(path: Path) -> list[int]:
    codes = []
    with av.open(str(path)) as c:
        for f in c.decode(video=0):
            y = f.to_ndarray(format="gray")
            cell = y.shape[1] // BITS
            bits = [y[4:STRIP - 4, i * cell + 3:(i + 1) * cell - 3].mean() > 128 for i in range(BITS)]
            codes.append(sum(1 << i for i, b in enumerate(bits) if b))
    return codes


def packet_hashes(path: Path) -> list[tuple[str, bool]]:
    out = []
    with av.open(str(path)) as c:
        for p in c.demux(video=0):
            if p.size:
                out.append((hashlib.md5(bytes(p)).hexdigest(), p.is_keyframe))
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)

    vs = next(s for s in probe(args.video)["streams"] if s["codec_type"] == "video")
    fps = vs["avg_frame_rate"]
    n_frames = int(vs["nb_frames"])
    gop = round(Fraction(fps))  # sample has a keyframe every 1 s; reproduce that

    stamped = args.work / "מקור_מסומן.mp4"
    t0 = time.perf_counter()
    stamp(args.video, stamped, gop, fps)
    stamp_s = time.perf_counter() - t0
    src_codes = read_codes(stamped)
    assert src_codes == list(range(len(src_codes))), "barcode stamping/reading is not reliable"

    # half-open frame ranges; mixes mid-GOP, exactly-on-keyframe and one-frame-before-keyframe boundaries
    ranges = [(1237, 3011), (6000, 9876), (15001, 15499), (20049, 20051), (24999, n_frames)]
    # smartcut --frames ends are inclusive; the last frame must be written as -1 (an explicit last index
    # overflows: smartcut 1.7 adds 1 to end frames and indexes past the frame table — M0 finding)
    spec = ",".join(f"{a},{-1 if b == n_frames else b - 1}" for a, b in ranges)
    out = args.work / "חיתוך_חכם.mp4"
    t1 = time.perf_counter()
    run([sys.executable, "-m", "smartcut", str(stamped), str(out), "--frames", "-k", spec])
    cut_s = time.perf_counter() - t1

    got = read_codes(out)
    want = [f for a, b in ranges for f in range(a, b)]
    mism = [(i, w, g) for i, (w, g) in enumerate(zip(want, got)) if w != g]

    # stream-copy check: how many output packets are byte-identical to a source packet
    src_hash = {h for h, _ in packet_hashes(stamped)}
    out_p = packet_hashes(out)
    copied = sum(h in src_hash for h, _ in out_p)

    info = probe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    report = {
        "source": {"codec": vs["codec_name"], "profile": vs.get("profile"), "size": f"{vs['width']}x{vs['height']}",
                   "fps": fps, "frames": n_frames, "gop_frames": gop},
        "ranges": ranges, "frames_expected": len(want), "frames_got": len(got),
        "frame_exact": not mism and len(want) == len(got), "first_mismatches": mism[:10],
        "packets_out": len(out_p), "packets_stream_copied": copied,
        "packets_reencoded": len(out_p) - copied,
        "out_video_dur": float(v["duration"]), "out_audio_dur": float(a["duration"]) if a else None,
        "expected_dur": float(Fraction(len(want)) / Fraction(fps)),
        "stamp_sec": round(stamp_s, 1), "smartcut_sec": round(cut_s, 1),
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    (Path(__file__).resolve().parent / "out" / "smartcut_verify.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
