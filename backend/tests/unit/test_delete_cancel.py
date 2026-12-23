"""delete_project (removes the folder, refreshes the list, refuses while active) and cooperative cancel of a running background task."""
from __future__ import annotations

import threading
import time

from podcast_engine.core.procs import CancelToken
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.workspace import projects


def wait(out, typ, t=5.0):
    end = time.time() + t
    while time.time() < end:
        got = [x for x in out if x["type"] == typ]
        if got:
            return got[-1]
        time.sleep(0.01)
    raise AssertionError(f"no {typ}: {out}")


def setup(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    a, _ = projects.create_project(root, "A")
    b, _ = projects.create_project(root, "B")
    (a / "input" / "v.mp4").write_bytes(b"x" * 500)
    out: list[dict] = []
    e = Engine(out.append)
    e.handle(m.ListProjects(id="l0", root=str(root)))
    return root, a, b, e, out


def test_delete_removes_folder_and_refreshes_list(tmp_path):
    root, a, b, e, out = setup(tmp_path)
    e.handle(m.DeleteProject(id="d1", project_dir=str(a)))
    ev = wait(out, "project_deleted")
    assert ev["re"] == "d1" and ev["freed_bytes"] >= 500
    assert not a.exists() and b.exists()
    lst = [x for x in out if x["type"] == "projects"][-1]
    assert [i["dir"] for i in lst["items"]] == [str(b)]


def test_delete_refuses_running_project_and_outside_workspace(tmp_path):
    root, a, b, e, out = setup(tmp_path)
    gate = threading.Event()
    t = threading.Thread(target=gate.wait, daemon=True)
    t.start()
    e._job, e._job_dir = ("j", CancelToken(), t), str(a)
    e.handle(m.DeleteProject(id="d1", project_dir=str(a)))
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_BUSY" and a.exists()
    e.handle(m.DeleteProject(id="d2", project_dir=str(b)))          # a different project is not blocked by that run
    wait(out, "project_deleted")
    assert not b.exists()
    gate.set()
    t.join(2)
    (tmp_path / "other").mkdir()
    outside, _ = projects.create_project(tmp_path / "other", "X")      # a folder of no connected workspace is never deleted
    e.handle(m.DeleteProject(id="d3", project_dir=str(outside)))
    assert out[-1]["type"] == "error" and outside.exists()


def test_cancel_stops_background_task_and_clears_slot(tmp_path):
    root, a, b, e, out = setup(tmp_path)
    tok = CancelToken()
    stopped = threading.Event()

    def work():                                          # a cooperative loop, like the LLM / ffmpeg loops
        while not tok.is_set():
            time.sleep(0.01)
        stopped.set()
    t = threading.Thread(target=work, daemon=True)
    t.start()
    e._job, e._job_dir = ("job-1", tok, t), str(a)
    e.handle(m.Cancel(id="c1"))
    assert stopped.wait(2) and tok.is_set()
    t.join(2)
    assert not t.is_alive() and e.cancel_active() is False      # slot is idle again: nothing left to cancel
    e.handle(m.DeleteProject(id="d1", project_dir=str(a)))      # and the project can now be deleted
    wait(out, "project_deleted")
