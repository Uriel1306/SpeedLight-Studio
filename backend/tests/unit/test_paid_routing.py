"""Paid Gemini routing: strongest-live-first chain, 404 re-discovery, bounded fallback, fatal stops, free-tier gate, model-list cache invalidation."""
from __future__ import annotations

import pytest
from pydantic import BaseModel

from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import budget
from podcast_engine.intelligence import llm_client as lc
from tests.unit.test_budget import seed_pricing

LIVE = ["gemini-3-flash", "gemini-3-pro", "gemini-3-flash-lite", "gemini-2.5-pro"]


class Out(BaseModel):
    n: int


def http(status, msg=""):
    class E(Exception):
        status_code = status

    return E(msg or f"HTTP {status}")


class Gem(lc.LlmClient):
    """A Gemini-shaped client: real list/ranking/budget path, scripted provider replies keyed by model."""
    provider = "gemini"

    def __init__(self, script, live=LIVE, **kw):
        super().__init__(**{"allow_cloud": True, "api_key": "KEY-A", "model": "", "auto_resolve": True, **kw})
        self.script, self.live, self.seen, self.list_calls = {k: list(v) for k, v in script.items()}, live, [], 0
        self.sleeps: list[float] = []
        self._sleep = self.sleeps.append

    def _list_raw(self):
        self.list_calls += 1
        return [{"id": f"models/{i}", "actions": ["generateContent"]} for i in self.live]

    def _call(self, system, user, schema):
        budget.check(self.model)
        self.seen.append(self.model)
        step = self.script.get(self.model, ['{"n": 1}']).pop(0)
        if isinstance(step, BaseException):
            raise step
        budget.record(self.model, 1000, 1000)                                            # exact accounting after a success, like GeminiClient
        return step


@pytest.fixture(autouse=True)
def _paid_env():
    lc.invalidate_model_cache()
    seed_pricing({"gemini-3-flash-lite": (0.1, 0.4, True), "gemini-3-flash": (0.3, 2.5, False), "gemini-3-pro": (2, 12, False), "gemini-2.5-pro": (1.25, 10, False)})
    budget.set_cap(50.0)
    yield
    lc.invalidate_model_cache()
    budget.set_active_model(None)                                                        # process-global: never leak into other test files
    budget.set_active_key(None)


@pytest.fixture
def strongest(monkeypatch):
    """Legacy mechanics tests (rotation, 404, 503, cap) assert on the strongest-first order, not on the price-tier policy."""
    monkeypatch.setattr(lc, "quality_order", lc.rank_models)


def paid(script, tier="quality", **kw):
    c = Gem(script, **kw)
    c.paid_routing = budget.paid_allowed(False)
    c.tier = tier                                                                         # older tests assert the strongest-first order = the quality tier
    return c


@pytest.mark.usefixtures("strongest")
def test_paid_selects_strongest_live_model_and_ranks_pro_flash_lite():
    c = paid({})
    assert c.paid_routing and c.generate("s", "u", Out, cache=False).n == 1
    assert c.model == "gemini-3-pro" and c.fallback_models == ["gemini-2.5-pro", "gemini-3-flash", "gemini-3-flash-lite"]


@pytest.mark.usefixtures("strongest")
def test_missing_configured_model_404_rediscovers_rotates_and_updates_active_model():
    c = paid({"gemini-9-gone": [http(404)]}, model="gemini-9-gone", explicit_model=True)
    seen = []
    c.on_switch = seen.append
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert c.model == "gemini-3-pro" and seen == ["gemini-3-pro"] and budget.active_model() == "gemini-3-pro"
    assert c.tried == ["gemini-9-gone"]


@pytest.mark.usefixtures("strongest")
def test_transient_503_rotates_down_the_chain_and_clears_the_stale_wait_banner():
    c = paid({"gemini-3-pro": [http(503), http(503)], "gemini-2.5-pro": [http(429, "retry in 2s"), '{"n": 5}']})
    waits: list[str] = []
    c.on_wait = waits.append
    assert c.generate("s", "u", Out, cache=False).n == 5
    assert c.seen == ["gemini-3-pro", "gemini-3-pro", "gemini-2.5-pro", "gemini-2.5-pro"] and waits[0] and waits[-1] == ""
    assert budget.active_model() == "gemini-2.5-pro"


def test_free_auto_and_zero_cap_stay_free_tier_only():
    budget.set_cap(0.0)
    assert budget.paid_allowed(False) is False and budget.paid_allowed(True) is False
    live = [lc.ModelInfo(id=i, display_name=i) for i in LIVE]
    assert lc.fallback_chain(live, "gemini-3-flash-lite") == []                          # no free-tier model besides the current one
    assert lc.resolve_model("", type("C", (), {"list_models": lambda self: live})()) == "gemini-3-flash-lite"
    c = Gem({}, model="gemini-3-pro", explicit_model=True)                               # paid_routing stays False
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out, cache=False)
    assert ei.value.code == "E_BUDGET_CAP_REACHED" and c.seen == []
    budget.set_cap(50.0)
    assert budget.paid_allowed(True) is False and budget.paid_allowed(False) is True


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.usefixtures("strongest")
def test_fatal_auth_stops_without_rotating(status):
    c = paid({"gemini-3-pro": [http(status)]})
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out, cache=False)
    assert ei.value.code == "E_API_AUTH" and c.seen == ["gemini-3-pro"] and c.tried == []


def test_budget_cap_reached_stops_immediately_without_fallback():
    budget.set_cap(1.0)
    budget.record("gemini-3-pro", 10_000_000, 0)
    c = paid({}, live=["gemini-3-pro", "gemini-2.5-pro"])                                # no free-tier model on this key
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out, cache=False)
    assert ei.value.code == "E_BUDGET_CAP_REACHED" and c.seen == [] and c.tried == []


def test_exhausted_chain_raises_structured_error_with_every_tried_model():
    c = paid({m: [http(404)] for m in LIVE})
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out, cache=False)
    assert ei.value.code == "E_API_MODEL_UNAVAILABLE" and set(ei.value.details["tried"]) == set(LIVE) and len(c.seen) == 4


def test_key_change_and_mode_switch_invalidate_the_model_cache_and_ttl_expires():
    a = paid({})
    a.list_models()
    a.list_models()
    assert a.list_calls == 1
    lc.invalidate_model_cache("gemini")                                                  # SetApiKeys / ₪0 -> paid
    a.list_models()
    assert a.list_calls == 2
    b = paid({}, api_key="KEY-B")                                                        # a different key never reads A's list
    b.list_models()
    assert b.list_calls == 1
    lc.MODEL_CACHE_TTL, old = -1.0, lc.MODEL_CACHE_TTL
    try:
        a.list_models()
    finally:
        lc.MODEL_CACHE_TTL = old
    assert a.list_calls == 3


def _engine(monkeypatch):
    from podcast_engine.ipc.handlers import Engine

    monkeypatch.setattr(lc.GeminiClient, "_list_raw", lambda self: [{"id": f"models/{i}", "actions": ["generateContent"]} for i in LIVE])
    e = Engine(lambda _x: None)
    e.keys["gemini"] = "KEY-A"
    return e


def test_intel_client_paid_only_when_free_auto_is_off_and_cap_allows(monkeypatch):
    e = _engine(monkeypatch)
    c = e._intel_client(False)                                                           # cap = 50 (fixture)
    assert c.paid_routing and c.model == "gemini-3-flash" and "gemini-3-pro" in c.fallback_models      # default tier = economy (cheapest latest-generation non-lite tier first; lite / older ones come last); the persona default (gemini-3.8-flash) never overrides it
    lc.invalidate_model_cache()
    assert e._intel_client(True).paid_routing is False                                   # Free AI on: free-only
    lc.invalidate_model_cache()
    assert e._intel_client().paid_routing is False                                       # default stays free
    budget.set_cap(0.0)
    lc.invalidate_model_cache()
    free = e._intel_client(False)                                                        # cap == 0: free-only even with Free AI off
    assert free.paid_routing is False and free.model == "gemini-3-flash-lite" and "gemini-3-pro" not in free.fallback_models
    budget.set_cap(None)
    assert budget.paid_allowed(False) is True                                            # unlimited cap is paid too


ELEMENTS = ["gemini-4-hydrogen", "gemini-4-argon", "gemini-4-carbon", "gemini-4-neon", "gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-3-pro"]


def _elements():
    seed_pricing({"gemini-4-hydrogen": (1.5, 7.5, True), "gemini-4-argon": (4, 20, False), "gemini-4-carbon": (4, 20, False), "gemini-4-neon": (8, 40, False),
                  "gemini-3.8-flash": (0.75, 3.75, True), "gemini-3.8-flash-lite": (0.3, 2.5, True), "gemini-3-pro": (2, 12, False)})


def test_auto_free_starts_from_the_strongest_free_tier_model_never_paid_only(monkeypatch):
    _elements()
    live = [lc.ModelInfo(id=i, display_name=i) for i in ELEMENTS]
    assert lc.free_tier_order(live) == ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.8-flash-lite"]
    e = _engine(monkeypatch)
    monkeypatch.setattr(lc.GeminiClient, "_list_raw", lambda self: [{"id": f"models/{i}", "actions": ["generateContent"]} for i in ELEMENTS])
    c = e._intel_client(True)
    assert c.model == "gemini-4-hydrogen" and c.paid_routing is False and all(budget.is_free_model(m) for m in c.fallback_models)


@pytest.mark.usefixtures("strongest")
def test_unset_model_takes_the_top_live_paid_model_not_the_persona_default_and_argon_is_never_auto_picked():
    _elements()
    live = [lc.ModelInfo(id=i, display_name=i) for i in ELEMENTS]
    ranked = lc.rank_models(live)
    assert ranked[0] == "gemini-4-neon" and ranked[:3] == ["gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen"] and "gemini-4-argon" not in ranked
    assert ranked.index("gemini-3-pro") < ranked.index("gemini-3.8-flash") < ranked.index("gemini-3.8-flash-lite")
    c = paid({}, live=ELEMENTS, model="gemini-3.8-flash", explicit_model=False)          # the persona default is live, yet loses to the top ranked model
    assert c.generate("s", "u", Out, cache=False).n == 1 and c.model == "gemini-4-neon" and "gemini-4-argon" not in c.fallback_models


def test_argon_is_allowed_only_when_set_explicitly():
    _elements()
    c = paid({}, live=ELEMENTS, model="gemini-4-argon", explicit_model=True)
    assert c.generate("s", "u", Out, cache=False).n == 1 and c.seen == ["gemini-4-argon"] and "gemini-4-argon" not in c.fallback_models


@pytest.mark.usefixtures("strongest")
def test_cap_reached_mid_run_falls_back_to_the_strongest_free_model_with_zero_further_spend():
    _elements()
    budget.set_cap(1.0)
    c = paid({}, live=ELEMENTS)
    notes: list[tuple[str, str]] = []
    switched: list[str] = []
    c.on_notice = lambda t, m: notes.append((t, m))
    c.on_switch = switched.append
    assert c.generate("s", "u", Out, cache=False).n == 1 and c.model == "gemini-4-neon"
    budget.record("gemini-4-neon", 10_000_000, 0)                                         # the episode's earlier windows burned the cap
    spent = budget.read()["spent_ils"]
    assert c.generate("s", "u2", Out, cache=False).n == 1 and c.generate("s", "u3", Out, cache=False).n == 1
    assert c.model == "gemini-4-hydrogen" and budget.active_model() == "gemini-4-hydrogen" and switched[-1] == "gemini-4-hydrogen"
    assert c.seen[-2:] == ["gemini-4-hydrogen"] * 2 and budget.read()["spent_ils"] == spent          # every later call is free-tier: zero extra spend
    assert notes == [("תקרת התקציב בתשלום נוצלה — ממשיך אוטומטית במודל חינמי (gemini-4-hydrogen)", "gemini-4-hydrogen")]


def test_cap_reached_with_no_free_model_raises_the_budget_error():
    budget.set_cap(1.0)
    c = paid({}, live=["gemini-3-pro", "gemini-2.5-pro"])
    c.generate("s", "u", Out, cache=False)
    budget.record("gemini-3-pro", 10_000_000, 0)
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u2", Out, cache=False)
    assert ei.value.code == "E_BUDGET_CAP_REACHED"


def test_task_tier_picks_economy_helium_first_and_quality_neon_first_and_argon_stays_skipped():
    live_ids = ["gemini-4-neon", "gemini-4-helium", "gemini-4-hydrogen", "gemini-4-argon", "gemini-3.8-flash", "gemini-3-pro"]
    seed_pricing({"gemini-4-neon": (8, 40, False), "gemini-4-helium": (1, 5, False), "gemini-4-hydrogen": (1.5, 7.5, True), "gemini-4-argon": (4, 20, False),
                  "gemini-3.8-flash": (0.75, 3.75, True), "gemini-3-pro": (2, 12, False)})
    budget.set_cap(None)
    live = [lc.ModelInfo(id=i, display_name=i) for i in live_ids]
    assert lc.tier_order(live, "economy") == ["gemini-4-helium", "gemini-4-hydrogen", "gemini-4-neon", "gemini-3.8-flash", "gemini-3-pro"]      # gen 4 first, ascending price 6 / 9 / 48; older generations last, newest first
    assert lc.tier_order(live, "quality") == ["gemini-4-hydrogen", "gemini-4-helium", "gemini-4-neon", "gemini-3.8-flash", "gemini-3-pro"]      # second-lowest gen-4 tier, then the cheapest, then dearer
    for t in ("economy", "quality"):
        assert "gemini-4-argon" not in lc.tier_order(live, t) and "gemini-4-argon" not in lc.fallback_chain(live, "gemini-4-neon", paid=True, tier=t)
    eco = paid({}, tier="economy", live=live_ids, model="gemini-3.8-flash", explicit_model=False)
    assert eco.generate("s", "u", Out, cache=False).n == 1 and eco.model == "gemini-4-helium" and eco.fallback_models[:2] == ["gemini-4-hydrogen", "gemini-4-neon"]
    q = paid({}, tier="quality", live=live_ids, model="gemini-3.8-flash", explicit_model=False)
    assert q.generate("s", "u", Out, cache=False).n == 1 and q.model == "gemini-4-hydrogen"


def test_set_tier_switches_a_resolved_client_and_never_overrides_an_explicit_model_or_free_mode():
    live_ids = ["gemini-4-neon", "gemini-4-helium", "gemini-4-argon"]
    seed_pricing({"gemini-4-neon": (8, 40, False), "gemini-4-helium": (1, 5, False), "gemini-4-argon": (4, 20, False)})
    budget.set_cap(None)
    c = paid({}, tier="economy", live=live_ids, explicit_model=False)
    c.generate("s", "u", Out, cache=False)
    assert c.model == "gemini-4-helium"
    c.set_tier("quality")
    assert c.model == "gemini-4-neon" and "gemini-4-argon" not in c.fallback_models
    c.set_tier("economy")
    assert c.model == "gemini-4-helium"
    manual = paid({}, live=live_ids, model="gemini-4-argon", explicit_model=True)
    manual.generate("s", "u", Out, cache=False)
    manual.set_tier("economy")
    assert manual.model == "gemini-4-argon"                                               # an explicit settings.llm.model always wins
    c.paid_routing = False
    c.set_tier("quality")
    assert c.model == "gemini-4-helium"                                                   # free mode / cap 0: the tier is inert



# ============================================================================ dual Gemini keys: gemini_free (no billing) + gemini_paid (billing)
from types import SimpleNamespace  # noqa: E402

from podcast_engine.core.errors import WARNINGS  # noqa: E402
from podcast_engine.intelligence import auto_edit as ae  # noqa: E402
from podcast_engine.models import ipc as m  # noqa: E402

FREE_LIVE = ["gemini-4-helium", "gemini-4-hydrogen", "gemini-3-flash-lite"]
PAID_LIVE = ["gemini-4-neon", "gemini-4-carbon", "gemini-4-argon", "gemini-4-hydrogen", "gemini-4-helium"]
KEYS2 = {"gemini_free": "KEY-FREE", "gemini_paid": "KEY-PAID"}


def _dual_env(monkeypatch):
    """Real GeminiClient routing/billing; only the SDK edges are scripted: the list per KEY and the reply (with usage metadata)."""
    seed_pricing({"gemini-4-helium": (1.5, 7.5, True), "gemini-4-hydrogen": (1.5, 7.5, True), "gemini-3-flash-lite": (0.1, 0.4, True),
                  "gemini-4-carbon": (4, 20, False), "gemini-4-neon": (8, 40, False), "gemini-4-argon": (4, 20, False)})
    lc.invalidate_model_cache()
    st = SimpleNamespace(lists=[], calls=[])
    lists = {"KEY-FREE": FREE_LIVE, "KEY-PAID": PAID_LIVE}

    def list_raw(self):
        st.lists.append(self._key)
        return [{"id": f"models/{i}", "actions": ["generateContent"]} for i in lists[self._key]]

    def call(self, system, user, schema):                                                 # GeminiClient._call minus the SDK: same check / record with the real key flag
        budget.check(self.model, self.is_paid_key)
        budget.set_active_model(self.model)
        st.calls.append((self._key, self.model))
        budget.record(self.model, 1_000_000, 1_000_000, 0, self.is_paid_key)
        return '{"n": 1}'

    monkeypatch.setattr(lc.GeminiClient, "_list_raw", list_raw)
    monkeypatch.setattr(lc.GeminiClient, "_call", call)
    return st


def _job_client(tmp_path, keys, auto_free=False):
    events: list = []
    ctx = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(allow_cloud=True, auto_free=auto_free, llm=None)), project_dir="p", keys=dict(keys),
                          llm_factory=None, studio=tmp_path, cancel=SimpleNamespace(sleep=lambda s: None), active_model=None,
                          emit=lambda t, **kw: events.append((t, kw)))
    persona = SimpleNamespace(llm=SimpleNamespace(provider="gemini", gemini=SimpleNamespace(model=""), anthropic=SimpleNamespace(model="")))
    ae.projects.load_meta = lambda _d: SimpleNamespace(allow_cloud=True)
    return ae.client_for(ctx, persona), events


@pytest.fixture
def _meta():
    orig = ae.projects.load_meta
    yield
    ae.projects.load_meta = orig


def _engine_plain():
    from podcast_engine.ipc.handlers import Engine

    return Engine(lambda _x: None)


def test_1_both_keys_empty_is_a_validation_error_and_legacy_or_one_key_is_accepted(monkeypatch):
    e = _engine_plain()
    monkeypatch.setattr(type(e), "_discover_models_async", lambda self, keys: None)       # no background network in unit tests
    with pytest.raises(EngineError) as ei:
        e.on_set_api_keys(m.SetApiKeys(gemini_free_api_key="  ", gemini_paid_api_key=None))
    assert ei.value.code == "E_INVALID_ARGUMENT" and "מפתח Gemini" in ei.value.he_message
    e.on_set_api_keys(m.SetApiKeys(gemini_paid_api_key="P"))
    assert (e.keys["gemini_free"], e.keys["gemini_paid"], e.keys["gemini"]) == (None, "P", None)
    e.on_set_api_keys(m.SetApiKeys(gemini_api_key="OLD-LEGACY"))                          # legacy single key: kept in its own slot, never wiped
    assert (e.keys["gemini"], e.keys["gemini_free"], e.keys["gemini_paid"]) == ("OLD-LEGACY", None, None)
    e.on_set_api_keys(m.SetApiKeys(gemini_free_api_key="F", gemini_paid_api_key="P"))     # typed keys retire the legacy slot
    assert (e.keys["gemini"], e.keys["gemini_free"], e.keys["gemini_paid"]) == (None, "F", "P")


def test_2_auto_free_or_zero_cap_with_only_a_paid_key_is_rejected_in_hebrew(monkeypatch, tmp_path, _meta):
    _dual_env(monkeypatch)
    e = _engine_plain()
    e.keys["gemini_paid"] = "KEY-PAID"
    with pytest.raises(EngineError) as ei:
        e._intel_client(True)
    assert ei.value.code == "E_API_KEY_MISSING" and ei.value.details["required"] == "gemini_free" and "מפתח Gemini חינמי" in ei.value.he_message
    with pytest.raises(EngineError):
        ae.client_for(SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(allow_cloud=True, auto_free=True)), project_dir="p", llm_factory=None,
                                      keys={"gemini_paid": "KEY-PAID"}), SimpleNamespace(llm=SimpleNamespace(provider="gemini")))
    budget.set_cap(0.0)                                                                    # cap == 0 needs the free key too, even with Free AI off
    with pytest.raises(EngineError) as ei2:
        e._intel_client(False)
    assert ei2.value.code == "E_API_KEY_MISSING"
    e.keys["gemini_free"] = "KEY-FREE"
    assert e._intel_client(True) is not None                                               # both keys: fine


def test_3_both_keys_economy_runs_on_the_free_key_at_zero_and_quality_on_the_paid_key_at_the_paid_rate(monkeypatch, tmp_path, _meta):
    st = _dual_env(monkeypatch)
    c, _ = _job_client(tmp_path, KEYS2)
    assert c.paid_routing and c._key == "KEY-PAID"                                         # a paid budget starts on gemini_paid
    c.set_tier("economy")
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert st.calls == [("KEY-FREE", "gemini-4-helium")] and budget.read()["spent_ils"] == 0.0 and budget.read()["calls"][-1]["cost_ils"] == 0.0
    c.set_tier("quality")
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert st.calls[-1] == ("KEY-PAID", "gemini-4-carbon") and "gemini-4-argon" not in c.fallback_models            # second-lowest price tier, retired argon skipped
    rate = budget.read()["usd_to_ils"]
    assert budget.read()["spent_ils"] == pytest.approx(budget.cost_ils("gemini-4-carbon", 1_000_000, 1_000_000, rate)) and budget.read()["spent_ils"] > 0
    c.set_tier("economy")                                                                  # back to the free key for the next scan
    c.generate("s", "u", Out, cache=False)
    assert st.calls[-1][0] == "KEY-FREE"
    only_free, _ = _job_client(tmp_path, {"gemini_free": "KEY-FREE"})                      # one free key: free-only whatever the cap
    assert only_free.paid_routing is False and only_free.is_paid_key is False
    only_free.set_tier("quality")
    only_free.generate("s", "u", Out, cache=False)
    assert st.calls[-1] == ("KEY-FREE", "gemini-4-helium")


def test_4_a_paid_key_bills_even_a_free_tier_model_at_its_paid_rate_with_the_cached_discount():
    seed_pricing({"gemini-4-helium": (1.5, 7.5, True), "gemini-4-hydrogen": (1.5, 7.5, True)})
    rate = budget.read()["usd_to_ils"]
    for mdl in ("gemini-4-helium", "gemini-4-hydrogen"):
        before = budget.read()["spent_ils"]
        c = budget.record(mdl, 1_000_000, 1_000_000, 0, True)
        assert c == pytest.approx((1.5 + 7.5) * rate) and c > 0 and budget.read()["spent_ils"] == pytest.approx(before + c)
        assert budget.record(mdl, 1_000_000, 1_000_000, 0, False) == 0.0                   # the same model on the free key: ₪0
        cached = budget.record(mdl, 1_000_000, 0, 1_000_000, True)                         # every input token cached -> 5% of the input rate
        assert cached == pytest.approx(1.5 * 0.05 * rate)
    assert budget.record("gemini-4-helium", 10, 10) == 0.0                                 # untyped (legacy) call: the model-name rule, as before
    budget.set_cap(0.0)
    with pytest.raises(EngineError) as ei:
        budget.check("gemini-4-helium", True)                                              # ₪0 cap: the paid key never runs, whatever the model
    assert ei.value.code == "E_BUDGET_CAP_REACHED"
    budget.check("gemini-4-helium", False)


@pytest.mark.usefixtures("strongest")
def test_5_cap_reached_mid_run_with_both_keys_swaps_to_the_free_key_warns_in_hebrew_and_continues_at_zero(monkeypatch, tmp_path, _meta):
    st = _dual_env(monkeypatch)
    budget.set_cap(1.0)
    c, events = _job_client(tmp_path, KEYS2)
    c.set_tier("quality")
    c.generate("s", "u", Out, cache=False)                                                 # one neon call blows far past ₪1
    spent = budget.read()["spent_ils"]
    assert st.calls == [("KEY-PAID", "gemini-4-neon")] and spent > 1.0
    assert c.generate("s", "u", Out, cache=False).n == 1                                   # the cap check refuses the paid key -> real key swap
    assert c._key == "KEY-FREE" and c.is_paid_key is False and c.paid_routing is False
    assert st.calls[-1] == ("KEY-FREE", "gemini-4-helium") and budget.active_model() == "gemini-4-helium"
    warn = [kw for t, kw in events if t == "warning" and kw["code"] == "W_BUDGET_FALLBACK_FREE"]
    assert len(warn) == 1 and warn[0]["args"]["model"] == "gemini-4-helium" and "מודל חינמי" in warn[0]["args"]["text"] and "W_BUDGET_FALLBACK_FREE" in WARNINGS
    c.set_tier("quality")                                                                  # capped: quality no longer re-opens the paid key
    c.generate("s", "u", Out, cache=False)
    assert st.calls[-1][0] == "KEY-FREE" and budget.read()["spent_ils"] == spent and budget.read()["calls"][-1]["cost_ils"] == 0.0


@pytest.mark.usefixtures("strongest")
def test_6_cap_reached_mid_run_with_only_a_paid_key_stops_cleanly_and_never_falls_back(monkeypatch, tmp_path, _meta):
    st = _dual_env(monkeypatch)
    budget.set_cap(1.0)
    c, events = _job_client(tmp_path, {"gemini_paid": "KEY-PAID"})
    c.set_tier("quality")
    c.generate("s", "u", Out, cache=False)
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out, cache=False)
    assert ei.value.code == "E_BUDGET_CAP_REACHED" and c._key == "KEY-PAID" and c.is_paid_key is True
    assert len(st.calls) == 1 and not [1 for t, kw in events if t == "warning"] and budget.active_model() == "gemini-4-neon"


def test_7_model_lists_are_cached_per_key_and_invalidated_per_key(monkeypatch):
    st = _dual_env(monkeypatch)
    c = lc.make_client("gemini", "", allow_cloud=True, keys=KEYS2, cache_dir=None)
    assert c._key == "KEY-PAID"
    paid_ids = [x.id for x in c.list_models()]
    c.use_key(False)
    free_ids = [x.id for x in c.list_models()]
    assert set(paid_ids) == set(PAID_LIVE) and set(free_ids) == set(FREE_LIVE) and st.lists == ["KEY-PAID", "KEY-FREE"]      # never shared
    c.list_models()
    c.use_key(True)
    c.list_models()
    assert st.lists == ["KEY-PAID", "KEY-FREE"]                                            # both served from their own 30-minute entries
    lc.invalidate_model_cache("gemini", key="KEY-FREE")                                    # only the changed key
    c.list_models()
    assert st.lists == ["KEY-PAID", "KEY-FREE"][:2]                                        # paid entry survived
    c.use_key(False)
    c.list_models()
    assert st.lists[-1] == "KEY-FREE" and len(st.lists) == 3


def test_legacy_single_key_stays_untyped_and_bills_by_model_name(monkeypatch):
    c = lc.make_client("gemini", "gemini-4-helium", allow_cloud=True, keys={"gemini": "OLD"}, cache_dir=None)
    assert c._key == "OLD" and c.is_paid_key is None and lc.gemini_keys({"gemini": "OLD"}) == ("OLD", None)
    c.configure_routing(True)
    assert c.paid_routing is True                                                          # exactly the pre-dual behaviour


# ------------------------------------------------------------------ multi-key rotation (typed `gemini_keys` list)
KLIVE = ["gemini-3-flash-lite", "gemini-3-pro", "gemini-4-argon"]
RPD = http(429, "Quota exceeded for metric generate_content_free_tier_requests, limit: 20, PerDay")
SEEN: list[tuple[str, str]] = []                                                         # (key, model) of every real call, across every client
LISTED: list[str] = []                                                                   # keys that asked for a model list
SCRIPT: dict[tuple[str, str], BaseException] = {}                                       # (key, model) -> always raise this


class GemK(lc.LlmClient):
    """Per-key scripted Gemini: the REAL gate + ledger (`is_paid_key` through budget.check / budget.record)."""
    provider = "gemini"

    def _list_raw(self):
        LISTED.append(self._key)
        return [{"id": f"models/{i}", "actions": ["generateContent"]} for i in KLIVE]

    def _call(self, system, user, schema):
        budget.check(self.model, self.is_paid_key)
        SEEN.append((self._key, self.model))
        if (self._key, self.model) in SCRIPT:
            raise SCRIPT[(self._key, self.model)]
        budget.record(self.model, 1000, 1000, 0, self.is_paid_key)
        return '{"n": 1}'


@pytest.fixture
def keyenv(monkeypatch):
    monkeypatch.setattr(lc, "GeminiClient", GemK)
    seed_pricing({"gemini-3-flash-lite": (0.1, 0.4, True), "gemini-3-pro": (2, 12, False), "gemini-4-argon": (4, 20, False)})
    budget.reset()
    for lst in (SEEN, LISTED):
        lst.clear()
    SCRIPT.clear()
    lc.reset_key_cooldowns()
    yield
    lc.reset_key_cooldowns()


def _keys(*spec):
    return {"gemini_keys": [{"id": f"k{i}", "key": k, "tier": t, "label": ""} for i, (k, t) in enumerate(spec)]}


def test_rpd_on_free_key_1_rotates_to_free_key_2_which_records_zero(keyenv):
    SCRIPT[("K1-free", "gemini-3-flash-lite")] = RPD
    c = lc.make_client("gemini", "", allow_cloud=True, keys=_keys(("K1-free", "free"), ("K2-free", "free"), ("P-paid", "paid")), cache_dir=None, auto_resolve=True, explicit_model=False)
    c.configure_routing(True)
    c.set_tier("economy")                                                                # economy: free keys first, the paid key only after them
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert SEEN == [("K1-free", "gemini-3-flash-lite"), ("K2-free", "gemini-3-flash-lite")] and "K2-free" in LISTED
    assert c.is_paid_key is False and lc.key_cooled("K1-free") and not lc.key_cooled("K2-free")
    assert budget.read()["spent_ils"] == 0.0 and budget.read()["calls"][-1]["cost_ils"] == 0.0


def test_all_free_keys_exhausted_with_auto_free_fails_cleanly_and_never_touches_the_paid_key(keyenv):
    for k in ("K1-free", "K2-free"):
        SCRIPT[(k, "gemini-3-flash-lite")] = RPD
    keys = _keys(("K1-free", "free"), ("K2-free", "free"), ("P-paid", "paid"))
    auto = lc.FreeAutoClient(lambda m: lc.make_client("gemini", m, allow_cloud=True, keys=keys, cache_dir=None, key_slot="free"), seed_model="gemini-3-flash-lite", pacing_sec=0)
    auto.set_sleep(lambda s: None)
    with pytest.raises(EngineError) as ei:
        auto.generate("s", "u", Out, cache=False)
    assert ei.value.code == "E_API_DAILY_QUOTA" and ei.value.details["all_free_exhausted"]
    assert [k for k, _ in SEEN] == ["K1-free", "K2-free"] and "P-paid" not in LISTED
    assert budget.read()["spent_ils"] == 0.0


def test_stale_argon_override_is_blocked_on_a_free_key(keyenv):
    c = lc.make_client("gemini", "gemini-4-argon", allow_cloud=True, keys=_keys(("K1-free", "free")), cache_dir=None, auto_resolve=True, explicit_model=True)
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert SEEN == [("K1-free", "gemini-3-flash-lite")] and "argon" not in c.model
    auto = lc.FreeAutoClient(lambda m: lc.make_client("gemini", m, allow_cloud=True, keys=_keys(("K1-free", "free")), cache_dir=None, key_slot="free"), seed_model="gemini-4-argon", pacing_sec=0)
    assert auto.generate("s", "u", Out, cache=False).n == 1 and SEEN[-1][1] == "gemini-3-flash-lite"      # Free AI ignores the stale seed too


def test_cap_reached_on_paid_key_falls_back_to_the_first_free_key_else_stops(keyenv):
    budget.set_cap(1.0)
    budget.record("gemini-3-pro", 10_000_000, 0, 0, True)                                  # the ₪ cap is spent
    lc.mark_key_cooldown("K1-free")                                                      # K1 is exhausted: the fallback rotates on to K2
    c = lc.make_client("gemini", "", allow_cloud=True, keys=_keys(("K1-free", "free"), ("K2-free", "free"), ("P-paid", "paid")), cache_dir=None, auto_resolve=True, explicit_model=False)
    c.configure_routing(True)
    c.set_tier("quality")
    notes: list[tuple[str, str]] = []
    c.on_notice = lambda text, model: notes.append((text, model))                          # client_for turns this into W_BUDGET_FALLBACK_FREE
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert SEEN == [("K2-free", "gemini-3-flash-lite")] and c.is_paid_key is False
    assert len(notes) == 1 and "תקרת התקציב" in notes[0][0] and notes[0][1] == "gemini-3-flash-lite"
    SEEN.clear()
    only_paid = lc.make_client("gemini", "", allow_cloud=True, keys=_keys(("P-paid", "paid")), cache_dir=None, auto_resolve=True, explicit_model=False)
    only_paid.configure_routing(True)
    with pytest.raises(EngineError) as ei:
        only_paid.generate("s", "u", Out, cache=False)
    assert ei.value.code == "E_BUDGET_CAP_REACHED" and SEEN == []


# ============================================================================ per-key cap_ils: validation, legacy fallback, rotation
def _entry(i, tier, cap="unset"):
    e = {"id": i, "key": f"KEY-{i}", "tier": tier, "label": ""}
    if cap != "unset":
        e["cap_ils"] = cap
    return e


def _cap_env(monkeypatch):
    """Like `_dual_env` but per key: every list = PAID_LIVE; the stub applies the same fingerprint check/record as `GeminiClient._call`."""
    seed_pricing({"gemini-4-helium": (1.5, 7.5, True), "gemini-4-hydrogen": (1.5, 7.5, True), "gemini-3-flash-lite": (0.1, 0.4, True),
                  "gemini-4-carbon": (4, 20, False), "gemini-4-neon": (8, 40, False), "gemini-4-argon": (4, 20, False)})
    lc.invalidate_model_cache()
    st = SimpleNamespace(calls=[])
    monkeypatch.setattr(lc.GeminiClient, "_list_raw", lambda self: [{"id": f"models/{i}", "actions": ["generateContent"]} for i in PAID_LIVE])

    def call(self, system, user, schema):
        fp = lc.key_fingerprint(self._key) if self.is_paid_key else None
        budget.check(self.model, self.is_paid_key, fp, self._key_cap() if fp else None)
        budget.set_active_model(self.model)
        st.calls.append(self._key)
        budget.record(self.model, 10_000, 10_000, 0, self.is_paid_key, fp)                 # ≈ ₪1.8 on neon
        return '{"n": 1}'

    monkeypatch.setattr(lc.GeminiClient, "_call", call)
    return st


def test_cap_ils_free_is_forced_to_zero_and_paid_rejects_negative_nonnumeric_and_nonfinite():
    assert budget.normalize_key_cap("free", 99.0) == 0.0 and budget.normalize_key_cap("free", None) == 0.0
    assert budget.normalize_key_cap("paid", None) is None and budget.normalize_key_cap("paid", 12) == 12.0 and budget.normalize_key_cap("paid", 0) == 0.0
    for bad in (-0.01, "abc", float("nan"), float("inf"), float("-inf"), True, [1]):
        with pytest.raises(EngineError) as ei:
            budget.normalize_key_cap("paid", bad)
        assert ei.value.code == "E_INVALID_ARGUMENT" and "תקרת ההוצאה" in ei.value.he_message
    eng = _engine_plain()
    with pytest.raises(EngineError) as ei:                                                 # the IPC path (init / set_api_keys)
        eng._clean_entries([m.GeminiKeyEntry(id="a", key="K", tier="paid", cap_ils=float("nan"))])
    assert ei.value.code == "E_INVALID_ARGUMENT" and ei.value.details["field"] == "gemini_keys[0].cap_ils"
    ok = eng._clean_entries([m.GeminiKeyEntry(id="a", key="K", tier="free", cap_ils=50), m.GeminiKeyEntry(id="b", key="L", tier="paid", cap_ils=7.5),
                             m.GeminiKeyEntry(id="c", key="M", tier="paid")])
    assert [e["cap_ils"] for e in ok] == [0.0, 7.5, None]


def test_devserver_and_dev_secrets_carry_cap_ils_and_never_wipe_legacy_entries(tmp_path, monkeypatch):
    from podcast_engine import devserver as ds
    from podcast_engine.core import dev_secrets

    rows = [{"id": "f", "tier": "free", "key": "KF", "cap_ils": 9}, {"id": "p", "tier": "paid", "key": "KP", "cap_ils": 3}, {"id": "q", "tier": "paid", "key": "KQ"}]
    merged = ds.merge_gemini_entries([], rows)
    assert [e["cap_ils"] for e in merged] == [0.0, 3.0, None]
    for bad in (-1, "x", float("nan"), float("inf")):
        with pytest.raises(ds.NativeError):
            ds.merge_gemini_entries([], [{"id": "p", "tier": "paid", "key": "KP", "cap_ils": bad}])
    monkeypatch.setattr(dev_secrets, "path", lambda: tmp_path / "dev_secrets.json")
    monkeypatch.setattr(dev_secrets, "_seal", lambda raw: ("plain", raw))
    dev_secrets.save({"gemini_keys": merged})
    assert [e["cap_ils"] for e in dev_secrets.load()["gemini_keys"]] == [0.0, 3.0, None]
    dev_secrets.save({"gemini_keys": [{"id": "old", "key": "K", "tier": "paid", "label": "", "cap_ils": -5}]})             # damaged value: kept, cap dropped
    assert dev_secrets.load()["gemini_keys"] == [{"id": "old", "key": "K", "tier": "paid", "label": "", "cap_ils": None}]


def test_legacy_paid_entry_without_cap_falls_back_to_the_global_cap_and_old_ledgers_still_read(monkeypatch):
    _cap_env(monkeypatch)
    budget.set_cap(1.0)
    c = lc.make_client("gemini", "", allow_cloud=True, keys={"gemini_keys": [_entry("p", "paid"), _entry("u", "paid", 5.0), _entry("f", "free")]}, cache_dir=None)
    assert c._key_cap("KEY-p") == 1.0 and c._key_cap("KEY-u") == 5.0 and c._key_cap("KEY-f") is None
    budget.set_cap(None)
    assert c._key_cap("KEY-p") is None                                                     # global unlimited -> no per-key cap
    budget._write({"cap_ils": 3.0, "spent_ils": 2.0, "usd_to_ils": 3.7, "calls": []})      # an older ledger file: no `keys`
    assert budget.read()["keys"] == {} and budget.read()["spent_ils"] == 2.0


@pytest.mark.usefixtures("strongest")
def test_two_paid_keys_rotate_at_their_cap_then_fall_back_to_free_with_a_hebrew_warning(monkeypatch, tmp_path, _meta):
    st = _cap_env(monkeypatch)
    budget.set_cap(None)
    keys = {"gemini_keys": [_entry("p1", "paid", 1.0), _entry("p2", "paid", 2.5), _entry("f", "free")]}
    c, events = _job_client(tmp_path, keys)
    c.set_tier("quality")
    for _ in range(3):
        assert c.generate("s", "u", Out, cache=False).n == 1
    assert st.calls == ["KEY-p1", "KEY-p2", "KEY-p2"] and c.is_paid_key is True           # p1 hit ₪1.0 -> p2 (₪1.8 < ₪2.5) -> p2 again
    fp1, fp2 = lc.key_fingerprint("KEY-p1"), lc.key_fingerprint("KEY-p2")
    ks, total = budget.read()["keys"], budget.read()["spent_ils"]
    assert ks[fp1] > 1.0 and ks[fp2] > 2.5 and total == pytest.approx(ks[fp1] + ks[fp2]) and not [1 for t, kw in events if t == "warning"]
    assert c.generate("s", "u", Out, cache=False).n == 1                                   # both paid keys capped -> the free key
    assert st.calls[-1] == "KEY-f" and c.is_paid_key is False and budget.read()["calls"][-1]["cost_ils"] == 0.0
    assert budget.read()["spent_ils"] == pytest.approx(total) and lc.key_fingerprint("KEY-f") not in budget.read()["keys"]
    warn = [kw for t, kw in events if t == "warning" and kw["code"] == "W_BUDGET_FALLBACK_FREE"]
    assert len(warn) == 1 and "מודל חינמי" in warn[0]["args"]["text"]


@pytest.mark.usefixtures("strongest")
def test_all_paid_keys_capped_without_a_free_key_stops_with_budget_cap_reached(monkeypatch, tmp_path, _meta):
    st = _cap_env(monkeypatch)
    budget.set_cap(None)
    c, events = _job_client(tmp_path, {"gemini_keys": [_entry("p1", "paid", 1.0), _entry("p2", "paid", 1.0)]})
    c.set_tier("quality")
    c.generate("s", "u", Out, cache=False)
    c.generate("s", "u", Out, cache=False)
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u", Out, cache=False)
    assert ei.value.code == "E_BUDGET_CAP_REACHED" and st.calls == ["KEY-p1", "KEY-p2"] and not [1 for t, kw in events if t == "warning"]


# ============================================================================ cost/quality policy: economy = free helium first, quality = paid neon first
def test_economy_with_free_and_paid_keys_picks_free_helium_first(monkeypatch, tmp_path, _meta):
    st = _dual_env(monkeypatch)
    c, _ = _job_client(tmp_path, KEYS2)
    c.set_tier("economy")
    c.generate("s", "u", Out, cache=False)
    assert st.calls == [("KEY-FREE", "gemini-4-helium")] and c.fallback_models[0] == "gemini-4-hydrogen" and budget.read()["spent_ils"] == 0.0


def test_economy_falls_back_to_paid_helium_then_hydrogen_then_neon(monkeypatch, tmp_path, _meta):
    st = _dual_env(monkeypatch)
    lc.reset_key_cooldowns()
    lc.mark_key_cooldown("KEY-FREE")                                                       # the only free key is exhausted
    try:
        c, _ = _job_client(tmp_path, _keys(("KEY-FREE", "free"), ("KEY-PAID", "paid")))
        c.set_tier("economy")
        c.generate("s", "u", Out, cache=False)
    finally:
        lc.reset_key_cooldowns()
    assert st.calls == [("KEY-PAID", "gemini-4-helium")] and c.is_paid_key is True
    assert c.fallback_models[:2] == ["gemini-4-hydrogen", "gemini-4-carbon"] and "gemini-4-argon" not in c.fallback_models
    assert c.fallback_models.index("gemini-4-carbon") < c.fallback_models.index("gemini-4-neon")          # ascending price: $24 before $48


def test_quality_with_free_and_paid_keys_picks_second_lowest_price_tier(monkeypatch, tmp_path, _meta):
    st = _dual_env(monkeypatch)
    c, _ = _job_client(tmp_path, KEYS2)
    c.set_tier("quality")
    c.generate("s", "u", Out, cache=False)
    assert st.calls == [("KEY-PAID", "gemini-4-carbon")] and c.fallback_models[:2] == ["gemini-4-helium", "gemini-4-hydrogen"] and "gemini-4-argon" not in c.fallback_models      # carbon, then the cheapest tier, then the dearer neon


@pytest.mark.usefixtures("strongest")
def test_quality_with_all_paid_keys_capped_falls_back_to_free_helium_with_hebrew_warning(monkeypatch, tmp_path, _meta):
    st = _cap_env(monkeypatch)
    budget.set_cap(None)
    keys = {"gemini_keys": [_entry("p1", "paid", 1.0), _entry("f", "free")]}
    c, events = _job_client(tmp_path, keys)
    c.set_tier("quality")
    c.generate("s", "u", Out, cache=False)                                                 # p1 burns its ₪1 cap on neon
    c.generate("s", "u", Out, cache=False)
    assert st.calls == ["KEY-p1", "KEY-f"] and c.is_paid_key is False and c.model == "gemini-4-helium"
    warn = [kw for t, kw in events if t == "warning" and kw["code"] == "W_BUDGET_FALLBACK_FREE"]
    assert len(warn) == 1 and warn[0]["args"]["model"] == "gemini-4-helium" and "מודל חינמי" in warn[0]["args"]["text"]


def test_legacy_global_zero_cap_with_a_paid_key_cap_still_routes_quality_to_neon_first(monkeypatch, tmp_path, _meta):
    st = _cap_env(monkeypatch)
    seed_pricing({"gemini-4-helium": (1.5, 7.5, True), "gemini-4-hydrogen": (1.5, 7.5, True), "gemini-4-neon": (3, 15, False), "gemini-4-carbon": (4, 20, False)})
    lc.invalidate_model_cache()
    budget.set_cap(0.0)                                                                    # legacy global ₪0, but p1 has its own ₪10 cap
    ents = [_entry("p1", "paid", 10.0), _entry("f", "free")]
    assert budget.paid_allowed(False, ents) is True and budget.paid_allowed(False, [_entry("p1", "paid", 0.0), _entry("f", "free")]) is False
    assert budget.paid_allowed(False, [_entry("p1", "paid"), _entry("f", "free")]) is False         # legacy paid entry inherits the global ₪0
    assert budget.paid_allowed(False) is False and budget.paid_allowed(True, ents) is False
    c, _ = _job_client(tmp_path, {"gemini_keys": ents})
    c.set_tier("quality")
    c.generate("s", "u", Out, cache=False)
    assert st.calls == ["KEY-p1"] and c.is_paid_key is True and c.model == "gemini-4-neon"


# ============================================================================ data-driven routing over unseen future models (no model name is known to the code)
FUTURE = ["gemini-5-lite", "gemini-4.5-flash", "gemini-5-mid", "gemini-5-top", "gemini-5-alpha"]
FUTURE_PRICES = {"gemini-5-lite": (0.1, 0.4, True), "gemini-4.5-flash": (0.2, 0.3, True), "gemini-5-mid": (1, 3, False), "gemini-5-top": (4, 12, False), "gemini-5-alpha": (4, 12, False)}


def _future():
    seed_pricing(FUTURE_PRICES)
    return [lc.ModelInfo(id=i, display_name=i) for i in FUTURE]


def test_future_economy_takes_the_strongest_model_of_the_cheapest_price_tier():
    live = _future()
    assert lc.price_tiers(live) == [["gemini-4.5-flash", "gemini-5-lite"], ["gemini-5-mid"], ["gemini-5-alpha", "gemini-5-top"]]      # price 0.5 / 4 / 16; flash beats lite at the same price
    assert lc.tier_order(live, "economy") == ["gemini-5-mid", "gemini-5-alpha", "gemini-5-top", "gemini-5-lite", "gemini-4.5-flash"]      # latest gen, non-lite first; lite / older last
    c = paid({}, tier="economy", live=FUTURE, explicit_model=False)
    assert c.generate("s", "u", Out, cache=False).n == 1 and c.model == "gemini-5-mid" and c.fallback_models[0] == "gemini-5-alpha"


def test_future_quality_starts_one_price_tier_up_and_keeps_dearer_tiers_as_fallbacks():
    live = _future()
    assert lc.tier_order(live, "quality") == ["gemini-5-alpha", "gemini-5-top", "gemini-5-mid", "gemini-5-lite", "gemini-4.5-flash"]      # gen-5 non-lite pool only: 2nd-lowest tier, cheapest, then lite / older
    c = paid({}, tier="quality", live=FUTURE, explicit_model=False)
    assert c.generate("s", "u", Out, cache=False).n == 1 and c.model == "gemini-5-alpha" and c.fallback_models[:2] == ["gemini-5-top", "gemini-5-mid"]
    one = [m for m in live if m.id in ("gemini-5-top", "gemini-5-alpha")]
    assert lc.tier_order(one, "quality") == lc.tier_order(one, "economy") == ["gemini-5-alpha", "gemini-5-top"]      # a single price tier: its strongest first (tie-break table, then id)


def test_future_free_key_takes_the_highest_ranked_free_model_and_steps_down_on_failure():
    ids = ["gemini-5-lite", "gemini-5-mid", "gemini-5-top", "gemini-4.5-flash"]
    seed_pricing({"gemini-5-lite": (0.1, 0.4, True), "gemini-5-mid": (0.2, 0.8, True), "gemini-5-top": (1, 3, True), "gemini-4.5-flash": (0.2, 0.3, True)})
    live = [lc.ModelInfo(id=i, display_name=i) for i in ids]
    assert lc.free_tier_order(live) == ["gemini-5-top", "gemini-5-mid", "gemini-5-lite", "gemini-4.5-flash"]      # newest generation, then strongest tier; no fixed list
    c = Gem({"gemini-5-top": [http(503), http(503)]}, live=ids)
    c.paid_routing = False
    assert c.generate("s", "u", Out, cache=False).n == 1
    assert c.seen[0] == "gemini-5-top" and c.model == "gemini-5-mid"                                              # transient failures step down to the next free model


# ============================================================================ regression: lite / older generations never enter the primary paid pool
MIXED = ["gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-3.1-flash-lite", "gemini-3.8-flash", "gemini-4-helium", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"]
MIXED_PRICES = {"gemini-2.5-flash-lite": (0.1, 0.4, True), "gemini-2.5-flash": (0.3, 2.5, True), "gemini-3.1-flash-lite": (0.25, 1.5, True), "gemini-3.8-flash": (0.75, 3.75, True),
                "gemini-4-hydrogen": (1.5, 7.5, True), "gemini-4-neon": (3, 15, False), "gemini-4-carbon": (4, 20, False)}      # helium is not in the pricing cache: it takes the conservative fallback rate = hydrogen's tier


def test_mixed_live_list_quality_neon_economy_helium_older_generations_only_after_all_latest_fail():
    seed_pricing(MIXED_PRICES)
    live = [lc.ModelInfo(id=i, display_name=i) for i in MIXED]
    q, e = lc.tier_order(live, "quality"), lc.tier_order(live, "economy")
    assert q[0] == "gemini-4-neon" and e[0] == "gemini-4-helium"
    gen4 = {"gemini-4-helium", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"}
    for order in (q, e):
        assert set(order[:4]) == gen4                                                                  # every latest-generation candidate before any other
        assert order[4:] == ["gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite"]      # then older / lite, newest first
    c = paid({}, tier="quality", live=MIXED, explicit_model=False)
    assert c.generate("s", "u", Out, cache=False).n == 1 and c.model == "gemini-4-neon" and "gemini-3.1-flash-lite" not in c.fallback_models[:3]
    c = paid({}, tier="economy", live=MIXED, explicit_model=False)
    assert c.generate("s", "u", Out, cache=False).n == 1 and c.model == "gemini-4-helium"


def test_paid_economy_503s_step_up_through_every_latest_generation_tier_before_older_or_lite_models():
    seed_pricing(MIXED_PRICES)
    fail = {m: [http(503)] * 6 for m in ("gemini-4-helium", "gemini-4-hydrogen", "gemini-4-neon")}
    c = paid(fail, tier="economy", live=MIXED, explicit_model=False)
    assert c.generate("s", "u", Out, cache=False).n == 1
    order = list(dict.fromkeys(c.seen))
    assert order == ["gemini-4-helium", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"] and c.model == "gemini-4-carbon"      # cheapest tier -> next up -> highest
    assert not {"gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite"} & set(c.seen)
    allfail = {m: [http(503)] * 6 for m in MIXED[4:]}
    c = paid(allfail, tier="economy", live=MIXED, explicit_model=False)
    c.generate("s", "u", Out, cache=False)
    order = list(dict.fromkeys(c.seen))
    assert order[:4] == ["gemini-4-helium", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"] and order[4] == "gemini-3.8-flash"      # older / lite only once every gen-4 model failed


def test_shorts_window_scan_and_reduce_both_use_the_quality_tier():
    """map_reduce sets tier='quality' before every window scan and before the global reduce (never 'economy')."""
    from podcast_engine.intelligence import auto_edit as ae
    from tests.unit import test_auto_edit as tae

    class TierClient(tae.FakeClient):
        def __init__(self):
            super().__init__()
            self.tier, self.tiers_at_call = "economy", []

        def set_tier(self, t):
            self.tier = t

        def generate(self, system, user, schema, *, cache=True):
            self.tiers_at_call.append((schema.__name__, self.tier))
            return super().generate(system, user, schema, cache=cache)

    c = TierClient()
    ae.map_reduce(tae.transcript(), tae.persona(llm={"window_minutes": 4}), c)
    scans = [t for s, t in c.tiers_at_call if s == "WindowPlan"]
    assert len(scans) > 1 and set(scans) == {"quality"}
    assert [t for s, t in c.tiers_at_call if s == "GlobalPlan"] == ["quality"]


# ============================================================================ paid_economy tier + the _intel_client / call-site routing fixes
REAL_PRICES = {"gemini-4-hydrogen": (1.5, 7.5, True), "gemini-4-neon": (3, 15, False), "gemini-4-carbon": (4, 20, False), "gemini-4-argon": (4, 20, False),
               "gemini-3-flash-lite": (0.1, 0.4, True)}      # helium is absent from the cache on purpose (as in the real one): the fallback rate = hydrogen's tier
_REPLY = {"Out": '{"n": 1}', "MdDoc": '{"markdown": "x"}', "RatingBatch": '{"items": []}'}


def _real_env(monkeypatch):
    """Real GeminiClient routing/billing with the real price ladder; the SDK edge records (key, model) and replies by schema name."""
    seed_pricing(REAL_PRICES)
    lc.invalidate_model_cache()
    st = SimpleNamespace(calls=[])
    monkeypatch.setattr(lc.GeminiClient, "_list_raw", lambda self: [{"id": f"models/{i}", "actions": ["generateContent"]} for i in PAID_LIVE])

    def call(self, system, user, schema):
        fp = lc.key_fingerprint(self._key) if self.is_paid_key else None
        budget.check(self.model, self.is_paid_key, fp, self._key_cap() if fp else None)
        budget.set_active_model(self.model)
        st.calls.append((self._key, self.model))
        budget.record(self.model, 10_000, 10_000, 0, self.is_paid_key, fp)
        return _REPLY.get(schema.__name__, "{}")

    monkeypatch.setattr(lc.GeminiClient, "_call", call)
    return st


def _intel_factory(entries):
    """The real `Engine._intel_client` on a minimal stand-in `self` (keys + typed entries only)."""
    from podcast_engine.ipc import handlers as h

    me = SimpleNamespace(keys={"gemini_free": "KEY-f", "gemini_paid": "KEY-p1"}, gemini_entries=entries, emit=lambda *a, **k: None, _read_profile=lambda *a: ("", None))
    me._client_keys = lambda: {**me.keys, "gemini_keys": list(me.gemini_entries)}
    return me, lambda auto_free=False: h.Engine._intel_client(me, auto_free)


def test_paid_economy_uses_the_economy_order_on_the_paid_key_and_is_a_known_tier():
    live = [lc.ModelInfo(id=i, display_name=i) for i in PAID_LIVE + ["gemini-3-flash-lite"]]
    seed_pricing(REAL_PRICES)
    assert "paid_economy" in lc.TIERS and lc.tier_order(live, "paid_economy") == lc.tier_order(live, "economy")
    assert lc.tier_order(live, "paid_economy")[:3] == ["gemini-4-helium", "gemini-4-hydrogen", "gemini-4-neon"] and lc.tier_order(live, "quality")[0] == "gemini-4-neon"


def test_intel_client_synthesize_starts_on_paid_helium_not_neon_and_not_free(monkeypatch, _meta):
    from podcast_engine.intelligence import channel_style as cs

    st = _real_env(monkeypatch)
    budget.set_cap(None)
    monkeypatch.setattr(cs.ch, "read_catalog", lambda plat: [{"title": "t", "description": "d", "view_count": 1}])
    monkeypatch.setattr(cs.ch, "write_guide", lambda name, text: None)
    monkeypatch.setattr(cs, "ensure_playbook", lambda: None)
    monkeypatch.setattr(cs, "_read", lambda name: "")
    _, make = _intel_factory([_entry("p1", "paid"), _entry("f", "free")])
    client = make(False)
    assert client._explicit_model is False and client.is_paid_key is True
    assert cs.synthesize(client) == ["youtube_style_guide", "tiktok_shorts_insights", "editor_thinking_playbook"]
    assert st.calls == [("KEY-p1", "gemini-4-helium")] * 3          # all three guides: paid key, cheapest latest-gen tier; never neon, never the free key


def test_rate_catalog_starts_on_paid_helium(monkeypatch, _meta):
    from podcast_engine.intelligence import channel_style as cs

    st = _real_env(monkeypatch)
    budget.set_cap(None)
    monkeypatch.setattr(cs, "unrated", lambda: [{"platform": "youtube", "id": "v1", "title": "t"}])
    monkeypatch.setattr(cs, "_neighbor_ctx", lambda: {})
    monkeypatch.setattr(cs.ch, "update_catalog_item", lambda *a, **k: True)
    _, make = _intel_factory([_entry("p1", "paid"), _entry("f", "free")])
    client = make(False)
    cs.rate_catalog(client)
    assert st.calls == [("KEY-p1", "gemini-4-helium")] and client.tier == "paid_economy"
    assert client.fallback_models[0] == "gemini-4-hydrogen"       # the fallback chain follows the active tier, not the function default


def test_intel_client_with_free_ai_on_never_touches_the_paid_key(monkeypatch, _meta):
    from podcast_engine.intelligence import channel_style as cs

    st = _real_env(monkeypatch)
    budget.set_cap(None)
    monkeypatch.setattr(cs, "unrated", lambda: [{"platform": "youtube", "id": "v1", "title": "t"}])
    monkeypatch.setattr(cs, "_neighbor_ctx", lambda: {})
    monkeypatch.setattr(cs.ch, "update_catalog_item", lambda *a, **k: True)
    _, make = _intel_factory([_entry("p1", "paid"), _entry("f", "free")])
    cs.rate_catalog(make(True))
    assert [k for k, _ in st.calls] == ["KEY-f"]


def test_auto_edit_scan_reduce_and_boundary_start_on_paid_neon(monkeypatch, tmp_path, _meta):
    from tests.unit import test_auto_edit as tae

    st = _real_env(monkeypatch)
    budget.set_cap(None)
    reply = dict(_REPLY)
    monkeypatch.setattr(lc.GeminiClient, "_call", lambda self, system, user, schema: (
        st.calls.append((self._key, self.model, schema.__name__)), budget.record(self.model, 1000, 1000, 0, self.is_paid_key),
        '{"removals": [{"from_id": "U0003", "to_id": "U0004", "reason": "major_stutter_retake"}]}' if schema.__name__ == "WindowPlan" and "חלון 1/" in user else reply.get(schema.__name__, "{}"))[-1])
    c, _ = _job_client(tmp_path, {"gemini_keys": [_entry("p1", "paid"), _entry("f", "free")]})
    t = tae.transcript()
    ae.run(t, tae.persona(llm={"window_minutes": 4}), c)
    by = {}
    for k, mdl, sch in st.calls:
        by.setdefault(sch, set()).add((k, mdl))
    assert by["WindowPlan"] == {("KEY-p1", "gemini-4-neon")} and by["GlobalPlan"] == {("KEY-p1", "gemini-4-neon")}
    assert by["BoundaryPlan"] == {("KEY-p1", "gemini-4-neon")}


@pytest.mark.parametrize("tier,first", [("paid_economy", "gemini-4-helium"), ("quality", "gemini-4-neon")])
def test_all_paid_keys_capped_falls_back_to_free_with_hebrew_warning_for_paid_economy_and_quality(monkeypatch, tmp_path, _meta, tier, first):
    st = _real_env(monkeypatch)
    budget.set_cap(None)
    c, events = _job_client(tmp_path, {"gemini_keys": [_entry("p1", "paid", 0.05), _entry("f", "free")]})
    c.set_tier(tier)
    c.generate("s", "u", Out, cache=False)                                                  # p1 burns its ₪0.05 cap on the tier's first model
    assert st.calls[0] == ("KEY-p1", first)
    c.generate("s", "u", Out, cache=False)
    assert [k for k, _ in st.calls] == ["KEY-p1", "KEY-f"] and c.is_paid_key is False and c.model == "gemini-4-helium"
    warn = [kw for t, kw in events if t == "warning" and kw["code"] == "W_BUDGET_FALLBACK_FREE"]
    assert len(warn) == 1 and "מודל חינמי" in warn[0]["args"]["text"] and warn[0]["args"]["model"] == "gemini-4-helium"


def test_library_distill_sets_the_economy_tier_explicitly():
    from podcast_engine.workspace import shorts_library as lib

    class C:
        tier = "quality"

        def set_tier(self, t):
            self.tier = t

        def generate(self, system, user, schema, *, cache=True):
            self.at_call = self.tier
            return lib.Insight(why="w", rules=["r"])

    c = C()
    lib.distill(c, "tx", True, "")
    assert c.at_call == "economy"


def test_job_preflight_key_check_sees_typed_gemini_keys_only():
    """Regression: only `gemini_keys` (free cap 0 + paid cap 10), legacy `gemini` slot empty -> job preflight must not raise E_API_KEY_MISSING."""
    from podcast_engine.core import hardware
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.pipeline.jobs import _llm_key_present

    h = Engine.__new__(Engine)
    h.keys = {"gemini": None, "gemini_api_key": None}
    h._set_gemini_entries([_entry("free", "free", 0), _entry("paid", "paid", 10)])
    keys = h._client_keys()
    assert not keys.get("gemini")                                   # the old check (keys.get("gemini")) saw nothing
    assert _llm_key_present(keys, "gemini")
    assert not _llm_key_present({"gemini": None, "gemini_keys": []}, "gemini")
    assert _llm_key_present({"gemini": "LEGACY"}, "gemini")        # legacy single key still works
    assert _llm_key_present({"anthropic": "A"}, "anthropic") and not _llm_key_present({}, "anthropic")
    with pytest.raises(EngineError) as ei:                          # the gate itself is unchanged
        hardware.preflight(project_dir=None, sources=[], needs_llm=True, llm_key_present=_llm_key_present({}, "gemini"))
    assert ei.value.code == "E_API_KEY_MISSING"


def test_topic_pipeline_stages_reach_the_right_paid_models(monkeypatch, tmp_path, _meta):
    """Topic map + narrative seam check on `paid_economy`; cutter, cleanup and reels on `quality`. Never the free key."""
    from tests.unit import test_auto_edit as tae
    from tests.unit import test_topic_pipeline as ttp

    st = _real_env(monkeypatch)
    budget.set_cap(None)
    t = tae.long_transcript(80)
    maps = ttp.topics(t, [0, 15, 30, 45, 60])

    def call(self, system, user, schema):
        st.calls.append((self._key, self.model, schema.__name__))
        budget.record(self.model, 1000, 1000, 0, self.is_paid_key)
        return maps.model_dump_json() if schema.__name__ == "TopicMap" else ttp.reel_plan(user).model_dump_json() if schema.__name__ == "ReelPlan" else "{}"
    monkeypatch.setattr(lc.GeminiClient, "_call", call)
    c, _ = _job_client(tmp_path, {"gemini_keys": [_entry("p1", "paid"), _entry("f", "free")]})
    dec, _ = ae.run(t, tae.persona(), c)
    assert dec.shorts and all(s["segments"] for s in dec.shorts)
    by = {n: {(k, m) for k, m, x in st.calls if x == n} for _, _, n in st.calls}
    assert by["TopicMap"] == by["SeamReport"] == {("KEY-p1", "gemini-4-helium")}
    assert by["EpisodeCut"] == by["TopicCleanup"] == by["ReelPlan"] == {("KEY-p1", "gemini-4-neon")}
