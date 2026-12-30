"""Extra Shorts for an episode that is already finished: no ingest, no transcription, no master re-render.

Two steps on top of the cached artifacts:
 * `hunt`   - a Shorts Hunter pass over the cached transcript that skips what was already produced (>= 50 % word overlap with an
              existing Short), respects the Sponsor Shield, and appends the new Shorts to `decisions.json`, numbered on from the
              highest `Short_NN` that exists (in decisions or on disk). The batch waits in `.studio/more_shorts_pending.json`, never in decisions.json.
 * `render` - renders only the chosen pending Shorts into `output/Shorts/` merges them into decisions.json and appends their notes to `Shorts_Rationale.md`.
A later decide re-run (new persona / model / Shorts settings) rebuilds decisions.json and therefore replaces these extras (the UI says so).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..core import offsets as off
from ..core.atomic import write_bytes_atomic, write_json_atomic
from ..core.errors import EngineError
from ..intelligence import auto_edit, rationale
from ..models.persona import Persona
from ..models.timeline import Decisions, OffsetMap, short_spans
from ..models.transcript import Transcript
from ..workspace import profiles, projects
from . import jobs
from .decide import load_transcript

OVERLAP_LIMIT = 0.5
SHORT_ID = re.compile(r"^Short_(\d+)$")


# --------------------------------------------------------------------------------------------- pure helpers
def overlap_fraction(a: int, b: int, spans: list[tuple[int, int]]) -> float:
    """Share of the words a..b (inclusive) that lie inside ANY of `spans`."""
    n = b - a + 1
    if n <= 0:
        return 0.0
    covered = set()
    for x, y in spans:
        lo, hi = max(a, x), min(b, y)
        if lo <= hi:
            covered.update(range(lo, hi + 1))
    return len(covered) / n


def highest_short_number(dec: Decisions, shorts_dir: Path) -> int:
    nums = [int(m.group(1)) for s in dec.shorts if (m := SHORT_ID.match(str(s.get("id", ""))))]
    if shorts_dir.is_dir():
        nums += [int(m.group(1)) for f in shorts_dir.iterdir() if (m := SHORT_ID.match(f.stem))]
    return max(nums, default=0)


def _mmss(t: float) -> str:
    return f"{int(t) // 60:02d}:{int(t) % 60:02d}"


def with_overrides(persona: Persona, count: int | None, min_sec: int | None, max_sec: int | None) -> Persona:
    sp = persona.shorts
    upd: dict[str, Any] = {"min_count": 1, "max_count": count if count else max(1, sp.max_count)}
    if min_sec is not None:
        upd["min_duration_sec"] = min_sec
    if max_sec is not None:
        upd["max_duration_sec"] = max_sec
    if upd.get("min_duration_sec", sp.min_duration_sec) > upd.get("max_duration_sec", sp.max_duration_sec):
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "shorts_duration"})
    return persona.model_copy(update={"shorts": sp.model_copy(update=upd)})


def hunt(tr: Transcript, persona: Persona, dec: Decisions, client, *, count: int | None, min_sec: int | None, max_sec: int | None,
         guidance: str, next_number: int, progress=None, check=None, thought=None, selected: list[str] | None = None) -> tuple[list[dict], list[dict], list[str]]:
    """-> (new Short dicts numbered from `next_number`, rejected candidates, warnings). Pure apart from the client calls."""
    p = with_overrides(persona, count, min_sec, max_sec)
    existing = [span for s in dec.shorts for span in short_spans(s)]      # a multi-cut Short only takes the pieces it plays
    shield = [(b.w_start, b.w_end) for b in dec.sponsor_blocks]
    done = "; ".join(f"{_mmss(tr.words[a].start)}–{_mmss(tr.words[b].end)}" for a, b in existing if a < len(tr.words) and b < len(tr.words))
    extra = ""
    if done:
        extra += f"\nשורטס שכבר הופקו מהפרק הזה, אל תציע קטעים שחופפים להם: {done}."
    g = " ".join((guidance or "").split())[:600]
    if g:
        extra += f"\nהנחיה נוספת מהעורכת לסבב הזה: {g}"
    plan, shorts, rejected, warns = auto_edit.map_reduce(tr, p, client, progress, check, thought, extra_ask=extra, selected=selected)
    ranges = auto_edit.sentence_ranges(tr)
    if shorts is not None:                                     # the model may still propose a taken moment: drop it before fitting
        kept = []
        for c in shorts.shorts:
            a, b = ranges.get(c.from_id), ranges.get(c.to_id)
            if a and b and overlap_fraction(a[0], b[1], existing) < OVERLAP_LIMIT:
                kept.append(c)
        shorts = shorts.model_copy(update={"shorts": kept})
    built, w2 = auto_edit.build(tr, p, plan, shorts, extra_rejected=rejected)
    new: list[dict] = []
    rej = list(built.rejected_shorts)
    for s in sorted(built.shorts, key=lambda s: s["w_start"]):
        a, b = int(s["w_start"]), int(s["w_end"])
        if any(not (b < x or a > y) for x, y in shield):                       # a sponsor block of the ORIGINAL run
            rej.append({"title_he": s.get("title_he", ""), "virality": s.get("virality", 0), "reason": "sponsor_shield"})
        elif overlap_fraction(a, b, existing) >= OVERLAP_LIMIT:                # fitting can move the borders onto a taken moment
            rej.append({"title_he": s.get("title_he", ""), "virality": s.get("virality", 0), "reason": "overlap"})
        else:
            new.append(s)
    if count:
        new = sorted(sorted(new, key=lambda s: -int(s.get("virality", 0)))[:count], key=lambda s: s["w_start"])
    for i, s in enumerate(new):
        s["id"] = f"Short_{next_number + i:02d}"
        s["added"] = True
        s["pending"] = True
    warnings = list(dict.fromkeys([*warns, *w2]))
    if len(new) < (count or 1) and "W_SHORTS_UNDER_MIN" not in warnings:
        warnings.append("W_SHORTS_UNDER_MIN")
    return new, rej[:6], warnings


# --------------------------------------------------------------------------------------------- job steps
def load_ready(ctx: jobs.JobContext) -> tuple[Transcript, Decisions, Path]:
    st = ctx.state.stages
    if ctx.state.mode != "auto" or st["decide"].status not in ("done", "approved") or "decisions" not in st["decide"].artifacts \
            or st["transcribe"].status != "done" or st["export"].status != "done":
        raise EngineError("E_NOT_READY_FOR_MORE_SHORTS")
    f = ctx.abs(st["decide"].artifacts["decisions"])
    if not f.is_file():
        raise EngineError("E_NOT_READY_FOR_MORE_SHORTS")
    return load_transcript(ctx), Decisions.model_validate_json(f.read_text(encoding="utf-8")), f


PENDING_FILE = "more_shorts_pending.json"


def _pending_path(project_dir: Path) -> Path:
    return projects.studio(project_dir) / PENDING_FILE


def pending_of(project_dir: Path) -> list[dict]:
    """The found-but-not-rendered batch. It lives OUTSIDE decisions.json, so a normal export / Review never sees or renders it."""
    try:
        data = json.loads(_pending_path(project_dir).read_text(encoding="utf-8"))
        return [s for s in data.get("shorts", []) if isinstance(s, dict) and SHORT_ID.match(str(s.get("id", "")))]
    except (OSError, ValueError, AttributeError):
        return []


def discard_pending(project_dir: Path) -> None:
    _pending_path(project_dir).unlink(missing_ok=True)


def run_hunt(ctx: jobs.JobContext, *, count: int | None, min_sec: int | None, max_sec: int | None, guidance: str) -> list[dict]:
    tr, dec, _ = load_ready(ctx)
    loaded = profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path)
    persona = auto_edit.effective(loaded.persona, ctx.state.settings)
    client = auto_edit.client_for(ctx, persona)
    if client is None:
        raise EngineError("E_LOCAL_ONLY")
    discard_pending(ctx.project_dir)                                                 # an earlier unrendered batch is replaced by this one
    nxt = highest_short_number(dec, ctx.project_dir / "output" / "Shorts") + 1
    last_pct = [0.0]

    def on_prog(fr: float) -> None:
        last_pct[0] = round(100 * fr, 1)
        ctx.emit("more_shorts_progress", percent=last_pct[0], text_he="סורק את הפרק לשורטס נוספים…")

    if hasattr(client, "on_wait"):
        client.on_wait = lambda msg: ctx.emit("more_shorts_progress", percent=last_pct[0], text_he=msg)
    new, rejected, warns = hunt(tr, persona, dec, client, count=count, min_sec=min_sec, max_sec=max_sec, guidance=guidance,
                                next_number=nxt, progress=on_prog, check=ctx.check_cancel, selected=profiles.selected_ids(ctx.project_dir))
    for w in warns:
        ctx.warn(w)
    if new:
        write_json_atomic(_pending_path(ctx.project_dir), {"shorts": new, "rejected": rejected})
    return new


def run_render(ctx: jobs.JobContext, ids: list[str] | None) -> list[str]:
    """Render the pending Shorts (all, or only `ids`; the other pending ones are discarded), then merge them into decisions.json. -> rendered ids."""
    from ..export.shorts_render import render_shorts
    from .optimize import load_media_info, master_video, video_frames

    tr, dec, f = load_ready(ctx)
    pending = pending_of(ctx.project_dir)
    taken = {s["id"] for s in dec.shorts}
    chosen = [s for s in pending if (ids is None or s["id"] in set(ids)) and s["id"] not in taken]
    if not chosen:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "ids"})
    persona = profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path).persona
    omap = OffsetMap.model_validate_json(ctx.abs(ctx.state.stages["optimize"].artifacts["offset_map"]).read_text(encoding="utf-8"))
    info = load_media_info(ctx)
    rate = off.rate_of(omap)
    audio = ctx.abs(ctx.state.stages["ingest"].artifacts["audio_48k"])
    sdir = ctx.project_dir / "output" / "Shorts"
    sdir.mkdir(parents=True, exist_ok=True)
    render_shorts(chosen, tr, persona, rate, video_frames(info, rate), master_video(ctx, info), ctx.state.stages["ingest"].artifacts["audio_48k"],
                  ctx.project_dir, audio, sdir, ctx.cache_dir / "render_shorts", ctx.cancel, lambda code, **kw: ctx.warn(code, **kw),
                  block_sec=ctx.plan.pcm_block_sec,
                  on_progress=lambda fr: ctx.emit("more_shorts_progress", percent=round(100 * fr, 1), text_he="מרנדר את השורטס החדשים…"),
                  roomtone_rel=omap.roomtone_path)
    done = [{k: v for k, v in s.items() if k != "pending"} for s in chosen]
    from .decide import shorts_stills

    shorts_stills(ctx, tr, done, prune=False)
    shorts = [*dec.shorts, *done]
    write_json_atomic(f, json.loads(dec.model_copy(update={"shorts": shorts}).model_dump_json()))
    discard_pending(ctx.project_dir)
    md = ctx.project_dir / "output" / "Shorts_Rationale.md"
    section = rationale.render(dec.model_copy(update={"shorts": done, "rejected_shorts": []}), tr).split("\n", 2)[-1].strip()
    old = md.read_text(encoding="utf-8") if md.is_file() else "# נימוקי בחירת הקליפים\n"
    write_bytes_atomic(md, (old.rstrip() + "\n\n# סבב שורטס נוספים\n\n" + section + "\n").encode("utf-8"))
    mf = ctx.studio / "Episode_Metrics.json"
    if mf.is_file():                                                              # keep the Review strip honest (best effort)
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
            m["shorts_count"] = len(shorts)
            write_json_atomic(mf, m, keep_bak=False)
        except (OSError, ValueError):
            pass
    return sorted(s["id"] for s in done)
