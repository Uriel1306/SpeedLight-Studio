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
    assert app.invoke("api_key_status", {}) == {"gemini": False, "anthropic": False}
    app.invoke("set_api_key", {"provider": "anthropic", "key": "sk-ant-abc"})
    again = ds.App(0)                                                                   # "restart"
    assert again.invoke("api_key_status", {}) == {"gemini": False, "anthropic": True}
    assert again.engine.keys["anthropic"] == "sk-ant-abc"
    again.invoke("delete_api_key", {"provider": "anthropic"})
    assert ds.App(0).invoke("api_key_status", {}) == {"gemini": False, "anthropic": False}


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
