"""M17: the dev server remembers API keys across restarts (outside the repo, sealed on Windows) without weakening the privacy switch."""
from __future__ import annotations

import json
import sys

import pytest

from podcast_engine import devserver as ds
from podcast_engine.core import dev_secrets, paths
from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence.llm_client import make_client


def test_keys_round_trip_and_the_file_never_contains_the_plain_key_on_windows():
    dev_secrets.save({"gemini": "AIza-secret-123", "anthropic": None, "other": "x"})
    assert dev_secrets.load() == {"gemini": "AIza-secret-123"}
    text = dev_secrets.path().read_text(encoding="utf-8")
    assert dev_secrets.path().is_relative_to(paths.app_dirs().root)                    # app data, not the repository
    if sys.platform == "win32":
        assert "AIza-secret-123" not in text and json.loads(text)["enc"] == "dpapi"
    dev_secrets.save({})
    assert not dev_secrets.path().exists() and dev_secrets.load() == {}


def test_a_damaged_file_means_no_keys_not_a_crash():
    dev_secrets.path().parent.mkdir(parents=True, exist_ok=True)
    dev_secrets.path().write_text("{not json", encoding="utf-8")
    assert dev_secrets.load() == {}
    dev_secrets.path().write_text(json.dumps({"v": 1, "enc": "dpapi", "data": "AAAA"}), encoding="utf-8")
    assert dev_secrets.load() == {}


def test_a_dev_server_restart_remembers_the_key_and_delete_forgets_it():
    app = ds.App(0)
    assert app.invoke("api_key_status", {}) == {"gemini": False, "anthropic": False, "gemini_keys": []}
    app.invoke("set_api_key", {"provider": "anthropic", "key": "sk-ant-abc"})
    again = ds.App(0)                                                                   # "restart"
    assert again.invoke("api_key_status", {}) == {"gemini": False, "anthropic": True, "gemini_keys": []}
    assert again.engine.keys["anthropic"] == "sk-ant-abc"
    again.invoke("delete_api_key", {"provider": "anthropic"})
    assert ds.App(0).invoke("api_key_status", {}) == {"gemini": False, "anthropic": False, "gemini_keys": []}


def test_a_remembered_key_never_overrides_the_local_only_switch():
    dev_secrets.save({"gemini": "AIza-secret-123"})
    keys = ds.App(0).engine.keys
    client = make_client("gemini", "gemini-3.8-flash", allow_cloud=False, keys=keys, cache_dir=None)
    from podcast_engine.intelligence import auto_edit as ae
    with pytest.raises(EngineError) as e:
        client.generate("s", "u", ae.WindowPlan)
    assert e.value.code == "E_LOCAL_ONLY"


def test_a_refreshed_browser_tab_is_told_the_workspace_the_server_already_has():
    hub = ds.Hub()
    hub.send({"type": "hello"})
    hub.send({"type": "workspace_info", "path": "C:/ws"})
    q = hub.subscribe()                                                                 # a new tab / a refresh
    assert [q.get_nowait()["type"], q.get_nowait()["type"]] == ["hello", "workspace_info"]


# ------------------------------------------------------------------ dynamic gemini_keys list
def _engine(monkeypatch):
    from podcast_engine.ipc.handlers import Engine

    monkeypatch.setattr(Engine, "_discover_models_async", lambda self, keys: None)
    return Engine(lambda _x: None)


def test_legacy_fields_migrate_to_the_active_list_without_wiping(monkeypatch):
    from podcast_engine.models import ipc as m

    e = _engine(monkeypatch)
    e.on_set_api_keys(m.SetApiKeys(gemini_free_api_key="FREE-1234", gemini_paid_api_key="PAID-5678"))
    assert [(k["id"], k["tier"], k["key"]) for k in e.active_gemini_keys()] == [("legacy-free", "free", "FREE-1234"), ("legacy-paid", "paid", "PAID-5678")]
    e.on_set_api_keys(m.SetApiKeys(gemini_api_key="OLD-9999"))                           # untyped legacy: flagged, billed by model name as before
    (k,) = e.active_gemini_keys()
    assert (k["id"], k["key"], k.get("legacy")) == ("legacy", "OLD-9999", "1") and e.keys["gemini"] == "OLD-9999"


def test_gemini_keys_list_wins_and_mirrors_legacy_slots(monkeypatch):
    from podcast_engine.models import ipc as m

    e = _engine(monkeypatch)
    e.on_set_api_keys(m.SetApiKeys(gemini_api_key="OLD-9999", gemini_keys=[m.GeminiKeyEntry(id="a", key=" KA-1111 ", tier="free", label="main"),
                                                                           m.GeminiKeyEntry(id="b", key="KB-2222", tier="paid")]))
    assert (e.keys["gemini"], e.keys["gemini_free"], e.keys["gemini_paid"]) == (None, "KA-1111", "KB-2222")
    assert [k["id"] for k in e.active_gemini_keys()] == ["a", "b"]


def test_an_empty_key_entry_is_rejected_and_nothing_is_changed(monkeypatch):
    from podcast_engine.models import ipc as m

    e = _engine(monkeypatch)
    with pytest.raises(EngineError) as ei:
        e.on_set_api_keys(m.SetApiKeys(gemini_keys=[m.GeminiKeyEntry(id="a", key="  ", tier="free")]))
    assert ei.value.code == "E_INVALID_ARGUMENT" and e.active_gemini_keys() == []


def test_anthropic_alone_is_a_valid_save(monkeypatch):
    from podcast_engine.models import ipc as m

    e = _engine(monkeypatch)
    e.on_set_api_keys(m.SetApiKeys(anthropic_api_key="sk-ant-abc"))
    assert e.keys["anthropic"] == "sk-ant-abc" and e.active_gemini_keys() == []


def test_api_key_status_exposes_masked_metadata_only_and_survives_restart(monkeypatch):
    from podcast_engine.models import ipc as m

    app = ds.App(0)
    monkeypatch.setattr(type(app.engine), "_discover_models_async", lambda self, keys: None)
    app.engine.on_set_api_keys(m.SetApiKeys(gemini_keys=[m.GeminiKeyEntry(id="a", key="AIza-SECRET-1234", tier="paid", label="work")]))
    app._persist_keys()
    for a in (app, ds.App(0)):                                                           # live and after a "restart"
        status = a.invoke("api_key_status", {})
        assert status["gemini_keys"] == [{"id": "a", "tier": "paid", "label": "work", "last4": "1234", "cap_ils": None}]
        assert "SECRET" not in json.dumps(status)
    assert "SECRET" not in dev_secrets.path().read_text(encoding="utf-8") or sys.platform != "win32"
    dev_secrets.save({})
