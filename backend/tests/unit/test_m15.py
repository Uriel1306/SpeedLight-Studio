"""M15: native Explorer pickers in the dev bridge (loopback only), the editable editorial prompt, and its reset/migration."""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from podcast_engine import devserver as ds
from podcast_engine import native_dialogs as nd
from podcast_engine.core import paths
from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence.auto_edit import persona_block
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.models.persona import EDITOR_PROMPT_MAX, default_editor_prompt, patch_persona_text, validate_persona_text

EXAMPLE = (Path(__file__).resolve().parents[1] / "fixtures" / "show_persona.yaml").read_text(encoding="utf-8")


# ----------------------------------------------------------------------------------------------- native pickers
@pytest.fixture()
def srv():
    server, app = ds.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield app
    server.shutdown()
    server.server_close()


def post(app, path, body=None, headers=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
    h = {"Host": host or f"127.0.0.1:{app.port}", "Content-Type": "application/json", **(headers or {})}
    c.request("POST", path, body=json.dumps(body if body is not None else {}).encode(), headers=h)
    r = c.getresponse()
    return r.status, json.loads(r.read().decode("utf-8") or "{}")


def test_pick_folder_and_files_return_what_the_dialog_returned(srv, monkeypatch):
    monkeypatch.setattr(nd, "pick_folder", lambda: "C:\\Podcasts\\פרקים")
    monkeypatch.setattr(nd, "pick_files", lambda: ["C:\\a.mp4", "C:\\ב.mov"])
    assert post(srv, "/native/pick-folder") == (200, {"ok": True, "path": "C:\\Podcasts\\פרקים"})
    assert post(srv, "/native/pick-files") == (200, {"ok": True, "paths": ["C:\\a.mp4", "C:\\ב.mov"]})


def test_cancelling_a_dialog_is_not_an_error(srv, monkeypatch):
    monkeypatch.setattr(nd, "pick_folder", lambda: None)
    monkeypatch.setattr(nd, "pick_files", lambda: [])
    assert post(srv, "/native/pick-folder")[1] == {"ok": True, "path": None}
    assert post(srv, "/native/pick-files")[1] == {"ok": True, "paths": []}


def test_pickers_are_behind_the_same_loopback_guards(srv, monkeypatch):
    called = []
    monkeypatch.setattr(nd, "pick_folder", lambda: called.append(1))
    assert post(srv, "/native/pick-folder", host="evil.example:80")[0] == 403                     # DNS rebinding
    assert post(srv, "/native/pick-folder", headers={"Origin": "https://evil.example"})[0] == 403   # another website cannot open a dialog
    assert post(srv, "/native/pick-folder", headers={"Content-Type": "text/plain"})[0] in (400, 415)
    assert called == []
    assert post(srv, "/native/pick-folder", headers={"Origin": "http://localhost:1420"})[0] == 200
    c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    c.request("GET", "/native/pick-folder", headers={"Host": f"127.0.0.1:{srv.port}"})
    assert c.getresponse().status == 404                                                            # POST only


def test_busy_and_headless_are_reported_not_crashed(srv, monkeypatch):
    def busy():
        raise nd.DialogBusy()

    def headless():
        raise nd.DialogUnavailable("no display")

    monkeypatch.setattr(nd, "pick_folder", busy)
    monkeypatch.setattr(nd, "pick_files", headless)
    assert post(srv, "/native/pick-folder") == (409, {"error": "dialog_busy"})
    assert post(srv, "/native/pick-files") == (501, {"error": "dialog_unavailable"})


def test_invoke_routes_pick_commands_to_the_same_dialogs(srv, monkeypatch):
    monkeypatch.setattr(nd, "pick_folder", lambda: "C:\\x")
    monkeypatch.setattr(nd, "pick_files", lambda: [])
    assert post(srv, "/invoke", {"cmd": "pick_folder", "args": {}})[1]["result"] == "C:\\x"
    assert post(srv, "/invoke", {"cmd": "pick_videos", "args": {}})[1]["result"] is None          # nothing chosen -> null, like Tauri


def test_dialog_results_are_only_absolute_existing_clean_paths(tmp_path):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x")
    got = nd._clean([str(f), "relative.mp4", str(tmp_path / "missing.mp4"), str(f) + "\x00", "", 5, str(tmp_path)])      # type: ignore[list-item]
    assert got == [str(f), str(tmp_path)]
    assert len(nd._clean([str(f)] * 200)) == nd.MAX_FILES


def test_a_second_dialog_while_one_is_open_is_refused(monkeypatch):
    nd._lock.acquire()
    try:
        with pytest.raises(nd.DialogBusy):
            nd._show("folder")
    finally:
        nd._lock.release()


def test_tkinter_failure_on_windows_falls_back_to_powershell(monkeypatch, tmp_path):
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    monkeypatch.setattr(nd, "_tk", lambda kind: (_ for _ in ()).throw(RuntimeError("no tk")))
    monkeypatch.setattr(nd, "_powershell", lambda kind: [str(f)])
    monkeypatch.setattr(nd.sys, "platform", "win32")
    assert nd.pick_files() == [str(f)]
    monkeypatch.setattr(nd.sys, "platform", "linux")
    with pytest.raises(nd.DialogUnavailable):
        nd.pick_files()


def test_the_dialog_titles_and_scripts_are_constants_never_built_from_browser_input():
    import inspect

    src = inspect.getsource(nd)
    assert "def pick_folder() -> str | None" in src and "def pick_files() -> list[str]" in src       # no parameters: nothing to inject
    assert "shell=True" not in src


# ------------------------------------------------------------------------------------------ editorial prompt
def test_the_local_default_profile_brings_back_the_calibrated_prompt():
    d = paths.app_dirs().profiles / "defaults"
    d.mkdir(parents=True)
    (d / "editorial_persona.yaml").write_text(EXAMPLE, encoding="utf-8")
    p, errs = validate_persona_text(EXAMPLE)
    assert p and not errs
    assert p.editor_prompt.startswith("<role>") and "למי אכפת" in p.editor_prompt
    for tag in ("show_and_audience_context", "full_episode_editing_rules", "shorts_selection_rules", "scoring_rubric"):
        assert f"<{tag}>" in p.editor_prompt and f"</{tag}>" in p.editor_prompt
    assert default_editor_prompt() == p.editor_prompt.strip()
    assert (p.shorts.min_duration_sec, p.shorts.max_duration_sec, p.shorts.min_count, p.shorts.max_count) == (30, 95, 3, 8)
    assert p.shorts.overlap_dedup_threshold == 0.7


def test_prompt_edits_keep_line_breaks_comments_and_the_rest_of_the_file():
    new = patch_persona_text(EXAMPLE, {"editor_prompt": "שורה ראשונה  \n\n  שורה שלישית\n\n"})
    p, errs = validate_persona_text(new)
    assert p and not errs
    assert p.editor_prompt == "שורה ראשונה\n\n  שורה שלישית\n"               # trailing blanks trimmed, inner line breaks and indentation kept
    assert "# 5 = best Hebrew accuracy" in new and p.asr.hotwords == validate_persona_text(EXAMPLE)[0].asr.hotwords


def test_the_prompt_has_a_size_cap_and_an_empty_prompt_is_stored_as_empty():
    p, errs = validate_persona_text(patch_persona_text(EXAMPLE, {"editor_prompt": "א" * (EDITOR_PROMPT_MAX + 500)}))
    assert p and not errs and len(p.editor_prompt) <= EDITOR_PROMPT_MAX
    assert validate_persona_text(patch_persona_text(EXAMPLE, {"editor_prompt": "  "}))[0].editor_prompt == ""


def test_the_prompt_replaces_the_legacy_taste_fields_in_what_the_ai_sees():
    p = validate_persona_text(patch_persona_text(EXAMPLE, {"editor_prompt": "הפרומפט שלי", "red_lines": ["בלי פוליטיקה"]}))[0]
    block = persona_block(p)
    assert block.startswith("הפרומפט שלי") and "בלי פוליטיקה" in block                  # hand-written lists still apply
    assert "פרופיל העורך" not in block and "קהל יעד" not in block                        # the old fields would only contradict it
    legacy = validate_persona_text(patch_persona_text(EXAMPLE, {"editor_prompt": ""}))[0]
    assert "פרופיל העורך" in persona_block(legacy)                                       # no prompt = the previous behaviour, unchanged


@pytest.fixture()
def eng():
    paths.app_dirs().ensure()
    out: list[dict] = []
    e = Engine(out.append)
    return e, out


def persona_events(out):
    return [x for x in out if x["type"] == "persona"]


def test_patch_persona_none_restores_the_shipped_prompt(eng):
    e, out = eng
    e.on_patch_persona(m.PatchPersona(fields={"editor_prompt": "משהו אחר"}))
    assert persona_events(out)[-1]["parsed"]["editor_prompt"].strip() == "משהו אחר"
    e.on_patch_persona(m.PatchPersona(fields={"editor_prompt": None}))
    assert persona_events(out)[-1]["parsed"]["editor_prompt"].strip() == default_editor_prompt()


def test_reading_an_old_persona_never_writes_it_and_it_keeps_the_legacy_behaviour(eng):
    import io

    from ruamel.yaml import YAML

    e, out = eng
    y = YAML()
    y.allow_unicode = True
    doc = y.load(EXAMPLE)
    del doc["editor_prompt"]
    doc["audience"] = "יזמים צעירים"
    buf = io.StringIO()
    y.dump(doc, buf)
    target = paths.app_dirs().profiles / "editorial_persona.yaml"
    target.write_text(buf.getvalue(), encoding="utf-8")
    before = target.read_bytes()
    e.on_get_persona(m.GetPersona(scope="app"))
    assert target.read_bytes() == before                                                   # a GET never rewrites the editor's file
    parsed = persona_events(out)[-1]["parsed"]
    assert parsed["editor_prompt"] == "" and parsed["audience"] == "יזמים צעירים"
    assert "יזמים צעירים" in persona_block(validate_persona_text(buf.getvalue())[0])      # her own fields still drive the prompt
    e.on_patch_persona(m.PatchPersona(fields={"editor_prompt": ""}))                        # an explicitly empty prompt stays empty
    e.on_get_persona(m.GetPersona(scope="app"))
    assert persona_events(out)[-1]["parsed"]["editor_prompt"] == ""


def test_only_whitelisted_fields_are_patchable_and_the_prompt_is_one_of_them(eng):
    e, _ = eng
    with pytest.raises(EngineError):
        e.on_patch_persona(m.PatchPersona(fields={"llm.provider": "anthropic"}))
    with pytest.raises(EngineError):
        e.on_patch_persona(m.PatchPersona(fields={"show.hosts": []}))
