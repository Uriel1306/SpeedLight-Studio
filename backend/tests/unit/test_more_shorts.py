"""M17: extra Shorts on a finished episode: skip what exists (>= 50 % overlap), keep numbering, Sponsor Shield, no re-ingest / ASR / master."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from podcast_engine.core import paths
from podcast_engine.core.errors import EngineError
from podcast_engine.core.procs import CancelToken
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.models.timeline import Decisions, Keep, SponsorBlock
from podcast_engine.pipeline import jobs
from podcast_engine.pipeline import more_shorts as ms
from podcast_engine.workspace import projects
from tests.unit.test_auto_edit import FakeClient, N, persona, transcript


def old_short(n: int, a: int, b: int) -> dict:
    return {"id": f"Short_{n:02d}", "w_start": a, "w_end": b, "virality": 80, "title_he": f"ישן {n}", "fit": "in_range", "duration_sec": "45/1"}


def decisions(shorts: list[dict], shield: list[tuple[int, int]] = ()) -> Decisions:
    return Decisions(mode="auto", keeps=[Keep(id="K01", w_start=0, w_end=N - 1, confidence="green")], shorts=shorts,
                     sponsor_blocks=[SponsorBlock(w_start=a, w_end=b) for a, b in shield])


def pick(a_sent: int, b_sent: int, virality: int = 90, title: str = "חדש") -> ae.ShortOut:
    return ae.ShortOut(from_id=f"U{a_sent:04d}", to_id=f"U{b_sent:04d}", virality=virality, title_he=title, hook="הוק", why_he="למה")


def client_with(*shorts: ae.ShortOut) -> FakeClient:
    return FakeClient(window=lambda u: ae.WindowPlan(shorts=list(shorts)))


# sentences are 5 words / 2.5 s: a 30-60 s Short is 12-24 sentences = 60-120 words
def test_the_hunt_skips_moments_that_already_became_shorts_and_continues_the_numbering():
    old = decisions([old_short(1, 0, 74), old_short(2, 300, 374)])
    cl = client_with(pick(1, 15, 95, "חופף לראשון"), pick(70, 85, 90, "חדש אמיתי"))       # U0001..U0015 = words 0..74: the same moment
    new, rej, warns = ms.hunt(transcript(), persona(), old, cl, count=3, min_sec=None, max_sec=None, guidance="", next_number=3)
    assert [s["id"] for s in new] == ["Short_03"] and new[0]["title_he"] == "חדש אמיתי"
    assert new[0]["pending"] and new[0]["added"] and new[0]["w_start"] >= 345
    assert not any(ms.overlap_fraction(s["w_start"], s["w_end"], [(0, 74), (300, 374)]) >= 0.5 for s in new)
    assert "W_SHORTS_UNDER_MIN" in warns                                            # asked for 3, the episode only had one fresh moment


def test_exclusion_and_guidance_reach_the_system_prompt():
    seen: list[str] = []

    class C(FakeClient):
        def generate(self, system, user, schema, *, cache=True):
            seen.append(system)
            return super().generate(system, user, schema, cache=cache)
    ms.hunt(transcript(), persona(), decisions([old_short(1, 0, 74)]), C(), count=2, min_sec=None, max_sec=None, guidance="רק רגעים מצחיקים", next_number=2)
    assert "00:00–00:37" in seen[0] and "רק רגעים מצחיקים" in seen[0]


def test_the_original_sponsor_shield_is_respected():
    old = decisions([old_short(1, 0, 74)], shield=[(400, 420)])
    new, rej, _ = ms.hunt(transcript(), persona(), old, client_with(pick(78, 95)), count=3, min_sec=None, max_sec=None, guidance="", next_number=2)
    assert new == [] and any(r["reason"] == "sponsor_shield" for r in rej)


def test_duration_and_count_overrides_are_applied_and_validated():
    new, _, _ = ms.hunt(transcript(), persona(), decisions([]), client_with(pick(1, 15, 90), pick(40, 60, 85), pick(100, 110, 80)),
                        count=1, min_sec=20, max_sec=40, guidance="", next_number=1)
    assert len(new) == 1 and new[0]["id"] == "Short_01"
    assert float(eval(new[0]["duration_sec"])) <= 40
    with pytest.raises(EngineError):
        ms.hunt(transcript(), persona(), decisions([]), client_with(), count=1, min_sec=50, max_sec=40, guidance="", next_number=1)


def test_numbering_continues_from_the_highest_short_in_decisions_or_on_disk(tmp_path):
    sdir = tmp_path / "Shorts"
    sdir.mkdir()
    (sdir / "Short_07.mp4").write_bytes(b"x")
    assert ms.highest_short_number(decisions([old_short(2, 0, 9)]), sdir) == 7
    assert ms.highest_short_number(decisions([]), tmp_path / "none") == 0


# ------------------------------------------------------------------------------------- the job steps over a finished project
@pytest.fixture()
def done_project(tmp_path):
    paths.app_dirs().ensure()
    root = tmp_path / "ws"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק גמור")
    st = projects.load_state(pdir)
    studio = projects.studio(pdir)
    (studio / "transcript.json").write_text(transcript().model_dump_json(), encoding="utf-8")
    dec = decisions([old_short(1, 0, 74)])
    (studio / "decisions.json").write_text(dec.model_dump_json(), encoding="utf-8")
    st.mode = "auto"
    for name, arts in (("transcribe", {"transcript": ".studio/transcript.json"}), ("decide", {"decisions": ".studio/decisions.json"}),
                       ("export", {})):
        st.stages[name].status = "done"
        st.stages[name].artifacts = arts
    projects.save_state(pdir, st)
    (pdir / "output" / "Shorts").mkdir(parents=True)
    (pdir / "output" / "Shorts" / "Short_01.mp4").write_bytes(b"old")
    (pdir / "output" / "Full_Podcast_Clean.mp4").write_bytes(b"master")
    return pdir


def ctx_for(pdir, client):
    return jobs.open_context(pdir, job_id="j", emit=lambda *a, **k: None, cancel=CancelToken(), llm_factory=lambda p, mdl: client)


def test_run_hunt_appends_pending_shorts_without_touching_outputs(done_project):
    master = (done_project / "output" / "Full_Podcast_Clean.mp4").read_bytes()
    new = ms.run_hunt(ctx_for(done_project, client_with(pick(70, 85))), count=2, min_sec=None, max_sec=None, guidance="")
    assert [s["id"] for s in new] == ["Short_02"]
    saved = Decisions.model_validate_json((projects.studio(done_project) / "decisions.json").read_text(encoding="utf-8"))
    assert [s["id"] for s in saved.shorts] == ["Short_01"]                                          # a normal export / Review never sees the found batch
    assert [s["id"] for s in ms.pending_of(done_project)] == ["Short_02"]
    assert (done_project / "output" / "Full_Podcast_Clean.mp4").read_bytes() == master            # the master is never re-rendered
    assert [p.name for p in (done_project / "output" / "Shorts").iterdir()] == ["Short_01.mp4"]    # nothing rendered yet
    again = ms.run_hunt(ctx_for(done_project, client_with(pick(95, 110))), count=2, min_sec=None, max_sec=None, guidance="")
    assert [s["id"] for s in again] == ["Short_02"] and len(ms.pending_of(done_project)) == 1     # an unrendered batch is replaced, not stacked


def test_a_local_only_or_unfinished_project_is_refused(done_project):
    projects.update_meta(done_project, None, False)
    with pytest.raises(EngineError) as e:
        ms.run_hunt(ctx_for(done_project, client_with(pick(70, 85))), count=2, min_sec=None, max_sec=None, guidance="")
    assert e.value.code == "E_LOCAL_ONLY"
    projects.update_meta(done_project, None, True)
    st = projects.load_state(done_project)
    st.stages["export"].status = "pending"
    projects.save_state(done_project, st)
    with pytest.raises(EngineError) as e2:
        ms.run_hunt(ctx_for(done_project, client_with()), count=2, min_sec=None, max_sec=None, guidance="")
    assert e2.value.code == "E_NOT_READY_FOR_MORE_SHORTS"


def test_run_render_renders_only_the_chosen_ones_and_appends_the_rationale(done_project, monkeypatch):
    from podcast_engine.export import shorts_render
    from podcast_engine.models.timeline import OffsetMap, Rate
    from podcast_engine.pipeline import optimize

    studio = projects.studio(done_project)
    omap = OffsetMap(fps=Rate(num=30, den=1), sources=[], segments=[], master_frames=0)
    (studio / "offset_map.json").write_text(omap.model_dump_json(), encoding="utf-8")
    (done_project / "output" / "Shorts_Rationale.md").write_text("# נימוקי בחירת הקליפים\n\n## Short_01 — ישן 1\n", encoding="utf-8")
    st = projects.load_state(done_project)
    st.stages["optimize"].artifacts = {"offset_map": ".studio/offset_map.json"}
    st.stages["ingest"].artifacts = {"audio_48k": ".studio/a.wav", "media_info": ".studio/mi.json"}
    projects.save_state(done_project, st)
    rendered: list[str] = []

    def fake(shorts, tr, persona_, rate, total, video_rel, audio_rel, project_dir, audio_wav, out_dir, *a, **kw):
        for s in shorts:
            rendered.append(s["id"])
            (out_dir / f"{s['id']}.mp4").write_bytes(b"new")
        return {}
    monkeypatch.setattr(shorts_render, "render_shorts", fake)
    monkeypatch.setattr(optimize, "load_media_info", lambda ctx: object())
    monkeypatch.setattr(optimize, "master_video", lambda ctx, info: "input/v.mp4")
    monkeypatch.setattr(optimize, "video_frames", lambda info, rate: 1000)
    ms.run_hunt(ctx_for(done_project, client_with(pick(70, 85, 90, "א"), pick(95, 110, 80, "ב"))), count=2, min_sec=None, max_sec=None, guidance="")
    first = [s["id"] for s in ms.pending_of(done_project)]
    assert first == ["Short_02", "Short_03"]
    assert ms.run_render(ctx_for(done_project, client_with()), ["Short_02"]) == ["Short_02"]
    assert rendered == ["Short_02"] and (done_project / "output" / "Shorts" / "Short_01.mp4").read_bytes() == b"old"
    assert ms.pending_of(done_project) == []                                                       # Short_03 was not chosen: discarded
    saved = Decisions.model_validate_json((studio / "decisions.json").read_text(encoding="utf-8"))
    assert [s["id"] for s in saved.shorts] == ["Short_01", "Short_02"] and "pending" not in saved.shorts[1]
    md = (done_project / "output" / "Shorts_Rationale.md").read_text(encoding="utf-8")
    assert "## Short_01" in md and "סבב שורטס נוספים" in md and "## Short_02" in md and "Short_03" not in md


def test_the_command_is_validated_and_exclusive(done_project):
    paths.app_dirs().ensure()
    out: list[dict] = []
    e = Engine(out.append)
    with pytest.raises(EngineError):
        e.on_generate_more_shorts(m.GenerateMoreShorts(project_dir=str(done_project), min_sec=50, max_sec=40))
    e.on_generate_more_shorts(m.GenerateMoreShorts(id="g1", project_dir=str(done_project), count=2))     # no key: the worker reports its own error
    for _ in range(100):
        if any(x["type"] == "error" for x in out):
            break
        time.sleep(0.05)
    assert any(x["type"] == "ack" for x in out)
    err = [x for x in out if x["type"] == "error"][0]
    assert err["re"] == "g1" and err["code"] in ("E_API_KEY_MISSING", "E_LOCAL_ONLY", "E_NOT_READY_FOR_MORE_SHORTS")
    e._job = ("j", CancelToken(), threading.Thread(target=time.sleep, args=(1,)))
    e._job[2].start()
    with pytest.raises(EngineError) as b:
        e.on_render_more_shorts(m.RenderMoreShorts(project_dir=str(done_project)))
    assert b.value.code == "E_BUSY"
