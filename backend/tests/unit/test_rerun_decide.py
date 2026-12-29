"""The explicit "re-run AI decisions" button: fresh model answers end to end, and the old manual edits leave with the old cut."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from podcast_engine.core import hardware
from podcast_engine.core.errors import EngineError
from podcast_engine.core.procs import CancelToken, Cancelled
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.intelligence import llm_client as lc
from podcast_engine.models import ipc as m
from podcast_engine.models.state import LlmRef, RunSettings
from podcast_engine.pipeline import decide, jobs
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
