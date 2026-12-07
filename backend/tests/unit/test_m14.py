"""M14: 70% dedup wired to the persona, visual-editor fields, per-project library selection."""
from __future__ import annotations

from pathlib import Path

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import windows
from podcast_engine.models.persona import patch_persona_text, validate_persona_text
from podcast_engine.workspace import profiles, projects
from podcast_engine.workspace import shorts_library as lib

EXAMPLE = (Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")


def cand(w, a, b, v=50):
    return {"window": w, "a": a, "b": b, "virality": v, "edge": 0, "off": 0}


def test_overlap_threshold_defaults_to_70_percent_and_is_the_persona_slider():
    near = [cand(0, 0, 99, 80), cand(1, 25, 124, 60)]                    # 75 % of the shorter one overlaps
    assert [c["window"] for c in windows.dedup(near)] == [0]              # default 0.7: the lower-scoring variant collapses
    assert len(windows.dedup(near, 0.8)) == 2                              # the old 80 % threshold would have kept both
    p = validate_persona_text(EXAMPLE)[0]
    assert p.shorts.overlap_dedup_threshold == 0.7
    for bad in (0.4, 0.95):
        _, errs = validate_persona_text(patch_persona_text(EXAMPLE, {"shorts.overlap_dedup_threshold": bad}))
        assert errs
    ok, errs = validate_persona_text(patch_persona_text(EXAMPLE, {"shorts.overlap_dedup_threshold": 0.9}))
    assert ok and ok.shorts.overlap_dedup_threshold == 0.9


def test_visual_editor_fields_round_trip_through_the_persona():
    new = patch_persona_text(EXAMPLE, {"cleanup.max_silence_ms": 500, "cleanup.target_pause_ms": 180, "cleanup.remove_tangents": True,
                                       "shorts.min_duration_sec": 25, "shorts.max_duration_sec": 60, "shorts.min_count": 2, "shorts.max_count": 6,
                                       "asr.beam_size": 1, "asr.hotwords": [" גוגיאל ", "", "למי אכפת"]})
    p, errs = validate_persona_text(new)
    assert p and not errs
    assert (p.cleanup.max_silence_ms, p.cleanup.target_pause_ms, p.cleanup.remove_tangents) == (500, 180, True)
    assert (p.shorts.min_duration_sec, p.shorts.max_duration_sec, p.shorts.min_count, p.shorts.max_count) == (25, 60, 2, 6)
    assert p.asr.beam_size == 1 and p.asr.hotwords == ["גוגיאל", "למי אכפת"]
    assert "# 5 = best Hebrew accuracy" in new                                              # comments survive
    _, errs = validate_persona_text(patch_persona_text(EXAMPLE, {"asr.beam_size": 99}))
    assert errs
    _, errs = validate_persona_text(patch_persona_text(EXAMPLE, {"shorts.min_duration_sec": 55, "shorts.max_duration_sec": 60}))
    assert errs                                                                              # Hebrew cross-field message, never a crash


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(tmp_path / "app"))
    from podcast_engine.core import paths

    paths.app_dirs().ensure()
    monkeypatch.setattr(lib, "assert_public_host", lambda url, resolver=None: None)
    monkeypatch.setattr(lib, "resolve_redirects", lambda url, *a, **k: url)
    return tmp_path


def add(tmp_path, name, rating):
    v = tmp_path / f"{name}.mp4"
    v.write_bytes(b"x")
    words = [{"text": "שלום", "start": 0.0, "end": 0.3, "prob": 0.9}]
    return lib.import_one({"source": str(v), "display_name": name, "rating": rating}, transcriber=lambda *a: (words, 9.0))


def test_each_project_picks_its_active_library_examples(home):
    a, b, c = add(home, "א", 5), add(home, "ב", 1), add(home, "ג", 4)
    root = home / "ws"
    root.mkdir()
    pdir, meta = projects.create_project(root, "פרק")
    assert meta.selected_short_example_ids is None                                         # default: everything is active
    ids = lambda: sorted(e.library_id for e in profiles.load_persona(pdir).persona.few_shot if e.library_id)   # noqa: E731
    assert ids() == [a["id"], b["id"], c["id"]]
    stamp_all = profiles.library_stamp(profiles.selected_ids(pdir))
    m = projects.update_meta(pdir, None, None, [a["id"], "short_999"])                     # unknown ids are simply ignored
    assert m.selected_short_example_ids == sorted([a["id"], "short_999"]) and projects.load_meta(pdir).selected_short_example_ids == m.selected_short_example_ids
    assert ids() == [a["id"]] and profiles.library_stamp(profiles.selected_ids(pdir)) != stamp_all
    assert projects.update_meta(pdir, "שם חדש", None).selected_short_example_ids == m.selected_short_example_ids      # unrelated updates keep it
    assert projects.update_meta(pdir, None, None, []).selected_short_example_ids == [] and ids() == []                 # "clear all"
    assert projects.update_meta(pdir, None, None, None).selected_short_example_ids is None and len(ids()) == 3          # back to "all"
    assert projects.summarize(pdir).selected_short_example_ids is None


def test_ipc_only_touches_the_selection_when_it_is_sent(home):
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as mi

    root = home / "ws"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק")
    out: list[dict] = []
    eng = Engine(out.append)
    eng.handle(mi.UpdateProjectMeta(id="1", project_dir=str(pdir), selected_short_example_ids=["short_001"]))
    assert out[-1]["meta"]["selected_short_example_ids"] == ["short_001"]
    eng.handle(mi.UpdateProjectMeta(id="2", project_dir=str(pdir), allow_cloud=False))
    assert out[-1]["meta"]["selected_short_example_ids"] == ["short_001"] and out[-1]["meta"]["allow_cloud"] is False
    eng.handle(mi.UpdateProjectMeta(id="3", project_dir=str(pdir), selected_short_example_ids=None))
    assert out[-1]["meta"]["selected_short_example_ids"] is None


def test_unique_name_suffix_never_exceeds_80_chars():
    from podcast_engine.workspace import shorts_library as lib

    base = "א" * 80
    out = lib.unique_name(base, {lib._name_key(base)})
    assert len(out) <= 80 and out.endswith(" (2)")
