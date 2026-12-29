"""Human review (M7): the data the Review screen shows, the overrides it submits, and how they are applied.

Overrides are deliberately tiny and safe: the human can only DROP whole keeps or Shorts (never invent timing), so
the frame-exact invariants of optimize/export are untouched. Stored in `.studio/review_overrides.json` (the
submission) and mirrored into `.studio/review.json` by the review stage.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core.atomic import replace_with_retry, write_json_atomic
from ..core.errors import EngineError
from ..intelligence import channel_style, rationale
from ..models.timeline import Decisions, Keep, Provenance
from ..models.transcript import Transcript

OVERRIDES = "review_overrides.json"
OVERRIDES_ARCHIVE = "review_overrides.prev.json"      # edits of the previous decisions: kept for reference, never applied
MAX_IDS = 5000
MAX_NUDGE_WORDS = 30          # how far a boundary may sit from the engine's own choice (or an offered alternative)
CTX_WORDS = 5                 # word boundaries offered on each side of an edge in the UI
SHORT_CTX_WORDS = 12          # a Short's edge is trimmed in ~1 s steps: offer ~6 s of words either side
MAX_TITLE_CHARS = 80
MAX_CUE_CHARS = 240            # subtitle overlay lines (client-side WebVTT) come straight from the transcript sentences
EMPTY: dict = {"drop_keeps": [], "drop_shorts": [], "edges": {}, "short_titles": {}, "order_ids": [], "restore_gaps": [], "short_edges": {}}


def block_at(dec: Decisions, w: int) -> dict:
    """The scored narrative block holding word `w` ({} when the cut was not scored)."""
    return next((b for b in dec.blocks if b["w_start"] <= w <= b["w_end"]), {})


def gaps_of(dec: Decisions, n: int) -> list[dict]:
    """The stretches of words the cut removed (before, between and after the keeps), in order: `G01`.. = what the Review list shows as 'הוסר'."""
    spans, prev = [], -1
    for k in sorted(dec.keeps, key=lambda k: k.w_start):
        if k.w_start > prev + 1:
            spans.append((prev + 1, k.w_start - 1))
        prev = max(prev, k.w_end)
    if n and prev < n - 1:
        spans.append((prev + 1, n - 1))
    edges = [t.w_start for t in dec.topic_map]                       # a mapped episode: a gap never spans two topics, so one topic can be put back alone
    if edges:
        spans = [(x, y - 1) for a, b in spans for cuts in [[a, *[e for e in edges if a < e <= b], b + 1]] for x, y in zip(cuts, cuts[1:])]
    return [{"id": f"G{i:02d}", "w_start": a, "w_end": b} for i, (a, b) in enumerate(spans, 1)]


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
    return bool(raw) and decide_key is not None and raw.get("decide_key") != decide_key and any(raw.get(k) for k in EMPTY)


def archive_overrides(studio: Path) -> bool:
    """Set the saved edits aside: their ids (K03, Short_01) belong to decisions that were just replaced. -> whether there were any."""
    try:
        replace_with_retry(overrides_path(studio), studio / OVERRIDES_ARCHIVE)
    except FileNotFoundError:
        return False
    return True


def read_overrides(studio: Path, decide_key: str | None = None) -> dict:
    """Overrides are ids/words of ONE decisions file: if `decide` re-ran since they were written they mean nothing."""
    out: dict = {"drop_keeps": [], "drop_shorts": [], "edges": {}, "short_titles": {}, "order_ids": [], "restore_gaps": [], "short_edges": {}}
    raw = _raw(studio)
    if not raw or (decide_key is not None and raw.get("decide_key") != decide_key):
        return out
    for k in ("drop_keeps", "drop_shorts"):
        v = raw.get(k)
        out[k] = [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
    rg = raw.get("restore_gaps")
    out["restore_gaps"] = [{"id": g["id"], "w_start": g["w_start"], "w_end": g["w_end"]} for g in rg if isinstance(g, dict) and isinstance(g.get("id"), str)
                           and isinstance(g.get("w_start"), int) and isinstance(g.get("w_end"), int)] if isinstance(rg, list) else []
    se = raw.get("short_edges")
    if isinstance(se, dict):
        for sid, e in se.items():
            if isinstance(sid, str) and isinstance(e, dict):
                clean_e = {side: int(e[side]) for side in ("start", "end") if isinstance(e.get(side), int) and not isinstance(e.get(side), bool)}
                if clean_e:
                    out["short_edges"][sid] = clean_e
    oi = raw.get("order_ids")
    out["order_ids"] = [x for x in oi if isinstance(x, str)] if isinstance(oi, list) else []
    edges = raw.get("edges")
    if isinstance(edges, dict):
        for kid, e in edges.items():
            if isinstance(kid, str) and isinstance(e, dict):
                clean = {side: int(e[side]) for side in ("start", "end") if isinstance(e.get(side), int) and not isinstance(e.get(side), bool)}
                if clean:
                    out["edges"][kid] = clean
    titles = raw.get("short_titles")
    if isinstance(titles, dict):
        out["short_titles"] = {k: v for k, v in titles.items() if isinstance(k, str) and isinstance(v, str)}
    return out


def _alt_words(dec: Decisions) -> dict[tuple[str, str], set[int]]:
    """(keep id, 'start'|'end') -> the words the engine itself offered as alternatives for that boundary."""
    out: dict[tuple[str, str], set[int]] = {}
    for sn in dec.snaps:
        if not sn.alternatives or sn.word is None:
            continue
        side = "start" if sn.anchor.endswith(".in") else "end"
        for k in dec.keeps:
            if (k.w_start if side == "start" else k.w_end) == sn.word:
                out.setdefault((k.id, side), set()).update(a["w_start" if side == "start" else "w_end"] for a in sn.alternatives)
    return out


def _clean_short_edges(raw: object, dec: Decisions, n_words: int) -> dict[str, dict[str, int]]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > MAX_IDS:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_edges"})
    by_id = {s["id"]: s for s in dec.shorts}
    out: dict[str, dict[str, int]] = {}
    for sid, e in raw.items():
        if sid not in by_id or not isinstance(e, dict):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_edges", "unknown": str(sid)[:20]})
        s, item = by_id[sid], {}
        if s.get("segments"):                                        # +-1 s on the overall range means nothing for a stitched Short
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_edges", "short": sid, "reason": "multi_cut"})
        for side, orig in (("start", s["w_start"]), ("end", s["w_end"])):
            if side not in e:
                continue
            w = e[side]
            if isinstance(w, bool) or not isinstance(w, int) or not 0 <= w < n_words or abs(w - orig) > MAX_NUDGE_WORDS:
                raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_edges", "short": sid, "side": side})
            if w != orig:
                item[side] = w
        if item and item.get("start", s["w_start"]) > item.get("end", s["w_end"]):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_edges", "short": sid, "reason": "inverted"})
        if item:
            out[sid] = item
    return out


def _trim_short(s: dict, e: dict | None, title: str | None) -> dict:
    """A Short with its edges moved to new words (its played ranges are clipped/extended to match) and/or a new title."""
    if title is not None:
        s = {**s, "title_he": title}
    if not e:
        return s
    ws, we = e.get("start", s["w_start"]), e.get("end", s["w_end"])
    kp = [[max(a, ws), min(b, we)] for a, b in s.get("keeps", []) if b >= ws and a <= we] or [[ws, we]]
    kp[0][0], kp[-1][1] = ws, we
    return {**s, "w_start": ws, "w_end": we, "keeps": kp}


def _clean_edges(raw: object, dec: Decisions, n_words: int) -> dict[str, dict[str, int]]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > MAX_IDS:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "edges"})
    by_id = {k.id: k for k in dec.keeps}
    alts = _alt_words(dec)
    out: dict[str, dict[str, int]] = {}
    for kid, e in raw.items():
        if kid not in by_id or not isinstance(e, dict):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "edges", "unknown": str(kid)[:20]})
        k = by_id[kid]
        item: dict[str, int] = {}
        for side, orig in (("start", k.w_start), ("end", k.w_end)):
            if side not in e:
                continue
            w = e[side]
            if not isinstance(w, int) or isinstance(w, bool) or not 0 <= w < n_words:
                raise EngineError("E_INVALID_ARGUMENT", details={"field": "edges", "keep": kid, "side": side})
            if w != orig and abs(w - orig) > MAX_NUDGE_WORDS and w not in alts.get((kid, side), set()):
                raise EngineError("E_INVALID_ARGUMENT", details={"field": "edges", "keep": kid, "side": side, "reason": "too_far"})
            if w != orig:
                item[side] = w
        if item:
            out[kid] = item
    eff = [(k.id, out.get(k.id, {}).get("start", k.w_start), out.get(k.id, {}).get("end", k.w_end)) for k in dec.keeps]
    for idx, (kid, a, b) in enumerate(eff):
        if a > b or (idx and a <= eff[idx - 1][2]) or (idx + 1 < len(eff) and b >= eff[idx + 1][1]):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "edges", "keep": kid, "reason": "overlap"})
    return out


def _clean_titles(raw: object, dec: Decisions) -> dict[str, str]:
    if raw is None:
        return {}
    known = {s["id"]: s.get("title_he", "") for s in dec.shorts}
    if not isinstance(raw, dict) or len(raw) > MAX_IDS:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_titles"})
    out: dict[str, str] = {}
    for sid, t in raw.items():
        if sid not in known or not isinstance(t, str):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_titles", "unknown": str(sid)[:20]})
        t = " ".join(t.split())
        if t == known[sid] or (not t and not known[sid]):
            continue                                     # unchanged: never reject what the engine itself produced
        if not t or len(t) > MAX_TITLE_CHARS or any(ord(c) < 32 for c in t):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "short_titles", "short": sid})
        if t != known[sid]:
            out[sid] = t
    return out


def write_overrides(studio: Path, review: dict, dec: Decisions, decide_key: str | None = None, n_words: int | None = None) -> dict:
    """Validate a UI submission against the real decisions (unknown ids/words are an error, not silently ignored)."""
    clean: dict = {}
    for key, known in (("drop_keeps", {k.id for k in dec.keeps}), ("drop_shorts", {s["id"] for s in dec.shorts})):
        ids = review.get(key, [])
        if not isinstance(ids, list) or len(ids) > MAX_IDS or not all(isinstance(x, str) for x in ids):
            raise EngineError("E_INVALID_ARGUMENT", details={"field": key})
        bad = [x for x in ids if x not in known]
        if bad:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": key, "unknown": bad[:5]})
        clean[key] = sorted(set(ids))
    if len(clean["drop_keeps"]) >= len(dec.keeps) and not review.get("restore_gaps"):
        raise EngineError("E_TIMELINE_EMPTY")
    if n_words is None:
        n_words = max([k.w_end for k in dec.keeps], default=0) + 1 + MAX_NUDGE_WORDS
    rg = review.get("restore_gaps", [])
    if not isinstance(rg, list) or len(rg) > MAX_IDS or not all(isinstance(x, str) for x in rg):
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "restore_gaps"})
    spans = {g["id"]: g for g in gaps_of(dec, n_words)}
    if [x for x in rg if x not in spans]:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "restore_gaps", "unknown": [x for x in rg if x not in spans][:5]})
    clean["restore_gaps"] = [spans[x] for x in dict.fromkeys(rg)]
    clean["short_edges"] = _clean_short_edges(review.get("short_edges"), dec, n_words)
    oi = review.get("order_ids", [])
    if not isinstance(oi, list) or len(oi) > MAX_IDS or not all(isinstance(x, str) for x in oi):
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "order_ids"})
    bad = [x for x in oi if x not in {k.id for k in dec.keeps} | {t["id"] for t in dec.teaser_options}]
    if bad:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "order_ids", "unknown": bad[:5]})
    clean["order_ids"] = list(dict.fromkeys(oi))                  # [] = chronological
    clean["edges"] = _clean_edges(review.get("edges"), dec, n_words)
    clean["short_titles"] = _clean_titles(review.get("short_titles"), dec)
    write_json_atomic(overrides_path(studio), {"schema_version": 2, "decide_key": decide_key, **clean}, keep_bak=False)
    return clean


def apply(dec: Decisions, overrides: dict, *, drops: bool = True) -> Decisions:
    """Pure: boundary edits and Short titles, then (unless `drops=False`, used by the Review screen to keep dropped
    items visible) drop the chosen keeps (and inserts anchored after them) and Shorts. Keeps keep their original ids."""
    edges, titles, sedges = overrides.get("edges", {}), overrides.get("short_titles", {}), overrides.get("short_edges", {})
    if edges or titles or sedges:
        keeps = [k.model_copy(update={"w_start": edges[k.id].get("start", k.w_start), "w_end": edges[k.id].get("end", k.w_end),      # a moved edge leaves its camera cut
                                      **{f: None for side, f in (("start", "snap_in"), ("end", "snap_out")) if side in edges[k.id]}}) if k.id in edges else k
                 for k in dec.keeps]
        shorts = [_trim_short(s, sedges.get(s["id"]), titles.get(s["id"])) for s in dec.shorts]
        dec = dec.model_copy(update={"keeps": keeps, "shorts": shorts})
    dk, ds = (set(overrides.get("drop_keeps", [])), set(overrides.get("drop_shorts", []))) if drops else (set(), set())
    order = overrides.get("order_ids") or []
    rg = (overrides.get("restore_gaps") or []) if drops else []
    if not dk and not ds and not order and not rg:
        return dec
    keeps = [k for k in dec.keeps if k.id not in dk]
    if rg:                                                # stretches the human put back: new keeps spanning exactly the removed words
        keeps = sorted([*keeps, *[Keep(id=g["id"], w_start=g["w_start"], w_end=g["w_end"], confidence="yellow", tags=["restored"],
                                       provenance=[Provenance(source="manual")]) for g in rg]], key=lambda k: k.w_start)
        if dec.topic_map:                                 # what was put back joins its neighbours with nothing lost in between
            back = {g["id"] for g in rg}
            keeps = [b.model_copy(update={"glue": True}) if a is not None and b.w_start == a.w_end + 1 and (a.id in back or b.id in back) else b
                     for a, b in zip([None, *keeps], keeps)]
    if not keeps:
        raise EngineError("E_TIMELINE_EMPTY")
    inserts = []
    for i in dec.inserts:
        if i.after_keep in dk:                          # re-anchor on the nearest surviving earlier keep, else at start
            anchor = next(x for x in dec.keeps if x.id == i.after_keep)
            earlier = [k for k in dec.keeps if k.id not in dk and k.w_end < anchor.w_start]
            i = i.model_copy(update={"after_keep": earlier[-1].id, "position": "after_keep"} if earlier
                             else {"after_keep": None, "position": "at_start"})
        inserts.append(i)
    upd: dict = {"keeps": keeps, "inserts": inserts, "shorts": [s for s in dec.shorts if s["id"] not in ds]}
    if order:                                             # the human's block order; blocks they did not place follow in chronological order
        teasers, back = {t["id"] for t in dec.teaser_options}, {g["id"] for g in rg}
        chron = [k.id for k in sorted([*dec.keeps, *[k for k in keeps if k.id in back]], key=lambda k: k.w_start)]
        seq = [i for i in order if i in teasers or (i in chron and i not in back)]
        seq += [i for i in chron if i not in back and i not in seq]
        for n, i in enumerate(chron):                     # a restored stretch follows whatever precedes it in the source (even a dropped keep); the opening one plays first
            if i in back:
                seq.insert(seq.index(chron[n - 1]) + 1 if n else int(seq[:1] != [] and seq[0] in teasers), i)
        valid = {k.id for k in keeps} | teasers
        upd["ordered_block_ids"] = [i for i in seq if i in valid]
    return dec.model_copy(update=upd)


def load_decisions(studio: Path, decisions_file: Path, decide_key: str | None = None) -> Decisions:
    dec = Decisions.model_validate_json(decisions_file.read_text(encoding="utf-8"))
    return apply(dec, read_overrides(studio, decide_key))


def build(dec: Decisions, tr: Transcript, original: Decisions | None = None, overrides: dict | None = None) -> dict:
    """Payload of the `review_data` event. `dec` has the edits applied but nothing dropped (dropped ids are listed apart so
    the screen can show and restore them); `original` supplies the engine's own alternatives for ambiguous boundaries."""
    n = len(tr.words)

    def t0(i: int) -> float:
        return tr.words[min(max(i, 0), n - 1)].start

    def t1(i: int) -> float:
        return tr.words[min(max(i, 0), n - 1)].end

    def opts(w: int, edge_time, ctx: int = CTX_WORDS) -> list[dict]:
        return [{"w": i, "t": round(edge_time(i), 3)} for i in range(max(0, w - ctx), min(n, w + ctx + 1))]

    alts: dict[tuple[str, str], list[dict]] = {}
    for sn in (original or dec).snaps:
        if not sn.alternatives or sn.word is None:
            continue
        side = "start" if sn.anchor.endswith(".in") else "end"
        for k in (original or dec).keeps:
            if (k.w_start if side == "start" else k.w_end) == sn.word:
                cur = k.w_start if side == "start" else k.w_end
                alts[(k.id, side)] = [{"w": cur, "t": round((t0 if side == "start" else t1)(cur), 3), "score": sn.score, "current": True}] + [
                    {"w": a["w_start" if side == "start" else "w_end"], "t": round((t0 if side == "start" else t1)(a["w_start" if side == "start" else "w_end"]), 3),
                     "score": a["score"], "current": False} for a in sn.alternatives]
    keeps = [{"id": k.id, "start_sec": round(t0(k.w_start), 3), "end_sec": round(t1(k.w_end), 3),
              "confidence": k.confidence, "tags": list(k.tags), "w_start": k.w_start, "w_end": k.w_end,
              "start_opts": opts(k.w_start, t0), "end_opts": opts(k.w_end, t1),
              "needs_review": k.needs_review, "review_label": k.review_label,
              "score": block_at(dec, k.w_start).get("score", 0), "category": block_at(dec, k.w_start).get("category", ""),
              "block_reason": block_at(dec, k.w_start).get("reason_he", ""),
              "alternatives": [{"edge": side, **x} for side in ("start", "end") for x in alts.get((k.id, side), [])]} for k in dec.keeps]
    base = {s["id"]: s for s in (original or dec).shorts}
    shorts = [{"id": s["id"], "title_he": s.get("title_he", ""), "virality": s.get("virality", 0), "w_start": s["w_start"], "w_end": s["w_end"],
               "archetype": s.get("archetype", ""), "hook_quote_he": s.get("hook_quote_he", ""),
               "start_opts": opts(base.get(s["id"], s)["w_start"], t0, SHORT_CTX_WORDS), "end_opts": opts(base.get(s["id"], s)["w_end"], t1, SHORT_CTX_WORDS),
               "start_sec": round(t0(s["w_start"]), 3), "end_sec": round(t1(s["w_end"]), 3),
               "fit": s.get("fit", s.get("rationale", {}).get("fit", "in_range")), "rationale_line": rationale.one_line(s),
               "title_ideas": list(s.get("title_ideas", [])), "segments": list(s.get("segments") or []), "play_sec": float(s.get("play_sec") or 0)}
              for s in dec.shorts]
    src = original or dec
    gaps = gaps_of(src, n)
    topics = [{**t.model_dump(), "start": round(t.start, 3), "end": round(t.end, 3), "keep_ids": [k.id for k in src.keeps if t.w_start <= k.w_start <= t.w_end],
               "gap_ids": [g["id"] for g in gaps if t.w_start <= g["w_start"] <= t.w_end]} for t in dec.topic_map]
    return {
        "keeps": keeps, "shorts": shorts,
        "drop_keeps": list((overrides or {}).get("drop_keeps", [])), "drop_shorts": list((overrides or {}).get("drop_shorts", [])),
        "chapters": [{"at_sec": round(t0(c["at_word"]), 3), "title_he": c.get("title_he", "")} for c in dec.chapters],
        "markers": [{"category": m.category, "at_sec": round(t0(m.at_word if m.at_word is not None else 0), 3), "note": m.note}
                    for m in dec.markers],
        "sponsor_blocks": [{"start_sec": round(t0(b.w_start), 3), "end_sec": round(t1(b.w_end), 3)} for b in dec.sponsor_blocks],
        "episode_title_ideas": list(dec.episode_title_ideas), "youtube_description": channel_style.fix_sub_confirmation(dec.youtube_description),
        "reordered_blocks": list(dec.reordered_blocks), "suggested_order": list(dec.suggested_order),
        "order_ids": list((overrides or {}).get("order_ids", [])),
        "restore_gaps": [g["id"] for g in (overrides or {}).get("restore_gaps", [])],
        "short_edges": dict((overrides or {}).get("short_edges", {})),
        "gaps": [{**g, "start_sec": round(t0(g["w_start"]), 3), "end_sec": round(t1(g["w_end"]), 3), "score": block_at(dec, g["w_start"]).get("score", 0),
                  "category": block_at(dec, g["w_start"]).get("category", ""),
                  "reason": next((x["reason"] for x in (original or dec).removed_spans if x["w_start"] <= g["w_start"] <= x["w_end"]), "")}
                 for g in gaps],
        "topic_map": topics, "seam_notes": list(dec.seam_notes),
        "teaser_options": [{"id": t["id"], "start_sec": t["start_s"], "end_sec": t["end_s"], "angle_he": t["angle_he"], "quote_he": t["quote_he"],
                            "reason_he": t["reason_he"]} for t in dec.teaser_options],
        "unresolved_lines": len(dec.unresolved_lines), "drift_sec": dec.drift.drift_sec,
        "source_duration_sec": round(t1(n - 1), 3) if n else 0.0,
        "cues": [{"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text[:MAX_CUE_CHARS]} for s in tr.sentences],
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
