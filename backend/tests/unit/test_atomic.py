import json
import os

import pytest

from podcast_engine.core.atomic import ProjectLock, read_json, write_bytes_atomic, write_json_atomic
from podcast_engine.core.errors import EngineError


def test_write_creates_bak_and_leaves_no_temp(tmp_path):
    p = tmp_path / "state.json"
    write_json_atomic(p, {"a": 1})
    write_json_atomic(p, {"a": 2})
    assert read_json(p) == {"a": 2}
    assert json.loads((tmp_path / "state.json.bak").read_text()) == {"a": 1}
    assert [x.name for x in tmp_path.iterdir() if x.suffix == ".tmp"] == []


def test_corrupt_primary_falls_back_to_bak(tmp_path):
    p = tmp_path / "s.json"
    write_json_atomic(p, {"v": 1})
    write_json_atomic(p, {"v": 2})
    p.write_bytes(b"{ truncated")
    assert read_json(p) == {"v": 1}


def test_corrupt_without_bak_is_state_corrupt(tmp_path):
    p = tmp_path / "s.json"
    p.write_bytes(b"not json")
    with pytest.raises(EngineError) as e:
        read_json(p)
    assert e.value.code == "E_STATE_CORRUPT"


def test_missing_file_raises_filenotfound(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_json(tmp_path / "nope.json")


def test_hebrew_path_and_bytes(tmp_path):
    p = tmp_path / "תיקייה" / "קובץ.bin"
    p.parent.mkdir()
    write_bytes_atomic(p, b"\x00\x01")
    assert p.read_bytes() == b"\x00\x01"


def test_replace_retries_through_transient_permission_error(tmp_path, monkeypatch):
    real, calls = os.replace, {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("locked by AV")
        return real(a, b)

    monkeypatch.setattr(os, "replace", flaky)
    write_bytes_atomic(tmp_path / "x", b"ok")
    assert calls["n"] == 3 and (tmp_path / "x").read_bytes() == b"ok"


def test_lock_conflict_release_and_stale_takeover(tmp_path):
    path = tmp_path / ".studio" / ".lock"
    a = ProjectLock(path).acquire()
    info = a.read()
    assert info["pid"] == os.getpid()
    # a lock owned by a live OTHER process (parent) blocks
    path.write_text(json.dumps({"host": info["host"], "pid": os.getppid(), "created": info["created"]}))
    with pytest.raises(EngineError) as e:
        ProjectLock(path).acquire()
    assert e.value.code == "E_PROJECT_LOCKED"
    # dead pid → stale → taken over
    path.write_text(json.dumps({"host": info["host"], "pid": 999_999_999, "created": 0}))
    b = ProjectLock(path).acquire()
    assert b.read()["pid"] == os.getpid()
    b.release()
    assert not path.exists()


def test_lock_from_other_host_is_respected(tmp_path):
    path = tmp_path / ".lock"
    path.write_text(json.dumps({"host": "someone-else", "pid": 1, "created": 0}))
    with pytest.raises(EngineError):
        ProjectLock(path).acquire()
