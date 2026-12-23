"""Hard AI spending cap in ILS (₪): a persistent ledger, a pre-call guard and exact post-call accounting.

`<app>/profiles/budget_ledger.json`: {cap_ils, spent_ils, usd_to_ils, calls[]}. `cap_ils` None/0 = unlimited. Gemini only (the paid API)."""
from __future__ import annotations

import html as _html
import math
import re
import threading
import time
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone

from ..core import paths
from ..core.atomic import read_json, write_json_atomic
from ..core.errors import EngineError
from ..core.log import log

DEFAULT_USD_TO_ILS = 3.7
MAX_LOGGED_CALLS = 500
# No static price table: rates are scraped live from Google's pricing page and cached for 24 h (`profiles/pricing_cache.json`).
PRICING_URL = "https://ai.google.dev/gemini-api/docs/pricing"
PRICING_TTL_SEC = 24 * 3600
FALLBACK_PRICING_USD_PER_1M = (1.50, 7.50)           # offline on the first run AND an unknown model id: a safe, conservative rate
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
_LOCK = threading.RLock()
_listener: Callable[[], None] | None = None          # the engine pushes `budget_status` to the UI after every accounted call


def set_listener(fn: Callable[[], None] | None) -> None:
    global _listener
    _listener = fn


# ------------------------------------------------------------------------------------------------ live pricing
_FIRST_USD = re.compile(r"\$\s*(\d+(?:\.\d+)?)")
_MODEL_CODE = re.compile(r"`(gemini[\w.\-]*)`")


def parse_pricing(page: str) -> dict[str, dict]:
    """The pricing page (Markdoc embedded in HTML) -> {model_id: {input_usd_per_1m, output_usd_per_1m, has_free_tier}}.
    Each `## <model>` section: the backticked model code(s) near its top, the first `Input price` / `Output price` rows of the
    Standard table (columns: feature | free tier | paid $). `has_free_tier` = that input row's free-tier cell says "Free of charge"."""
    text = _html.unescape(page)
    out: dict[str, dict] = {}
    for sec in re.split(r"\n## ", text)[1:]:
        ids = list(dict.fromkeys(_MODEL_CODE.findall(sec[:900])))
        ip = re.search(r"\*\s*Input price[^\n]*\n\s*\*\s*([^\n]*)\n\s*\*\s*([^\n]*)", sec)
        op = re.search(r"\*\s*Output price[^\n]*\n\s*\*\s*([^\n]*)\n\s*\*\s*([^\n]*)", sec)
        if not ids or not ip or not op:
            continue
        pin, pout = _FIRST_USD.search(ip.group(2)), _FIRST_USD.search(op.group(2))
        if not pin or not pout:
            continue
        rec = {"input_usd_per_1m": float(pin.group(1)), "output_usd_per_1m": float(pout.group(1)), "has_free_tier": "free of charge" in ip.group(1).lower()}
        for mid in ids:
            out.setdefault(mid.lower(), rec)
    return out


def _fetch_pricing_page() -> str:
    req = urllib.request.Request(PRICING_URL, headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=8) as r:                                  # noqa: S310 — a fixed https URL; follows the site's own redirect
        return r.read(4_000_000).decode("utf-8", "replace")


def _cache_file():
    return paths.app_dirs().profiles / "pricing_cache.json"


def _cache() -> dict:
    f = _cache_file()
    try:
        d = read_json(f) if f.is_file() else {}
    except EngineError as e:
        log("pricing", "pricing cache unreadable, using defaults", level="WARN", code=e.code)
        d = {}
    return d if isinstance(d, dict) else {}


def refresh_live_pricing(force: bool = False, fetch: Callable[[], str] | None = None) -> bool:
    """Fetch + parse the live prices when the cache is older than 24 h (or `force`). Never raises: offline keeps the cache. -> whether it was updated."""
    c = _cache()
    if not force and isinstance(c.get("fetched_at"), (int, float)) and time.time() - c["fetched_at"] < PRICING_TTL_SEC and c.get("models"):
        return False
    try:
        models = parse_pricing((fetch or _fetch_pricing_page)())
    except Exception as e:                                                               # noqa: BLE001 — offline / blocked / layout change
        log("pricing", "live pricing refresh failed, keeping the cache", level="WARN", error=f"{type(e).__name__}: {e}"[:200])
        return False
    if not models:
        log("pricing", "pricing page parsed to nothing, keeping the cache", level="WARN")
        return False
    _file = _cache_file()
    _file.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(_file, {"fetched_at": time.time(), "models": models}, indent=None)
    return True


def refresh_async(force: bool = False) -> None:
    """Background refresh: an API call never waits for it."""
    threading.Thread(target=lambda: refresh_live_pricing(force), name="pricing-refresh", daemon=True).start()


def _lookup(model_id: str) -> dict | None:
    """Exact id, else the longest cached id that is a prefix of it (or that it prefixes): `gemini-4-hydrogen-preview-0601` -> `gemini-4-hydrogen`."""
    mid = (model_id or "").lower().removeprefix("models/")
    models = _cache().get("models") or {}
    if mid in models:
        return models[mid]
    near = [k for k in models if mid.startswith(k) or k.startswith(mid)]
    return models[max(near, key=len)] if near and mid else None


def get_model_pricing(model_id: str) -> tuple[float, float]:
    """USD per 1M tokens (input, output): live/cached exact -> cached family prefix -> the conservative fallback."""
    r = _lookup(model_id)
    return (float(r["input_usd_per_1m"]), float(r["output_usd_per_1m"])) if r else FALLBACK_PRICING_USD_PER_1M


def has_free_tier(model_id: str) -> bool | None:
    """From the cache; None while it is unknown (the caller falls back to name heuristics)."""
    r = _lookup(model_id)
    return bool(r["has_free_tier"]) if r else None


def is_free_model(model_id: str) -> bool:
    """The ONE free/paid rule for the model list, the free rotation and the ₪0 gate: the live pricing cache first; for a model the cache has not
    seen yet, the same name rule `llm_client.enrich` uses. (A split rule made the rotation pick a model that the gate then refused.)"""
    c = has_free_tier(model_id)
    if c is not None:
        return c
    from .llm_client import _PAID_RE

    mid = (model_id or "").lower().removeprefix("models/")
    return mid.startswith("gemini") and not _PAID_RE.search(mid)


def get_all_model_rates(model_ids: list[str] | None = None, usd_to_ils: float | None = None) -> dict[str, dict]:
    """{model_id: {input_usd, output_usd, input_ils, output_ils, has_free_tier}}: the one source for the engine AND the UI.
    `model_ids` = the live-discovered models (resolved with the same rules as billing); omitted = everything cached."""
    rate = usd_to_ils or read()["usd_to_ils"]
    ids = model_ids if model_ids is not None else list((_cache().get("models") or {}))
    out = {}
    for mid in ids:
        i, o = get_model_pricing(mid)
        out[mid] = {"input_usd": i, "output_usd": o, "input_ils": round(i * rate, 2), "output_ils": round(o * rate, 2), "has_free_tier": has_free_tier(mid)}
    return out


CACHED_INPUT_RATE = 0.05          # Gemini implicit caching: cached prompt tokens bill at 5% of the model's input rate


def cost_ils(model: str, input_tokens: int, output_tokens: int, usd_to_ils: float = DEFAULT_USD_TO_ILS, cached_tokens: int = 0) -> float:
    """`input_tokens` includes the cached ones (Gemini's prompt_token_count): full rate for the rest, 5% for `cached_tokens` (clamped to the input)."""
    pin, pout = get_model_pricing(model)
    inp = max(0, input_tokens)
    cached = min(max(0, cached_tokens), inp)
    return ((inp - cached) * pin + cached * pin * CACHED_INPUT_RATE + max(0, output_tokens) * pout) / 1_000_000 * usd_to_ils


def _file():
    return paths.app_dirs().profiles / "budget_ledger.json"


def read() -> dict:
    f = _file()
    try:
        d = read_json(f) if f.is_file() else {}
    except EngineError as e:
        log("budget", "budget ledger unreadable, using defaults", level="WARN", code=e.code)
        d = {}
    d = d if isinstance(d, dict) else {}
    cap = d["cap_ils"] if "cap_ils" in d else 0.0            # default ₪0: free-tier models only
    rate = d.get("usd_to_ils")
    return {"cap_ils": None if cap is None else (max(0.0, float(cap)) if isinstance(cap, (int, float)) and not isinstance(cap, bool) else 0.0),
            "spent_ils": float(d["spent_ils"]) if isinstance(d.get("spent_ils"), (int, float)) else 0.0,
            "usd_to_ils": float(rate) if isinstance(rate, (int, float)) and rate > 0 else DEFAULT_USD_TO_ILS,
            "keys": {str(k): float(v) for k, v in (d.get("keys") if isinstance(d.get("keys"), dict) else {}).items()
                     if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)},     # per-key spend by fingerprint (older ledgers: none)
            "calls": [c for c in d.get("calls", []) if isinstance(c, dict)][-MAX_LOGGED_CALLS:]}


def normalize_key_cap(tier: str, cap: object, field: str = "cap_ils") -> float | None:
    """Per-key cap of a `gemini_keys` entry: free -> always 0.0 (₪0); paid -> None (= use the global cap, legacy) or a finite number >= 0.
    A negative / non-numeric / NaN / inf value on a paid key is refused with E_INVALID_ARGUMENT (Hebrew)."""
    if tier == "free":
        return 0.0
    if cap is None:
        return None
    if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not math.isfinite(cap) or cap < 0:
        raise EngineError("E_INVALID_ARGUMENT", "תקרת ההוצאה של מפתח בתשלום חייבת להיות מספר חיובי (₪) או ריקה", details={"field": field})
    return float(cap)


def key_cap(entry: dict, global_cap: float | None) -> float | None:
    """Effective cap of a stored entry: free = 0; paid with its own `cap_ils`; a legacy paid entry without one -> the global cap (None = unlimited)."""
    if entry.get("tier") == "free":
        return 0.0
    c = entry.get("cap_ils")
    return float(c) if isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c) and c >= 0 else global_cap


def key_spent(fingerprint: str) -> float:
    return float(read()["keys"].get(fingerprint, 0.0))


def _write(d: dict) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(_file(), d, indent=None)


def status(key_fps: dict[str, str] | None = None) -> dict:
    """`key_fps` = {safe key id: fingerprint}; `key_spend` is then {id: spent ₪} (never the key itself)."""
    d = read()
    return {"key_spend": {i: round(float(d["keys"].get(fp, 0.0)), 4) for i, fp in (key_fps or {}).items()},
            "cap_ils": d["cap_ils"], "spent_ils": round(d["spent_ils"], 4), "usd_to_ils": d["usd_to_ils"], "calls": len(d["calls"]),
            "active_model": _ACTIVE_MODEL, **active_key_fields()}


_ACTIVE_MODEL: str | None = None                     # the model the last Gemini call used (shown live in the footer / pill)


def set_active_model(model: str | None) -> None:
    global _ACTIVE_MODEL
    _ACTIVE_MODEL = model


def active_model() -> str | None:
    return _ACTIVE_MODEL


_ACTIVE_KEY: tuple[str | None, str | None] = (None, None)      # (tier, label) of the key the last Gemini call used; never the key itself


def set_active_key(tier: str | None, label: str | None = None) -> None:
    global _ACTIVE_KEY
    _ACTIVE_KEY = (tier if tier in ("free", "paid") else None, (label or "").strip()[:40] or None)


def active_key_fields() -> dict:
    """Event fields next to `active_model`: whether the running call is on a free (₪0) or a paid (billed) key, plus its optional label."""
    return {"active_key_tier": _ACTIVE_KEY[0], "active_key_label": _ACTIVE_KEY[1]}


def set_cap(cap_ils: float | None, usd_to_ils: float | None = None) -> dict:
    with _LOCK:
        d = read()
        d["cap_ils"] = None if cap_ils is None else max(0.0, float(cap_ils))      # None = unlimited (API only); 0 = free models only
        if usd_to_ils and usd_to_ils > 0:
            d["usd_to_ils"] = float(usd_to_ils)
        _write(d)
    return status()


def reset() -> dict:
    with _LOCK:
        d = read()
        d["spent_ils"], d["calls"], d["keys"] = 0.0, [], {}
        _write(d)
    return status()


def reset_spend(key_fp: str | None = None) -> dict:
    """Spend-only reset (atomic): zeroes accumulated spend, never the cap / saved keys / per-key `cap_ils` (those live elsewhere).
    `key_fp` None = every key (total, per-key rows, logged calls); else only that key's row, removed from the total as well."""
    with _LOCK:
        d = read()
        if key_fp is None:
            d["spent_ils"], d["calls"], d["keys"] = 0.0, [], {}
        else:
            d["spent_ils"] = max(0.0, d["spent_ils"] - d["keys"].pop(key_fp, 0.0))
        _write(d)
    return status()


def paid_allowed(auto_free: bool, entries: list[dict] | None = None) -> bool:
    """Paid routing: only with Free AI off AND a budget that permits paid calls: the global cap (None = unlimited, or > 0) OR at least one typed
    paid key whose own effective cap leaves room (None = unlimited, or > spent). A global ₪0 with no such key keeps paid calls blocked."""
    if auto_free:
        return False
    d = read()
    cap = d["cap_ils"]
    if cap is None or cap > 0:
        return True
    from .llm_client import key_fingerprint

    for e in entries or []:
        if isinstance(e, dict) and e.get("tier") == "paid" and e.get("key"):
            kc = key_cap(e, cap)
            if kc is None or kc > d["keys"].get(key_fingerprint(e["key"]), 0.0):
                return True
    return False


def check(model: str | None = None, is_paid_key: bool | None = None, key_fp: str | None = None, key_cap_ils: float | None = None) -> None:
    """Before every Gemini call (no network touched): cap None = unlimited; cap 0 = only the free key / free-tier models; else refuse paid spend once spent.
    `is_paid_key`: the key the call really uses (True = billed, False = ₪0 free key); None = legacy model-name rule.
    `key_fp` + `key_cap_ils`: a paid key's own cap (None = no per-key cap): refused once that key's accumulated spend reaches it (`details.key_capped`)."""
    d = read()
    if is_paid_key and key_fp and key_cap_ils is not None and d["keys"].get(key_fp, 0.0) >= key_cap_ils:
        raise EngineError("E_BUDGET_CAP_REACHED", f"מפתח Gemini בתשלום הגיע לתקרה שלו (₪{d['keys'].get(key_fp, 0.0):.2f} מתוך ₪{key_cap_ils:.2f}).",
                          details={"spent_ils": d["keys"].get(key_fp, 0.0), "cap_ils": key_cap_ils, "key_capped": True, "key": key_fp})
    cap = d["cap_ils"]
    free_model = is_free_model(model or "")
    spend = (not free_model) if is_paid_key is None else bool(is_paid_key)        # a paid key bills EVERY model, even a free-tier one
    if cap == 0 and not (is_paid_key and key_cap_ils) and (spend or not free_model):          # a free key still refuses paid-only models (the free rotation skips them)
        raise EngineError("E_BUDGET_CAP_REACHED", "תקרת התקציב היא ₪0: מותרים רק מודלים חינמיים. בחרו מודל חינמי או הגדילו את התקרה בהגדרות.",
                          details={"spent_ils": d["spent_ils"], "cap_ils": cap, "model": model})
    if cap is not None and cap > 0 and d["spent_ils"] >= cap and spend:      # spent: only ₪0 calls (free key / free-tier model) may continue
        raise EngineError("E_BUDGET_CAP_REACHED", f"הגעת לתקרת התקציב שהגדרת (₪{d['spent_ils']:.2f} מתוך ₪{cap:.2f}). ניתן להגדיל או לאפס בהגדרות.",
                          details={"spent_ils": d["spent_ils"], "cap_ils": cap})


def record(model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0, is_paid_key: bool | None = None, key_fp: str | None = None) -> float:
    """After a successful call: the exact cost from the response's usage metadata, appended atomically. -> the call's cost in ₪.
    `is_paid_key`: False = the free key (always ₪0); True = the paid key (always the model's paid rate, 5% for cached tokens); None = legacy model-name rule."""
    with _LOCK:
        d = read()
        # free tier = ₪0; a model missing from the cache uses the same name rule as the gate (helium/hydrogen are not paid-by-default)
        free = is_free_model(model) if is_paid_key is None else not is_paid_key
        c = 0.0 if free else cost_ils(model, input_tokens, output_tokens, d["usd_to_ils"], cached_tokens)
        d["spent_ils"] += c
        if key_fp and c > 0:                                     # free keys / free models stay ₪0 and never create a per-key row
            d["keys"][key_fp] = d["keys"].get(key_fp, 0.0) + c
        d["calls"].append({"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": model, "input_tokens": int(input_tokens),
                           "output_tokens": int(output_tokens), "cached_tokens": max(0, int(cached_tokens or 0)), "cost_ils": round(c, 6)})
        d["calls"] = d["calls"][-MAX_LOGGED_CALLS:]
        _write(d)
    if _listener:
        try:
            _listener()
        except Exception as e:                          # noqa: BLE001 — a UI push must never lose a paid reply
            log("budget", "budget listener failed", level="DEBUG", error=f"{type(e).__name__}: {e}"[:200])
    return c
