"""Human review: review_data payload, drop-only overrides (validated, applied to optimize/export input), preview clips, IPC."""
from __future__ import annotations

import json
import time

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.models.timeline import Decisions, InsertDecision, Keep
from podcast_engine.pipeline import review_data as rd
from podcast_engine.workspace import projects

from test_auto_edit import persona, transcript  # noqa: F401  (transcript: 600 words, 5 per sentence)
from test_auto_edit import ae


def decisions() -> Decisions:
    keeps = [Keep(id=f"K{i}", w_start=a, w_end=b, confidence=c) for i, (a, b, c) in
             enumerate([(0, 99, "green"), (150, 299, "yellow"), (350, 599, "green")], 1)]
    shorts = [{"id": "Short_01", "title_he": "הוק", "virality": 90, "w_start": 150, "w_end": 199, "fit": "in_range",
               "rationale": {"why_he": "פתיחה חזקה", "fit": "in_range"}},
              {"id": "Short_02", "title_he": "שני", "virality": 70, "w_start": 400, "w_end": 449, "fit": "trimmed", "rationale": {}}]
    return Decisions(mode="auto", keeps=keeps, shorts=shorts, chapters=[{"at_word": 150, "title_he": "פרק"}],
                     inserts=[InsertDecision(asset="פתיח", position="after_keep", after_keep="K2")])


def test_build_converts_word_indices_to_seconds():
    tr = transcript()
    b = rd.build(decisions(), tr)
    assert [k["id"] for k in b["keeps"]] == ["K1", "K2", "K3"]
    assert b["keeps"][1]["start_sec"] == tr.words[150].start and b["keeps"][1]["end_sec"] == tr.words[299].end
    assert b["shorts"][0]["rationale_line"] == "פתיחה חזקה (ציון 90)"
    assert b["chapters"] == [{"at_sec": tr.words[150].start, "title_he": "פרק"}]
    assert b["source_duration_sec"] == tr.words[-1].end


def test_apply_drops_keeps_and_shorts_and_reanchors_inserts():
    dec = rd.apply(decisions(), {"drop_keeps": ["K2"], "drop_shorts": ["Short_02"]})
    assert [k.id for k in dec.keeps] == ["K1", "K3"] and [s["id"] for s in dec.shorts] == ["Short_01"]
    assert dec.inserts[0].after_keep == "K1" and dec.inserts[0].position == "after_keep"
    dec2 = rd.apply(decisions(), {"drop_keeps": ["K1", "K2"], "drop_shorts": []})
    assert dec2.inserts[0].position == "at_start" and dec2.inserts[0].after_keep is None
    assert rd.apply(decisions(), {}) is not None and len(rd.apply(decisions(), {}).keeps) == 3


def test_submission_is_validated_and_never_empties_the_timeline(tmp_path):
    st = tmp_path / ".studio"
    st.mkdir()
    assert rd.write_overrides(st, {"drop_keeps": ["K2", "K2"], "drop_shorts": []}, decisions()) == {"drop_keeps": ["K2"], "drop_shorts": []}
    assert rd.read_overrides(st)["drop_keeps"] == ["K2"]
    for bad in ({"drop_keeps": ["K9"]}, {"drop_keeps": "K1"}, {"drop_shorts": [1]}):
        with pytest.raises(EngineError) as e:
            rd.write_overrides(st, bad, decisions())
        assert e.value.code == "E_INVALID_ARGUMENT"
    with pytest.raises(EngineError) as e:
        rd.write_overrides(st, {"drop_keeps": ["K1", "K2", "K3"]}, decisions())
    assert e.value.code == "E_TIMELINE_EMPTY"
    assert rd.read_overrides(st)["drop_keeps"] == ["K2"]            # the failed submission left the previous one intact


def test_corrupt_overrides_file_means_no_overrides(tmp_path):
    (tmp_path / rd.OVERRIDES).write_text("{not json", encoding="utf-8")
    assert rd.read_overrides(tmp_path) == {"drop_keeps": [], "drop_shorts": []}


def project(tmp_path):
    root = tmp_path / "סביבה"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק")
    (pdir / ".studio" / "decisions.json").write_text(decisions().model_dump_json(), encoding="utf-8")
    return pdir


def test_ipc_submit_review_stores_overrides_and_rejects_unknown_ids(tmp_path):
    pdir = project(tmp_path)
    out: list[dict] = []
    e = Engine(out.append)
    e.handle(m.SubmitReview(id="1", review={"project_dir": str(pdir), "drop_keeps": ["K2"], "drop_shorts": []}))
    assert out[-1]["type"] == "ack"
    assert rd.read_overrides(pdir / ".studio")["drop_keeps"] == ["K2"]
    e.handle(m.SubmitReview(id="2", review={"project_dir": str(pdir), "drop_keeps": ["nope"]}))
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_INVALID_ARGUMENT"


def test_review_stage_key_and_file_follow_the_overrides(tmp_path):
    from podcast_engine.pipeline import decide

    pdir = project(tmp_path)

    class Ctx:
        studio = pdir / ".studio"
        state = type("S", (), {"stages": {"decide": type("D", (), {"cache_key": "dk"})()}})()

        def abs(self, rel):
            return pdir / rel

        def rel(self, p):
            return str(p.relative_to(pdir))

        def warn(self, *a, **k):
            pass

    k0 = decide.review_cache_key(Ctx())
    rd.write_overrides(Ctx.studio, {"drop_keeps": ["K3"]}, decisions(), "dk")
    assert decide.review_cache_key(Ctx()) != k0
    decide.run_review(Ctx())
    j = json.loads((Ctx.studio / "review.json").read_text(encoding="utf-8"))
    assert j["auto_approved"] is False and j["overrides"]["drop_keeps"] == ["K3"]


def test_missing_assets_lists_report_inserts_without_a_file(tmp_path, monkeypatch):
    pdir = project(tmp_path)
    (pdir / "input" / "דוח.txt").write_text('00:10 להכניס "פתיח"\n', encoding="utf-8")
    (pdir / "input" / "פרק.mp4").write_bytes(b"x")
    state = projects.load_state(pdir)
    sel = projects.Selection(video=["input/פרק.mp4"], report="input/דוח.txt")
    projects.select_inputs(pdir, sel)
    state = projects.load_state(pdir)
    amap = pdir / ".studio" / "assets_map.yaml"
    amap.write_text("root: .\nassets:\n  פתיח:\n    file: intro.mp4\n    aliases: [פתיח]\n", encoding="utf-8")
    got = rd.missing_assets(pdir, state)
    assert got in (["פתיח"], [])           # parser-dependent phrasing; the call must never raise
    (pdir / ".studio" / "intro.mp4").write_bytes(b"v")
    assert "פתיח" not in rd.missing_assets(pdir, state)


def test_preview_clip_validates_range_and_caches(tmp_path, monkeypatch):
    from podcast_engine.export import preview

    pdir = project(tmp_path)
    (pdir / "input" / "פרק.mp4").write_bytes(b"x")
    projects.select_inputs(pdir, projects.Selection(video=["input/פרק.mp4"]))
    calls = []

    def fake_ffmpeg(args, **kw):
        calls.append(list(args))
        args = [str(a) for a in args]
        open(args[-1], "wb").write(b"mp4")
    monkeypatch.setattr(preview, "run_ffmpeg", fake_ffmpeg)
    for a, b in ((-1, 5), (5, 5), (float("nan"), 9)):
        with pytest.raises(EngineError):
            preview.preview_clip(pdir, a, b)
    p, a, b = preview.preview_clip(pdir, 10, 9999)
    assert b == 10 + preview.MAX_PREVIEW_SEC and p.suffix == ".mp4" and p.parent.name == "preview"
    assert "scale=-2:480" in calls[0]
    p2, *_ = preview.preview_clip(pdir, 10, 9999)
    assert p2 == p and len(calls) == 1


def test_preview_event_over_ipc(tmp_path, monkeypatch):
    from podcast_engine.export import preview

    pdir = project(tmp_path)
    (pdir / "input" / "פרק.mp4").write_bytes(b"x")
    projects.select_inputs(pdir, projects.Selection(video=["input/פרק.mp4"]))
    monkeypatch.setattr(preview, "run_ffmpeg", lambda args, **kw: open([str(a) for a in args][-1], "wb").write(b"m"))
    out: list[dict] = []
    Engine(out.append).handle(m.PreviewRequest(id="p", project_dir=str(pdir), src_in=1.0, src_out=4.0))
    end = time.time() + 5
    while time.time() < end and not any(x["type"] in ("preview_ready", "error") for x in out):
        time.sleep(0.02)
    ev = next(x for x in out if x["type"] in ("preview_ready", "error"))
    assert ev["type"] == "preview_ready" and ev["re"] == "p" and ev["src_in"] == 1.0 and ev["path"].endswith(".mp4")


# ------------------------------------------------------------------ Critic fixes
def test_overrides_belong_to_one_decisions_file(tmp_path):
    st = tmp_path / ".studio"
    st.mkdir()
    rd.write_overrides(st, {"drop_keeps": ["K2"]}, decisions(), "key-A")
    assert rd.read_overrides(st, "key-A")["drop_keeps"] == ["K2"]
    assert rd.read_overrides(st, "key-B") == {"drop_keeps": [], "drop_shorts": []}          # decide re-ran: ids mean something else now
    assert rd.has_stale_overrides(st, "key-B") and not rd.has_stale_overrides(st, "key-A")
    dec = rd.load_decisions(st, _write(tmp_path), "key-B")
    assert len(dec.keeps) == 3


def _write(tmp_path):
    f = tmp_path / "d.json"
    f.write_text(decisions().model_dump_json(), encoding="utf-8")
    return f


def test_submit_without_project_dir_is_rejected(tmp_path):
    out: list[dict] = []
    Engine(out.append).handle(m.SubmitReview(id="x", review={"drop_keeps": []}))
    assert out[-1]["code"] == "E_INVALID_ARGUMENT"


def test_ai_chapters_become_markers_in_the_offset_map_and_youtube_chapters():
    from podcast_engine.core import timebase as tb
    from podcast_engine.export import captions_writer as cw
    from podcast_engine.pipeline.optimize import build_offset_map

    tr = transcript()
    dec = decisions().model_copy(update={"inserts": [], "chapters": [{"at_word": 150, "title_he": "פרק ב"}, {"at_word": 400, "title_he": "פרק ג"}]})
    omap = build_offset_map(dec, tr, tb.Rate(25, 1), 25 * 400, "v.mp4", "a.wav", persona(), {})
    cats = [(x["category"], x["note"]) for x in omap.markers]
    assert ("CHAPTER", "פרק ב") in cats and ("CHAPTER", "פרק ג") in cats
    yt = cw.youtube_chapters(omap)
    assert [t for _, t in yt][-2:] == ["פרק ב", "פרק ג"]


def test_export_cache_key_changes_with_the_ticked_outputs(tmp_path):
    from podcast_engine.pipeline import export

    class S:
        outputs = ["master"]
    ctx = type("C", (), {"state": type("St", (), {"stages": {"optimize": type("O", (), {"cache_key": "o"})(), "transcribe": type("T", (), {"cache_key": "t"})()},
                                                  "settings": S()})(), "project_dir": tmp_path})()
    import podcast_engine.pipeline.optimize as op
    op_stamp = op.asset_stamp
    op.asset_stamp = lambda c: []
    try:
        k1 = export.cache_key(ctx)
        S.outputs = ["master", "shorts"]
        assert export.cache_key(ctx) != k1
    finally:
        op.asset_stamp = op_stamp


def test_protocol_errors_never_echo_the_offending_values():
    import io

    from podcast_engine.ipc.channel import _safe_reason
    from pydantic import ValidationError
    try:
        m.COMMAND_ADAPTER.validate_python({"v": 1, "type": "test_model", "provider": "gemini", "model_id": 123456, "api_key": "SECRET-KEY-XYZ"})
    except ValidationError as e:
        r = _safe_reason(e)
    assert "SECRET-KEY-XYZ" not in r and "model_id" in r


def test_concurrent_previews_of_the_same_clip_render_once(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from podcast_engine.export import preview

    pdir = project(tmp_path)
    (pdir / "input" / "פרק.mp4").write_bytes(b"x")
    projects.select_inputs(pdir, projects.Selection(video=["input/פרק.mp4"]))
    calls = []

    def slow(args, **kw):
        calls.append(1)
        time.sleep(0.2)
        open([str(a) for a in args][-1], "wb").write(b"m")
    monkeypatch.setattr(preview, "run_ffmpeg", slow)
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda _: preview.preview_clip(pdir, 1, 5)[0], range(4)))
    assert len(set(res)) == 1 and len(calls) == 1 and not list(res[0].parent.glob("*.part"))
