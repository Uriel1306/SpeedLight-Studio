"""Shorts: one standalone clip per `decisions.shorts` entry, rendered through the same offset-map machinery as the master.

Every Short gets its own offset map (built by `optimize.build_offset_map` from the Short's cleaned word ranges), so its
cut points, captions and A/V sync obey the same invariants as the programme. Output: `Shorts/Short_NN.mp4` + `.srt`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..core import offsets as off
from ..core.atomic import write_bytes_atomic
from ..core.procs import CancelToken
from ..core.errors import EngineError
from ..models.timeline import Decisions, Keep, MarkerDecision, OffsetMap
from ..models.transcript import Transcript
from . import captions_writer as cw
from .master_render import render_master


def short_decisions(short: dict) -> Decisions:
    """One Short as a cut of its own. A multi-cut Short plays its segments in their listed order, whatever their order in the source."""
    if short.get("segments"):
        keeps: list[Keep] = []
        for s in short["segments"]:
            kp = s.get("keeps") or [[s["w_start"], s["w_end"]]]
            for n, (a, b) in enumerate(kp):
                keeps.append(Keep(id=f"S{len(keeps) + 1:02d}", w_start=int(a), w_end=int(b), confidence="green", tags=["reel"],
                                  snap_in=s.get("snap_in") if n == 0 else None, snap_out=s.get("snap_out") if n == len(kp) - 1 else None))
        marks = [MarkerDecision(category=m["category"], at_word=short["segments"][m["segment"]]["w_start"], note=m["note"])
                 for m in short.get("markers", []) if 0 <= m.get("segment", -1) < len(short["segments"])]
        return Decisions(mode="auto", keeps=keeps, markers=marks, ordered_block_ids=[k.id for k in keeps])
    ranges = short.get("keeps") or [[short["w_start"], short["w_end"]]]
    return Decisions(mode="auto", keeps=[Keep(id=f"S{i:02d}", w_start=int(a), w_end=int(b), confidence="green")
                                         for i, (a, b) in enumerate(ranges, 1)])


def render_shorts(shorts: list[dict], tr: Transcript, persona, rate, total_frames: int, video_rel: str, audio_rel: str,
                  project_dir: Path, audio_wav: Path, out_dir: Path, work: Path, cancel: CancelToken,
                  warn: Callable[..., None], block_sec: int = 10, on_progress: Callable[[float], None] | None = None,
                  roomtone_rel: str | None = None, sidecars: Callable[[dict, OffsetMap], dict[str, Path]] | None = None) -> dict[str, Path]:
    """-> {"Short_01.mp4": path, "Short_01.srt": path, ...}. Existing files are replaced atomically. `sidecars` = extra files per Short (NLE timelines)."""
    from ..pipeline.optimize import build_offset_map

    res: dict[str, Path] = {}
    sub = persona.subtitles
    for n, sh in enumerate(shorts):
        cancel.check()
        omap: OffsetMap = build_offset_map(short_decisions(sh), tr, rate, total_frames, video_rel, audio_rel, persona, {},
                                           warn=warn, roomtone_rel=roomtone_rel)
        if off.check_invariants(omap, total_frames, ordered=bool(sh.get("segments"))):
            raise EngineError("E_INTERNAL", details={"short": sh["id"]})
        name = sh["id"]                                   # Short_NN, assigned by the guardrails (never user text)
        mp4 = out_dir / f"{name}.mp4"
        render_master(omap, project_dir, audio_wav, mp4, work / name, cancel, warn, block_sec=block_sec,
                      on_progress=(lambda f, n=n: on_progress and on_progress((n + f) / len(shorts))))
        cues = cw.build_cues(cw.kept_words(tr, omap), sub.max_chars_per_line, sub.max_lines, sub.max_cps)
        srt = out_dir / f"{name}.srt"
        write_bytes_atomic(srt, cw.write_srt(cues, sub.rtl_mode == "rlm", sub.bom))
        ass = out_dir / f"{name}.ass"                      # fixed-size, 2-short-line burn-in subtitles (vertical 1080x1920)
        write_bytes_atomic(ass, cw.write_ass(cues, vertical=True, rtl=sub.rtl_mode == "rlm"))
        res[mp4.name], res[srt.name], res[ass.name] = mp4, srt, ass
        if sidecars:
            res.update(sidecars(sh, omap))
    return res
