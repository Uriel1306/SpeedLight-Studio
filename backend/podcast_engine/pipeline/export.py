"""Stage `export`: master mp4 + SRT + TXT + timecodes report into `output/` (§5.2)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..core import paths
from ..core.atomic import write_bytes_atomic
from ..core.errors import EngineError
from ..export import captions_writer as cw
from ..export import edit_sheet
from ..intelligence import channel_style
from ..export import edl_cuts, edl_markers, fcpxml_writer, nle_common, otio_writer, xmeml_writer
from ..export.master_render import render_master
from ..models.timeline import Decisions, OffsetMap
from . import jobs, review_data
from .decide import load_transcript

VERSION = "4"
SHORT_NLE = {".xml": xmeml_writer.write, ".fcpxml": fcpxml_writer.write, ".edl": edl_cuts.write}      # per multi-cut Short


def stale_short(p: Path) -> bool:
    """May a leftover in `Shorts/` be deleted? Timeline files only under our own `Short_NN` names: an editor may save their own project there."""
    return p.is_file() and (p.suffix in (".mp4", ".srt") or (p.suffix in SHORT_NLE and re.fullmatch(r"Short_\d+", p.stem) is not None))


def cache_key(ctx: jobs.JobContext) -> str:
    st = ctx.state
    from .optimize import asset_stamp

    return jobs.sha("export", VERSION, st.stages["optimize"].cache_key, st.stages["transcribe"].cache_key, asset_stamp(ctx),
                    sorted(st.settings.outputs))


def output_stem(ctx: jobs.JobContext) -> str:
    return paths.sanitize_project_name(ctx.meta.display_name)


def run_export(ctx: jobs.JobContext) -> dict[str, str]:
    stage = "export"
    omap = OffsetMap.model_validate_json(ctx.abs(ctx.state.stages["optimize"].artifacts["offset_map"]).read_text(encoding="utf-8"))
    tr = load_transcript(ctx)
    dec = review_data.load_decisions(ctx.studio, ctx.abs(ctx.state.stages["decide"].artifacts["decisions"]), ctx.state.stages["decide"].cache_key)
    from ..workspace import profiles

    persona = profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path).persona
    out_dir = ctx.project_dir / "output"
    stem = output_stem(ctx)
    master = out_dir / "Full_Podcast_Clean.mp4"
    work = ctx.cache_dir / "render"
    audio = ctx.abs(ctx.state.stages["ingest"].artifacts["audio_48k"])
    render_master(omap, ctx.project_dir, audio, master, work, ctx.cancel, lambda code, **kw: ctx.warn(code, **kw),
                  block_sec=ctx.plan.pcm_block_sec, on_progress=lambda f: ctx.progress(stage, 5 + 85 * f))
    ctx.check_cancel(stage)
    words = cw.kept_words(tr, omap)
    sub = persona.subtitles
    cues = cw.build_cues(words, sub.max_chars_per_line, sub.max_lines, sub.max_cps)
    files = {
        "master": master,
        "srt": out_dir / "Full_Podcast_Clean.srt",
        "txt": out_dir / "Full_Podcast_Transcript.txt",
        "timecodes": out_dir / "timecodes_report.txt",
        "edit_sheet": out_dir / "Edit_Sheet_HE.txt",
        "titles": out_dir / "YouTube_Titles_And_Description.txt",
    }
    write_bytes_atomic(files["srt"], cw.write_srt(cues, sub.rtl_mode == "rlm", sub.bom))
    write_bytes_atomic(files["txt"], cw.write_txt(tr, omap, sub.bom))
    if dec.episode_title_ideas or dec.youtube_description or any(s.get("title_ideas") for s in dec.shorts):
        write_bytes_atomic(files["titles"], channel_style.render_titles_txt(dec).encode("utf-8"))
    else:
        files.pop("titles")
    write_bytes_atomic(files["edit_sheet"], edit_sheet.render(ctx.meta.display_name, dec.keeps, tr, teaser=cold_open_clip(dec)).encode("utf-8"))
    write_bytes_atomic(files["timecodes"], cw.write_timecodes(omap, {k.id: k.confidence for k in dec.keeps}))
    files.update(write_nle(ctx, omap, out_dir))
    files.update(write_cold_open(ctx, dec, tr, persona, omap, out_dir, audio))
    write_bytes_atomic(ctx.studio / "export_info.json", json.dumps(export_info(dec)).encode("utf-8"))      # what THIS master was rendered with (Results shows it)
    if "shorts" in ctx.state.settings.outputs:
        files.update(write_shorts(ctx, dec, tr, persona, omap, out_dir, audio))
    else:
        remove_stale_shorts(out_dir)
    return {k: ctx.rel(v) for k, v in files.items()}


def export_info(dec: Decisions) -> dict:
    """The ordering and teaser the master was rendered with: `order` chrono|ai, `teaser` = the teaser id that plays first, else None."""
    first = dec.ordered_block_ids[:1]
    return {"order": "ai" if dec.ordered_block_ids else "chrono", "teaser": next((t["id"] for t in dec.teaser_options if first == [t["id"]]), None)}


def cold_open_clip(dec: Decisions) -> dict | None:
    """The teaser the editor explicitly chose, as a one-range clip. None = no cold open: by default the cut is the clean episode only."""
    cold = next((b["block_id"] for b in dec.reordered_blocks if b.get("role") == "cold_open"), None)
    cid = dec.ordered_block_ids[0] if dec.ordered_block_ids else None          # only an explicit order can start with a teaser
    src = next((t for t in dec.teaser_options if t["id"] == cid), None) or (next((k for k in dec.keeps if k.id == cid), None) if cid == cold else None)
    if src is None:
        return None                                                            # no teaser proposed, or the human chose "ללא טיזר"
    ws, we = (src["w_start"], src["w_end"]) if isinstance(src, dict) else (src.w_start, src.w_end)
    return {"id": "ColdOpen", "w_start": ws, "w_end": we, "keeps": [[ws, we]]}


def write_cold_open(ctx: jobs.JobContext, dec: Decisions, tr, persona, omap: OffsetMap, out_dir: Path, audio: Path) -> dict[str, Path]:
    """`ColdOpen.mp4` (+ sidecar .srt/.ass) next to the full episode: the selected teaser as a standalone clip. Never burns subtitles in."""
    from ..core import offsets as off
    from ..export.shorts_render import render_shorts
    from .optimize import load_media_info, master_video, video_frames

    clip = cold_open_clip(dec)
    if clip is None:
        for p in out_dir.glob("ColdOpen.*"):
            p.unlink(missing_ok=True)                           # a stale teaser from an earlier plan must not linger
        return {}
    info = load_media_info(ctx)
    rate = off.rate_of(omap)
    made = render_shorts([clip], tr, persona, rate, video_frames(info, rate), master_video(ctx, info), ctx.state.stages["ingest"].artifacts["audio_48k"],
                         ctx.project_dir, audio, out_dir, ctx.cache_dir / "render_cold_open", ctx.cancel, lambda code, **kw: ctx.warn(code, **kw),
                         block_sec=ctx.plan.pcm_block_sec, roomtone_rel=omap.roomtone_path)
    return {{"mp4": "cold_open", "srt": "cold_open_srt", "ass": "cold_open_ass"}[n.rsplit(".", 1)[1]]: p for n, p in made.items()}


def write_shorts(ctx: jobs.JobContext, dec: Decisions, tr, persona, omap: OffsetMap, out_dir: Path, audio: Path) -> dict[str, Path]:
    """`Shorts/Short_NN.mp4|srt` + `Shorts_Rationale.md` (auto mode). Stale Shorts from an earlier plan are removed."""
    from ..core import offsets as off
    from ..export.shorts_render import render_shorts
    from ..intelligence import rationale
    from .optimize import load_media_info, master_video, video_frames

    sdir = out_dir / "Shorts"
    files: dict[str, Path] = {}
    if dec.shorts:
        info = load_media_info(ctx)
        rate = off.rate_of(omap)

        def sidecars(short: dict, somap: OffsetMap) -> dict[str, Path]:
            if not (short.get("segments") and persona.shorts.export_nle_per_short):
                return {}
            tl = timeline_of(ctx, somap, short["id"])
            res = {short["id"] + suffix: sdir / (short["id"] + suffix) for suffix in SHORT_NLE}
            for (suffix, fn), p in zip(SHORT_NLE.items(), res.values()):
                write_bytes_atomic(p, fn(tl))
            return res
        made = render_shorts(dec.shorts, tr, persona, rate, video_frames(info, rate), master_video(ctx, info),
                             ctx.state.stages["ingest"].artifacts["audio_48k"], ctx.project_dir, audio, sdir,
                             ctx.cache_dir / "render_shorts", ctx.cancel, lambda code, **kw: ctx.warn(code, **kw),
                             block_sec=ctx.plan.pcm_block_sec, on_progress=lambda f: ctx.progress("export", 90 + 8 * f),
                             roomtone_rel=omap.roomtone_path, sidecars=sidecars)
        files.update({f"short:{k}": v for k, v in made.items()})
    if sdir.is_dir():
        keep = {p.name for p in files.values()}
        for stale in sdir.iterdir():
            if stale.name not in keep and stale_short(stale):
                stale.unlink(missing_ok=True)
    if dec.mode != "auto":
        (out_dir / "Shorts_Rationale.md").unlink(missing_ok=True)
    if dec.mode == "auto":
        md = out_dir / "Shorts_Rationale.md"
        write_bytes_atomic(md, rationale.render(dec, tr).encode("utf-8"))
        files["shorts_rationale"] = md
    return files


def remove_stale_shorts(out_dir: Path) -> None:
    """Shorts were un-ticked (or never wanted): nothing from an earlier run may remain looking current."""
    (out_dir / "Shorts_Rationale.md").unlink(missing_ok=True)
    sdir = out_dir / "Shorts"
    if sdir.is_dir():
        for f in sdir.iterdir():
            if stale_short(f):
                f.unlink(missing_ok=True)


def timeline_of(ctx: jobs.JobContext, omap: OffsetMap, name: str) -> nle_common.Timeline:
    """The NLE model of one offset map (the episode or one Short), with open handles on the whole source files."""
    import soundfile as sf

    from ..core import offsets as off
    from .optimize import load_media_info, video_frames

    info = load_media_info(ctx)
    rate = off.rate_of(omap)
    a1 = next((s for s in omap.sources if s.id == "A1"), None)
    frames = {"V1": video_frames(info, rate)}
    ch = 1
    if a1 is not None:
        with sf.SoundFile(str(ctx.project_dir / a1.path)) as f:
            frames["A1"] = -(-f.frames * rate.num // (f.samplerate * rate.den))      # ceil: never shorter than a clip's out
            ch = f.channels
    v = info.video
    return nle_common.build(omap, ctx.project_dir.resolve(), name, frames, (v.width, v.height) if v else (1920, 1080), ch)


def write_nle(ctx: jobs.JobContext, omap: OffsetMap, out_dir: Path) -> dict[str, Path]:
    """Premiere xmeml, FCPXML, OTIO and Resolve marker EDL, all from the same offset map (open handles on whole files)."""
    tl = timeline_of(ctx, omap, "Full_Podcast_Clean")
    outs = {"xmeml": ("Edit_Timeline_Premiere.xml", xmeml_writer.write), "fcpxml": ("Edit_Timeline.fcpxml", fcpxml_writer.write),
            "otio": ("Edit_Timeline.otio", otio_writer.write), "edl_markers": ("Markers_Resolve.edl", edl_markers.write)}
    res = {}
    for key, (fname, fn) in outs.items():
        res[key] = out_dir / fname
        write_bytes_atomic(res[key], fn(tl))
    return res


IMPL = jobs.StageImpl(VERSION, cache_key, run_export)
