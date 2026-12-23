"""dev-server: loopback only, Host/Origin guards, Range (206) media inside a connected workspace, SSE events, keys never echoed."""
from __future__ import annotations

import http.client
import json
import threading
import time

import pytest

from podcast_engine import devserver as ds


@pytest.fixture()
def srv(tmp_path):
    server, app = ds.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "סביבה"
    root.mkdir()
    app.engine.connected.append(root)
    (root / "v.mp4").write_bytes(bytes(range(256)) * 40)                    # 10240 bytes
    (root / "secret.txt").write_text("nope", encoding="utf-8")
    outside = tmp_path / "out.mp4"
    outside.write_bytes(b"x" * 10)
    yield server, app, root, outside
    server.shutdown()
    server.server_close()


def req(app, method, path, body=None, headers=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
    h = {"Host": host or f"127.0.0.1:{app.port}", **(headers or {})}
    if body is not None:
        body = json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    return r, data


def test_binds_loopback_only_and_has_no_host_option(srv):
    server, app, *_ = srv
    assert server.server_address[0] == "127.0.0.1" and ds.BIND_HOST == "127.0.0.1"
    import inspect
    assert "0.0.0.0" not in inspect.getsource(ds).replace('"0.0.0.0"', "").replace("never 0.0.0.0", "")


def test_host_and_origin_guards(srv):
    _, app, *_ = srv
    assert req(app, "GET", "/health")[0].status == 200
    assert req(app, "GET", "/health", host="evil.example:80")[0].status == 403        # DNS rebinding
    assert req(app, "GET", "/health", headers={"Origin": "https://evil.example"})[0].status == 403
    r, _ = req(app, "GET", "/health", headers={"Origin": "http://localhost:5173"})
    assert r.status == 200 and r.getheader("Access-Control-Allow-Origin") == "http://localhost:5173"
    assert req(app, "POST", "/send", headers={"Content-Type": "text/plain"})[0].status in (400, 415)


def test_media_ranges(srv):
    _, app, root, outside = srv
    p = "/media?path=" + str(root / "v.mp4").replace("\\", "/").replace(" ", "%20")
    from urllib.parse import quote
    p = "/media?path=" + quote(str(root / "v.mp4"))
    r, d = req(app, "GET", p)
    assert r.status == 200 and len(d) == 10240 and r.getheader("Accept-Ranges") == "bytes"
    r, d = req(app, "GET", p, headers={"Range": "bytes=100-199"})
    assert r.status == 206 and d == (bytes(range(256)) * 40)[100:200] and r.getheader("Content-Range") == "bytes 100-199/10240"
    r, d = req(app, "GET", p, headers={"Range": "bytes=10200-"})
    assert r.status == 206 and len(d) == 40
    r, d = req(app, "GET", p, headers={"Range": "bytes=-50"})
    assert r.status == 206 and len(d) == 50 and r.getheader("Content-Range") == "bytes 10190-10239/10240"
    r, _ = req(app, "GET", p, headers={"Range": "bytes=99999-"})
    assert r.status == 416 and r.getheader("Content-Range") == "bytes */10240"
    assert req(app, "GET", p, headers={"Range": "bytes=abc"})[0].status == 416
    r, d = req(app, "HEAD", p, headers={"Range": "bytes=0-9"})
    assert r.status == 206 and d == b""


def test_media_is_scoped_to_the_connected_workspace_and_to_media_types(srv):
    from urllib.parse import quote
    _, app, root, outside = srv
    assert req(app, "GET", "/media?path=" + quote(str(outside)))[0].status == 404                 # outside the workspace
    assert req(app, "GET", "/media?path=" + quote(str(root / "secret.txt")))[0].status == 404     # not a media type
    assert req(app, "GET", "/media?path=" + quote(str(root / ".." / "out.mp4")))[0].status == 404  # traversal
    assert req(app, "GET", "/media?path=")[0].status == 404


def test_parse_range_unit():
    assert ds.parse_range(None, 100) is None and ds.parse_range("bytes=0-999", 100) == (0, 99)
    assert ds.parse_range("bytes=5-", 100) == (5, 99) and ds.parse_range("bytes=-10", 100) == (90, 99)
    assert ds.parse_range("bytes=50-10", 100) == "bad" and ds.parse_range("bytes=-", 100) == "bad"
    assert ds.parse_range("bytes=0-1,5-6", 100) is None


def test_keys_stay_in_memory_and_status_is_boolean(srv, tmp_path, capfd):
    _, app, *_ = srv
    r, d = req(app, "POST", "/invoke", {"cmd": "set_api_key", "args": {"provider": "gemini", "key": "AIza-SECRET-123"}})
    assert r.status == 200 and b"SECRET" not in d
    r, d = req(app, "POST", "/invoke", {"cmd": "api_key_status"})
    res = json.loads(d)["result"]
    assert (res["gemini"], res["anthropic"]) == (True, False) and res["gemini_keys"] == [{"id": "legacy", "tier": "free", "label": "", "last4": "-123", "cap_ils": None}] and b"SECRET" not in d
    out = capfd.readouterr()
    assert "SECRET" not in out.out + out.err
    assert "AIza-SECRET-123" not in "".join(p.read_text(errors="ignore") for p in tmp_path.rglob("*") if p.is_file())
    assert req(app, "POST", "/invoke", {"cmd": "rm -rf"})[0].status == 400


def test_send_routes_commands_and_events_arrive_over_sse(srv):
    _, app, *_ = srv
    c = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
    c.request("GET", "/events", headers={"Host": f"127.0.0.1:{app.port}"})
    r = c.getresponse()
    assert r.status == 200 and r.getheader("Content-Type").startswith("text/event-stream")
    first = r.fp.readline().decode("utf-8")
    assert first.startswith("data: ") and json.loads(first[6:])["type"] == "hello"
    r2, _ = req(app, "POST", "/send", {"v": 1, "type": "ping", "id": "p1"})
    assert r2.status == 200
    end = time.time() + 5
    got = None
    while time.time() < end and got is None:
        line = r.fp.readline().decode("utf-8")
        if line.startswith("data: ") and json.loads(line[6:]).get("type") == "pong":
            got = json.loads(line[6:])
    assert got and got["re"] == "p1"
    assert req(app, "POST", "/send", {"type": "nonsense"})[0].status == 400
    assert req(app, "POST", "/send", {"type": "run_pipeline", "id": "x", "project_dir": "/nope"})[0].status in (200, 400)
    c.close()


def test_only_the_ui_origins_are_trusted_and_head_has_no_body(srv):
    _, app, *_ = srv
    assert req(app, "GET", "/health", headers={"Origin": "http://localhost:3000"})[0].status == 403          # another local dev app
    assert req(app, "GET", "/health", headers={"Origin": "http://127.0.0.1:5173"})[0].status == 200
    r, d = req(app, "HEAD", "/health")
    assert r.status == 200 and d == b""
    assert ds.parse_range("items=0-1", 100) is None


from pydantic import BaseModel
from podcast_engine.core.errors import EngineError


class P(BaseModel):
    x: int = 1


def test_free_auto_keeps_full_retries_on_the_last_model_and_falls_back_on_overload():
    from podcast_engine.intelligence import llm_client as lc

    made = []

    class I:
        def __init__(self, m):
            self.model, self.calls, self.max_retries = m, 0, 5
            made.append(self)

        def set_sleep(self, f):
            pass

        def list_models(self, force_refresh=False):
            return [lc.ModelInfo(id="gemini-3-flash", display_name="a"), lc.ModelInfo(id="gemini-3-flash-lite", display_name="b")]

        def generate(self, s, u, schema, *, cache=True):
            if self.model == "gemini-3-flash":
                raise EngineError("E_API_OVERLOADED")
            self.calls = 1
            return schema()

    c = lc.FreeAutoClient(lambda m: I(m), seed_model="gemini-3-flash", pacing_sec=0)
    c.generate("s", "u", P)
    by = {i.model: i.max_retries for i in made if i.model.endswith("lite")}
    assert by["gemini-3-flash-lite"] == 5 and c.model == "gemini-3-flash-lite"


def test_stalled_sse_client_is_dropped_without_blocking_the_engine():
    hub = ds.Hub()
    slow, fast = hub.subscribe(), hub.subscribe()
    t0 = time.monotonic()
    for i in range(5001):
        hub.send({"type": "log", "i": i})
        fast.get_nowait() if fast.qsize() > 100 else None            # a healthy tab keeps draining
    assert time.monotonic() - t0 < 5
    assert getattr(slow, "dead", False) and slow not in hub.subs and fast in hub.subs
    hub.unsubscribe(slow)                                             # idempotent when the handler cleans up afterwards


# ---- set_gemini_keys: merge by id, delete, reject, masked status, Anthropic-only
def _invoke(app, cmd, args=None):
    return req(app, "POST", "/invoke", {"cmd": cmd, "args": args or {}})


def _status(app):
    r, d = _invoke(app, "api_key_status")
    assert b"SECRET" not in d                                   # never a raw key in the status
    return json.loads(d)["result"]


def test_set_gemini_keys_keeps_an_omitted_key_and_persists_the_merge(srv):
    from podcast_engine.core import dev_secrets

    _, app, *_ = srv
    first = [{"id": "a", "tier": "free", "label": "א", "key": "SECRET-AAAA-1111"}, {"id": "b", "tier": "paid", "label": "ב", "key": "SECRET-BBBB-2222"}]
    assert _invoke(app, "set_gemini_keys", {"entries": first})[0].status == 200
    for blank in (None, "", "   "):                             # omitted / None / whitespace-only key on a known id: the secret stays
        row = {"id": "a", "tier": "paid", "label": "חדש"} if blank is None else {"id": "a", "tier": "paid", "label": "חדש", "key": blank}
        assert _invoke(app, "set_gemini_keys", {"entries": [row, first[1]]})[0].status == 200
    assert [e["key"] for e in app.engine.gemini_entries] == ["SECRET-AAAA-1111", "SECRET-BBBB-2222"]
    assert app.engine.gemini_entries[0]["tier"] == "paid" and app.engine.gemini_entries[0]["label"] == "חדש"
    assert [e["key"] for e in dev_secrets.load()["gemini_keys"]] == ["SECRET-AAAA-1111", "SECRET-BBBB-2222"]      # saved for the next restart
    assert _status(app)["gemini_keys"] == [{"id": "a", "tier": "paid", "label": "חדש", "last4": "1111", "cap_ils": None}, {"id": "b", "tier": "paid", "label": "ב", "last4": "2222", "cap_ils": None}]


def test_set_gemini_keys_deletes_omitted_entries_and_invalidates_their_model_cache(srv):
    from podcast_engine.core import dev_secrets
    from podcast_engine.intelligence import llm_client as lc

    _, app, *_ = srv
    both = [{"id": "a", "tier": "free", "label": "", "key": "SECRET-AAAA-1111"}, {"id": "b", "tier": "free", "label": "", "key": "SECRET-BBBB-2222"}]
    _invoke(app, "set_gemini_keys", {"entries": both})
    seen = []
    orig = lc.invalidate_model_cache
    lc.invalidate_model_cache = lambda provider=None, key=None: seen.append((provider, key))
    try:
        assert _invoke(app, "set_gemini_keys", {"entries": [{"id": "a", "tier": "free", "label": ""}]})[0].status == 200
    finally:
        lc.invalidate_model_cache = orig
    assert seen == [("gemini", "SECRET-BBBB-2222")]            # only the removed key's cached list
    assert [e["id"] for e in app.engine.gemini_entries] == ["a"]
    assert [e["id"] for e in dev_secrets.load()["gemini_keys"]] == ["a"]
    assert _invoke(app, "set_gemini_keys", {"entries": []})[0].status == 200          # every Gemini row removed
    assert app.engine.gemini_entries == [] and not app.engine.keys.get("gemini_free") and "gemini_keys" not in dev_secrets.load()
    assert _status(app)["gemini_keys"] == []


def test_set_gemini_keys_rejects_a_new_id_without_a_key_in_hebrew_and_changes_nothing(srv):
    _, app, *_ = srv
    _invoke(app, "set_gemini_keys", {"entries": [{"id": "a", "tier": "free", "label": "", "key": "SECRET-AAAA-1111"}]})
    for bad in ({"id": "n", "tier": "free", "label": ""}, {"id": "n", "tier": "free", "label": "", "key": "  "}, {"id": "n", "tier": "free", "label": "", "key": None}):
        r, d = _invoke(app, "set_gemini_keys", {"entries": [{"id": "a", "tier": "free", "label": ""}, bad]})
        assert r.status == 400 and "מפתח Gemini ריק" in json.loads(d)["message"]
    assert [e["id"] for e in app.engine.gemini_entries] == ["a"]
    assert _invoke(app, "set_gemini_keys", {"entries": [{"id": "x", "tier": "gold", "label": "", "key": "k"}]})[0].status == 400
    assert _invoke(app, "set_gemini_keys", {"entries": "nope"})[0].status == 400


def test_anthropic_only_save_still_works_and_survives_gemini_list_changes(srv):
    _, app, *_ = srv
    assert _invoke(app, "set_api_key", {"provider": "anthropic", "key": "sk-ant-SECRET"})[0].status == 200
    st = _status(app)
    assert st["anthropic"] is True and st["gemini_keys"] == []
    _invoke(app, "set_gemini_keys", {"entries": [{"id": "a", "tier": "free", "label": "", "key": "SECRET-AAAA-1111"}]})
    _invoke(app, "set_gemini_keys", {"entries": []})
    assert _status(app)["anthropic"] is True and app.engine.keys["anthropic"] == "sk-ant-SECRET"


def test_delete_gemini_clears_typed_list_slots_cache_and_persists(srv):
    from podcast_engine.core import dev_secrets
    from podcast_engine.intelligence import llm_client as lc

    _, app, *_ = srv
    _invoke(app, "set_api_key", {"provider": "anthropic", "key": "sk-ant-SECRET"})
    _invoke(app, "set_gemini_keys", {"entries": [{"id": "a", "tier": "free", "label": "", "key": "SECRET-AAAA-1111"}, {"id": "b", "tier": "paid", "label": "", "key": "SECRET-BBBB-2222"}]})
    seen = []
    orig = lc.invalidate_model_cache
    lc.invalidate_model_cache = lambda provider=None, key=None: seen.append((provider, key))
    try:
        assert _invoke(app, "delete_api_key", {"provider": "gemini"})[0].status == 200
    finally:
        lc.invalidate_model_cache = orig
    assert sorted(seen) == [("gemini", "SECRET-AAAA-1111"), ("gemini", "SECRET-BBBB-2222")]
    assert app.engine.gemini_entries == [] and not any(app.engine.keys.get(k) for k in ("gemini", "gemini_free", "gemini_paid"))
    saved = dev_secrets.load()
    assert "gemini_keys" not in saved and saved.get("anthropic") == "sk-ant-SECRET"
    st = _status(app)
    assert st == {"gemini": False, "anthropic": True, "gemini_keys": []}


def test_set_api_key_rejects_non_gemini_anthropic_providers(srv):
    _, app, *_ = srv
    _invoke(app, "set_api_key", {"provider": "gemini_paid", "key": "SECRET-PAID"})
    assert not app.engine.keys.get("gemini_paid")


def test_list_models_and_test_model_forward_a_typed_key_without_storing_it(srv):
    _, app, *_ = srv
    sent = []
    app.command = lambda c: sent.append(c)
    app.invoke("list_models", {"requestId": "r1", "provider": "gemini", "apiKey": "  typed-1  ", "projectDir": "C:/p"})
    app.invoke("test_model", {"requestId": "r2", "provider": "gemini", "modelId": "m", "api_key": "typed-2"})
    app.invoke("list_models", {"requestId": "r3", "provider": "gemini", "apiKey": "   "})
    app.invoke("test_model", {"requestId": "r4", "provider": "gemini", "modelId": "m", "apiKey": "k" * 513})
    assert sent[0]["api_key"] == "typed-1" and sent[1]["api_key"] == "typed-2"
    assert "api_key" not in sent[2] and "api_key" not in sent[3]
    assert not any(app.engine.keys.get(k) for k in ("gemini", "gemini_free", "gemini_paid")) and app.engine.gemini_entries == []
