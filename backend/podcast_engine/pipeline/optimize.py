"""Stage `optimize`: decisions -> frame-exact `offset_map.json` (§6.5). Pure planning, no media is touched.

Rules (deterministic, all integer frames on the CFR grid):
 * a keep's picture range = first word start - pads.before .. last word end + pads.after, rounded OUT to frames, but
   never further than the midpoint of the gap to the neighbouring (dropped) word, so a cut never re-admits speech;
 * ranges that touch or overlap, with no insert between them, merge into one segment;
 * J-cut: a segment that follows another gets `audio_lead_frames` of audio ahead of its picture (limited so the lead
   never reaches back into the previous dropped word);
 * inserts become `asset` segments after their keep; missing asset files are skipped with W_ASSET_MISSING.
"""
from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

from ..core import offsets as off
from ..core import timebase as tb
from ..core.atomic import write_json_atomic
from ..core.errors import EngineError
from ..export import assets_conform as ac
from ..models.media import MediaInfo
from ..models.timeline import Decisions, OffsetMap, Rate, Segment, TimelineSource
from ..models.transcript import Transcript
from ..workspace import profiles
from . import jobs, review_data
from .decide import load_transcript

VERSION = "1"


def master_video(ctx: jobs.JobContext, info: MediaInfo) -> str:
    """Project-relative path of the CFR video every later stage reads (the conformed copy if ingest made one)."""
    return info.conformed_path or ctx.state.inputs.video[0].path


def load_media_info(ctx: jobs.JobContext) -> MediaInfo:
    rel = ctx.state.stages["ingest"].artifacts["media_info"]
    return MediaInfo.model_validate_json(ctx.abs(rel).read_text(encoding="utf-8"))


def video_frames(info: MediaInfo, rate: tb.Rate) -> int:
    v = info.video
    if v is None:
        raise EngineError("E_UNSUPPORTED_MEDIA", "לא נמצא וידאו בקובץ")
    return v.frames or int(tb.time_to_frame(tb.float_to_fraction(info.duration_sec), rate, "round"))


def keep_frame_range(tr: Transcript, w0: int, w1: int, rate: tb.Rate, before_ms: int, after_ms: int,
                     total_frames: int, snap_in: str | None = None, snap_out: str | None = None) -> tuple[int, int, int]:
    """-> (src_in, src_out, floor_frame): half-open frame range and the earliest frame the J-cut may reach back to.
    `snap_in`/`snap_out` = the exact time of a camera cut that replaces the padding (never outside the gap next to the word)."""
    words = tr.words
    fr = lambda sec: tb.float_to_fraction(sec)  # noqa: E731
    first, last = words[w0], words[w1]
    t_in = fr(first.start) - Fraction(before_ms, 1000)
    t_out = fr(last.end) + Fraction(after_ms, 1000)
    floor_t = Fraction(0)
    if w0 > 0:
        prev_end = fr(words[w0 - 1].end)
        floor_t = prev_end
        t_in = max(t_in, (prev_end + fr(first.start)) / 2)
    if w1 < len(words) - 1:
        t_out = min(t_out, (fr(last.end) + fr(words[w1 + 1].start)) / 2)
    a = max(0, tb.time_to_frame(max(t_in, Fraction(0)), rate, "floor"))
    if snap_in:                                               # "round": the new shot's first frame, never the last one of the old shot
        a = max(0, tb.time_to_frame(min(max(tb.fraction_from_str(snap_in), floor_t), fr(first.start)), rate, "round"))
    b = min(total_frames, max(a + 1, tb.time_to_frame(t_out, rate, "ceil")))
    if snap_out:
        roof = fr(words[w1 + 1].start) if w1 < len(words) - 1 else tb.fraction_from_str(snap_out)
        b = min(total_frames, max(a + 1, tb.time_to_frame(max(min(tb.fraction_from_str(snap_out), roof), fr(last.end)), rate, "round")))
    return a, b, max(0, tb.time_to_frame(floor_t, rate, "ceil"))


def asset_stamp(ctx: jobs.JobContext) -> list:
    """(key, size, mtime) of every asset file that exists: replacing or adding an insert changes the timeline."""
    a = profiles.load_assets(ctx.project_dir, ctx.state.settings.assets_map_path)
    out = []
    for k, f in sorted(a.files.items()):
        if f.is_file():
            st = f.stat()
            out.append((k, st.st_size, st.st_mtime_ns))
    return out


def cache_key(ctx: jobs.JobContext) -> str:
    st = ctx.state
    from .decide import _fsha

    persona = profiles.find(ctx.project_dir, profiles.PERSONA_FILE, st.settings.persona_path)
    assets = profiles.find(ctx.project_dir, profiles.ASSETS_FILE, st.settings.assets_map_path)
    return jobs.sha("optimize", VERSION, st.stages["decide"].cache_key, st.stages["review"].cache_key,
                    st.stages["ingest"].cache_key, _fsha(persona), _fsha(assets), asset_stamp(ctx))


def build_offset_map(dec: Decisions, tr: Transcript, rate: tb.Rate, total_frames: int, video_rel: str, audio_rel: str,
                     persona, asset_frames: dict[str, tuple], warn=lambda code, **kw: None,
                     roomtone_rel: str | None = None) -> OffsetMap:
    """Pure planner. `asset_frames[key] = (frames, project-or-abs path, gain_db)` for assets that exist."""
    c = persona.cleanup
    ranges: list[dict] = []
    for k in dec.keeps:
        a, b, floor = keep_frame_range(tr, k.w_start, k.w_end, rate, c.pads.before_ms, c.pads.after_ms, total_frames, k.snap_in, k.snap_out)
        ranges.append({"keep": k.id, "a": a, "b": b, "floor": floor, "w0": k.w_start, "w1": k.w_end, "glue": k.glue})
    order = {kid: n for n, kid in enumerate(dec.ordered_block_ids)}
    teaser = next((t for t in dec.teaser_options if dec.ordered_block_ids[:1] == [t["id"]]), None)
    if teaser:                                                # the cold-open teaser plays first, as a COPY of a range that also plays in its own place
        a, b, floor = keep_frame_range(tr, teaser["w_start"], teaser["w_end"], rate, c.pads.before_ms, c.pads.after_ms, total_frames)
        ranges.append({"keep": teaser["id"], "a": a, "b": b, "floor": floor, "w0": teaser["w_start"], "w1": teaser["w_end"], "glue": False})
    reordered = bool(order)                                 # an explicit block order (AI proposal / human) replaces the chronological one
    ranges.sort(key=lambda r: (order.get(r["keep"], len(order)), r["a"]) if reordered else r["a"])
    inserts_after: dict[str | None, list] = {}
    for ins in dec.inserts:
        inserts_after.setdefault(ins.after_keep if ins.position != "at_start" else None, []).append(ins)

    # merge touching/overlapping ranges that have no insert between them
    merged: list[dict] = []
    for r in ranges:
        prev = merged[-1] if merged else None
        if prev and r["glue"] and prev["w1"] == r["w0"] - 1 and prev["b"] < r["b"]:      # split at a topic edge only: the pause between the two plays on
            r["a"] = prev["b"]
        if prev and prev["a"] <= r["a"] <= prev["b"] and not inserts_after.get(prev["keeps"][-1]):
            prev["b"], prev["w1"] = max(prev["b"], r["b"]), r["w1"]
            prev["keeps"].append(r["keep"])
        else:
            if prev and prev["a"] <= r["a"] < prev["b"]:      # overlap but an insert sits between: trim, never overlap
                r["a"] = prev["b"]
            if r["b"] > r["a"]:
                merged.append({"a": r["a"], "b": r["b"], "floor": r["floor"], "w1": r["w1"], "keeps": [r["keep"]]})
    if not merged:
        raise EngineError("E_TIMELINE_EMPTY")

    stitched = bool(dec.topic_map) or any("reel" in k.tags for k in dec.keeps)
    xfade = min(30, max(15, c.crossfade_ms)) if stitched else c.crossfade_ms      # many cuts close together: audible clicks and smears both hurt
    segs: list[Segment] = []
    pos = 0

    def add_assets(after_key: str | None) -> None:
        nonlocal pos
        for ins in inserts_after.get(after_key, []):
            got = asset_frames.get(ins.asset)
            if got is None:
                warn("W_ASSET_MISSING", asset=ins.asset)
                continue
            frames, path, gain = got[:3]
            apath = got[3] if len(got) > 3 else None
            segs.append(Segment(kind="asset", master_in=pos, asset=ins.asset, asset_path=path, asset_audio_path=apath,
                                frames=frames, gain_db=gain))
            pos += frames

    add_assets(None)
    for i, m in enumerate(merged):
        lead = 0
        if segs:                                               # J-cut only where there is something before to lead from
            lead = max(0, min(c.jcut_frames, m["a"] - m["floor"]))
        segs.append(Segment(kind="source", master_in=pos, keep=m["keeps"][0], video="V1", audio="A1", src_in=m["a"],
                            src_out=m["b"], audio_lead_frames=lead, crossfade_ms=xfade))
        pos += m["b"] - m["a"]
        for kid in m["keeps"]:
            add_assets(kid)
    omap = OffsetMap(fps=Rate(num=rate.num, den=rate.den),
                     sources=[TimelineSource(id="V1", kind="video", path=video_rel),
                              TimelineSource(id="A1", kind="audio", path=audio_rel, sync={"method": "embedded", "confidence": 1.0})],
                     segments=segs, master_frames=pos, roomtone_path=roomtone_rel)
    # AUDIO_PATCH: the master range of the patched words (words cut away leave no master range -> nothing to patch)
    for p in dec.audio_patches:
        if not tr.words:
            break
        w0, w1 = max(0, p["w_start"]), min(len(tr.words) - 1, p["w_end"])
        f0 = tb.time_to_frame(tb.float_to_fraction(tr.words[w0].start), rate, "floor")
        f1 = tb.time_to_frame(tb.float_to_fraction(tr.words[w1].end), rate, "ceil")
        for sg in off.source_segments(omap):
            a, b = max(f0, sg.src_in), min(f1, sg.src_out)
            if b > a:
                omap.audio_patches.append({"master_in": sg.master_in + (a - sg.src_in), "frames": b - a})
    # markers: the master frame of the word they sit on (a cut word -> the next kept frame)
    for mk in dec.markers:
        if mk.at_word is None or not tr.words:
            continue
        f = tb.time_to_frame(tb.float_to_fraction(tr.words[min(mk.at_word, len(tr.words) - 1)].start), rate, "floor")
        mf = off.src_frame_to_master(omap, "V1", f)
        if mf is None:
            nxt = [s for s in off.source_segments(omap) if s.src_in >= f]
            mf = min(nxt, key=lambda s: s.src_in).master_in if nxt else omap.master_frames - 1
        omap.markers.append({"category": mk.category, "master_frame": mf, "note": mk.note})
    for ch in dec.chapters:                                    # AI chapters: same word -> master frame rule as markers
        if not tr.words:
            break
        f = tb.time_to_frame(tb.float_to_fraction(tr.words[min(ch["at_word"], len(tr.words) - 1)].start), rate, "floor")
        mf = off.src_frame_to_master(omap, "V1", f)
        if mf is None:
            nxt = [s for s in off.source_segments(omap) if s.src_in >= f]
            mf = min(nxt, key=lambda s: s.src_in).master_in if nxt else None
        if mf is not None:
            omap.markers.append({"category": "CHAPTER", "master_frame": mf, "note": ch.get("title_he", "")})
    for sb in dec.sponsor_blocks:                              # a sponsor block opens a chapter of its own
        if not tr.words:
            break
        f = tb.time_to_frame(tb.float_to_fraction(tr.words[min(sb.w_start, len(tr.words) - 1)].start), rate, "floor")
        mf = off.src_frame_to_master(omap, "V1", f)               # a block is made of keeps, so its first word is always kept
        if mf is not None and not any(m["category"] == "SPONSOR" and m["master_frame"] == mf for m in omap.markers):
            omap.markers.append({"category": "SPONSOR", "master_frame": mf, "note": "ספונסר"})
        f1 = tb.time_to_frame(tb.float_to_fraction(tr.words[min(sb.w_end, len(tr.words) - 1)].end), rate, "ceil")
        e = off.src_frame_to_master(omap, "V1", max(0, f1 - 1))
        holder = next((x for x in omap.segments if e is not None and x.master_in <= e < x.master_in + x.length), None)
        if holder is not None:
            mk = min(e + 1, holder.master_in + holder.length)         # the frame after the block's last kept word
            tail = holder.master_in + holder.length - mk
            if holder is not omap.segments[-1] or tail > (c.pads.after_ms * rate.num) // (1000 * rate.den) + 1:
                omap.markers.append({"category": "SPONSOR_END", "master_frame": mk, "note": "המשך"})   # programme goes on after it
    if reordered:
        omap.markers.sort(key=lambda m: m["master_frame"])
    errs = off.check_invariants(omap, total_frames, ordered=reordered)
    if errs:
        raise EngineError("E_INTERNAL", details={"offset_map": errs[:5]})
    return omap


def conform_target(ctx: jobs.JobContext, info: MediaInfo, rate: tb.Rate) -> ac.Target:
    import numpy as np
    import soundfile as sf

    v = info.video
    with sf.SoundFile(str(ctx.abs(ctx.state.stages["ingest"].artifacts["audio_48k"]))) as f:
        ch = f.channels
    prof = (v.profile or "high").lower()
    prof = "baseline" if "baseline" in prof else "main" if "main" in prof else "high"
    env = np.load(ctx.abs(ctx.state.stages["ingest"].artifacts["envelope"]))
    return ac.Target(rate=rate, width=v.width, height=v.height, channels=ch, profile=prof,
                     programme_rms_db=ac.programme_rms_db(env))


def asset_lengths(ctx: jobs.JobContext, dec: Decisions, info: MediaInfo, rate: tb.Rate) -> dict[str, tuple]:
    """Conform every inserted asset to the programme (cached): key -> (frames, project-rel video, gain_db, project-rel wav)."""
    assets = profiles.load_assets(ctx.project_dir, ctx.state.settings.assets_map_path)
    wanted = sorted({i.asset for i in dec.inserts})
    out: dict[str, tuple] = {}
    target = None
    tone = ctx.abs(ctx.state.stages["ingest"].artifacts["roomtone"]) if "roomtone" in ctx.state.stages["ingest"].artifacts else None
    for n, key in enumerate(wanted):
        f = assets.files.get(key)
        if f is None or not f.is_file():
            continue
        target = target or conform_target(ctx, info, rate)
        c = ac.conform_asset(f, ctx.cache_dir / "conform", target, ctx.cancel, tone)
        out[key] = (c.frames, ctx.rel(c.video), assets.assets.assets[key].gain_db, ctx.rel(c.audio) if c.audio else None)
        ctx.progress("optimize", 20 + 70 * (n + 1) / len(wanted))
    return out


def run_optimize(ctx: jobs.JobContext) -> dict[str, str]:
    dec = review_data.load_decisions(ctx.studio, ctx.abs(ctx.state.stages["decide"].artifacts["decisions"]), ctx.state.stages["decide"].cache_key)
    tr = load_transcript(ctx)
    info = load_media_info(ctx)
    v = info.video
    if v is None:
        raise EngineError("E_UNSUPPORTED_MEDIA", "אין וידאו בקובץ")
    rate = tb.Rate(v.fps_num, v.fps_den)
    persona = profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path).persona
    ctx.progress("optimize", 20)
    omap = build_offset_map(dec, tr, rate, video_frames(info, rate), master_video(ctx, info),
                            ctx.state.stages["ingest"].artifacts["audio_48k"], persona,
                            asset_lengths(ctx, dec, info, rate), warn=lambda code, **kw: ctx.warn(code, **kw),
                            roomtone_rel=ctx.state.stages["ingest"].artifacts.get("roomtone"))
    out = ctx.studio / "offset_map.json"
    write_json_atomic(out, json.loads(omap.model_dump_json()))
    return {"offset_map": ctx.rel(out)}


IMPL = jobs.StageImpl(VERSION, cache_key, run_optimize)
