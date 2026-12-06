"""MemoryTier is evaluated at job start and at stage boundaries only — never mid-chunk (ARCHITECTURE §7.4)."""
from __future__ import annotations

import json
import threading

import pytest

from podcast_engine.core.procs import CancelToken
from podcast_engine.models.state import RunSettings
from podcast_engine.pipeline import jobs
from podcast_engine.workspace import projects


def run_job(pdir, probe, until="transcribe", settings=None):
    evs, calls = [], []

    def ram():
        calls.append(threading.current_thread().name)
        return probe(len(calls))

    res = jobs.execute_job(pdir, job_id="t", emit=lambda t, **kw: evs.append({"type": t, **kw}), cancel=CancelToken(),
                           until=until, settings=settings or RunSettings(preflight_settle_sec=0), ram_probe=ram)
    return res, evs, calls


@pytest.fixture
def model_env(monkeypatch, tiny_model):
    monkeypatch.setenv("PODCASTSTUDIO_ASR_MODEL", str(tiny_model))


def test_low_ram_job_start_is_tier1_with_warning(hebrew_project, model_env):
    res, evs, calls = run_job(hebrew_project, lambda n: 1.2, until="ingest")
    acc = next(e for e in evs if e["type"] == "job_accepted")
    assert res == "done" and acc["memory_tier"] == "low" and [w["code"] for w in acc["warnings"]] == ["W_LOW_RAM"]
    hw = projects.load_state(hebrew_project).hardware
    assert hw.memory_tier == "low" and hw.asr_chunk_min == 10


def test_big_machine_job_start_is_tier3_without_warning(hebrew_project, model_env):
    res, evs, _ = run_job(hebrew_project, lambda n: 24.0, until="ingest")
    acc = next(e for e in evs if e["type"] == "job_accepted")
    assert acc["memory_tier"] == "high" and acc["warnings"] == []
    hw = projects.load_state(hebrew_project).hardware
    assert hw.memory_tier == "high" and hw.asr_chunk_min == 25 and hw.cpu_threads >= 1


def test_tier_is_reevaluated_once_per_stage_boundary_and_never_inside_a_stage(hebrew_project, model_env):
    # call 1 = preflight (low RAM), call 2 = the ingest -> transcribe boundary (user closed apps: plenty of RAM)
    res, evs, calls = run_job(hebrew_project, lambda n: 1.0 if n == 1 else 20.0)
    assert res == "done"
    assert len(calls) == 2, "the RAM probe must run only at job start and at the single stage boundary, never mid-chunk"
    change = [e for e in evs if e["type"] == "log" and e["code"] == "W_TIER_CHANGED"]
    assert len(change) == 1 and change[0]["args"]["from"] == "low" and change[0]["args"]["to"] == "high"
    assert change[0]["args"]["stage"] == "transcribe"
    hw = projects.load_state(hebrew_project).hardware
    assert hw.memory_tier == "high" and hw.asr_chunk_min == 25                      # stored so a resume knows the plan
    plan = json.loads((hebrew_project / ".studio" / "asr" / "plan.json").read_text(encoding="utf-8"))
    assert len(plan["chunks"]) == 1                                                  # 100 s clip, 25-min chunks (new tier applied)


def test_ram_drop_at_a_boundary_downgrades_and_warns(hebrew_project, model_env):
    res, evs, calls = run_job(hebrew_project, lambda n: 20.0 if n == 1 else 1.0)
    assert res == "done"
    ch = [e for e in evs if e["type"] == "log" and e["code"] == "W_TIER_CHANGED"][0]
    assert (ch["args"]["from"], ch["args"]["to"]) == ("high", "low")
    assert any(e["type"] == "warning" and e["code"] == "W_LOW_RAM" for e in evs)
    assert projects.load_state(hebrew_project).hardware.memory_tier == "low"
