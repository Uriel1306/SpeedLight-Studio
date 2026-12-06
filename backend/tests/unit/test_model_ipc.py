"""IPC `list_models` / `test_model`: runs off the dispatcher thread, honours per-project privacy, never echoes the key."""
from __future__ import annotations

import json
import threading
import time

import pytest

from podcast_engine.intelligence import llm_client as lc
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.workspace import projects

from test_llm_client import GEMINI_RAW


@pytest.fixture
def eng(monkeypatch):
    lc._MODEL_CACHE.clear()
    calls = {"list": 0, "call": 0}
    monkeypatch.setattr(lc.GeminiClient, "_list_raw", lambda self: calls.__setitem__("list", calls["list"] + 1) or GEMINI_RAW)
    monkeypatch.setattr(lc.GeminiClient, "_call", lambda self, s, u, schema: calls.__setitem__("call", calls["call"] + 1) or '{"ok": true}')
    out: list[dict] = []
    e = Engine(out.append)
    e.keys["gemini"] = "STORED-KEY-999"
    return e, out, calls


def wait(out, typ, n=1, t=5.0):
    end = time.time() + t
    while time.time() < end:
        got = [x for x in out if x["type"] == typ]
        if len(got) >= n:
            return got[-1]
        time.sleep(0.01)
    raise AssertionError(f"no {typ}: {out}")


def test_list_models_event_and_cache_and_refresh(eng):
    e, out, calls = eng
    e.handle(m.ListModels(id="a", provider="gemini"))
    ev = wait(out, "models")
    assert ev["re"] == "a" and [i["id"] for i in ev["items"]] == ["gemini-3.8-flash", "gemini-3.8-pro"] and ev["items"][0]["input_token_limit"] == 1048576
    e.handle(m.ListModels(id="b", provider="gemini"))
    wait(out, "models", 2)
    assert calls["list"] == 1
    e.handle(m.ListModels(id="c", provider="gemini", force_refresh=True))
    wait(out, "models", 3)
    assert calls["list"] == 2


def test_test_model_event_uses_typed_key_and_never_echoes_it(eng):
    e, out, calls = eng
    e.handle(m.TestModel(id="t", provider="gemini", model_id="gemini-3.8-flash", api_key="TYPED-KEY-123"))
    ev = wait(out, "model_test")
    assert ev["ok"] and ev["model_id"] == "gemini-3.8-flash" and ev["latency_ms"] is not None and ev["message_he"].startswith("המודל זמין ותקין")
    blob = json.dumps(out, ensure_ascii=False)
    assert "TYPED-KEY-123" not in blob and "STORED-KEY-999" not in blob
    assert e.keys["gemini"] == "STORED-KEY-999"                       # a tested key is not adopted or persisted


def test_test_model_failure_is_a_result_not_a_crash(eng, monkeypatch):
    e, out, _ = eng

    def boom(self, s, u, schema):
        raise lc.TransportError(401)
    monkeypatch.setattr(lc.GeminiClient, "_call", boom)
    e.handle(m.TestModel(id="t", provider="gemini", model_id="gemini-3.8-flash"))
    ev = wait(out, "model_test")
    assert ev["ok"] is False and ev["error_code"] == "E_API_AUTH" and ev["message_he"]


def test_local_only_project_blocks_discovery_and_test(eng, tmp_path):
    e, out, calls = eng
    root = tmp_path / "ס"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פ")
    projects.update_meta(pdir, None, False)
    e.handle(m.ListModels(id="a", provider="gemini", project_dir=str(pdir)))
    assert wait(out, "error")["code"] == "E_LOCAL_ONLY"
    e.handle(m.TestModel(id="b", provider="gemini", model_id="gemini-3.8-flash", project_dir=str(pdir)))
    ev = wait(out, "model_test")
    assert ev["ok"] is False and ev["error_code"] == "E_LOCAL_ONLY" and calls == {"list": 0, "call": 0}


def test_missing_key_and_hostile_model_id(eng):
    e, out, _ = eng
    e.keys["gemini"] = None
    e.handle(m.ListModels(id="a", provider="gemini"))
    assert wait(out, "error")["code"] == "E_API_KEY_MISSING"
    e.handle(m.TestModel(id="b", provider="gemini", model_id="x/../../y; rm -rf"))
    assert [x for x in out if x["type"] == "error"][-1]["code"] == "E_INVALID_ARGUMENT"


def test_a_slow_provider_does_not_block_the_dispatcher(eng, monkeypatch):
    e, out, _ = eng
    gate = threading.Event()
    monkeypatch.setattr(lc.GeminiClient, "_list_raw", lambda self: gate.wait(5) and GEMINI_RAW)
    e.handle(m.ListModels(id="a", provider="gemini"))
    e.handle(m.Ping(id="p"))
    assert wait(out, "pong")["re"] == "p" and not [x for x in out if x["type"] == "models"]
    gate.set()
    wait(out, "models")
