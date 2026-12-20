"""480p review-player clips cut straight from the source (never the master: previews must work before export)."""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

from ..core import encoders
from ..core.atomic import replace_with_retry
from ..core.encoders import h264_args
from ..core.errors import EngineError
from ..core.procs import run_ffmpeg
from ..workspace import projects

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
MAX_PREVIEW_SEC = 180.0
KEEP_PREVIEWS = 12


def preview_clip(project_dir: Path, src_in: float, src_out: float, cancel=None) -> tuple[Path, float, float]:
    if not (src_in >= 0 and src_out > src_in) or src_in != src_in or src_out != src_out:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "range"})
    src_out = min(src_out, src_in + MAX_PREVIEW_SEC)
    state = projects.load_state(project_dir)
    if not state.inputs.video:
        raise EngineError("E_SOURCE_NOT_FOUND")
    src = projects.resolve_path(project_dir, state.inputs.video[0].path)
    if not src.is_file():
        raise EngineError("E_SOURCE_NOT_FOUND", details={"path": state.inputs.video[0].path})
    st = src.stat()
    key = hashlib.sha256(f"{src}|{st.st_size}|{st.st_mtime_ns}|{src_in:.3f}|{src_out:.3f}".encode()).hexdigest()[:16]
    out_dir = projects.studio(project_dir) / "cache" / "preview"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{key}.mp4"
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(str(out), threading.Lock())
    with lock:                                              # one render per clip; a second request waits and reuses it
        if not out.is_file():
            _render(src, src_in, src_out, out, cancel)
    _prune(out_dir, keep=out)
    return out, src_in, src_out


def _render(src: Path, src_in: float, src_out: float, out: Path, cancel=None) -> None:
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.{threading.get_ident()}.part")
    try:
        run_ffmpeg(["-ss", f"{src_in:.3f}", "-t", f"{src_out - src_in:.3f}", "-i", str(src), "-vf", encoders.lanczos_scale(-2, 480),
                    *h264_args("preview"), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
                    "-movflags", "+faststart", "-f", "mp4", str(tmp)], cancel=cancel)
        replace_with_retry(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)


def _prune(d: Path, keep: Path) -> None:
    files = sorted((f for f in d.glob("*.mp4") if f != keep and not f.name.endswith(".part")), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files[KEEP_PREVIEWS - 1:]:
        try:
            f.unlink()
        except OSError:
            pass
