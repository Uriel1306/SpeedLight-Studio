"""Stage `export`: master mp4 + SRT + TXT + timecodes report into `output/` (§5.2)."""
from __future__ import annotations

from pathlib import Path

from ..core import paths
from ..core.atomic import write_bytes_atomic
from ..core.errors import EngineError
from ..export import captions_writer as cw
from ..export.master_render import render_master
from ..models.timeline import Decisions, OffsetMap
from . import jobs
from .decide import load_transcript

VERSION = "2"


def cache_key(ctx: jobs.JobContext) -> str:
    st = ctx.state
    from .optimize import asset_stamp

    return jobs.sha("export", VERSION, st.stages["optimize"].cache_key, st.stages["transcribe"].cache_key, asset_stamp(ctx))


def output_stem(ctx: jobs.JobContext) -> str:
    return paths.sanitize_project_name(ctx.meta.display_name)


def run_export(ctx: jobs.JobContext) -> dict[str, str]:
    stage = "export"
    omap = OffsetMap.model_validate_json(ctx.abs(ctx.state.stages["optimize"].artifacts["offset_map"]).read_text(encoding="utf-8"))
    tr = load_transcript(ctx)
    dec = Decisions.model_validate_json(ctx.abs(ctx.state.stages["decide"].artifacts["decisions"]).read_text(encoding="utf-8"))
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
    }
    write_bytes_atomic(files["srt"], cw.write_srt(cues, sub.rtl_mode == "rlm", sub.bom))
    write_bytes_atomic(files["txt"], cw.write_txt(tr, omap, sub.bom))
    write_bytes_atomic(files["timecodes"], cw.write_timecodes(omap, {k.id: k.confidence for k in dec.keeps}))
    return {k: ctx.rel(v) for k, v in files.items()}


IMPL = jobs.StageImpl(VERSION, cache_key, run_export)
