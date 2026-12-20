"""Which H.264 encoder the bundled FFmpeg has. The shipped build is LGPL (no libx264), so the app must not assume it.

Preference: libx264 (GPL builds / dev machines, CRF quality) -> libopenh264 -> hardware (nvenc, qsv, amf) -> Media Foundation.
Everything except libx264 is driven by a target bitrate (they have no CRF). `PODCASTSTUDIO_H264_ENCODER` forces one (tests).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from functools import lru_cache

from .errors import EngineError
from .procs import ffmpeg_threads, find_tool

PREFERENCE = ("libx264", "libopenh264", "h264_nvenc", "h264_qsv", "h264_amf", "h264_mf")
# (libx264 CRF, bitrate for the others) per purpose; `master` hardware/libx264 presets live in `quality_args` (CRF 18 / CQ 19)
QUALITY = {"master": (18, "40M"), "preview": (28, "2M")}


def parse_encoders(text: str) -> set[str]:
    """Names from `ffmpeg -encoders` (lines look like ` V....D libx264  libx264 H.264 / AVC ...`)."""
    return {m.group(1) for m in re.finditer(r"^\s*V\S*\s+(\S+)", text, re.M)}


@lru_cache(maxsize=4)
def _installed(ffmpeg: str) -> frozenset[str]:
    flags = 0x0800_0000 if sys.platform == "win32" else 0
    out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False, creationflags=flags).stdout
    return frozenset(parse_encoders(out))


@lru_cache(maxsize=16)
def _works(ffmpeg: str, enc: str) -> bool:
    """A 3-frame trial encode. `-encoders` lists h264_nvenc/qsv/amf even on a laptop with no such GPU: listed != usable."""
    flags = 0x0800_0000 if sys.platform == "win32" else 0
    try:
        r = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=25:d=0.5",
                            "-frames:v", "3", "-pix_fmt", "yuv420p", "-c:v", enc, "-b:v", "1M", "-f", "null", "-"],
                           capture_output=True, timeout=30, check=False, creationflags=flags)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def pick(available: set[str] | frozenset[str] | None = None, *, verify: bool | None = None) -> str:
    """First preferred encoder that is listed AND really encodes. Software ones are tried before any hardware one, so a
    machine with no NVIDIA/Intel GPU never ends up on h264_nvenc/h264_qsv."""
    forced = os.environ.get("PODCASTSTUDIO_H264_ENCODER")
    if forced:
        return forced
    check = (available is None) if verify is None else verify
    ffmpeg = find_tool("ffmpeg") if (available is None or check) else ""
    have = available if available is not None else _installed(ffmpeg)
    for name in PREFERENCE:
        if name in have and (not check or _works(ffmpeg, name)):
            return name
    raise EngineError("E_ENCODER_MISSING", details={"tried": list(PREFERENCE), "listed": sorted(set(PREFERENCE) & set(have))})


FALLBACK = "libx264"
HW_ORDER = ("h264_nvenc", "h264_qsv", "h264_amf")
_ENC_FLAGS = ("-profile:v", "high", "-pix_fmt", "yuv420p")


def quality_args(enc: str, *, look_ahead: bool = False) -> list[str] | None:
    """Quality-first presets for the final video (never a driver's default low bitrate). None = no CRF-style preset for this encoder."""
    if enc == "h264_nvenc":
        return ["-c:v", enc, "-rc", "vbr", "-cq", "19", "-preset", "p5", *_ENC_FLAGS]
    if enc == "h264_qsv":
        return ["-c:v", enc, "-global_quality", "19", "-preset", "medium", *(["-look_ahead", "1"] if look_ahead else []), *_ENC_FLAGS]
    if enc == "h264_amf":
        return ["-c:v", enc, "-rc", "cqp", "-qp_i", "19", "-qp_p", "19", "-quality", "quality", *_ENC_FLAGS]
    if enc == FALLBACK:
        return ["-c:v", enc, "-preset", "medium", "-crf", "18", *_ENC_FLAGS]
    return None


def preferred() -> str:
    """The encoder exports use: forced (tests) -> the verified hardware profile -> the classic picker."""
    forced = os.environ.get("PODCASTSTUDIO_H264_ENCODER")
    if forced:
        return forced
    try:
        from .. import hardware

        return hardware.probe().video_encoder
    except Exception:  # noqa: BLE001 — a failing probe must never fail an export
        return pick()


def lanczos_scale(width: int, height: int) -> str:
    """Sharp `scale` filter with even output dimensions (9:16 Shorts = 1080x1920); width/height may be -2 to keep the aspect."""
    ev = lambda v: v if v < 0 else v - (v % 2)  # noqa: E731
    return f"scale={ev(width)}:{ev(height)}:flags=lanczos"


def h264_args(purpose: str = "master", *, encoder: str | None = None) -> list[str]:
    """`-c:v ... <quality>` for the chosen encoder; callers add GOP flags, etc. `master` = final quality (CRF 18 / CQ 19), `preview` = small."""
    enc = encoder or preferred()
    crf, bitrate = QUALITY[purpose]
    cap = ["-threads", str(ffmpeg_threads())] if ffmpeg_threads() and enc in ("libx264", "libopenh264") else []
    if purpose == "master":
        look = False
        if enc == "h264_qsv":
            from .. import hardware

            prof = hardware.cached()
            look = bool(prof and prof.qsv_look_ahead)
        q = quality_args(enc, look_ahead=look)
        if q:
            return [*q, *cap]
    if enc == "libx264":
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), *cap]
    return ["-c:v", enc, "-b:v", bitrate, *cap]


def software_encoder() -> str:
    """libx264 when the build has it, else the LGPL build's own software encoder (never a hardware one)."""
    have = _installed(find_tool("ffmpeg"))
    for name in (FALLBACK, "libopenh264", "h264_mf"):
        if name in have:
            return name
    return FALLBACK


def downgrade_args(args: list) -> list | None:
    """The same ffmpeg arguments with the hardware encoder block swapped for software CRF 18, or None when there is no hardware block."""
    a = [str(x) for x in args]
    for hw in HW_ORDER:
        for look in (True, False):
            for purpose in QUALITY:
                block = h264_args(purpose, encoder=hw) if not (purpose == "master" and hw == "h264_qsv") else (quality_args(hw, look_ahead=look) or [])
                n = len(block)
                for i in range(len(a) - n + 1):
                    if n and a[i:i + n] == block:
                        return [*a[:i], *h264_args("master", encoder=software_encoder()), *a[i + n:]]
    return None
