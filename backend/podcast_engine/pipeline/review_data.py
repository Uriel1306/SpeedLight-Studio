"""Human review (M7): the data the Review screen shows, the overrides it submits, and how they are applied.

Overrides are deliberately tiny and safe: the human can only DROP whole keeps or Shorts (never invent timing), so
the frame-exact invariants of optimize/export are untouched. Stored in `.studio/review_overrides.json` (the
submission) and mirrored into `.studio/review.json` by the review stage.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core.atomic import write_json_atomic
from ..core.errors import EngineError
from ..intelligence import rationale
from ..models.timeline import Decisions
from ..models.transcript import Transcript

OVERRIDES = "review_overrides.json"
MAX_IDS = 5000


def overrides_path(studio: Path) -> Path:
    return studio / OVERRIDES


def _raw(studio: Path) -> dict:
    try:
        raw = json.loads(overrides_path(studio).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def has_stale_overrides(studio: Path, decide_key: str | None) -> bool:
    raw = _raw(studio)
    return bool(raw) and decide_key is not None and raw.get("decide_key") != decide_key and bool(raw.get("drop_keeps") or raw.get("drop_shorts"))


def read_overrides(studio: Path, decide_key: str | None = None) -> dict[str, list[str]]:
    """Overrides are ids of ONE decisions file: if `decide` re-ran since they were written they no longer mean anything."""
    out = {"drop_keeps": [], "drop_shorts": []}
    raw = _raw(studio)
    if not raw or (decide_key is not None and raw.get("decide_key") != decide_key):
        return out
    for k in out:
        v = raw.get(k)
        out[k] = [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
    return out


def write_overrides(studio: Path, review: dict, dec: Decisions, decide_key: str | None = None) -> dict[str, list[str]]:
    """Validate a UI submission against the real decisions (unknown ids are an error, not silently ignored)."""
    clean: dict[str, list[str]] = {}
    for key, known in (("drop_keeps", {k.id for k in dec.keeps}), ("drop_shorts", {s["id"] for s in dec.shorts})):
        ids = review.get(key, [])
        if not isinstance(ids, list) or len(ids) > MAX_IDS or not all(isinstance(x, str) for x in ids):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": key})
        bad = [x for x in ids if x not in known]
        if bad:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": key, "unknown": bad[:5]})
        clean[key] = sorted(set(ids))
    if len(clean["drop_keeps"]) >= len(dec.keeps):
        raise EngineError("E_TIMELINE_EMPTY")
    write_json_atomic(overrides_path(studio), {"schema_version": 1, "decide_key": decide_key, **clean}, keep_bak=False)
    return clean


def apply(dec: Decisions, overrides: dict[str, list[str]]) -> Decisions:
    """Pure: drop the chosen keeps (and inserts anchored after them) and Shorts. Keeps keep their original ids."""
    dk, ds = set(overrides.get("drop_keeps", [])), set(overrides.get("drop_shorts", []))
    if not dk and not ds:
        return dec
    keeps = [k for k in dec.keeps if k.id not in dk]
    if not keeps:
        raise EngineError("E_TIMELINE_EMPTY")
    inserts = []
    for i in dec.inserts:
        if i.after_keep in dk:                          # re-anchor on the nearest surviving earlier keep, else at start
            earlier = [k for k in dec.keeps if k.id not in dk and k.w_end < next(x.w_start for x in dec.keeps if x.id == i.after_keep)]
            i = i.model_copy(update={"after_keep": earlier[-1].id, "position": "after_keep"} if earlier
                             else {"after_keep": None, "position": "at_start"})
        inserts.append(i)
    return dec.model_copy(update={"keeps": keeps, "inserts": inserts, "shorts": [s for s in dec.shorts if s["id"] not in ds]})


def load_decisions(studio: Path, decisions_file: Path, decide_key: str | None = None) -> Decisions:
    dec = Decisions.model_validate_json(decisions_file.read_text(encoding="utf-8"))
    return apply(dec, read_overrides(studio, decide_key))


def build(dec: Decisions, tr: Transcript) -> dict:
    """Payload of the `review_data` event (seconds, not word indices)."""
    n = len(tr.words)

    def t0(i: int) -> float:
        return tr.words[min(max(i, 0), n - 1)].start

    def t1(i: int) -> float:
        return tr.words[min(max(i, 0), n - 1)].end

    keeps = [{"id": k.id, "start_sec": round(t0(k.w_start), 3), "end_sec": round(t1(k.w_end), 3),
              "confidence": k.confidence, "tags": list(k.tags)} for k in dec.keeps]
    shorts = [{"id": s["id"], "title_he": s.get("title_he", ""), "virality": s.get("virality", 0),
               "start_sec": round(t0(s["w_start"]), 3), "end_sec": round(t1(s["w_end"]), 3),
               "fit": s.get("fit", s.get("rationale", {}).get("fit", "in_range")), "rationale_line": rationale.one_line(s)}
              for s in dec.shorts]
    return {
        "keeps": keeps, "shorts": shorts,
        "chapters": [{"at_sec": round(t0(c["at_word"]), 3), "title_he": c.get("title_he", "")} for c in dec.chapters],
        "markers": [{"category": m.category, "at_sec": round(t0(m.at_word if m.at_word is not None else 0), 3), "note": m.note}
                    for m in dec.markers],
        "sponsor_blocks": [{"start_sec": round(t0(b.w_start), 3), "end_sec": round(t1(b.w_end), 3)} for b in dec.sponsor_blocks],
        "unresolved_lines": len(dec.unresolved_lines), "drift_sec": dec.drift.drift_sec,
        "source_duration_sec": round(t1(n - 1), 3) if n else 0.0,
    }


def missing_assets(project_dir: Path, state) -> list[str]:
    """Assets the report asks to insert whose file is absent (source_segment beats need no file). Best effort: a
    broken report/persona is reported by the run itself, so any failure here simply means 'nothing known missing'."""
    from ..workspace import profiles, projects
    from .rough_cut.lexer import load_report, structure

    rep = getattr(getattr(state, "inputs", None), "report", None)
    if rep is None:
        return []
    try:
        assets = profiles.load_assets(project_dir, state.settings.assets_map_path)
        text = load_report(projects.resolve_path(project_dir, rep.path))
        cmds = structure(text, assets.assets.aliases())
    except Exception:  # noqa: BLE001
        return []
    out: list[str] = []
    for c in cmds:
        k = c.asset_key
        if not k or k in out:
            continue
        a = assets.assets.assets.get(k)
        if a is None or (a.mode != "source_segment" and not assets.available.get(k, False)):
            out.append(k)
    return out
