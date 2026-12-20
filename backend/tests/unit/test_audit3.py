"""Zero-trust audit #3: library inheritance, cache-key precision, huge review payloads, redirect safety, corrupt persona."""
from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.ipc.channel import Channel, MAX_LINE_BYTES
from podcast_engine.models.persona import patch_persona_text, validate_persona_text
from podcast_engine.models.state import RunSettings
from podcast_engine.workspace import profiles
from podcast_engine.workspace import shorts_library as lib

EXAMPLE = (Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(tmp_path / "app"))
    from podcast_engine.core import paths

    paths.app_dirs().ensure()
    monkeypatch.setattr(lib, "assert_public_host", lambda url, resolver=None: None)
    monkeypatch.setattr(lib, "resolve_redirects", lambda url, *a, **k: url)
    return tmp_path


def add_item(tmp_path, name="a", good=True):
    v = tmp_path / f"{name}.mp4"
    v.write_bytes(b"x")
    words = [{"text": t, "start": i * 0.4, "end": i * 0.4 + 0.3, "prob": 0.9} for i, t in enumerate("שלום לכולם היום נדבר.".split())]
    return lib.import_one({"source": str(v), "is_good": good, "display_name": name}, transcriber=lambda *a: (words, 10.0))


def test_a_two_hour_review_payload_fits_in_one_ipc_line():
    assert MAX_LINE_BYTES >= 8_000_000
    cues = [{"start": i * 3.0, "end": i * 3.0 + 2.5, "text": "ש" * 240} for i in range(2400)]       # worst case: 2 h of max-length Hebrew sentences
    out = io.BytesIO()
    Channel(io.BytesIO(), out)._write({"v": 1, "type": "review_data", "cues": cues})
    line = out.getvalue()
    assert len(line) > 1_000_000 and json.loads(line)["type"] == "review_data"                      # was replaced by E_PROTOCOL at 1 MB


def test_project_persona_file_inherits_the_global_library(home):
    add_item(home, "טוב", True)
    add_item(home, "רע", False)
    proj = home / "ws" / "פרק"
    (proj / ".studio").mkdir(parents=True)
    (proj / ".studio" / "editorial_persona.yaml").write_text(EXAMPLE, encoding="utf-8")                 # project-level persona wins the lookup
    lp = profiles.load_persona(proj)
    assert lp.path.parent.name == ".studio"
    assert sorted(e.library_id for e in lp.persona.few_shot if e.library_id) == ["short_001", "short_002"]
    manual = [e for e in lp.persona.few_shot if not e.library_id]
    assert len(manual) == len(validate_persona_text(EXAMPLE)[0].few_shot)                          # hand-written entries untouched
    # a stale copy synced into the file is replaced by the live library, never duplicated
    lib.sync_persona(home / "app" / "profiles" / "editorial_persona.yaml", lambda: EXAMPLE)
    lib.update_item("short_001", {"display_name": "שם חדש"})
    (proj / ".studio" / "editorial_persona.yaml").write_text((home / "app" / "profiles" / "editorial_persona.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    lp2 = profiles.load_persona(proj)
    got = [e for e in lp2.persona.few_shot if e.library_id]
    assert [e.library_id for e in got] == ["short_001", "short_002"] and got[0].title == "שם חדש"


def test_library_stamp_tracks_prompt_relevant_changes_only(home):
    empty = profiles.library_stamp()
    add_item(home, "x")
    s1 = profiles.library_stamp()
    assert s1 != empty
    lib.update_item("short_001", {"display_name": "y"})
    s2 = profiles.library_stamp()
    assert s2 != s1
    assert profiles.library_stamp() == s2                                                           # stable when nothing changed


def ctx_for(proj, settings=None, mode="auto"):
    st = SimpleNamespace(mode=mode, inputs=SimpleNamespace(report=None),
                         stages={"ingest": SimpleNamespace(cache_key="ING"), "transcribe": SimpleNamespace(cache_key="TR")},
                         settings=settings or RunSettings())
    return SimpleNamespace(project_dir=proj, state=st, abs=lambda p: Path(p))


def test_cache_keys_hit_exactly_the_right_stage(home, monkeypatch):
    from podcast_engine.pipeline import decide, transcribe

    proj = home / "ws" / "p"
    (proj / ".studio").mkdir(parents=True)
    pf = proj / ".studio" / "editorial_persona.yaml"
    pf.write_text(EXAMPLE, encoding="utf-8")
    monkeypatch.setenv("PODCASTSTUDIO_NO_HOTWORDS", "")
    tk = lambda: transcribe.cache_key(ctx_for(proj))          # noqa: E731
    dk = lambda **kw: decide.cache_key(ctx_for(proj, RunSettings(**kw)))   # noqa: E731
    t0, d0 = tk(), dk()
    # taste fields: decide re-runs, transcribe NEVER
    pf.write_text(patch_persona_text(pf.read_text(encoding="utf-8"), {"editor_profile.humor_tolerance": "high", "red_lines": ["חדש"]}), encoding="utf-8")
    assert tk() == t0 and dk() != d0
    d1 = dk()
    # a library item: decide (auto) re-runs, transcribe never
    add_item(home, "x")
    assert tk() == t0 and dk() != d1
    d2 = dk()
    # free-AI switch: decide only
    assert dk(auto_free=False) != d2 and tk() == t0      # Free AI is the default now: switching it OFF is the change
    # beam size: transcribe re-runs (and therefore everything downstream)
    pf.write_text(pf.read_text(encoding="utf-8").replace("beam_size: 5", "beam_size: 1"), encoding="utf-8")
    assert tk() != t0


def test_corrupt_or_incomplete_persona_is_a_clear_error_not_a_crash(home):
    proj = home / "ws" / "p"
    (proj / ".studio").mkdir(parents=True)
    pf = proj / ".studio" / "editorial_persona.yaml"
    for bad in ("::: not yaml :::\n\t- [", "show: {}\n", "- a\n- b\n", ""):
        pf.write_text(bad, encoding="utf-8")
        with pytest.raises(EngineError) as ei:
            profiles.load_persona(proj)
        assert ei.value.code == "E_PERSONA_INVALID"
    # the library sync on a corrupt app persona reports False instead of raising after the Short was already saved
    app_persona = home / "app" / "profiles" / "editorial_persona.yaml"
    app_persona.write_text("::: [", encoding="utf-8")
    assert lib.sync_persona(app_persona, lambda: EXAMPLE) is False


class FakeOpener:
    def __init__(self, hops):
        self.hops, self.n = hops, 0

    def open(self, req, timeout=0):
        loc = self.hops[self.n] if self.n < len(self.hops) else None
        self.n += 1
        if loc:
            raise urllib.error.HTTPError(req.full_url, 302, "Found", {"Location": loc}, None)

        class R:
            status, headers = 200, {}

            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False
        return R()


def test_redirect_hops_are_validated(monkeypatch):
    monkeypatch.setattr(lib, "assert_public_host", lambda url, resolver=None: None)
    assert lib.resolve_redirects("https://vt.tiktok.com/x", FakeOpener(["https://www.tiktok.com/@a/video/1"])) == "https://www.tiktok.com/@a/video/1"
    for bad in ("http://127.0.0.1/admin", "http://2130706433/", "file:///c:/x", "http://localhost/x", "http://169.254.169.254/latest", "ftp://x.com/a"):
        with pytest.raises(EngineError):
            lib.resolve_redirects("https://short.example/x", FakeOpener([bad]))
    with pytest.raises(EngineError):
        lib.resolve_redirects("https://a.example/", FakeOpener(["https://b.example/"] * 10))          # loop
    # a hop whose NAME resolves to a private address
    import socket

    monkeypatch.undo()
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p: [(socket.AF_INET, 0, 0, "", ("10.1.2.3", 0))])
    with pytest.raises(EngineError):
        lib.resolve_redirects("https://innocent.example/x", FakeOpener([None]))
