"""The explicit "re-run AI decisions" button: fresh model answers end to end, and the old manual edits leave with the old cut."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from podcast_engine.core import hardware
from podcast_engine.core.errors import EngineError
from podcast_engine.core.procs import CancelToken, Cancelled
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.intelligence import llm_client as lc
from podcast_engine.models import ipc as m
from podcast_engine.models.persona import patch_persona_text
from podcast_engine.models.state import EpisodeTarget, LlmRef, RunSettings, ShortsRange
from podcast_engine.pipeline import decide, ingest, jobs
from podcast_engine.pipeline import review_data as rd
from podcast_engine.workspace import projects
from tests.unit.test_auto_edit import transcript

EDITS = {"schema_version": 2, "drop_keeps": ["K03"], "drop_shorts": [], "edges": {}, "short_titles": {"Short_01": "כותרת ישנה"}, "order_ids": ["K02", "K01"],
         "restore_gaps": [], "short_edges": {}}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """`run(**kw)` = one real `execute_job` up to decide on a transcribed Hebrew project; only the provider call is faked (`run.asked` counts it)."""
    pdir, _ = projects.create_project(tmp_path, "פרק בדיקה")
    (pdir / "input" / "פרק.mp4").write_bytes(b"video")
    (projects.studio(pdir) / "transcript.json").write_text(transcript().model_dump_json(), encoding="utf-8")
    st = projects.load_state(pdir)
    for name, arts in (("ingest", {}), ("transcribe", {"transcript": ".studio/transcript.json"})):
        st.stages[name].status, st.stages[name].cache_key, st.stages[name].artifacts = "done", name, arts
    projects.save_state(pdir, st)
    cached = {n: jobs.StageImpl("1", lambda ctx, n=n: n, lambda ctx: pytest.fail("must stay cached")) for n in ("ingest", "transcribe")}
    monkeypatch.setattr(jobs, "registry", lambda: {**cached, "decide": decide.IMPL})
    monkeypatch.setattr(hardware, "preflight", lambda **k: SimpleNamespace(plan=hardware.current_plan(), scratch_dir=None, warnings=[]))

    def call(self, system, user, schema):
        if schema is not ae.WindowPlan:
            raise EngineError("E_API_DAILY_QUOTA")                       # the optional passes (joins, titles) are skipped
        go.asked += 1
        if go.fail:
            raise go.fail
        return ae.WindowPlan(summary=f"תשובה {go.asked}").model_dump_json()
    monkeypatch.setattr(lc.AnthropicClient, "_call", call)

    def go(keys=None, **kw) -> str:
        return jobs.execute_job(pdir, job_id="t", emit=lambda *a, **k: None, cancel=CancelToken(), mode="auto", until="decide", keys={"anthropic": "KEY-123456"} if keys is None else keys,
                                settings=RunSettings(auto_free=False, llm=LlmRef(provider="anthropic", model="m")), **kw)
    go.asked, go.fail, go.pdir, go.studio = 0, None, pdir, projects.studio(pdir)
    return go


def save_edits(run) -> bytes:
    """Edits saved for the CURRENT decisions (matching key: the case the key check cannot catch)."""
    key = projects.load_state(run.pdir).stages["decide"].cache_key
    p = rd.overrides_path(run.studio)
    p.write_text(json.dumps({**EDITS, "decide_key": key}, ensure_ascii=False), encoding="utf-8")
    assert rd.read_overrides(run.studio, key)["drop_keeps"] == ["K03"]
    return p.read_bytes()


def test_only_fresh_ai_asks_the_model_again_and_its_answers_are_saved(run):
    replies = lambda: "".join(p.read_text(encoding="utf-8") for p in (run.studio / "llm").glob("*.json"))  # noqa: E731
    assert run() == "done" and run.asked == 1
    assert run(from_stage="decide") == "done" and run.asked == 1          # a retry replays the saved reply
    assert run(from_stage="decide", fresh_ai=True) == "done" and run.asked == 2
    assert "תשובה 2" in replies() and "תשובה 1" not in replies()           # written back over the old one
    assert run(from_stage="decide") == "done" and run.asked == 2


def test_free_ai_clients_are_fresh_too(monkeypatch, tmp_path):
    monkeypatch.setattr(ae.projects, "load_meta", lambda _d: SimpleNamespace(allow_cloud=True))
    persona = SimpleNamespace(llm=SimpleNamespace(provider="gemini", gemini=SimpleNamespace(model="gemini-3-flash"), anthropic=SimpleNamespace(model="")))
    for fresh in (False, True):
        ctx = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(allow_cloud=True, auto_free=True, llm=None)), project_dir="p", keys={"gemini_free": "KEY-FREE"},
                              llm_factory=None, studio=tmp_path, cancel=SimpleNamespace(sleep=lambda s: None), fresh_ai=fresh)
        assert ae.client_for(ctx, persona)._client("gemini-3-flash").fresh is fresh


def test_start_job_carries_fresh_ai_to_the_job(run, monkeypatch):
    from podcast_engine.ipc.handlers import Engine

    seen: list = []
    monkeypatch.setattr(jobs, "execute_job", lambda pdir, **kw: seen.append(kw["fresh_ai"]))
    e = Engine(lambda _x: None)
    monkeypatch.setattr(e, "_project", lambda d: run.pdir)
    for cmd in (m.StartJob(project_dir="p", from_stage="decide"), m.StartJob(project_dir="p", from_stage="decide", fresh_ai=True)):
        e.on_start_job(cmd)
        e._job[2].join(10)
    assert seen == [False, True]


def test_a_successful_forced_decide_sets_the_old_edits_aside(run):
    assert run() == "done"
    old = save_edits(run)
    assert run(from_stage="decide", fresh_ai=True) == "done"
    key = projects.load_state(run.pdir).stages["decide"].cache_key
    assert not rd.overrides_path(run.studio).exists() and (run.studio / rd.OVERRIDES_ARCHIVE).read_bytes() == old
    assert not any(rd.read_overrides(run.studio, key).values())


@pytest.mark.parametrize("why", ["api_error", "cancel", "missing_key", "write_error"])
def test_a_failed_decide_leaves_the_edits_untouched(run, monkeypatch, why):
    assert run() == "done"
    old, before = save_edits(run), (run.studio / "decisions.json").read_bytes()
    if why == "write_error":
        def boom(*a, **k):
            raise OSError("disk")
        monkeypatch.setattr(decide, "write_json_atomic", boom)
    run.fail = {"api_error": EngineError("E_API_AUTH"), "cancel": Cancelled()}.get(why)
    assert run(from_stage="decide", fresh_ai=True, keys={} if why == "missing_key" else None) == ("cancelled" if why == "cancel" else "failed")
    assert rd.overrides_path(run.studio).read_bytes() == old and not (run.studio / rd.OVERRIDES_ARCHIVE).exists()
    assert (run.studio / "decisions.json").read_bytes() == before


@pytest.mark.parametrize("fail, status", [(Cancelled(), "cancelled"), (EngineError("E_API_AUTH"), "failed")])
def test_an_unfinished_rerun_refuses_a_submission_and_says_so_in_the_review(run, monkeypatch, fail, status):
    from podcast_engine.ipc.handlers import Engine

    out: list[dict] = []
    e = Engine(out.append)
    monkeypatch.setattr(e, "_project", lambda d: run.pdir)
    review = lambda: (e.handle(m.GetReview(id="g", project_dir="p")), out[-1])[1]  # noqa: E731
    submit = lambda: (e.handle(m.SubmitReview(id="s", review={"project_dir": "p", "drop_keeps": [], "drop_shorts": []})), out[-1])[1]  # noqa: E731
    assert run() == "done" and review()["cut_ready"] is True
    old = save_edits(run)
    run.fail = fail
    assert run(from_stage="decide", fresh_ai=True) == status
    assert review()["type"] == "review_data" and review()["cut_ready"] is False
    refused = submit()
    assert refused["type"] == "error" and refused["details"]["reason"] == "decide_not_done" and "להריץ מחדש" in refused["he_message"]
    assert rd.overrides_path(run.studio).read_bytes() == old
    run.fail = None
    assert run(from_stage="decide", fresh_ai=True) == "done" and submit()["type"] == "ack"


# ---------------------------------------------------------------- exporting a reviewed cut: it is THE cut the human approved, or nothing runs
EXAMPLE = (Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")
SETUP = {"auto_free": False, "llm": LlmRef(provider="anthropic", model="m"), "preflight_settle_sec": 0}


@pytest.fixture
def flow(run, monkeypatch):
    """The whole job on the `run` project: real ingest key, real decide, counted stand-ins for the heavy stages. `flow.ran` = stages that ran."""
    persona = run.studio / "editorial_persona.yaml"
    persona.write_text(EXAMPLE, encoding="utf-8")
    audio = run.studio / "audio.wav"

    def stage(name, artifact=None):
        def go(ctx):
            flow_.ran.append(name)
            if artifact is None:
                return {}
            artifact.write_bytes(artifact.read_bytes() if artifact.exists() else b"audio")
            return {artifact.stem: ctx.rel(artifact)}
        return go

    def real_decide(ctx):
        flow_.ran.append("decide")
        return decide.IMPL.run(ctx)
    monkeypatch.setattr(jobs, "registry", lambda: {
        "ingest": jobs.StageImpl("1", ingest.cache_key, stage("ingest", audio)),
        "transcribe": jobs.StageImpl("1", lambda ctx: flow_.transcribe_key, stage("transcribe", run.studio / "transcript.json")),
        "decide": jobs.StageImpl("1", decide.cache_key, real_decide),
        **{n: jobs.StageImpl("1", lambda ctx, n=n: f"{n}:{len(flow_.events)}", stage(n)) for n in ("review", "optimize", "export")}})

    def flow_(settings=None, **kw) -> str:
        flow_.ran, flow_.events = [], []
        return jobs.execute_job(run.pdir, job_id="t", emit=lambda t, **k: flow_.events.append({"type": t, **k}), cancel=CancelToken(),
                                keys={"anthropic": "KEY-123456"}, settings=RunSettings(**{**SETUP, **(settings or {})}), **{"mode": "auto", **kw})
    flow_.error = lambda: next(e for e in flow_.events if e["type"] == "error")
    flow_.files = lambda: {n: (run.studio / n).read_bytes() for n in ("decisions.json", "transcript.json", rd.overrides_path(run.studio).name)}
    flow_.stage = lambda n: projects.load_state(run.pdir).stages[n]
    flow_.transcribe_key, flow_.persona, flow_.audio, flow_.run, flow_.ran, flow_.events = "T", persona, audio, run, [], []
    assert flow_(until="decide") == "done" and flow_.ran == ["ingest", "transcribe", "decide"]
    save_edits(run)
    return flow_


def change_persona(flow) -> None:
    flow.persona.write_text(patch_persona_text(flow.persona.read_text(encoding="utf-8"), {"editor_profile.humor_tolerance": "high"}), encoding="utf-8")


def test_new_setup_choices_never_touch_a_reviewed_cut(flow):
    before, saved = flow.files(), projects.load_state(flow.run.pdir).settings
    changed = {"shorts": ShortsRange(min_count=1, max_count=2, min_duration_sec=10, max_duration_sec=30), "episode": EpisodeTarget(min_min=5, max_min=9),
               "llm": LlmRef(provider="gemini"), "auto_free": True, "outputs": ["master"]}
    assert flow(changed, mode="rough_cut", from_stage="review") == "done"
    assert flow.ran == ["review", "optimize", "export"] and flow.files() == before and flow.run.asked == 1
    st = projects.load_state(flow.run.pdir)
    assert st.mode == "auto" and st.settings.outputs == ["master"]                       # only what to render is taken from the request
    assert st.settings.model_copy(update={"outputs": saved.outputs}) == saved


def test_a_changed_persona_stops_the_export_until_the_editor_accepts(flow):
    before, key = flow.files(), flow.stage("decide").cache_key
    change_persona(flow)
    assert flow(from_stage="review") == "failed" and flow.ran == [] and flow.run.asked == 1
    assert flow.error()["code"] == "E_CUT_OUTDATED" and flow.error()["details"]["can_accept"] is True
    st = projects.load_state(flow.run.pdir)
    assert flow.files() == before and st.stages["decide"].status == "done" and st.last_error is None       # still a reviewable project
    assert flow(from_stage="review", accept_outdated_cut=True) == "done" and flow.ran == ["review", "optimize", "export"]
    assert flow.files() == before and flow.stage("decide").cache_key == key
    assert rd.read_overrides(flow.run.studio, key)["drop_keeps"] == ["K03"]              # the edits still belong to the cut that was exported


def test_a_changed_transcript_key_also_stops_the_export(flow):
    before, flow.transcribe_key = flow.files(), "T2"
    assert flow(from_stage="review") == "failed" and flow.ran == [] and flow.error()["code"] == "E_CUT_OUTDATED"
    assert flow.files() == before
    assert flow(from_stage="review", accept_outdated_cut=True) == "done" and "transcribe" not in flow.ran


@pytest.mark.parametrize("status", ["stale", "failed", "pending", "running"])
def test_an_unfinished_decide_is_never_exported_even_when_accepted(flow, status):
    st = projects.load_state(flow.run.pdir)
    st.stages["decide"].status = status
    projects.save_state(flow.run.pdir, st)
    before = flow.files()
    assert flow(from_stage="review", accept_outdated_cut=True) == "failed" and flow.ran == [] and flow.files() == before
    assert flow.error()["code"] == "E_CUT_OUTDATED" and not flow.error()["details"].get("can_accept")


@pytest.mark.parametrize("kw", [{"from_stage": "review"}, {}])
def test_a_cleaned_cache_only_re_extracts_the_audio_of_the_same_video(flow, kw):
    before = flow.files()
    flow.audio.unlink()
    assert flow(**kw) == "done" and flow.ran == ["ingest", "review", "optimize", "export"]
    assert flow.files() == before and flow.run.asked == 1


def test_a_replaced_video_is_never_taken_for_a_cleaned_cache(flow):
    before = flow.files()
    flow.audio.unlink()
    (flow.run.pdir / "input" / "פרק.mp4").write_bytes(b"another video")
    assert flow(from_stage="review", accept_outdated_cut=True) == "failed" and flow.error()["code"] == "E_SOURCE_CHANGED"
    assert flow(from_stage="review", accept_outdated_cut=True) == "failed" and flow.error()["details"]["reason"] == "source"      # the new fingerprint is saved by now
    assert flow.ran == [] and flow.files() == before
    assert flow(until="decide") == "done" and flow.ran == ["ingest", "transcribe", "decide"]          # a normal run starts over on the new video


def test_later_stages_survive_ingest_only_for_a_verified_unchanged_source():
    def same(key="K", sources=(SimpleNamespace(fingerprint="f"),)) -> bool:
        ctx = SimpleNamespace(state=SimpleNamespace(inputs=SimpleNamespace(video=list(sources), audio=[])))
        return jobs._same_source(ctx, SimpleNamespace(cache_key="K"), key)
    assert same() is True
    assert same(key="K2") is False and same(sources=()) is False
    assert same(sources=(SimpleNamespace(fingerprint="f"), SimpleNamespace(fingerprint=None))) is False


def test_start_job_carries_the_acceptance_to_the_job(run, monkeypatch):
    from podcast_engine.ipc.handlers import Engine

    seen: list = []
    monkeypatch.setattr(jobs, "execute_job", lambda pdir, **kw: seen.append(kw["accept_outdated_cut"]))
    e = Engine(lambda _x: None)
    monkeypatch.setattr(e, "_project", lambda d: run.pdir)
    for cmd in (m.StartJob(project_dir="p", from_stage="review"), m.StartJob(project_dir="p", from_stage="review", accept_outdated_cut=True)):
        e.on_start_job(cmd)
        e._job[2].join(10)
    assert seen == [False, True]


def test_submitted_edits_make_a_finished_export_stale_even_when_the_run_is_refused(flow, monkeypatch):
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as m

    assert flow(from_stage="review") == "done" and flow.stage("export").status == "done"
    out: list[dict] = []
    e = Engine(out.append)
    monkeypatch.setattr(e, "_project", lambda d: flow.run.pdir)
    submit = lambda edges: e.handle(m.SubmitReview(id="s", review={"project_dir": "p", "drop_keeps": [], "drop_shorts": [], "edges": edges}))  # noqa: E731
    keep = json.loads((flow.run.studio / "decisions.json").read_text(encoding="utf-8"))["keeps"][0]
    submit({})
    assert flow(from_stage="review") == "done" and flow.stage("export").status == "done"
    submit({})
    assert out[-1]["type"] == "ack" and flow.stage("export").status == "done"             # the edits the master was made with: nothing to do
    submit({keep["id"]: {"end": keep["w_end"] - 1}})
    assert out[-1]["type"] == "ack" and flow.stage("export").status == "stale"
    change_persona(flow)
    assert flow(from_stage="review") == "failed" and flow.error()["code"] == "E_CUT_OUTDATED"
    assert flow.stage("export").status == "stale" and projects.summarize(flow.run.pdir).stage != "done"      # Review keeps offering the export, also after a restart
    assert flow(from_stage="review", accept_outdated_cut=True) == "done" and flow.stage("export").status == "done"
