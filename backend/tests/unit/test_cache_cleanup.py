"""One-click cache cleanup: frees `.studio/cache/` only, reports sizes, refuses while locked/running."""
from __future__ import annotations

import json
import os

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.pipeline import jobs
from podcast_engine.workspace import projects


def make(tmp_path):
    root = tmp_path / "סביבה"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק")
    st = pdir / ".studio"
    (st / "transcript.json").write_text('{"keep":"me"}', encoding="utf-8")
    (st / "decisions.json").write_text("{}", encoding="utf-8")
    (st / "Episode_Metrics.json").write_text("{}", encoding="utf-8")
    (pdir / "output").mkdir(exist_ok=True)
    (pdir / "output" / "Full_Podcast_Clean.mp4").write_bytes(b"x" * 100)
    (pdir / "input" / "פרק.mp4").write_bytes(b"y" * 1000)
    cache = st / "cache"
    (cache / "render" / "deep").mkdir(parents=True)
    (cache / "audio_48k.wav").write_bytes(b"a" * 5000)
    (cache / "render" / "deep" / "v.mp4").write_bytes(b"b" * 7000)
    return pdir


def test_storage_breakdown_and_cleanup_preserve_everything_else(tmp_path):
    pdir = make(tmp_path)
    total, cache = projects.storage(pdir)
    assert cache == 12000 and total >= 12000 + 1100
    s = projects.summarize(pdir)
    assert (s.total_bytes, s.cache_bytes) == (total, cache)
    assert projects.clean_cache(pdir) == 7000                       # audio_48k.wav (5000) is an NLE media reference: kept
    assert [f.name for f in (pdir / ".studio" / "cache").iterdir()] == ["audio_48k.wav"]
    st = pdir / ".studio"
    assert json.loads((st / "transcript.json").read_text(encoding="utf-8")) == {"keep": "me"}
    assert (st / "project.json").exists() and (st / "decisions.json").exists() and (st / "Episode_Metrics.json").exists()
    assert (pdir / "output" / "Full_Podcast_Clean.mp4").read_bytes() == b"x" * 100
    assert (pdir / "input" / "פרק.mp4").stat().st_size == 1000
    assert projects.clean_cache(pdir) == 0 and projects.summarize(pdir).cache_bytes == 5000


@pytest.mark.skipif(os.name != "nt", reason="junctions are a Windows thing")
def test_a_junction_inside_the_cache_is_unlinked_never_followed(tmp_path):
    import subprocess

    pdir = make(tmp_path)
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("1", encoding="utf-8")
    link = pdir / ".studio" / "cache" / "jn"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    assert projects.storage(pdir)[1] == 12000                       # the junction target is not counted
    projects.clean_cache(pdir)
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "1" and not link.exists()


def wait(out, typ, t=5.0):
    import time

    end = time.time() + t
    while time.time() < end:
        got = [x for x in out if x["type"] == typ]
        if got:
            return got[-1]
        time.sleep(0.01)
    raise AssertionError(f"no {typ}: {out}")


def engine():
    out: list[dict] = []
    return Engine(out.append), out


def test_ipc_command_roundtrip(tmp_path):
    pdir = make(tmp_path)
    e, out = engine()
    e.handle(m.CleanProjectCache(id="c1", project_dir=str(pdir)))
    ev = wait(out, "cache_cleaned")
    assert ev["type"] == "cache_cleaned" and ev["freed_bytes"] == 7000 and ev["summary"]["cache_bytes"] == 5000 and ev["re"] == "c1"
    e.handle(m.GetEpisodeMetrics(id="c2", project_dir=str(pdir)))
    assert out[-1]["type"] == "episode_metrics" and out[-1]["metrics"] == {}
    (pdir / ".studio" / "Episode_Metrics.json").unlink()
    e.handle(m.GetEpisodeMetrics(id="c3", project_dir=str(pdir)))
    assert out[-1]["metrics"] is None


def test_cleanup_refuses_while_another_process_holds_the_project(tmp_path):
    pdir = make(tmp_path)
    lock = jobs.lock_for(pdir)
    lock.acquire()
    try:
        e, out = engine()
        # same process re-acquire is allowed by the lock, so simulate a foreign owner through a live job thread instead
        import threading

        gate = threading.Event()
        t = threading.Thread(target=gate.wait, daemon=True)
        t.start()
        e._job = ("j", None, t)
        e.handle(m.CleanProjectCache(id="c1", project_dir=str(pdir)))
        assert out[-1]["type"] == "error" and out[-1]["code"] == "E_BUSY"
        assert (pdir / ".studio" / "cache" / "audio_48k.wav").exists()
        gate.set()
    finally:
        lock.release()


def test_next_run_recreates_what_was_cleaned(tmp_path):
    """The stage cache check looks at artifact files, so a cleaned cache means that stage re-runs instead of reading ghosts."""
    pdir = make(tmp_path)
    arts = {"render": ".studio/cache/render/deep/v.mp4"}

    class C:
        def abs(self, p):
            return pdir / p

    impl = jobs.StageImpl("1", lambda c: "k", lambda c: arts)
    assert impl.artifacts_exist(C(), arts) is True
    projects.clean_cache(pdir)
    assert impl.artifacts_exist(C(), arts) is False


def test_cost_report_reads_dumps_without_keys(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("cr", Path(__file__).resolve().parents[2] / "scripts" / "llm_cost_report.py")
    cr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cr)
    d = tmp_path / ".studio" / "llm"
    d.mkdir(parents=True)
    (d / "a.json").write_text(json.dumps({"model": "m", "system": "x" * 300, "user": "y" * 300, "reply": "z" * 150}), encoding="utf-8")
    (d / "bad.json").write_text("{", encoding="utf-8")
    r = cr.report(tmp_path, 1.0, 2.0)
    assert r["calls"] == 1 and r["est_input_tokens"] == 200 and r["est_output_tokens"] == 50 and r["models"] == ["m"]


def test_a_running_clean_blocks_start_job_and_a_second_clean(tmp_path, monkeypatch):
    import threading

    pdir = make(tmp_path)
    out: list = []
    eng = Engine(out.append)
    gate = threading.Event()
    real = projects.clean_cache
    monkeypatch.setattr(projects, "clean_cache", lambda d: (gate.wait(5), real(d))[1])
    eng.handle(m.CleanProjectCache(id="c1", project_dir=str(pdir)))
    with pytest.raises(EngineError) as e:
        eng.on_clean_project_cache(m.CleanProjectCache(id="c2", project_dir=str(pdir)))
    assert e.value.code == "E_BUSY"
    with pytest.raises(EngineError) as e:
        eng.on_start_job(m.StartJob(id="j1", project_dir=str(pdir), mode="rough_cut"))
    assert e.value.code == "E_BUSY"
    gate.set()
    wait(out, "cache_cleaned")
    eng.on_clean_project_cache(m.CleanProjectCache(id="c3", project_dir=str(pdir)))     # free again
    wait(out, "cache_cleaned")


def test_concat_lists_escape_apostrophes_and_cross_volume_moves_fall_back(tmp_path, monkeypatch):
    from pathlib import Path as P

    from podcast_engine.export import master_render as mr

    assert mr.concat_line(P("C:/ws/צ'יפס/a.mp4")) == "file 'C:/ws/צ'" + chr(92) + "''יפס/a.mp4'" + chr(10)
    tmp, out = tmp_path / "t.mp4", tmp_path / "o" / "m.mp4"
    out.parent.mkdir()
    tmp.write_bytes(b"data")
    real = mr.os.replace
    calls = []

    def fake(a, b):
        calls.append(str(a))
        if str(a) == str(tmp):
            raise OSError(17, "cross-device")
        real(a, b)

    monkeypatch.setattr(mr.os, "replace", fake)
    mr.move_into_place(tmp, out)
    assert out.read_bytes() == b"data" and not tmp.exists() and not list(out.parent.glob(".*partial"))


def test_list_projects_before_any_workspace_is_empty_not_an_error():
    e, out = engine()
    e.handle(m.ListProjects(id="l1"))
    assert out[-1]["type"] == "projects" and out[-1]["items"] == [] and out[-1]["re"] == "l1"


def test_preview_cache_clean_frees_only_the_preview_folder(tmp_path):
    pdir = make(tmp_path)
    prev = pdir / ".studio" / "cache" / "preview"
    prev.mkdir(parents=True)
    (prev / "p1.mp4").write_bytes(b"p" * 3000)
    e, out = engine()
    e.handle(m.CleanPreviewCache(id="p1", project_dir=str(pdir)))
    ev = wait(out, "preview_cache_cleaned")
    assert ev["freed_bytes"] == 3000 and ev["projects"] == 1 and not (prev / "p1.mp4").exists()
    assert (pdir / ".studio" / "cache" / "audio_48k.wav").exists()          # the rest of the cache is untouched


def test_exported_log_has_no_api_keys(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "engine.log").write_text("ERROR call failed key=AIzaSyA1234567890abcdefghijklmnop\nok line\n", encoding="utf-8")
    e, out = engine()
    e.log_dir, e.connected = logs, [root]
    e.handle(m.ExportDiagnostics(id="d1"))
    ev = wait(out, "diagnostics_exported")
    text = open(ev["path"], encoding="utf-8").read()
    assert ev["in_workspace"] and "AIza" not in text and "ok line" in text


def test_move_into_place_retries_transient_permission_error_and_raises_locked_when_persistent(tmp_path, monkeypatch):
    from podcast_engine.core import atomic
    from podcast_engine.export import master_render as mr

    monkeypatch.setattr(atomic, "_RETRY_DELAYS", (0.0, 0.0, 0.0))
    tmp, out = tmp_path / "tmp.mp4", tmp_path / "out.mp4"
    tmp.write_bytes(b"ok")
    real = mr.os.replace
    attempts = 0

    def flaky(a, b):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise PermissionError(13, "transient AV lock")
        real(a, b)

    monkeypatch.setattr(mr.os, "replace", flaky)
    mr.move_into_place(tmp, out)
    assert attempts == 3 and out.read_bytes() == b"ok"

    tmp2, out2 = tmp_path / "tmp2.mp4", tmp_path / "out2.mp4"
    tmp2.write_bytes(b"locked")
    monkeypatch.setattr(mr.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "player locked")))
    with pytest.raises(EngineError) as ei:
        mr.move_into_place(tmp2, out2)
    assert ei.value.code == "E_OUTPUT_LOCKED"
