"""Video stills for the UI (M18): the project card and every Short in the Review playlist.

 * `<project>/.studio/thumb.jpg`             - written during ingest, from the source video.
 * `<project>/.studio/thumbs/short_<NN>.jpg` - one per Short (`Short_NN`), 1.5 s after its start, written when the Shorts are
                                               decided (and when extra Shorts are rendered).
Best effort and cheap: input seeking (`-ss` BEFORE `-i`) decodes one frame only. A failure never fails the stage; the UI shows
a dark placeholder for a missing still (older projects have none). Cancellation still propagates.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterable

from ..core.errors import EngineError
from ..core.procs import CancelToken, Cancelled, run_ffmpeg

PROJECT_THUMB = "thumb.jpg"
THUMBS_DIR = "thumbs"
SHORT_OFFSET_SEC = 1.5
WIDTH = 640
_SHORT_ID = re.compile(r"^Short_(\d+)$")


def short_name(short_id: str) -> str | None:
    m = _SHORT_ID.match(short_id)
    return f"short_{int(m.group(1)):02d}.jpg" if m else None


def make_thumb(video: Path, at_sec: float, out: Path, cancel: CancelToken | None = None) -> bool:
    """One JPEG frame of `video` at `at_sec` -> `out` (atomic). -> written?"""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".partial.jpg")
    try:
        run_ffmpeg(["-ss", f"{max(0.0, at_sec):.3f}", "-i", str(video), "-map", "0:v:0", "-an", "-sn",
                    "-vf", f"scale='min({WIDTH},iw)':-2", "-vframes", "1", "-q:v", "4", str(tmp)], cancel=cancel)
        if not tmp.is_file() or tmp.stat().st_size == 0:          # a seek past the end writes nothing
            return False
        os.replace(tmp, out)
        return True
    except Cancelled:
        raise
    except EngineError as e:
        if e.code == "E_CANCELLED":
            raise
        return False
    except OSError:
        return False
    finally:
        tmp.unlink(missing_ok=True)


def project_thumb(studio: Path, video: Path, duration_sec: float | None, cancel: CancelToken | None = None) -> bool:
    """A frame from the first part of the episode, past any black intro (20 % in, at most 30 s)."""
    dur = duration_sec or 0.0
    at = min(30.0, dur * 0.2) if dur > 0 else 0.0
    return make_thumb(video, at, studio / PROJECT_THUMB, cancel)


def short_thumbs(studio: Path, video: Path, shorts: Iterable[tuple[str, float, float]], cancel: CancelToken | None = None,
                 *, prune: bool = False) -> list[str]:
    """(id, start_sec, end_sec) per Short -> written ids. `prune` drops stills of Shorts that no longer exist (a new decide run)."""
    d = studio / THUMBS_DIR
    items = [(sid, a, b, short_name(sid)) for sid, a, b in shorts]
    keep = {n for *_, n in items if n}
    if prune and d.is_dir():
        for f in d.glob("short_*.jpg"):
            if f.name not in keep:
                f.unlink(missing_ok=True)
    done = []
    for sid, a, b, name in items:
        if name is None:
            continue
        at = min(a + SHORT_OFFSET_SEC, a + max(0.0, (b - a) / 2))
        if make_thumb(video, at, d / name, cancel):
            done.append(sid)
    return done


def project_thumb_rel(project_dir: Path) -> str | None:
    """Project-relative path of the card still, when it exists (forward slashes, like every other project path)."""
    return ".studio/" + PROJECT_THUMB if (Path(project_dir) / ".studio" / PROJECT_THUMB).is_file() else None


def short_thumb_rel(project_dir: Path, short_id: str) -> str | None:
    name = short_name(short_id)
    if name and (Path(project_dir) / ".studio" / THUMBS_DIR / name).is_file():
        return f".studio/{THUMBS_DIR}/{name}"
    return None
