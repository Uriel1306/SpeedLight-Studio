"""Stage `decide` (rough-cut): report -> structured commands -> snapped to the transcript -> `decisions.json` (§6.4).

Alignment (lexer / hebrew_norm / snapper / executor, M0-tested) handles report-clock drift, Hebrew spelling
variants and elongations. This module adds what needs project context: asset `mode`, exact-Fraction slot times,
keep ids and the JSON contract. Word indices in decisions are 0-based positions in `transcript.words`.
"""
from __future__ import annotations

import bisect
import json
from pathlib import Path

from ..core.atomic import write_json_atomic
from ..core.errors import EngineError
from ..core.timebase import float_to_fraction, fraction_to_str
from ..models.timeline import (Decisions, Drift, InsertDecision, Keep, MarkerDecision, Provenance, SnapRecord,
                               SponsorBlock, short_spans)
from ..models.transcript import Transcript
from ..workspace import profiles
from . import jobs
from .rough_cut.executor import ExecResult, execute
from .rough_cut.lexer import load_report, structure
from .rough_cut.snapper import Word

VERSION = "6"


def load_transcript(ctx: jobs.JobContext) -> Transcript:
    rel = ctx.state.stages["transcribe"].artifacts.get("transcript")
    if not rel:
        raise EngineError("E_INTERNAL", "חסר תמלול")
    return Transcript.model_validate_json(ctx.abs(rel).read_text(encoding="utf-8"))


def _fsha(p: Path) -> str:
    return jobs.sha(p.read_bytes().hex()) if p.exists() else ""


# The key covers EVERYTHING by default. Only what is named here cannot change a cut; a new field therefore re-cuts until someone excludes it.
KEY_EXCLUDED_SETTINGS = {
    "shorts", "episode", "llm",                           # already merged into `effective()`
    "persona_path", "persona_sha256", "assets_map_path", "assets_map_sha256",      # the content is hashed instead (the sha fields are written after the key is made)
    "outputs", "asr_chunk_sec", "preflight_settle_sec",   # export / transcribe / preflight only
}
KEY_EXCLUDED_PERSONA: dict = {"schema_version": True, "asr": True, "subtitles": True, "transcript_txt": True,      # transcribe / export own these
                              "shorts": {"aspect", "crop_9x16", "export_nle_per_short"}}


def _is_long(ctx: jobs.JobContext, persona) -> bool | None:
    """Which auto pipeline this transcript takes (None = no readable transcript yet)."""
    from ..intelligence import auto_edit

    try:
        words = load_transcript(ctx).words
    except (EngineError, OSError, ValueError, AttributeError, KeyError):
        return None
    return auto_edit.uses_topic_pipeline(words[-1].end, persona) if words else None


def cache_key(ctx: jobs.JobContext) -> str:
    st, s = ctx.state, ctx.state.settings
    rep = st.inputs.report
    persona = profiles.find(ctx.project_dir, profiles.PERSONA_FILE, s.persona_path)
    assets = profiles.find(ctx.project_dir, profiles.ASSETS_FILE, s.assets_map_path)
    if st.mode == "auto":
        from ..intelligence import auto_edit, channel_style

        ep = auto_edit.effective(profiles.load_persona(ctx.project_dir, s.persona_path).persona, s)
        ids = profiles.selected_ids(ctx.project_dir)
        return jobs.sha("decide", VERSION, st.mode, ctx.state.stages["transcribe"].cache_key,
                        ep.model_dump(mode="json", exclude=KEY_EXCLUDED_PERSONA), s.model_dump(mode="json", exclude=KEY_EXCLUDED_SETTINGS),
                        profiles.library_stamp(ids), channel_style.cut_stamp(_is_long(ctx, ep), ids))
    return jobs.sha("decide", VERSION, st.mode, ctx.state.stages["transcribe"].cache_key,
                    _fsha(ctx.abs(rep.path)) if rep else None, _fsha(persona), _fsha(assets))


def _word_at_or_before(starts: list[float], t: float) -> int:
    return max(0, bisect.bisect_right(starts, t) - 1)


def build_decisions(res: ExecResult, words: list[Word], amap, mode_label: str = "rough_cut") -> tuple[Decisions, list[str]]:
    """Pure: ExecResult + words + AssetsMap -> Decisions. Returns (decisions, warnings)."""
    warnings: list[str] = []
    n = len(words)
    starts = [w.start for w in words]
    drift = res.drift.get("drift_sec", 0.0)
    keeps = [Keep(id=f"K{i + 1:02d}", w_start=k.w_start, w_end=k.w_end, confidence=k.confidence,
                  provenance=[Provenance(lines=list(k.provenance))], tags=list(k.tags))
             for i, k in enumerate(sorted(res.keeps, key=lambda k: k.w_start))]
    markers = [MarkerDecision(category=m.category, at_word=m.at_word, note=m.note, line=m.line_no)  # type: ignore[arg-type]
               for m in res.markers]
    inserts: list[InsertDecision] = []
    for ins in res.inserts:
        asset = amap.assets.get(ins.asset_key) if amap else None
        mode = asset.mode if asset else "insert_external"
        slot = ins.slot
        prev = [k for k in keeps if ins.at_word is None or k.w_end < ins.at_word] if ins.position != "at_start" else []
        after = prev[-1] if prev else None
        if mode == "source_segment" and slot is not None and after is not None:
            # the beat is footage from the episode itself: extend the keep through the slot's end, add a BEAT marker
            t_in, t_out = slot[0] + drift, slot[1] + drift
            new_end = _word_at_or_before(starts, t_out)
            nxt = next((k for k in keeps if k.w_start > after.w_end), None)
            if nxt is not None:
                new_end = min(new_end, nxt.w_start - 1)
            beat_word = min(n - 1, max(0, _word_at_or_before(starts, t_in) + (1 if starts[_word_at_or_before(starts, t_in)] < t_in else 0)))
            if new_end > after.w_end:
                after.w_end = new_end
            markers.append(MarkerDecision(category="BEAT", at_word=beat_word, note=ins.asset_key, line=ins.line_no))
            continue
        if mode == "source_segment" and slot is None:
            # nothing to extend and nothing external to insert: mark where the beat sits (end of the preceding keep)
            at = min(n - 1, (after.w_end + 1) if after is not None else 0)
            markers.append(MarkerDecision(category="BEAT", at_word=at, note=ins.asset_key, line=ins.line_no))
            continue
        inserts.append(InsertDecision(
            asset=ins.asset_key, mode=mode, position="at_start" if ins.position == "at_start" or after is None else "after_keep",
            after_keep=after.id if after is not None and ins.position != "at_start" else None,
            slot_report=[fraction_to_str(float_to_fraction(slot[0])), fraction_to_str(float_to_fraction(slot[1]))] if slot else None,
            line=ins.line_no))
        if amap is not None and ins.asset_key not in amap.assets:
            warnings.append("W_ASSET_MISSING")
    for m in markers:
        if m.at_word is None and keeps:
            m.at_word = keeps[0].w_start
    snaps = [SnapRecord(anchor=s.anchor.key, quote=s.anchor.quote, word=s.word_idx, time=s.time, score=round(s.score, 1),
                        margin=round(s.margin, 1), dt=None if s.delta_t is None else round(s.delta_t, 2),
                        confidence=s.confidence,
                        alternatives=[{"w_start": c.w_start, "w_end": c.w_end, "time": c.time, "score": round(c.score, 1)}
                                      for c in s.alternatives],
                        notes=list(getattr(s, "notes", []) or []))
             for s in res.snaps]
    if any(s.confidence != "green" for s in snaps):
        warnings.append("W_ANCHORS_NEED_REVIEW")
    dec = Decisions(mode=mode_label, semantics=res.semantics, keeps=keeps, inserts=inserts, markers=markers,  # type: ignore[arg-type]
                    sponsor_blocks=[SponsorBlock(w_start=a, w_end=b, lines=list(ln)) for a, b, ln in res.sponsor_blocks],
                    snaps=snaps, drift=Drift(drift_sec=round(res.drift.get("drift_sec", 0.0), 3),
                                              samples=int(res.drift.get("samples", 0))),
                    audio_patches=[{"w_start": a, "w_end": b, "line": ln} for a, b, ln in res.audio_patches],
                    unresolved_lines=list(res.unresolved))
    return dec, warnings


def _retire_old_edits(ctx: jobs.JobContext) -> None:
    """Call right after a new decisions.json is on disk. A forced re-run usually keeps the same `decide_key`, so the key alone cannot tell that the
    saved edits belong to the previous cut. An unforced run (e.g. a retry) retires them too when the key still matches."""
    from . import review_data

    forced = ctx.force or ctx.force_from <= jobs.STAGES.index("decide")
    if forced or not review_data.has_stale_overrides(ctx.studio, ctx.state.stages["decide"].cache_key):
        review_data.archive_overrides(ctx.studio)


def run_decide(ctx: jobs.JobContext) -> dict[str, str]:
    if ctx.state.mode == "auto":
        return run_auto(ctx)
    rep = ctx.state.inputs.report
    if rep is None:
        raise EngineError("E_REPORT_MISSING")
    tr = load_transcript(ctx)
    words = [Word(i, w.text, w.start, w.end) for i, w in enumerate(tr.words)]
    persona = profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path)
    assets = profiles.load_assets(ctx.project_dir, ctx.state.settings.assets_map_path)
    ctx.state.settings = ctx.state.settings.model_copy(update={
        "persona_sha256": persona.sha256, "assets_map_sha256": assets.sha256})
    try:
        text = load_report(ctx.abs(rep.path))
    except Exception as e:  # noqa: BLE001 - unreadable docx/encoding
        raise EngineError("E_REPORT_PARSE", details={"error": str(e)[:200]}) from e
    cmds = structure(text, assets.assets.aliases(),
                     sponsor_terms=tuple(t for s in persona.persona.sponsors for t in s.terms))
    if not cmds:
        raise EngineError("E_REPORT_EMPTY")
    ctx.progress("decide", 30)
    res = execute(cmds, words)
    dec, warns = build_decisions(res, words, assets.assets)
    ctx.emit("log", level="info", code="I_REPORT_DRIFT", args={"drift_sec": round(dec.drift.drift_sec, 2)})
    if not dec.keeps:
        raise EngineError("E_TIMELINE_EMPTY", details={"unresolved": dec.unresolved_lines})
    for w in dict.fromkeys(warns):
        ctx.state.stages["decide"].warnings.append(w)
        counts = {c: sum(1 for s in dec.snaps if s.confidence == c) for c in ("green", "yellow", "red")}
        ctx.warn(w, **counts) if w == "W_ANCHORS_NEED_REVIEW" else ctx.warn(w)
    out = ctx.studio / "decisions.json"
    write_json_atomic(out, json.loads(dec.model_dump_json()))
    _retire_old_edits(ctx)
    return {"decisions": ctx.rel(out)}


def run_auto(ctx: jobs.JobContext) -> dict[str, str]:
    """AI Auto-Edit + Shorts Hunter. Local-only projects get deterministic cleanup alone (no client is even built)."""
    from ..intelligence import auto_edit
    from . import cues

    tr = load_transcript(ctx)
    loaded = profiles.load_persona(ctx.project_dir, ctx.state.settings.persona_path)
    ctx.state.settings = ctx.state.settings.model_copy(update={"persona_sha256": loaded.sha256})
    persona = auto_edit.effective(loaded.persona, ctx.state.settings)
    ctx.progress("decide", 20)
    client = auto_edit.client_for(ctx, persona)
    ctx.active_model = getattr(client, "model", None) or None
    if client is not None:
        client.on_switch = lambda m: setattr(ctx, "active_model", m)     # a fallback model shows up at once
        if hasattr(client, "on_wait"):
            client.on_wait = lambda msg: ctx.thought("decide", msg, every=0)
    rel = ctx.state.stages["ingest"].artifacts.get("audio_48k")
    energy = auto_edit.wav_energy(ctx.abs(rel)) if rel and ctx.abs(rel).is_file() else None      # laughter guard: a loud "dead air" is a reaction
    dec, warns = auto_edit.run(tr, persona, client, progress=lambda f: ctx.progress("decide", 20 + 65 * f), check=ctx.check_cancel,
                           thought=lambda t: ctx.thought("decide", t, every=0), energy=energy,
                           selected=profiles.selected_ids(ctx.project_dir),
                           cues=cues.ensure(ctx) if client is not None and tr.words and auto_edit.uses_topic_pipeline(tr.words[-1].end, persona) else None)
    if not dec.keeps:
        raise EngineError("E_TIMELINE_EMPTY")
    ctx.progress("decide", 90)
    for w in dict.fromkeys(warns):
        ctx.state.stages["decide"].warnings.append(w)
        ctx.warn(w)
    if client is not None and persona.llm.provider == "gemini":
        ctx.warn("W_LLM_FREE_TIER")
    if client is not None:
        from ..core.log import log
        from ..intelligence import channel_style
        from . import titles

        try:
            ctx.progress("decide", 93)
            channel_style.apply_ideas(dec, titles.generate_with_retry(ctx, client, persona, tr, dec))
        except EngineError as e:                              # titles are a bonus: the cut itself never fails because of them
            code = "W_IDEAS_QUOTA" if e.code in ("E_API_RATE_LIMIT", "E_API_DAILY_QUOTA") else "W_IDEAS_SKIPPED"
            log("decide", f"title ideas skipped: {e.code}", level="WARN", exc=e)
            ctx.state.stages["decide"].warnings.append(code)
            ctx.warn(code)
    out = ctx.studio / "decisions.json"
    dec = Decisions.model_validate_json(dec.model_dump_json())        # `model_copy` skips validation: never store a file the next stage cannot read
    write_json_atomic(out, json.loads(dec.model_dump_json()))
    _retire_old_edits(ctx)
    shorts_stills(ctx, tr, dec.shorts, prune=True)
    return {"decisions": ctx.rel(out)}


def shorts_stills(ctx: jobs.JobContext, tr: Transcript, shorts: list[dict], *, prune: bool) -> None:
    """Playlist stills for the Review screen: 1.5 s into each Short of the source video. Never fails the stage."""
    from ..export import thumbs

    n = len(tr.words)
    if not ctx.state.inputs.video or not n:
        return
    firsts = [(str(s.get("id", "")), *short_spans(s)[0]) for s in shorts if "w_start" in s and "w_end" in s]      # a multi-cut Short: its opening piece
    items = [(sid, tr.words[min(max(a, 0), n - 1)].start, tr.words[min(max(b, 0), n - 1)].end) for sid, a, b in firsts]
    thumbs.short_thumbs(ctx.studio, ctx.abs(ctx.state.inputs.video[0].path), items, ctx.cancel, prune=prune)


IMPL = jobs.StageImpl(VERSION, cache_key, run_decide)


# ------------------------------------------------------------------------------------------ review
def review_cache_key(ctx: jobs.JobContext) -> str:
    from . import review_data

    return jobs.sha("review", VERSION, ctx.state.stages["decide"].cache_key, review_data.read_overrides(ctx.studio, ctx.state.stages["decide"].cache_key))


def run_review(ctx: jobs.JobContext) -> dict[str, str]:
    """CLI/rough-cut: no human in the loop, so review auto-approves with an empty overrides file (the UI replaces
    this with the awaiting_review pause in M7). Overrides schema: `{"overrides": {}}` — nothing is applied."""
    from . import review_data

    out = ctx.studio / "review.json"
    dk = ctx.state.stages["decide"].cache_key
    ov = review_data.read_overrides(ctx.studio, dk)
    if review_data.has_stale_overrides(ctx.studio, dk):
        ctx.warn("W_REVIEW_OVERRIDES_STALE")
    human = any(ov.values())
    write_json_atomic(out, {"schema_version": 1, "auto_approved": not human, "overrides": ov}, keep_bak=False)
    if not human:
        ctx.state.stages["review"].warnings.append("W_REVIEW_AUTO_APPROVED")
        ctx.warn("W_REVIEW_AUTO_APPROVED")
    return {"review": ctx.rel(out)}


REVIEW_IMPL = jobs.StageImpl(VERSION, review_cache_key, run_review)
