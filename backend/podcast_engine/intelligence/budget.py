"""Hard AI spending cap in ILS (₪): a persistent ledger, a pre-call guard and exact post-call accounting.

`<app>/profiles/budget_ledger.json`: {cap_ils, spent_ils, usd_to_ils, calls[]}. `cap_ils` None/0 = unlimited. Gemini only (the paid API)."""
from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime, timezone

from ..core import paths
from ..core.atomic import read_json, write_json_atomic
from ..core.errors import EngineError

DEFAULT_USD_TO_ILS = 3.7
MAX_LOGGED_CALLS = 500
# USD per 1M tokens: (input, output). Exact ids first, then by family keyword, then the conservative fallback.
MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-pro": (1.25, 10.0),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.0-flash-lite": (0.075, 0.30),
    "gemini-3-pro": (2.00, 12.00),
    "gemini-3-flash": (0.50, 3.00),
}
FAMILY_PRICING_USD_PER_1M = (("lite", (0.10, 0.40)), ("flash", (0.50, 3.00)), ("pro", (2.00, 12.00)))
FALLBACK_PRICING_USD_PER_1M = (2.00, 12.00)          # unknown / new ids: price like the dearest family, never under-count
_LOCK = threading.RLock()
_listener: Callable[[], None] | None = None          # the engine pushes `budget_status` to the UI after every accounted call


def set_listener(fn: Callable[[], None] | None) -> None:
    global _listener
    _listener = fn


def pricing(model: str) -> tuple[float, float]:
    mid = (model or "").lower().removeprefix("models/")
    if mid in MODEL_PRICING_USD_PER_1M:
        return MODEL_PRICING_USD_PER_1M[mid]
    for key, rate in FAMILY_PRICING_USD_PER_1M:
        if key in mid:
            return rate
    return FALLBACK_PRICING_USD_PER_1M


def cost_ils(model: str, input_tokens: int, output_tokens: int, usd_to_ils: float = DEFAULT_USD_TO_ILS) -> float:
    pin, pout = pricing(model)
    return (max(0, input_tokens) * pin + max(0, output_tokens) * pout) / 1_000_000 * usd_to_ils


def _file():
    return paths.app_dirs().profiles / "budget_ledger.json"


def read() -> dict:
    f = _file()
    try:
        d = read_json(f) if f.is_file() else {}
    except EngineError:
        d = {}
    d = d if isinstance(d, dict) else {}
    cap = d.get("cap_ils")
    rate = d.get("usd_to_ils")
    return {"cap_ils": float(cap) if isinstance(cap, (int, float)) and cap > 0 else None,
            "spent_ils": float(d["spent_ils"]) if isinstance(d.get("spent_ils"), (int, float)) else 0.0,
            "usd_to_ils": float(rate) if isinstance(rate, (int, float)) and rate > 0 else DEFAULT_USD_TO_ILS,
            "calls": [c for c in d.get("calls", []) if isinstance(c, dict)][-MAX_LOGGED_CALLS:]}


def _write(d: dict) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(_file(), d, indent=None)


def status() -> dict:
    d = read()
    return {"cap_ils": d["cap_ils"], "spent_ils": round(d["spent_ils"], 4), "usd_to_ils": d["usd_to_ils"], "calls": len(d["calls"])}


def set_cap(cap_ils: float | None, usd_to_ils: float | None = None) -> dict:
    with _LOCK:
        d = read()
        d["cap_ils"] = float(cap_ils) if cap_ils and cap_ils > 0 else None
        if usd_to_ils and usd_to_ils > 0:
            d["usd_to_ils"] = float(usd_to_ils)
        _write(d)
    return status()


def reset() -> dict:
    with _LOCK:
        d = read()
        d["spent_ils"], d["calls"] = 0.0, []
        _write(d)
    return status()


def check() -> None:
    """Before every paid call: refuse (no network touched) once the cap is spent."""
    d = read()
    cap = d["cap_ils"]
    if cap is not None and d["spent_ils"] >= cap:
        raise EngineError("E_BUDGET_CAP_REACHED", f"הגעת לתקרת התקציב שהגדרת (₪{d['spent_ils']:.2f} מתוך ₪{cap:.2f}). ניתן להגדיל או לאפס בהגדרות.",
                          details={"spent_ils": d["spent_ils"], "cap_ils": cap})


def record(model: str, input_tokens: int, output_tokens: int) -> float:
    """After a successful call: the exact cost from the response's usage metadata, appended atomically. -> the call's cost in ₪."""
    with _LOCK:
        d = read()
        c = cost_ils(model, input_tokens, output_tokens, d["usd_to_ils"])
        d["spent_ils"] += c
        d["calls"].append({"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": model, "input_tokens": int(input_tokens),
                           "output_tokens": int(output_tokens), "cost_ils": round(c, 6)})
        d["calls"] = d["calls"][-MAX_LOGGED_CALLS:]
        _write(d)
    if _listener:
        try:
            _listener()
        except Exception:                               # noqa: BLE001 — a UI push must never lose a paid reply
            pass
    return c
