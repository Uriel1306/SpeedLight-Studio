"""`.studio/Episode_Metrics.json`: the numbers behind the Review screen's 4-metric strip (no charts, no estimates)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ..core import offsets as off
from ..core.atomic import write_json_atomic
from ..models.timeline import Decisions, OffsetMap


def _secs(a: str | None, b: str | None) -> float | None:
    try:
        return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds(), 2)
    except (TypeError, ValueError):
        return None


def compute(dec: Decisions, omap: OffsetMap, raw_sec: float, stages: dict, cached: list[str], run_sec: float) -> dict:
    rate = off.rate_of(omap)
    clean = float(omap.master_frames * rate.den / rate.num)
    first_id = dec.ordered_block_ids[0] if dec.ordered_block_ids else None
    is_teaser_copy = bool(
        first_id
        and any(t.get("id") == first_id for t in dec.teaser_options)
        and omap.segments
        and omap.segments[0].kind == "source"
        and omap.segments[0].keep == first_id
    )
    teaser_frames = omap.segments[0].length if is_teaser_copy else 0
    asset_frames = sum(s.length for s in omap.segments if s.kind == "asset")
    teaser_sec = float(teaser_frames * rate.den / rate.num)
    added_sec = float((teaser_frames + asset_frames) * rate.den / rate.num)
    body_clean = max(0.0, clean - added_sec)
    src = [s for s in omap.segments if s.kind == "source"]
    cuts = sum(1 for a, b in zip(src, src[1:]) if b.src_in > a.src_out)
    reasons = dict(dec.cut_reasons) if dec.cut_reasons else ({"report": cuts} if cuts else {})
    if dec.snaps:
        conf = {c: sum(1 for x in dec.snaps if x.confidence == c) for c in ("green", "yellow", "red")}
    else:
        conf = {c: sum(1 for k in dec.keeps if k.confidence == c) for c in ("green", "yellow", "red")}
    return {"schema_version": 1, "raw_duration_sec": round(raw_sec, 2), "clean_duration_sec": round(clean, 2),
            "teaser_sec": round(teaser_sec, 2), "added_sec": round(added_sec, 2),
            "saved_sec": round(raw_sec - body_clean, 2), "saved_percent": round(100 * (raw_sec - body_clean) / raw_sec, 1) if raw_sec else 0.0,
            "cut_count": cuts, "cuts_by_reason": reasons, "inserts": len(dec.inserts), "shorts_count": len(dec.shorts),
            "chapters_count": len(dec.chapters), "confidence": conf, "mode": dec.mode,
            "run_sec": run_sec,
            "stages": {n: {"seconds": _secs(st.started_at, st.finished_at), "cached": n in cached} for n, st in stages.items()}}


def write(ctx, run_sec: float) -> Path:
    st = ctx.state.stages
    from ..pipeline import review_data

    dec = review_data.load_decisions(ctx.studio, ctx.abs(st["decide"].artifacts["decisions"]), st["decide"].cache_key)
    omap = OffsetMap.model_validate_json(ctx.abs(st["optimize"].artifacts["offset_map"]).read_text(encoding="utf-8"))
    info = json.loads(ctx.abs(st["ingest"].artifacts["media_info"]).read_text(encoding="utf-8"))
    m = compute(dec, omap, float(info.get("duration_sec") or 0), st, list(ctx.cached_stages), run_sec)
    out = ctx.studio / "Episode_Metrics.json"
    write_json_atomic(out, m, keep_bak=False)
    return out
