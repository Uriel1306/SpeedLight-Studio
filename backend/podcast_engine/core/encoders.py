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
from .procs import find_tool

PREFERENCE = ("libx264", "libopenh264", "h264_nvenc", "h264_qsv", "h264_amf", "h264_mf")
# (libx264 CRF, bitrate for the others) per purpose
QUALITY = {"master": (14, "40M"), "preview": (28, "2M")}


def parse_encoders(text: str) -> set[str]:
    """Names from `ffmpeg -encoders` (lines look like ` V....D libx264  libx264 H.264 / AVC ...`)."""
    return {m.group(1) for m in re.finditer(r"^\s*V\S*\s+(\S+)", text, re.M)}


@lru_cache(maxsize=4)
def _installed(ffmpeg: str) -> frozenset[str]:
    flags = 0x0800_0000 if sys.platform == "win32" else 0
    out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30, check=False, creationflags=flags).stdout
    return frozenset(parse_encoders(out))


def pick(available: set[str] | frozenset[str] | None = None) -> str:
    forced = os.environ.get("PODCASTSTUDIO_H264_ENCODER")
    if forced:
        return forced
    have = available if available is not None else _installed(find_tool("ffmpeg"))
    for name in PREFERENCE:
        if name in have:
            return name
    raise EngineError("E_ENCODER_MISSING", details={"tried": list(PREFERENCE)})


def h264_args(purpose: str = "master", *, encoder: str | None = None) -> list[str]:
    """`-c:v ... <quality>` for the chosen encoder; callers add pix_fmt, GOP flags, etc."""
    enc = encoder or pick()
    crf, bitrate = QUALITY[purpose]
    if enc == "libx264":
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf)]
    return ["-c:v", enc, "-b:v", bitrate]
