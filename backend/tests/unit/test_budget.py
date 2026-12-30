"""Hard ₪ spending cap: token math, atomic ledger, pre-call block, self-creating intelligence folder."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest
from pydantic import BaseModel

from podcast_engine.core import paths
from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import budget, channel as ch
from podcast_engine.intelligence import llm_client as lc


def seed_pricing(models: dict, fetched_at: float | None = None) -> None:
    """Write `pricing_cache.json` the way the live fetch does (the engine has no static price table)."""
    import time

    f = paths.app_dirs().profiles / "pricing_cache.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"fetched_at": fetched_at or time.time(), "models": {k: {"input_usd_per_1m": i, "output_usd_per_1m": o, "has_free_tier": free}
                                                                                for k, (i, o, free) in models.items()}}), encoding="utf-8")


FLASH_RATES = {"gemini-2.5-flash": (0.30, 2.50, False), "gemini-2.5-flash-lite": (0.10, 0.40, False), "gemini-free-test": (1.5, 7.5, True)}


@pytest.fixture(autouse=True)
def _rates():
    seed_pricing(FLASH_RATES)


# A trimmed copy of the real page's structure (Markdoc inside HTML, `&quot;` escaped).
PAGE = """<html><body>
## Gemini 4 Hydrogen  {% id=&quot;gemini-4-hydrogen&quot; %}
*[`gemini-4-hydrogen`](/docs/models/gemini-4-hydrogen)*
  {% table %}
  * Feature
  * Free Tier
  * Paid Tier, per 1M tokens in USD

  ---

  * Input price
  * Free of charge
  * $1.50

  ---

  * Output price (including thinking tokens)
  * Free of charge
  * $7.50

  ---

  * Context caching price
  * Free of charge
  * $0.075
## Gemini 4 Carbon  {% id=&quot;gemini-4-carbon&quot; %}
*[`gemini-4-carbon`](/docs/models/gemini-4-carbon)*
  * Input price
  * Not available
  * $4.00 (text / image)

  * Output price (including thinking tokens)
  * Not available
  * $20.00
## Pricing for tools
no model here
</body></html>"""


def test_pricing_page_parser_cache_ttl_and_offline_fallback(monkeypatch):
    got = budget.parse_pricing(PAGE)
    assert got == {"gemini-4-hydrogen": {"input_usd_per_1m": 1.5, "output_usd_per_1m": 7.5, "has_free_tier": True},
                   "gemini-4-carbon": {"input_usd_per_1m": 4.0, "output_usd_per_1m": 20.0, "has_free_tier": False}}
    (paths.app_dirs().profiles / "pricing_cache.json").unlink()
    fetches = []
    fetch = lambda: fetches.append(1) or PAGE                                           # noqa: E731
    assert budget.refresh_live_pricing(fetch=fetch) is True and len(fetches) == 1
    f = paths.app_dirs().profiles / "pricing_cache.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    assert set(d["models"]) == {"gemini-4-hydrogen", "gemini-4-carbon"} and d["fetched_at"] > 0 and not list(f.parent.glob("*.tmp"))
    assert budget.refresh_live_pricing(fetch=fetch) is False and len(fetches) == 1       # fresh (< 24 h): no request
    assert budget.refresh_live_pricing(force=True, fetch=fetch) is True and len(fetches) == 2
    d["fetched_at"] -= 25 * 3600
    f.write_text(json.dumps(d), encoding="utf-8")
    assert budget.refresh_live_pricing(fetch=fetch) is True and len(fetches) == 3        # older than the 24 h TTL
    d["fetched_at"] -= 25 * 3600
    f.write_text(json.dumps(d), encoding="utf-8")
    assert budget.refresh_live_pricing(fetch=lambda: (_ for _ in ()).throw(OSError("offline"))) is False       # offline keeps the stale cache
    assert budget.get_model_pricing("gemini-4-hydrogen") == (1.5, 7.5)
    # resolution order: exact -> family prefix -> conservative fallback
    assert budget.get_model_pricing("models/gemini-4-hydrogen-preview-0601") == (1.5, 7.5)
    assert budget.get_model_pricing("gemini-9-unknown") == budget.FALLBACK_PRICING_USD_PER_1M == (1.50, 7.50)
    f.unlink()
    assert budget.get_model_pricing("gemini-4-hydrogen") == (1.50, 7.50) and budget.has_free_tier("gemini-4-hydrogen") is None      # first run, offline
    rates = budget.get_all_model_rates(["gemini-9-unknown"], usd_to_ils=3.7)
    assert rates == {"gemini-9-unknown": {"input_usd": 1.5, "output_usd": 7.5, "input_ils": 5.55, "output_ils": 27.75, "has_free_tier": None}}


def test_token_to_ils_math_and_pricing_fallbacks():
    # 1M in + 1M out of gemini-2.5-flash = $0.30 + $2.50 = $2.80 = ₪10.36 at 3.7
    assert budget.cost_ils("gemini-2.5-flash", 1_000_000, 1_000_000, 3.7) == pytest.approx(10.36)
    assert budget.cost_ils("models/gemini-2.5-flash-lite", 1_000_000, 0, 3.7) == pytest.approx(0.37)
    assert budget.get_model_pricing("mystery-model") == budget.FALLBACK_PRICING_USD_PER_1M
    assert budget.cost_ils("x", -5, -5) == 0.0


def test_ledger_persists_atomically_accumulates_and_resets():
    assert budget.status() == {"cap_ils": 0.0, "spent_ils": 0.0, "usd_to_ils": 3.7, "calls": 0, "key_spend": {}, "active_model": None, "active_key_tier": None, "active_key_label": None}     # default cap = ₪0
    budget.set_cap(35, 4.0)
    c = budget.record("gemini-2.5-flash", 100_000, 10_000)
    f = paths.app_dirs().profiles / "budget_ledger.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    assert d["cap_ils"] == 35.0 and d["usd_to_ils"] == 4.0 and d["spent_ils"] == pytest.approx(c)
    assert d["calls"][0]["model"] == "gemini-2.5-flash" and d["calls"][0]["input_tokens"] == 100_000 and d["calls"][0]["cost_ils"] > 0
    assert not list(f.parent.glob("*.tmp"))
    budget.record("gemini-2.5-flash", 100_000, 10_000)
    assert budget.status()["calls"] == 2 and budget.status()["spent_ils"] == pytest.approx(2 * c, abs=1e-3)
    assert budget.reset()["spent_ils"] == 0.0 and budget.status()["cap_ils"] == 35.0
    assert budget.set_cap(0)["cap_ils"] == 0.0
    budget.check("gemini-free-test")                                     # ₪0 cap: free-tier models still run
    with pytest.raises(EngineError) as ei:
        budget.check("gemini-2.5-flash")                                 # ₪0 cap: paid models are refused
    assert ei.value.code == "E_BUDGET_CAP_REACHED"
    assert budget.record("gemini-free-test", 1_000_000, 1_000_000) == 0.0          # free tier is charged ₪0
    assert budget.set_cap(None)["cap_ils"] is None                       # None = unlimited (API)
    budget.check("gemini-2.5-flash")


class Out(BaseModel):
    n: int


class _Models:
    def __init__(self, parent):
        self.parent = parent

    def generate_content(self, **kw):
        self.parent.requests += 1
        return NS(text='{"n": 1}', prompt_feedback=None, candidates=[NS(finish_reason="STOP", safety_ratings=[])],
                  usage_metadata=NS(prompt_token_count=1_000_000, candidates_token_count=100_000, thoughts_token_count=0))


def _client(monkeypatch):
    fake = NS(requests=0)
    fake.models = _Models(fake)
    monkeypatch.setattr(lc.GeminiClient, "_client", lambda self: fake)
    monkeypatch.setattr(lc.GeminiClient, "_config", lambda self, *a: None)
    return lc.GeminiClient(allow_cloud=True, api_key="K", model="gemini-2.5-flash"), fake


def test_a_call_is_accounted_and_the_next_one_is_blocked_before_the_api_once_the_cap_is_spent(monkeypatch):
    import sys
    import types

    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setitem(sys.modules, "google.genai", types.ModuleType("google.genai"))
    sys.modules["google"].genai = sys.modules["google.genai"]
    c, fake = _client(monkeypatch)
    budget.set_cap(1.0)                                                     # one call costs ₪(0.30+0.25)*3.7 ≈ 2.04
    assert c.generate("s", "u1", Out, cache=False).n == 1 and fake.requests == 1
    assert budget.status()["spent_ils"] == pytest.approx((0.30 + 0.25) * 3.7)
    with pytest.raises(EngineError) as ei:
        c.generate("s", "u2", Out, cache=False)
    assert ei.value.code == "E_BUDGET_CAP_REACHED" and fake.requests == 1   # blocked: no second request
    assert "₪2.04 מתוך ₪1.00" in ei.value.he_message
    budget.set_cap(None)
    assert c.generate("s", "u3", Out, cache=False).n == 1 and fake.requests == 2


def test_the_intelligence_folder_is_created_on_demand_and_listed_in_the_status():
    d = paths.app_dirs().profiles / "channel_intelligence"
    assert not d.exists()
    ch.save_sources(["https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"])
    assert d.is_dir() and (d / "sources.json").is_file()
    import shutil

    shutil.rmtree(d)
    assert ch.ci_dir() == d and d.is_dir()                                  # every accessor re-creates it
    assert ch.file_status() and d.is_dir()


def test_every_accounted_call_notifies_the_listener_and_a_failing_listener_is_harmless():
    seen: list[float] = []
    budget.set_listener(lambda: seen.append(budget.status()["spent_ils"]))
    try:
        budget.record("gemini-2.5-flash", 1000, 1000)
        assert len(seen) == 1 and seen[0] > 0
        budget.set_listener(lambda: 1 / 0)
        assert budget.record("gemini-2.5-flash", 1000, 1000) > 0
    finally:
        budget.set_listener(None)


def test_zero_cap_gate_agrees_with_the_free_model_list_for_models_the_pricing_cache_has_not_seen():
    seed_pricing({"gemini-3.8-flash": (0.75, 3.75, True), "gemini-4-neon": (3.0, 15.0, False)})
    budget.set_cap(0.0)
    budget.check("gemini-3.7-flash")                                            # unseen flash model: free by the same name rule the model list uses
    budget.check("gemini-3.8-flash")
    for paid in ("gemini-4-neon", "gemini-3.9-pro"):                            # cached as paid / unseen pro
        with pytest.raises(EngineError) as ei:
            budget.check(paid)
        assert ei.value.code == "E_BUDGET_CAP_REACHED"


def test_free_auto_and_zero_cap_are_the_defaults_and_saved_values_win():
    from podcast_engine.models.state import RunSettings

    assert RunSettings().auto_free is True and budget.status()["cap_ils"] == 0.0
    assert RunSettings(auto_free=False).auto_free is False            # an explicitly saved choice is kept
    budget.set_cap(35)
    assert budget.status()["cap_ils"] == 35.0                         # a saved cap is never overwritten by the default


# ---- implicit-cache billing + pricing-cache refresh/fallback ----------------------------------------------------------------

def _paid(monkeypatch=None):
    seed_pricing({"gemini-4-carbon": (4.0, 20.0, False)})
    budget.set_cap(None, 4.0)


def test_cached_tokens_bill_at_five_percent_of_the_input_rate():
    _paid()
    # 1M input of which 400k cached: 600k*$4 + 400k*$4*5% = $2.4 + $0.08 = $2.48 -> ₪9.92 at 4.0 (no output)
    assert budget.cost_ils("gemini-4-carbon", 1_000_000, 0, 4.0, cached_tokens=400_000) == pytest.approx(9.92)
    assert budget.cost_ils("gemini-4-carbon", 1_000_000, 0, 4.0) == pytest.approx(16.0)         # default 0 cached = unchanged
    c = budget.record("gemini-4-carbon", 1_000_000, 0, cached_tokens=400_000)
    assert c == pytest.approx(9.92) and budget.read()["calls"][-1]["cached_tokens"] == 400_000


def test_cached_tokens_above_input_are_clamped():
    _paid()
    # all input counted as cached (clamped at 0 full-rate tokens): 1M * $4 * 5% = $0.2 -> ₪0.80
    assert budget.cost_ils("gemini-4-carbon", 1_000_000, 0, 4.0, cached_tokens=5_000_000) == pytest.approx(0.8)
    assert budget.record("gemini-4-carbon", 1_000_000, 0, cached_tokens=5_000_000) == pytest.approx(0.8)


def test_old_ledger_entries_without_cached_tokens_still_read():
    _paid()
    f = budget._file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"cap_ils": None, "spent_ils": 1.0, "calls": [{"timestamp": "t", "model": "m", "input_tokens": 5, "output_tokens": 1, "cost_ils": 1.0}]}), "utf-8")
    d = budget.read()
    assert d["calls"][0].get("cached_tokens", 0) == 0 and d["spent_ils"] == 1.0
    budget.record("gemini-4-carbon", 10, 1)                                    # appending to an old ledger works; new entry has the field
    assert budget.read()["calls"][-1]["cached_tokens"] == 0 and len(budget.read()["calls"]) == 2


def test_failed_pricing_refresh_logs_a_warning(monkeypatch):
    seen = []
    monkeypatch.setattr(budget, "log", lambda *a, **k: seen.append((a, k)))

    def boom():
        raise OSError("offline")

    assert budget.refresh_live_pricing(force=True, fetch=boom) is False
    assert seen and seen[0][1]["level"] == "WARN" and "OSError: offline" in seen[0][1]["error"]


def test_helium_and_hydrogen_missing_from_the_cache_are_not_billed_as_paid():
    seed_pricing({"gemini-4-carbon": (4.0, 20.0, False)})                      # helium/hydrogen absent
    budget.set_cap(None, 4.0)
    for m in ("gemini-4-helium", "gemini-4-hydrogen"):
        assert budget.has_free_tier(m) is None and budget.is_free_model(m) is True
        assert budget.record(m, 1_000_000, 1_000_000, cached_tokens=1000) == 0.0
    assert budget.record("gemini-4-carbon", 1_000_000, 0) > 0                  # a cached paid model is still billed


def _spend_two_keys():
    budget.set_cap(35, 4.0)
    budget.record("gemini-2.5-flash", 100_000, 10_000, is_paid_key=True, key_fp="fpA")
    budget.record("gemini-2.5-flash", 200_000, 20_000, is_paid_key=True, key_fp="fpB")
    return budget.read()


def test_reset_spend_zeroes_total_per_key_and_calls_but_keeps_the_cap():
    d = _spend_two_keys()
    assert d["spent_ils"] > 0 and set(d["keys"]) == {"fpA", "fpB"}
    st = budget.reset_spend()
    after = budget.read()
    assert st["spent_ils"] == 0.0 and st["cap_ils"] == 35.0 and after["usd_to_ils"] == 4.0
    assert after["keys"] == {} and after["calls"] == []
    budget.check("gemini-2.5-flash", is_paid_key=True, key_fp="fpA", key_cap_ils=0.01)       # stale per-key / global cap state is gone


def test_reset_spend_clears_a_reached_cap_state():
    budget.set_cap(1.0)
    budget.record("gemini-2.5-flash", 1_000_000, 100_000, is_paid_key=True, key_fp="fpA")      # ≈ ₪2.2 > the ₪1 cap
    with pytest.raises(EngineError) as ei:
        budget.check("gemini-2.5-flash", is_paid_key=True)
    assert ei.value.code == "E_BUDGET_CAP_REACHED"
    with pytest.raises(EngineError):
        budget.check("gemini-2.5-flash", is_paid_key=True, key_fp="fpA", key_cap_ils=0.5)
    budget.reset_spend()
    budget.check("gemini-2.5-flash", is_paid_key=True, key_fp="fpA", key_cap_ils=0.5)
    budget.check("gemini-2.5-flash", is_paid_key=True)


def test_reset_spend_single_key_only_removes_that_keys_spend():
    d = _spend_two_keys()
    budget.reset_spend("fpA")
    after = budget.read()
    assert after["keys"] == {"fpB": pytest.approx(d["keys"]["fpB"])}
    assert after["spent_ils"] == pytest.approx(d["keys"]["fpB"]) and len(after["calls"]) == 2
    budget.reset_spend("nope")                                                                  # unknown key: harmless
    assert budget.read()["spent_ils"] == pytest.approx(d["keys"]["fpB"])


def test_reset_budget_spend_command_leaves_saved_keys_and_per_key_caps_intact():
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as m

    entries = [{"id": "a", "key": "AIza-free", "tier": "free", "label": "f", "cap_ils": 0.0},
               {"id": "b", "key": "AIza-paid", "tier": "paid", "label": "p", "cap_ils": 12.5}]
    before = json.loads(json.dumps(entries))
    emitted = []
    eng = NS(gemini_entries=entries, _emit_budget=lambda c=None: emitted.append(budget.status()))
    _spend_two_keys()
    Engine.on_reset_budget_spend(eng, m.ResetBudgetSpend(id="r1"))
    assert eng.gemini_entries == before and [e["cap_ils"] for e in entries] == [0.0, 12.5]
    assert emitted[-1]["spent_ils"] == 0.0 and budget.read()["keys"] == {}
    assert m.ResetBudgetSpend(id="r2", key="fpA").key == "fpA"


def test_status_key_spend_by_safe_id(tmp_path, monkeypatch):
    from podcast_engine.intelligence import budget
    monkeypatch.setattr(budget, "read", lambda: {"cap_ils": 5.0, "spent_ils": 1.5, "usd_to_ils": 3.7, "calls": [], "keys": {"fp1": 1.25}})
    st = budget.status({"k1": "fp1", "k2": "fp2"})
    assert st["key_spend"] == {"k1": 1.25, "k2": 0.0}
