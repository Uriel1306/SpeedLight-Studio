"""The recording's length on the Setup screen: probed once per file version, off the dispatcher thread, and never fatal."""
from __future__ import annotations

import os

import pytest

from podcast_engine.core import procs
from podcast_engine.core.errors import EngineError
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.workspace import projects


@pytest.fixture
def scan(tmp_path, monkeypatch):
    pdir, _ = projects.create_project(tmp_path, "פרק")
    video = pdir / "input" / "פרק.mp4"
    video.write_bytes(b"video")
    os.utime(video, (1_000_000, 1_000_000))                                   # old enough to be settled
    monkeypatch.setattr(projects, "_durations", {})
    out: list[dict] = []
    e = Engine(out.append)
    monkeypatch.setattr(e, "_project", lambda d: pdir)
    threads: list = []

    def in_thread(name, fn):
        threads.append(name)
        fn()
    monkeypatch.setattr(e, "_in_thread", in_thread)

    def go() -> list:
        out.clear()
        threads.clear()
        e.handle(m.ScanProject(id="s", project_dir="p"))
        assert [x["type"] for x in out] == ["project_scan", "source_durations"][:len(out)]          # the late event never carries a whole (possibly stale) summary
        assert all(x["project_dir"] == out[0]["summary"]["dir"] and "summary" not in x for x in out[1:])
        return [i["duration_sec"] for x in out for i in (x["summary"]["inputs"] if "summary" in x else x["inputs"])]
    go.threads, go.video, go.pdir = threads, video, pdir
    return go


def test_the_length_follows_in_its_own_event_and_is_remembered(scan, monkeypatch):
    calls = []
    monkeypatch.setattr(procs, "ffprobe_json", lambda p, *a: calls.append(p) or {"format": {"duration": "7384.5"}})
    assert scan() == [None, 7384.5] and scan.threads == ["probe_duration"]
    assert scan() == [7384.5] and scan.threads == [] and len(calls) == 1
    assert [i.duration_sec for i in projects.summarize(scan.pdir).inputs] == [7384.5]      # any other summary shows it too, without probing
    os.utime(scan.video, (2_000_000, 2_000_000))
    assert scan() == [None, 7384.5] and len(calls) == 2                       # a replaced file is measured again


@pytest.mark.parametrize("answer", [EngineError("E_CORRUPT_MEDIA"), {}, {"format": {"duration": "N/A"}}, {"format": {"duration": "nan"}}])
def test_an_unreadable_video_has_no_length_and_no_error(scan, monkeypatch, answer):
    calls = []

    def probe(p, *a):
        calls.append(p)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(procs, "ffprobe_json", probe)
    assert scan() == [None] and scan() == [None] and len(calls) == 1


def test_listing_projects_never_probes(scan, monkeypatch):
    monkeypatch.setattr(procs, "ffprobe_json", lambda *a: pytest.fail("probed"))
    assert [i.duration_sec for i in projects.summarize(scan.pdir).inputs] == [None]
