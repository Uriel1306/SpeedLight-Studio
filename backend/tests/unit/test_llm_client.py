"""LlmClient: privacy guard, retry/backoff, validation + repair, cache, key hygiene. No network, no SDK."""
from __future__ import annotations

import json
import socket
import sys

import pytest
from pydantic import BaseModel

from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import llm_client as lc
from podcast_engine.intelligence.llm_client import LlmClient, TransportError, make_client


class Out(BaseModel):
    n: int


class Fake(LlmClient):
    provider = "fake"

    def __init__(self, script, **kw):
        super().__init__(**{"allow_cloud": True, "api_key": "SECRET-KEY-123", "model": "m", **kw})
        self.script = list(script)
        self.sleeps: list[float] = []
        self._sleep = self.sleeps.append

    def _call(self, system, user, schema):
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


def test_local_only_raises_before_anything_else(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("socket opened")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    c = Fake(['{"n":1}'], allow_cloud=False, api_key=None)       # no key either: E_LOCAL_ONLY wins over E_API_KEY_MISSING
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out)
    assert ei.value.code == "E_LOCAL_ONLY" and c.calls == 0


def test_local_only_does_not_import_the_sdks(monkeypatch):
    for mod in [m for m in sys.modules if m.split(".")[0] in ("google", "anthropic")]:
        monkeypatch.delitem(sys.modules, mod)
    for prov in ("gemini", "anthropic"):
        c = make_client(prov, "m", allow_cloud=False, keys={prov: "k"}, cache_dir=None)
        with pytest.raises(EngineError) as ei:
            c.generate("s", "u", Out)
        assert ei.value.code == "E_LOCAL_ONLY"
    assert not any(m.split(".")[0] in ("anthropic",) or m.startswith("google.genai") for m in sys.modules)


def test_local_only_blocks_even_a_cached_reply(tmp_path):
    ok = Fake(['{"n":4}'], cache_dir=tmp_path)
    assert ok.generate("s", "u", Out).n == 4
    off = Fake([], cache_dir=tmp_path, allow_cloud=False)
    with pytest.raises(EngineError):
        off.generate("s", "u", Out)


def test_missing_key():
    with pytest.raises(EngineError) as ei:
        Fake(['{"n":1}'], api_key=None).generate("s", "u", Out)
    assert ei.value.code == "E_API_KEY_MISSING"


def test_retry_with_exponential_backoff_then_success():
    c = Fake([TransportError(429), TransportError(503), TransportError(None, network=True), '{"n":7}'])
    assert c.generate("s", "u", Out).n == 7
    assert c.calls == 4 and len(c.sleeps) == 3
    assert c.sleeps[0] >= 1.0 and c.sleeps[1] >= 4.0 and c.sleeps[2] >= 4.0          # 429 starts at 1s; the 503 (2nd attempt) already waits 2*2s


def test_retry_after_header_is_honoured():
    c = Fake([TransportError(429, retry_after=17), '{"n":1}'])
    c.generate("s", "u", Out)
    assert 17 <= c.sleeps[0] <= 17 * 1.25 + 1e-9


def test_rate_limit_gives_up_with_a_typed_error():
    c = Fake([TransportError(429)] * (lc.MAX_RETRIES + 1))
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out)
    assert ei.value.code == "E_API_RATE_LIMIT" and c.calls == lc.MAX_RETRIES + 1
    assert max(c.sleeps) <= lc.MAX_DELAY * 1.25


@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_are_not_retried(status):
    c = Fake([TransportError(status), '{"n":1}'])
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out)
    assert ei.value.code == "E_API_AUTH" and c.calls == 1 and c.sleeps == []


def test_sdk_exception_classification_by_attributes():
    class APIStatusError(Exception):
        status_code = 429

    class ReadTimeout(Exception):
        pass

    assert lc.classify(APIStatusError("x")).status == 429
    assert lc.classify(ReadTimeout("x")).network is True


def test_invalid_output_is_repaired_once():
    c = Fake(["not json", '```json\n{"n":9}\n```'])
    assert c.generate("s", "u", Out).n == 9 and c.calls == 2


def test_invalid_twice_is_a_typed_error():
    c = Fake(["nope", '{"n":"x"}'])
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out)
    assert ei.value.code == "E_LLM_INVALID_OUTPUT"


def test_cache_hit_skips_the_provider_and_dump_has_no_key(tmp_path):
    c = Fake(['{"n":5}'], cache_dir=tmp_path)
    assert c.generate("s", "u", Out).n == 5
    again = Fake([], cache_dir=tmp_path)
    assert again.generate("s", "u", Out).n == 5 and again.calls == 0
    blob = "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.json"))
    assert "SECRET-KEY-123" not in blob and "SECRET-KEY-123" not in repr(c)
    assert Fake(['{"n":6}'], cache_dir=tmp_path).generate("s", "u2", Out).n == 6      # different prompt -> different key


def test_a_fresh_client_skips_the_saved_reply_but_saves_the_new_one(tmp_path):
    Fake(['{"n":5}'], cache_dir=tmp_path).generate("s", "u", Out)
    fresh = Fake(['{"n":9}'], cache_dir=tmp_path)
    fresh.fresh = True
    assert fresh.generate("s", "u", Out).n == 9 and fresh.calls == 1
    normal = Fake([], cache_dir=tmp_path)
    assert normal.fresh is False and normal.generate("s", "u", Out).n == 9 and normal.calls == 0


def test_corrupt_cache_entry_is_ignored(tmp_path):
    c = Fake(['{"n":5}'], cache_dir=tmp_path)
    c.generate("s", "u", Out)
    for p in tmp_path.glob("*.json"):
        p.write_text("{broken", encoding="utf-8")
    assert Fake(['{"n":8}'], cache_dir=tmp_path).generate("s", "u", Out).n == 8


def test_unknown_provider():
    with pytest.raises(EngineError) as ei:
        make_client("openai", "m", allow_cloud=True, keys={}, cache_dir=None)
    assert ei.value.code == "E_INVALID_ARGUMENT"


def test_error_details_never_contain_the_key():
    c = Fake([TransportError(429, "boom SECRET-KEY-123")] * (lc.MAX_RETRIES + 1))
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out)
    assert "SECRET-KEY-123" not in json.dumps(ei.value.to_payload(), ensure_ascii=False)


# ------------------------------------------------------------------------------------------- live model discovery
GEMINI_RAW = [
    {"id": "models/gemini-3.8-flash", "display_name": "Gemini 3.8 Flash", "input": 1048576, "output": 65536, "actions": ["generateContent", "countTokens"]},
    {"id": "models/gemini-3.8-pro", "display_name": "Gemini 3.8 Pro", "input": 2000000, "output": 65536, "actions": ["generateContent"]},
    {"id": "models/text-embedding-004", "display_name": "Embedding", "input": 2048, "output": 1, "actions": ["embedContent"]},
    {"id": "models/gemini-embedding-001", "display_name": "Gemini Embedding", "input": 2048, "output": 1, "actions": ["embedContent"]},
    {"id": "models/imagen-4.0-generate", "display_name": "Imagen", "input": 480, "output": 8, "actions": ["predict"]},
    {"id": "models/gemini-3.8-flash-image", "display_name": "Flash Image", "input": 1000, "output": 1000, "actions": ["generateContent"]},
    {"id": "models/veo-3.0-generate", "display_name": "Veo", "input": 480, "output": 8, "actions": ["predictLongRunning"]},
    {"id": "models/gemini-3.8-flash-preview-tts", "display_name": "TTS", "input": 8000, "output": 16000, "actions": ["generateContent"]},
    {"id": "models/gemini-3.8-flash-live", "display_name": "Live", "input": 8000, "output": 8000, "actions": ["bidiGenerateContent"]},
    {"id": "models/gemma-3-27b-it", "display_name": "Gemma", "input": 131072, "output": 8192, "actions": ["generateContent"]},
    {"id": "models/aqa", "display_name": "AQA", "input": 7168, "output": 1024, "actions": ["generateAnswer"]},
]
ANTHROPIC_RAW = [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5"}, {"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"},
                 {"id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5"}, {"id": "voyage-3", "display_name": "embeddings"}]


def test_gemini_list_keeps_text_models_only_with_metadata():
    got = lc.filter_models("gemini", GEMINI_RAW)
    assert [m.id for m in got] == ["gemini-3.8-flash", "gemini-3.8-pro"]
    assert got[0].display_name == "Gemini 3.8 Flash" and got[0].input_token_limit == 1048576 and got[0].output_token_limit == 65536


def test_anthropic_list_keeps_claude_text_models():
    got = lc.filter_models("anthropic", ANTHROPIC_RAW)
    assert [m.id for m in got] == ["claude-haiku-5-5", "claude-opus-5-5", "claude-sonnet-5-5"] and got[0].input_token_limit is None


def test_hostile_model_ids_are_dropped():
    got = lc.filter_models("gemini", [{"id": "models/gemini-a/../../etc", "actions": ["generateContent"]},
                                      {"id": "gemini-b;rm", "actions": ["generateContent"]},
                                      {"id": "gemini-ok", "actions": ["generateContent"]}])
    assert [m.id for m in got] == ["gemini-ok"]


class Listing(Fake):
    def _list_raw(self):
        self.listed = getattr(self, "listed", 0) + 1
        return GEMINI_RAW


def test_list_is_cached_per_session_until_force_refresh():
    lc._MODEL_CACHE.clear()
    c = Listing([])
    c.provider = "gemini"
    a = c.list_models()
    assert len(a) == 2 and c.list_models() and c.listed == 1
    c.list_models(force_refresh=True)
    assert c.listed == 2
    other = Listing([], api_key="ANOTHER-KEY")
    other.provider = "gemini"
    other.list_models()
    assert other.listed == 1                                           # a different key is a different cache entry
    assert "SECRET" not in repr(list(lc._MODEL_CACHE.keys()))


def test_list_models_respects_local_only_and_missing_key():
    lc._MODEL_CACHE.clear()
    with pytest.raises(EngineError) as ei:
        Listing([], allow_cloud=False).list_models()
    assert ei.value.code == "E_LOCAL_ONLY"
    with pytest.raises(EngineError) as ei:
        Listing([], api_key=None).list_models()
    assert ei.value.code == "E_API_KEY_MISSING"


def test_verify_model_ok_reports_latency_and_uses_a_structured_call():
    c = Fake(['{"ok": true}'])
    r = lc.verify_model(c)
    assert r.ok and r.latency_ms is not None and r.message_he.startswith("המודל זמין ותקין (") and r.message_he.endswith("ms)")
    assert c.max_output_tokens == 1024 and c.max_retries == 1


@pytest.mark.parametrize("err,code", [(TransportError(401), "E_API_AUTH"), (TransportError(404), "E_API_MODEL_UNAVAILABLE"),
                                      (TransportError(400), "E_API_BAD_REQUEST"), (TransportError(429), "E_API_RATE_LIMIT")])
def test_verify_model_maps_provider_failures_to_hebrew(err, code):
    c = Fake([err, err])
    r = lc.verify_model(c)
    assert not r.ok and r.error_code == code and r.message_he and "SECRET-KEY-123" not in r.message_he


def test_verify_model_detects_a_model_without_json_support():
    r = lc.verify_model(Fake(["hello, plain prose", "still prose"]))
    assert not r.ok and r.error_code == "E_LLM_INVALID_OUTPUT"


def test_verify_model_local_only():
    assert lc.verify_model(Fake([], allow_cloud=False)).error_code == "E_LOCAL_ONLY"


def test_missing_sdk_is_its_own_error_not_no_network():
    class NoSdk(Fake):
        def _call(self, system, user, schema):
            raise ModuleNotFoundError("No module named 'google'", name="google")
    with pytest.raises(EngineError) as e:
        NoSdk([]).generate("s", "u", Out)
    assert e.value.code == "E_API_SDK_MISSING"


def test_gemini_invalid_key_400_is_an_auth_error_and_retry_after_is_clamped():
    c = Fake([TransportError(400, "API key not valid. Please pass a valid API key.")])
    with pytest.raises(EngineError) as e:
        c.generate("s", "u", Out)
    assert e.value.code == "E_API_AUTH"
    c2 = Fake([TransportError(429, "slow", retry_after=3600), '{"n":1}'])
    c2.generate("s", "u", Out)
    assert max(c2.sleeps) <= lc.MAX_DELAY * 1.25 + 1e-6


def test_cache_hit_replays_offline_without_a_key_but_never_when_local_only(tmp_path):
    a = Fake(['{"n":1}'], cache_dir=tmp_path)
    a.generate("s", "u", Out)
    b = Fake([], cache_dir=tmp_path, api_key=None)
    assert b.generate("s", "u", Out).n == 1
    with pytest.raises(EngineError) as e:
        Fake([], cache_dir=tmp_path, allow_cloud=False).generate("s", "u", Out)
    assert e.value.code == "E_LOCAL_ONLY"


def test_allow_cloud_can_be_a_live_callable():
    flag = {"on": True}
    c = Fake(['{"n":1}', '{"n":2}'], allow_cloud=lambda: flag["on"])
    assert c.generate("s", "u1", Out).n == 1
    flag["on"] = False
    with pytest.raises(EngineError):
        c.generate("s", "u2", Out)


def test_gemini_list_models_keeps_its_fresh_client_alive_while_paging(monkeypatch):
    class Page:
        def __init__(self, owner):
            self.owner = owner

        def __iter__(self):
            assert not self.owner.closed, "Cannot send a request, as the client has been closed."
            return iter([type("M", (), {"name": "models/gemini-2.5-flash", "display_name": "F", "supported_actions": ["generateContent"]})()])

    made = []

    class FakeClient:
        def __init__(self):
            self.closed = False
            self.models = type("Ms", (), {"list": lambda s: Page(self)})()
            made.append(self)

        def __del__(self):
            self.closed = True

    c = lc.GeminiClient(allow_cloud=True, api_key="K", model="gemini-2.5-flash")
    monkeypatch.setattr(lc.GeminiClient, "_client", lambda self: FakeClient())
    assert [m.id for m in c.list_models(force_refresh=True)] == ["gemini-2.5-flash"]
    c.list_models(force_refresh=True)
    assert len(made) == 2                                           # a fresh client per call


def test_503_after_two_quick_attempts_switches_to_the_next_flash_model():
    class Boom(Exception):
        status_code = 503

    c = Fake([Boom("UNAVAILABLE"), Boom("UNAVAILABLE"), '{"n": 1}'])
    c.fallback_models = ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert c.model == "gemini-2.5-flash" and c.fallback_models == ["gemini-2.5-flash-lite"] and len(c.sleeps) == 1


def test_response_schema_drops_additional_properties_at_every_depth():
    from podcast_engine.models.base import Model          # extra="forbid" -> pydantic emits additionalProperties: false

    class Inner(Model):
        n: int

    class Outer(Model):
        items: list[Inner]
        extra: dict[str, int] = {}

    c = lc.GeminiClient(allow_cloud=True, api_key="K", model="gemini-2.5-flash")
    cfg = c._config("sys", Outer, True)
    text = json.dumps(cfg.response_schema, default=str)
    assert "additionalProperties" not in text and "additional_properties" not in text
    assert lc.strip_additional_properties({"a": {"additionalProperties": False, "b": [{"additional_properties": True, "c": 1}]}}) == {"a": {"b": [{"c": 1}]}}

def test_a_fallback_switch_is_reported_to_the_job_at_once():
    class Boom(Exception):
        status_code = 503

    c = Fake([Boom("UNAVAILABLE"), Boom("UNAVAILABLE"), '{"n": 1}'])
    c.fallback_models = ["gemma-4-31b-it"]
    seen: list[str] = []
    c.on_switch = seen.append
    c.generate("s", "u", Out, cache=False)
    assert seen == ["gemma-4-31b-it"] and c.model == "gemma-4-31b-it"


# --------------------------------------------------------------------------- M24: dynamic discovery, skipping fallback, thinking level
def _models(*ids):
    return [lc.ModelInfo(id=i, display_name=i) for i in ids]


def test_live_models_sort_newest_generation_first_and_free_tier_order_has_no_fixed_list():
    from tests.unit.test_budget import seed_pricing

    seed_pricing({"gemini-4-hydrogen": (1.5, 7.5, True), "gemini-4-carbon": (4.0, 20.0, False), "gemini-3.8-flash": (0.75, 3.75, True),
                  "gemini-3.5-flash-lite": (0.3, 2.5, True)})
    live = _models("gemini-3.5-flash-lite", "gemini-3.8-flash-lite", "gemini-4-carbon", "gemini-3.8-flash", "gemini-4-hydrogen", "gemini-5-new-argon")
    got = lc.sort_models(lc.enrich(live))
    assert [m.generation for m in got] == [5.0, 4.0, 4.0, 3.8, 3.8, 3.5]                                         # Gen 5 > 4 > 3.8 > 3.5, parsed live
    assert [m.id for m in got].index("gemini-3.8-flash") < [m.id for m in got].index("gemini-3.8-flash-lite")      # plain before -lite
    by = {m.id: m for m in got}
    assert by["gemini-4-hydrogen"].free_tier is True and by["gemini-4-carbon"].free_tier is False and by["gemini-5-new-argon"].free_tier is False   # argon: name hint
    assert (by["gemini-4-hydrogen"].input_usd, by["gemini-4-hydrogen"].output_ils) == (1.5, 27.75)
    assert lc.free_tier_order(live) == ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-3.5-flash-lite"]
    assert lc.fallback_chain(live, "models/gemini-3.8-flash") == ["gemini-4-hydrogen", "gemini-3.8-flash-lite", "gemini-3.5-flash-lite"]
    assert [m.id for m in lc.sort_models(lc.enrich(live), free_first=True)][:4] == ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-3.5-flash-lite"]


def test_404_403_zero_quota_and_overload_each_skip_to_the_next_live_model():
    def err(status, msg=""):
        class E(Exception):
            status_code = status

        return E(msg or f"HTTP {status}")

    c = Fake([err(404), err(403), err(429, "RESOURCE_EXHAUSTED quota limit: 0"), err(503), err(504), '{"n": 1}'])
    c.fallback_models = ["m-a", "m-b", "m-c", "m-d"]
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert c.model == "m-d" and c.fallback_models == [] and len(c.sleeps) == 1       # 404/403/limit:0 skip at once; the 1st 503 retries once, the 2nd overload switches
    plain = Fake([err(429, "quota exceeded, retry in 4s"), '{"n": 1}'])             # a normal 429 is a retry, not a skip
    plain.fallback_models = ["m-a"]
    assert plain.generate("s", "u", Out, cache=False).n == 1 and plain.model == "m" and plain.fallback_models == ["m-a"]


def test_free_auto_skips_a_403_paid_only_model():
    class Inner:
        def __init__(self, model):
            self.model, self.calls, self.max_retries = model, 0, 5

        def set_sleep(self, fn):
            pass

        def list_models(self, force_refresh=False):
            return _models("gemini-4-hydrogen", "gemini-3.8-flash")

        def generate(self, system, user, schema, *, cache=True):
            if self.model == "gemini-4-hydrogen":
                raise EngineError("E_API_AUTH", details={"status": 403})
            self.calls = 1
            return schema(n=1)

    seen = []
    c = lc.FreeAutoClient(lambda m: Inner(m), seed_model="gemini-3.8-flash", on_model=seen.append, pacing_sec=0)
    c.set_sleep(lambda s: None)
    assert c.generate("s", "u", Out).n == 1 and seen == ["gemini-4-hydrogen", "gemini-3.8-flash"]


def test_generation_4_models_get_low_thinking_older_ones_do_not():
    new = lc.GeminiClient(allow_cloud=True, api_key="K", model="models/gemini-4-hydrogen")._config("s", Out, True)
    old = lc.GeminiClient(allow_cloud=True, api_key="K", model="gemini-3.8-flash")._config("s", Out, True)
    assert new.thinking_config is not None and str(new.thinking_config.thinking_level).upper().endswith("LOW")
    assert old.thinking_config is None


def test_daily_quota_429_switches_model_immediately_without_sleeping():
    c = Fake([TransportError(429, "RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier"), '{"n":1}'])
    c.fallback_models = ["next-model"]
    assert c.generate("s", "u", Out).n == 1
    assert c.model == "next-model" and c.sleeps == []
    c2 = Fake([TransportError(429, "slow down", retry_after=120), '{"n":2}'])           # long retryDelay = a quota, not a blip
    c2.fallback_models = ["other"]
    assert c2.generate("s", "u", Out).n == 2 and c2.model == "other" and c2.sleeps == []
    c3 = Fake([TransportError(429, "slow down", retry_after=2), '{"n":3}'])               # a short 429 still backs off on the same model
    c3.fallback_models = ["other"]
    assert c3.generate("s", "u", Out).n == 3 and c3.model == "m" and len(c3.sleeps) == 1


def test_hung_call_is_cut_by_the_watchdog_and_reported_as_a_timeout():
    import threading

    gate = threading.Event()

    class Hang(Fake):
        def _call(self, system, user, schema):
            gate.wait(5)
            return '{"n":1}'

    c = Hang([])
    c.max_retries = 0
    c.hard_timeout = 0.05
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out)
    gate.set()
    assert ei.value.code in ("E_API_OVERLOADED", "E_API_NETWORK")


def test_unset_model_resolves_to_the_newest_free_live_model():
    from podcast_engine.intelligence.llm_client import ModelInfo, resolve_model

    class L:
        provider = "gemini"

        def list_models(self):
            return [ModelInfo(id="gemini-9-pro", display_name="p", free_tier=False, generation=9), ModelInfo(id="gemini-8-flash", display_name="f", free_tier=True, generation=8),
                    ModelInfo(id="gemini-7-flash", display_name="g", free_tier=True, generation=7)]

    assert resolve_model("", L()) == "gemini-8-flash" and resolve_model("keep", L()) == "keep"


def test_per_day_quota_without_fallback_fails_fast_and_is_marked_daily():
    c = Fake([TransportError(429, "RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier"), '{"n":1}'])
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out)
    assert ei.value.code == "E_API_DAILY_QUOTA" and ei.value.details.get("daily_quota") is True
    assert c.calls == 1 and c.sleeps == []


def test_per_minute_throttle_emits_calm_hebrew_wait_and_honors_body_retry_delay():
    waits: list[str] = []

    class BodyRetryErr(Exception):
        status_code = 429

        def __str__(self) -> str:
            return "RESOURCE_EXHAUSTED Please retry in 12s. retryDelay: '12s'"

    c = Fake([BodyRetryErr(), '{"n": 7}'])
    c.on_wait = waits.append
    assert c.generate("s", "u", Out).n == 7
    assert c.calls == 2 and len(c.sleeps) == 1 and 12.0 <= c.sleeps[0] <= 15.0
    assert waits and "מכסת הדקה של Gemini התמלאה זמנית" in waits[0]


def test_atomic_llm_cache_dump_survives_interruption_for_resume(tmp_path):
    c1 = Fake(['{"n": 1}', TransportError(429, "PerDay")], cache_dir=tmp_path)
    assert c1.generate("s", "win-1", Out).n == 1
    with pytest.raises(EngineError) as ei:
        c1.generate("s", "win-2", Out)
    assert ei.value.code == "E_API_DAILY_QUOTA"

    # Resume on fresh client: win-1 loads straight from atomic cache (0 calls), only win-2 calls API
    c2 = Fake(['{"n": 2}'], cache_dir=tmp_path)
    assert c2.generate("s", "win-1", Out).n == 1 and c2.calls == 0
    assert c2.generate("s", "win-2", Out).n == 2 and c2.calls == 1


def test_free_rotation_skips_a_model_the_zero_cap_gate_refuses():
    class Inner(Fake):
        def __init__(self, model):
            super().__init__(['{"n":5}'], model=model)

        def _call(self, system, user, schema):
            if self.model == "gemini-3.7-flash":
                raise EngineError("E_BUDGET_CAP_REACHED", details={"cap_ils": 0.0, "model": self.model})
            return super()._call(system, user, schema)

    c = lc.FreeAutoClient(lambda m: Inner(m), seed_model="gemini-3.7-flash", pacing_sec=0)
    c._order = ["gemini-3.7-flash", "gemini-3.6-flash"]
    assert c.generate("s", "u", Out).n == 5 and c.model == "gemini-3.6-flash"


def test_free_auto_seed_fallback_when_list_models_fails_without_name_error():
    class Flaky(Fake):
        def list_models(self, force_refresh=False):
            raise EngineError("E_API_OVERLOADED")

    c = lc.FreeAutoClient(lambda m: Flaky(['{"n": 4}'], model=m), seed_model="gemini-3.8-flash", pacing_sec=0)
    assert c.generate("s", "u", Out).n == 4 and c.model == "gemini-3.8-flash"

    paid = lc.FreeAutoClient(lambda m: Flaky([], model=m), seed_model="gemini-3.8-pro", pacing_sec=0)
    with pytest.raises(EngineError) as ei:
        paid.generate("s", "u", Out)
    assert ei.value.code == "E_API_MODEL_UNAVAILABLE"


def test_lazy_live_resolution_replaces_stale_default_and_respects_explicit_and_local_only():
    class Live(Fake):
        provider = "gemini"

        def list_models(self, force_refresh=False):
            return [
                lc.ModelInfo(id="gemini-2.5-pro", display_name="Pro", free_tier=False, generation=2.5),
                lc.ModelInfo(id="gemini-2.5-flash", display_name="Flash", free_tier=True, generation=2.5),
                lc.ModelInfo(id="gemini-2.5-flash-lite", display_name="Lite", free_tier=True, generation=2.5),
            ]

    switched: list[str] = []
    auto_def = Live(['{"n": 9}'], model="gemini-3.8-flash", auto_resolve=True, explicit_model=False)
    auto_def.on_switch = switched.append
    assert auto_def.generate("s", "u", Out).n == 9
    assert auto_def.model == "gemini-2.5-flash"
    assert switched == ["gemini-2.5-flash"]
    assert "gemini-2.5-flash-lite" in auto_def.fallback_models

    explicit = Live(['{"n": 2}'], model="gemini-custom", auto_resolve=True, explicit_model=True)
    assert explicit.generate("s", "u", Out).n == 2
    assert explicit.model == "gemini-custom"
    assert "gemini-2.5-flash" in explicit.fallback_models

    listed = 0

    class Offline(Live):
        def list_models(self, force_refresh=False):
            nonlocal listed
            listed += 1
            return super().list_models(force_refresh)

    off = Offline([], allow_cloud=False, model="gemini-3.8-flash", auto_resolve=True, explicit_model=False)
    with pytest.raises(EngineError) as ei:
        off.generate("s", "u", Out)
    assert ei.value.code == "E_LOCAL_ONLY" and listed == 0

    # Model already in live_ids (even with "models/" prefix on list) does NOT trigger on_switch and is excluded from fallback_models
    class PrefixedLive(Fake):
        provider = "gemini"

        def list_models(self, force_refresh=False):
            return [
                lc.ModelInfo(id="models/gemini-2.5-flash", display_name="Flash", free_tier=True, generation=2.5),
                lc.ModelInfo(id="models/gemini-2.5-flash-lite", display_name="Lite", free_tier=True, generation=2.5),
            ]

    sw_same: list[str] = []
    same = PrefixedLive(['{"n": 3}'], model="gemini-2.5-flash", auto_resolve=True, explicit_model=False)
    same.on_switch = sw_same.append
    assert same.generate("s", "u", Out).n == 3 and sw_same == []
    assert [m.removeprefix("models/") for m in same.fallback_models] == ["gemini-2.5-flash-lite"]

    # Pre-populated fallback_models is preserved
    preset = Live(['{"n": 5}'], model="gemini-2.5-flash", auto_resolve=True, explicit_model=False)
    preset.fallback_models = ["keep-fb"]
    assert preset.generate("s", "u", Out).n == 5 and preset.fallback_models == ["keep-fb"]

    # Transient list_models error is non-fatal when model is set, but raises when empty; auth/missing-key always propagate
    for code, fatal_with_model in (("E_API_AUTH", True), ("E_API_KEY_MISSING", True), ("E_API_OVERLOADED", False)):
        class ErrList(Fake):
            provider = "gemini"

            def list_models(self, force_refresh=False):
                raise EngineError(code)

        c_set = ErrList(['{"n": 6}'], model="gemini-2.5-flash", auto_resolve=True, explicit_model=False)
        if fatal_with_model:
            with pytest.raises(EngineError) as ei2:
                c_set.generate("s", "u", Out)
            assert ei2.value.code == code
        else:
            assert c_set.generate("s", "u", Out).n == 6

        c_empty = ErrList([], model="", auto_resolve=True, explicit_model=False)
        with pytest.raises(EngineError) as ei3:
            c_empty.generate("s", "u", Out)
        assert ei3.value.code == code


def test_free_auto_rotates_immediately_on_long_retry_delay_without_sleeping():
    slept: list[float] = []
    waits: list[str] = []
    gen_calls: list[str] = []

    class LiveFake(Fake):
        def list_models(self, force_refresh=False):
            return _models("gemini-3.8-flash", "gemini-3.5-flash-lite")

        def generate(self, system, user, schema, *, cache=True):
            gen_calls.append(self.model)
            return super().generate(system, user, schema, cache=cache)

    def factory(model: str):
        if model == "gemini-3.8-flash":
            return LiveFake([TransportError(429, "rate limit", retry_after=120)], model=model)
        return LiveFake(['{"n": 7}'], model=model)

    auto = lc.FreeAutoClient(factory, seed_model="gemini-3.8-flash", pacing_sec=0)
    auto.set_sleep(slept.append)
    auto.on_wait = waits.append
    assert auto.generate("s", "u", Out, cache=False).n == 7
    assert gen_calls == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert slept == [] and waits == []


def test_overload_backoff_is_slower_than_a_plain_retry_and_the_per_call_watchdog_is_short():
    from podcast_engine.intelligence import llm_client as lc

    c = Fake([TransportError(503), '{"n":1}'])
    c.generate("s", "u", Out)
    assert 2.0 <= c.sleeps[0] <= 2.5 + 1e-9                                  # 503 starts at 2s (+ up to 25% jitter), not 1s
    assert lc.HARD_CALL_SEC <= 60 and lc.HTTP_TIMEOUT_SEC <= 45


def test_free_auto_announces_the_live_model_on_start_and_on_rotation():
    from podcast_engine.intelligence import budget

    class Inner:
        def __init__(self, model):
            self.model, self.calls, self.max_retries = model, 0, 5

        def set_sleep(self, fn):
            pass

        def list_models(self, force_refresh=False):
            return _models("gemini-3.8-flash", "gemini-3.7-flash")

        def generate(self, system, user, schema, *, cache=True):
            if self.model == "gemini-3.8-flash":
                raise EngineError("E_API_RATE_LIMIT")
            self.calls = 1
            return schema(n=1)

    seen: list[tuple[str, str | None]] = []
    c = lc.FreeAutoClient(lambda m: Inner(m), seed_model="gemini-3.8-flash", on_model=lambda m: seen.append((m, budget.active_model())), pacing_sec=0)
    c.set_sleep(lambda s: None)
    assert c.generate("s", "u", Out).n == 1
    # announced even when the first model equals the seed, and again at once on the fallback; the budget's active model is already the new one
    assert seen == [("gemini-3.8-flash", "gemini-3.8-flash"), ("gemini-3.7-flash", "gemini-3.7-flash")]
