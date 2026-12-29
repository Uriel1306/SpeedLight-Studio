"""Provider-neutral LLM client (ARCHITECTURE §7.6): Gemini (default) and Anthropic (optional) behind one `generate()`.

Invariants enforced HERE, so no caller can bypass them:
 * `allow_cloud=False` raises `E_LOCAL_ONLY` before the key is read, before the SDK is imported, before any socket exists.
 * HTTP 429/5xx/network errors retry with exponential backoff (honouring Retry-After); the final failure is a typed EngineError.
 * Replies are validated against a Pydantic model; one repair attempt, then `E_LLM_INVALID_OUTPUT`.
 * Keys are never written anywhere: the debug dump in `.studio/llm/` holds provider, model, prompts and reply only.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from ..core.atomic import write_json_atomic
from ..core.errors import EngineError
from ..core.log import log, register_secret, scrub, technical

T = TypeVar("T", bound=BaseModel)

MODEL_ID_RE = re.compile(r"^(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
QUICK_SWITCH_AFTER = 2
MAX_RETRIES = 5
BASE_DELAY = 1.0
OVERLOAD_BASE_DELAY = 2.0                   # 503/504: Google demand spike, give it 2s, 4s... (+ jitter) before retrying / failing over
MAX_DELAY = 60.0
HTTP_TIMEOUT_SEC = 45
HARD_CALL_SEC = HTTP_TIMEOUT_SEC + 15       # watchdog above the socket timeout: a hung socket can never keep one call alive longer than this
MODEL_CACHE_TTL = 1800.0                    # live model list per key: re-discovered after 30 min, on 404, on key change and on a free->paid mode switch
LONG_RETRY_SEC = 30.0                       # a 429 asking to wait longer than this is a quota, not a blip: switch model now


KEY_COOLDOWN_SEC = 6 * 3600                 # an exhausted key (RPD / repeated 429 on every model) is skipped this long; the daily quota resets within the day
_MAX_COOLED = 64                            # bounded: the oldest entries are dropped first
_COOLED: dict[str, float] = {}              # key fingerprint -> monotonic expiry (in memory only, never persisted; the key itself is never stored)
_COOL_LOCK = threading.Lock()


def key_fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def mark_key_cooldown(key: str | None, seconds: float = KEY_COOLDOWN_SEC) -> None:
    if not key:
        return
    now = time.monotonic()
    with _COOL_LOCK:
        for f in [f for f, t in _COOLED.items() if t <= now]:
            _COOLED.pop(f, None)
        _COOLED[key_fingerprint(key)] = now + seconds
        while len(_COOLED) > _MAX_COOLED:
            _COOLED.pop(min(_COOLED, key=_COOLED.__getitem__), None)


def key_cooled(key: str | None) -> bool:
    with _COOL_LOCK:
        t = _COOLED.get(key_fingerprint(key or ""))
    return t is not None and t > time.monotonic()


def reset_key_cooldowns() -> None:
    with _COOL_LOCK:
        _COOLED.clear()


_RETRY_DELAY_RE = re.compile(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", re.I)


def daily_quota(raw: BaseException, status: int | None, retry_after: float | None, *, include_long_retry: bool = True) -> bool:
    """429 that will not clear by retrying the same model: zero quota, a per-day quota, or a long `retryDelay`."""
    if status != 429:
        return False
    s = str(raw)
    if re.search(r"limit:\s*0\b|PerDay|per day|daily|quota exceeded for metric.*per_day", s, re.I):
        return True
    if not include_long_retry:
        return False
    m = _RETRY_DELAY_RE.search(s)
    wait = float(m.group(1)) if m else retry_after
    return wait is not None and wait > LONG_RETRY_SEC


class TransportError(Exception):
    """What a provider `_call` raises; carries the HTTP-ish status so retry logic is provider independent."""

    def __init__(self, status: int | None, message: str = "", retry_after: float | None = None, network: bool = False):
        super().__init__(message)
        self.status, self.retry_after, self.network = status, retry_after, network


def classify(exc: BaseException) -> TransportError:
    """Map any SDK exception to a TransportError using only duck-typed attributes (status_code / code / class name)."""
    if isinstance(exc, TransportError):
        return exc
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    status = status if isinstance(status, int) else None
    name = type(exc).__name__.lower()
    ra = None
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is not None:
        try:
            ra = float(headers.get("retry-after")) if headers.get("retry-after") else None
        except (TypeError, ValueError):
            ra = None
    if ra is None and (m := _RETRY_DELAY_RE.search(str(exc))):
        ra = float(m.group(1))
    net = status is None and any(k in name for k in ("timeout", "connection", "network", "connect", "ssl", "socket", "gaierror", "dns", "remoteprotocol", "readerror", "writeerror"))
    return TransportError(status, str(exc)[:200], ra, net)


def _he_with_type(code: str, raw: BaseException, status: int | None) -> str:
    """The catalogue sentence plus what exactly failed: `אין חיבור לרשת (ConnectionError)` / `(HTTP 400, ClientError)`."""
    from ..core.errors import CATALOG

    base = CATALOG[code][0]
    return f"{base} ({'HTTP ' + str(status) + ', ' if status else ''}{type(raw).__name__})"


class LlmClient(ABC):
    provider = "base"

    def __init__(self, *, allow_cloud: bool, api_key: str | None, model: str, cache_dir: Path | None = None,
                 sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None,
                 auto_resolve: bool = False, explicit_model: bool = True):
        self._allow = allow_cloud                                # bool, or a callable re-read before EVERY call (live NDA switch)
        self._key, self.model = api_key, model
        self._auto_resolve = auto_resolve
        self._explicit_model = explicit_model
        register_secret(api_key)                                 # every console line and UI error is scrubbed of it
        self.cache_dir, self._sleep, self._rng = cache_dir, sleep, rng or random.Random(0)
        self.calls = 0                                          # real provider calls (cache hits excluded)
        self.max_retries = MAX_RETRIES
        self.hard_timeout = HARD_CALL_SEC
        self.on_switch: Callable[[str], None] | None = None     # told the new model id on every fallback (shown in Processing)
        self.on_wait: Callable[[str], None] | None = None       # calm Hebrew cooldown/retry update sent to UI while sleeping
        self.has_outer_fallback: bool = False                   # True when FreeAutoClient has another free model to rotate to
        self.fallback_models: list[str] = []                    # tried in order when the current model stays 503/504 after QUICK_SWITCH_AFTER attempts
        self.max_output_tokens: int | None = None               # None = provider default (tests of a model use a tiny cap)
        self.paid_routing: bool = False                         # True only for auto_free=False AND a budget that allows paid calls (cap None / >0): the chain spans ALL live models
        self.tier: str = "economy"                              # paid routing only: "quality" = paid key, second-lowest price tier first; "paid_economy" = paid key, cheapest price tier first; "economy" = free key first, cheapest first
        self.tried: list[str] = []                              # models already abandoned in this client (exhaustion details; never re-added by re-discovery)
        self._rediscovered = False                              # one forced re-discovery per client on a 404
        self.on_notice: Callable[[str, str], None] | None = None   # (Hebrew text, model): a one-off notice (budget fallback); falls back to on_wait
        self._waited = False                                    # a wait/retry banner is showing: clear it on success or switch
        self.is_paid_key: bool | None = None                    # Gemini: which key this client really uses (True = gemini_paid, billed; False = gemini_free, ₪0); None = untyped (legacy model-name billing)
        self._free_key: str | None = None                       # both Gemini keys, set by make_client: the client can swap between them (tier routing, cap fallback)
        self._paid_key: str | None = None
        self._paid_ok = False                                   # the budget permits paid calls (set by configure_routing)
        self._capped = False                                    # the cap was reached: free key only from here on
        self._entries: list[dict] = []                          # the typed `gemini_keys` list (id/key/tier): rotation walks it; empty = the legacy two slots only
        self.auto_rotate = True                                 # False for FreeAutoClient's inner clients: the outer client rotates keys after the whole model order is spent
        self.fresh = False                                      # True = never read a saved reply (new replies are still saved)
        self.free_only = False                                  # Free AI: never a paid-only / retired model, whatever the key or a stale override says

    @property
    def allow_cloud(self) -> bool:
        return bool(self._allow() if callable(self._allow) else self._allow)

    def set_sleep(self, fn: Callable[[float], None]) -> None:
        """Cancellable backoff: the job passes a sleeper that raises when the user cancels."""
        self._sleep = fn

    def __repr__(self) -> str:                                  # never print the key
        return f"{type(self).__name__}(model={self.model!r}, allow_cloud={self.allow_cloud})"

    def _resolve_live(self) -> None:
        """Lazy live resolution for unconfigured Gemini defaults + fallback chain before first provider call."""
        self._auto_resolve = False
        try:
            live = self.list_models()
        except EngineError as e:
            if e.code in ("E_LOCAL_ONLY", "E_API_KEY_MISSING", "E_API_AUTH") or not self.model:
                raise
            log("llm", f"live model resolution skipped: {e.code}", level="WARN")
            return
        if not live:
            return
        live_ids = {m.id.removeprefix("models/") for m in live}
        cur = (self.model or "").removeprefix("models/")
        if not cur or (not self._explicit_model and (cur not in live_ids or self.paid_routing)):      # paid + no explicit user model: the top ranked live model wins over the persona default
            chosen = resolve_model("", self).removeprefix("models/")      # paid routing: the strongest live model; free: the best free-tier one
            if chosen != cur:
                self.model = chosen
                if self.on_switch:
                    self.on_switch(chosen)
        if not self.fallback_models:
            self.fallback_models = fallback_chain(live, self.model, paid=self.paid_routing, tier=self.tier)

    def use_key(self, paid: bool) -> bool:
        """Swap the REAL API key (gemini_paid <-> gemini_free); the model-list cache is per key. False = that key is not configured."""
        key = next(iter(self._tier_keys(paid)), None)
        if not key:
            return False
        self._set_key(key, paid)
        return True

    def _tier_keys(self, paid: bool) -> list[str]:
        """Usable keys of a tier, in list order: cooled-down keys are skipped (legacy two slots: the single key of that tier)."""
        if self._entries:
            return [e["key"] for e in self._entries if e["tier"] == ("paid" if paid else "free") and not key_cooled(e["key"])]
        key = self._paid_key if paid else self._free_key
        return [key] if key else []

    def _set_key(self, key: str, paid: bool) -> None:
        self._key, self.is_paid_key = key, paid
        register_secret(key)
        self._publish_key()

    def _publish_key(self) -> None:
        """Tell the budget pill / progress events which tier (and label) the active key has. Typed keys only; the key itself never leaves."""
        if self.provider != "gemini" or self.is_paid_key is None:
            return
        from . import budget

        e = next((x for x in self._entries if x["key"] == self._key), None)
        budget.set_active_key("paid" if self.is_paid_key else "free", e.get("label") if e else None)

    def _rotate_key(self) -> bool:
        """RPD / repeated 429 on every model of the current key: cool it down and continue on the next non-cooled key of the same tier; a spent free tier
        moves to a paid key ONLY when paid routing is allowed (auto_free off + a budget that permits it). False = nowhere to go: the caller raises its quota error."""
        if self.provider != "gemini" or not self._entries or self.is_paid_key is None or not self._key or not self.auto_rotate:
            return False
        was_paid = bool(self.is_paid_key)
        mark_key_cooldown(self._key)
        if not self.use_key(was_paid):
            if was_paid or self.free_only or self._capped or not self._paid_ok or not self.use_key(True):
                return False
        log("llm", "api key exhausted: rotated to the next key", level="WARN", tier="paid" if self.is_paid_key else "free", fingerprint=key_fingerprint(self._key or ""))
        return self._after_key_switch()

    def _key_cap(self, key: str | None = None) -> float | None:
        """The per-key cap (₪) of a PAID key of the typed list; None = no per-key cap (legacy slots / unlimited global cap)."""
        from . import budget

        key = key or self._key
        e = next((x for x in self._entries if x["key"] == key and x["tier"] == "paid"), None)
        return None if e is None else budget.key_cap(e, budget.read()["cap_ils"])

    def _rotate_capped_paid(self, err: EngineError) -> bool:
        """A paid key reached ITS OWN cap: continue on the next paid key that still has room (when paid routing is allowed). False -> `_free_fallback` / stop."""
        from . import budget

        if not err.details.get("key_capped") or not self.is_paid_key or not self._paid_ok or self.free_only or not self.auto_rotate:
            return False
        nxt = next((k for k in self._tier_keys(True) if k != self._key and ((c := self._key_cap(k)) is None or budget.key_spent(key_fingerprint(k)) < c)), None)
        if not nxt:
            return False
        self._set_key(nxt, True)
        log("llm", "paid key reached its cap: rotated to the next paid key", level="WARN", fingerprint=key_fingerprint(nxt))
        return self._after_key_switch()

    def _after_key_switch(self) -> bool:
        self.paid_routing = bool(self.is_paid_key) and self._paid_ok
        self.tried, self._rediscovered = [], False
        try:
            live = self.list_models()                           # that key's own cached list
            chosen = self.model if self._explicit_model and (self.is_paid_key or _free_ok(self.model)) else resolve_model("", self).removeprefix("models/")
        except EngineError:
            return True                                         # the new key keeps the current model; the next call re-discovers
        self.model = chosen
        self.fallback_models = fallback_chain(live, chosen, paid=self.paid_routing, tier=self.tier)
        self._clear_wait()
        from . import budget

        budget.set_active_model(chosen)
        if self.on_switch:
            self.on_switch(chosen)
        return True

    def _free_tier_guard(self) -> None:
        """A free key (or Free AI) never runs a paid-only or retired model, even when a stale `settings.llm.model` override says so: the best free live model replaces it."""
        if self.provider != "gemini" or not self.model or not (self.is_paid_key is False or self.free_only) or _free_ok(self.model):
            return
        free = [i for i in free_tier_order(self.list_models()) if _free_ok(i)]
        if not free:
            raise EngineError("E_API_MODEL_UNAVAILABLE", details={"provider": "gemini", "model": self.model, "free_only": True})
        log("llm", "paid-only model blocked on a free key", level="WARN", model=self.model, to=free[0])
        self.model, self.fallback_models = free[0].removeprefix("models/"), free[1:]
        if self.on_switch:
            self.on_switch(self.model)

    def configure_routing(self, paid_allowed: bool) -> None:
        """Both keys: a paid budget starts on gemini_paid, otherwise gemini_free. One key: it is the only choice (the budget gate still guards it)."""
        typed = self.is_paid_key is not None
        self._paid_ok = paid_allowed and (self._paid_key is not None or not typed)      # only gemini_free: free-only whatever the cap says
        self.paid_routing = self._paid_ok
        if self._free_key and self._paid_key:
            self.use_key(self._paid_ok)

    def set_tier(self, tier: str) -> None:
        """Paid routing + no explicit user model: re-pick the model for the task tier (call sites call this before `generate`). No-op otherwise.
        Both keys + a paid budget: economy -> gemini_free (₪0), else gemini_paid (cheapest price tier first); quality -> gemini_paid (second-lowest price tier first);
        paid_economy -> gemini_paid like quality but the cheapest price tier first; a capped client stays on gemini_free (`_free_fallback` tells the user)."""
        tier = tier if tier in TIERS else "economy"
        self.tier = tier
        dual = bool(self._free_key and self._paid_key and self._paid_ok and not self._capped and self.provider == "gemini")
        if dual and not self._explicit_model:
            if tier in PAID_FIRST_TIERS:
                self.paid_routing = self.use_key(True)                      # quality / paid_economy: a non-capped paid key first
            else:
                self.paid_routing = not self.use_key(False) and self.use_key(True)      # economy: a non-cooled free key (₪0) first; paid only when none is usable
        elif not self.paid_routing:
            return
        if self._explicit_model or self._auto_resolve or self.provider != "gemini":
            return                                              # _resolve_live (first call) reads self.tier itself
        try:
            live = self.list_models()
            chosen = resolve_model("", self).removeprefix("models/") if live else ""
        except EngineError as e:
            log("llm", f"set_tier model re-pick skipped: {e.code}", level="DEBUG")
            return
        if chosen and chosen != (self.model or "").removeprefix("models/") and chosen not in self.tried:
            self.model = chosen
            if self.on_switch:
                self.on_switch(chosen)
        self.fallback_models = fallback_chain(live, self.model, paid=self.paid_routing, tier=tier) if live else self.fallback_models

    # ------------------------------------------------------------------ public
    def generate(self, system: str, user: str, schema: type[T], *, cache: bool = True) -> T:
        if not self.allow_cloud:
            raise EngineError("E_LOCAL_ONLY")                   # before the cache, the key, the SDK and any socket
        if self._auto_resolve:
            self._resolve_live()
        self._free_tier_guard()
        key = self._cache_key(system, user, schema)
        if cache and not self.fresh and self.cache_dir:
            hit = self.cache_dir / f"{key}.json"
            if hit.exists():
                try:
                    return schema.model_validate_json(json.loads(hit.read_text(encoding="utf-8"))["reply"])
                except (OSError, ValueError, ValidationError):
                    hit.unlink(missing_ok=True)
        self._guard()
        text = self._with_retry(system, user, schema)
        try:
            out = schema.model_validate_json(_strip_fence(text))
        except (ValidationError, ValueError) as first:
            fix = user + "\n\nהתשובה הקודמת לא עמדה בסכמה. החזר JSON תקין בלבד התואם בדיוק לסכמה.\n" + str(first)[:400]
            text = self._with_retry(system, fix, schema)
            try:
                out = schema.model_validate_json(_strip_fence(text))
            except (ValidationError, ValueError) as e:
                raise EngineError("E_LLM_INVALID_OUTPUT", details={"error": str(e)[:300]}) from e
        self._dump(key, system, user, text)
        return out

    # ------------------------------------------------------------------ internals
    def _guard(self) -> None:
        if not self.allow_cloud:
            raise EngineError("E_LOCAL_ONLY")                   # before the key, the SDK and any socket
        if not self._key:
            raise EngineError("E_API_KEY_MISSING", details={"provider": self.provider})

    def _with_retry(self, system: str, user: str, schema: type[BaseModel]) -> str:
        return self._retry(lambda: self._call(system, user, schema))

    def _retry(self, fn: Callable[[], T]) -> T:
        attempt = 0
        while True:
            try:
                self.calls += 1
                out = self._watchdog(fn)
                self._clear_wait()                              # a fallback / retry succeeded: no stale "waiting…" text may survive
                return out
            except EngineError as ee:
                if ee.code == "E_BUDGET_CAP_REACHED" and (self._rotate_capped_paid(ee) or self._free_fallback()):      # a key's cap: next paid key; else the free tier, zero further paid spend
                    attempt = 0
                    continue
                raise
            except ImportError as raw:                          # SDK not installed: a packaging bug, not "no network"
                raise EngineError("E_API_SDK_MISSING", details={"provider": self.provider, "module": getattr(raw, "name", None)}) from None
            except Exception as raw:                            # noqa: BLE001 — SDK exceptions are provider specific
                e = classify(raw)
                tech = technical(raw, e.status)
                det = {"status": e.status, "provider": self.provider, "model": self.model, "type": type(raw).__name__, "technical": tech}
                if self.tried:
                    det["tried"] = [*self.tried, self.model]    # the whole chain that was exhausted
                paid = self.paid_routing
                if paid and e.status == 404 and not self._rediscovered:
                    self._rediscover()                          # the live list may have changed: rebuild the ranked chain once
                quick = e.status in (503, 504) or (paid and e.status == 429)
                log("llm", f"{self.provider} call failed (attempt {attempt + 1})", level="ERROR", exc=raw, model=self.model, status=e.status, network=e.network)
                if self.fallback_models and ((e.status == 404 or (e.status == 403 and not paid)) or daily_quota(raw, e.status, e.retry_after)   # not available / paid-only on a free key / zero quota: next model NOW (403 on a paid key is fatal)
                                             or (quick and attempt + 1 >= QUICK_SWITCH_AFTER)):                                                # overloaded / timed out after quick retries
                    self._switch(e.status)
                    attempt = 0
                    continue
                if daily_quota(raw, e.status, e.retry_after, include_long_retry=getattr(self, "has_outer_fallback", False)):             # daily/per-day quota exhausted (or >30s cooldown when rotating free models): stop immediately without burning retries
                    if self._rotate_key():                      # this key's models are all spent for the day: the next key continues the same call
                        attempt = 0
                        continue
                    raise EngineError("E_API_DAILY_QUOTA", details={**det, "attempts": attempt + 1, "daily_quota": True}) from None
                if e.status in (401, 403) or (e.status == 400 and re.search(r"api[ _-]?key", str(raw), re.I)
                                              and re.search(r"invalid|not valid|expired", str(raw), re.I)):
                    raise EngineError("E_API_AUTH", details=det) from None
                retryable = e.status in (429, 500, 502, 503, 504, 529) or e.network
                if not retryable:
                    # Only an explicit block (see GeminiClient._check_block) is a "refusal". A rejected request is a bad request, anything else unexpected.
                    code = ("E_API_MODEL_UNAVAILABLE" if e.status == 404 else "E_API_BAD_REQUEST" if e.status in (400, 422) else "E_API_UNEXPECTED")
                    raise EngineError(code, he_message=_he_with_type(code, raw, e.status), details=det) from None
                if attempt >= self.max_retries and paid and self.fallback_models:
                    self._switch(e.status)                      # this model is spent: go down the ranked chain instead of failing
                    attempt = 0
                    continue
                if attempt >= self.max_retries and e.status == 429 and self._rotate_key():       # repeated 429 after the retries and every model: same rotation
                    attempt = 0
                    continue
                if attempt >= self.max_retries:
                    code = "E_API_RATE_LIMIT" if e.status == 429 else "E_API_OVERLOADED" if e.status else "E_API_NETWORK"
                    raise EngineError(code, he_message=_he_with_type(code, raw, e.status), details={**det, "attempts": attempt + 1}) from None
                delay = min(MAX_DELAY, e.retry_after) if e.retry_after is not None else min(MAX_DELAY, (OVERLOAD_BASE_DELAY if e.status in (503, 504) else BASE_DELAY) * 2 ** attempt)
                wait_sec = delay + self._rng.random() * 0.25 * delay
                if self.on_wait:
                    secs = max(1, round(wait_sec))
                    msg = (f"מכסת הדקה של Gemini התמלאה זמנית — ממתין {secs} שנ׳ וממשיך אוטומטית (ניסיון {attempt + 1}/{self.max_retries})…"
                           if e.status == 429 else
                           f"שירות ה-AI עמוס זמנית — ממתין {secs} שנ׳ ומנסה שוב (ניסיון {attempt + 1}/{self.max_retries})…")
                    self._waited = True
                    self.on_wait(msg)
                log("llm", f"retrying in {delay:.1f}s", level="WARN", model=self.model, attempt=attempt + 1, of=self.max_retries)
                self._sleep(wait_sec)
                attempt += 1

    def _clear_wait(self) -> None:
        if self._waited:
            self._waited = False
            if self.on_wait:
                self.on_wait("")

    def _switch(self, status: int | None) -> None:
        """The ONE model switch: record the abandoned model, take the next from the chain, publish it (budget pill + on_switch)."""
        nxt = self.fallback_models.pop(0)
        log("llm", f"{self.model} unusable (HTTP {status}); switching to the next live model {nxt}", level="WARN", model=self.model, to=nxt)
        self.tried.append(self.model)
        self.model = nxt
        self._clear_wait()
        if self.provider == "gemini":
            from . import budget

            budget.set_active_model(nxt)
        if self.on_switch:
            self.on_switch(nxt)

    def _free_fallback(self) -> bool:
        """Budget cap reached on a paid call -> the strongest free-tier model of the FREE key (the real key is swapped). False = none: a paid-only client stops with E_BUDGET_CAP_REACHED."""
        from . import budget

        if self.provider != "gemini" or not self.paid_routing or self.is_paid_key is False or (self.is_paid_key is None and budget.is_free_model(self.model)):      # only a client that was allowed to spend
            return False
        swap = self.is_paid_key is True
        paid_key = self._key
        if swap and not self._tier_keys(False):
            return False                                        # only gemini_paid (or every free key cooled down): never "fall back" on the billed key
        gone = set() if swap else {x.removeprefix("models/") for x in (*self.tried, self.model)}
        free: list[str] = []
        for fk in (self._tier_keys(False) if swap else [self._key]):       # rotate across the remaining free keys until one has a free-tier model
            if swap:
                self._set_key(fk, False)
            try:
                live = self.list_models()
            except EngineError:
                live = []
            free = [i for i in free_tier_order(live) if i.removeprefix("models/") not in gone and _free_ok(i)]
            if free:
                break
        if not free:
            if swap:
                self._set_key(paid_key, True)
            return False
        self.fallback_models, self.paid_routing, self._capped = free, False, True       # free-only from here on: budget.check(model, key) still guards every call
        self._switch(None)
        msg = f"תקרת התקציב בתשלום נוצלה — ממשיך אוטומטית במודל חינמי ({self.model})"
        log("llm", "budget cap reached: falling back to the free tier", level="WARN", model=self.model)
        if self.on_notice:
            self.on_notice(msg, self.model)
        elif self.on_wait:
            self.on_wait(msg)
        return True

    def _rediscover(self) -> None:
        self._rediscovered = True
        try:
            live = self.list_models(force_refresh=True)
        except EngineError as err:
            log("llm", f"re-discovery failed: {err.code}", level="WARN")
            return
        gone = {x.removeprefix("models/") for x in (*self.tried, self.model)}
        self.fallback_models = [i for i in fallback_chain(live, self.model, paid=True, tier=self.tier) if i.removeprefix("models/") not in gone]

    def _watchdog(self, fn: Callable[[], T]) -> T:
        """Run one provider call with a hard deadline: past HARD_CALL_SEC the call is abandoned (daemon thread) and reported as a 504 timeout,
        which the retry/fallback logic already understands."""
        box: dict = {}

        def run() -> None:
            try:
                box["v"] = fn()
            except BaseException as e:                          # noqa: BLE001 — re-raised on the caller's thread
                box["e"] = e

        t = threading.Thread(target=run, name="llm-call", daemon=True)
        t.start()
        t.join(self.hard_timeout)
        if t.is_alive():
            raise TransportError(504, f"hard timeout after {self.hard_timeout:.0f}s", None, True)
        if "e" in box:
            raise box["e"]
        return box["v"]

    def _cache_key(self, system: str, user: str, schema: type[BaseModel]) -> str:
        blob = json.dumps([self.provider, self.model, system, user, schema.model_json_schema()], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]

    def _dump(self, key: str, system: str, user: str, reply: str) -> None:
        if not self.cache_dir:
            return
        write_json_atomic(self.cache_dir / f"{key}.json",
                          {"provider": self.provider, "model": self.model, "system": system, "user": user, "reply": _strip_fence(reply)},
                          keep_bak=False, indent=1)

    # ------------------------------------------------------------------ live model discovery
    def list_models(self, force_refresh: bool = False) -> list["ModelInfo"]:
        """Text/reasoning models the key can use (embedding/image/video/audio/TTS excluded). Cached per session."""
        self._guard()
        ck = _cache_id(self.provider, self._key)                 # per KEY (free and paid never share a list); the key itself is never stored
        if force_refresh or ck not in _MODEL_CACHE or time.monotonic() - _MODEL_CACHE_TS.get(ck, time.monotonic()) > MODEL_CACHE_TTL:
            _MODEL_CACHE[ck] = filter_models(self.provider, self._retry(self._list_raw))
            _MODEL_CACHE_TS[ck] = time.monotonic()
        models = _MODEL_CACHE[ck]
        return sort_models(enrich(models)) if self.provider == "gemini" else list(models)

    def _list_raw(self) -> list[dict]:
        raise EngineError("E_NOT_IMPLEMENTED", details={"provider": self.provider})

    @abstractmethod
    def _call(self, system: str, user: str, schema: type[BaseModel]) -> str:
        """One provider request -> the JSON text of the reply. Raise anything; `classify` maps it."""


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    return t.strip()


class ModelInfo(BaseModel):
    id: str
    display_name: str
    input_token_limit: int | None = None
    output_token_limit: int | None = None
    generation: float | None = None          # parsed from the id (`gemini-3.8-flash` -> 3.8); live, never from a list
    free_tier: bool | None = None            # live pricing cache, else a name heuristic
    input_usd: float | None = None           # USD per 1M tokens (live pricing cache, else the conservative fallback)
    output_usd: float | None = None
    input_ils: float | None = None
    output_ils: float | None = None


_GEN_RE = re.compile(r"gemini-(\d+(?:\.\d+)?)", re.I)
_PAID_RE = re.compile(r"pro|ultra|opus|exp-|carbon|argon|neon", re.I)          # paid-only name hints while the pricing cache has not loaded


_ADDITIONAL_KEYS = ("additionalProperties", "additional_properties")


def strip_additional_properties(node):
    """Gemini's response_schema rejects `additionalProperties` at any depth (400 INVALID_ARGUMENT): remove it recursively."""
    if isinstance(node, dict):
        return {k: strip_additional_properties(v) for k, v in node.items() if k not in _ADDITIONAL_KEYS}
    if isinstance(node, list):
        return [strip_additional_properties(v) for v in node]
    return node


def gen_of(model_id: str) -> float:
    m = _GEN_RE.search(model_id or "")
    return float(m.group(1)) if m else 0.0


def enrich(models: list[ModelInfo]) -> list[ModelInfo]:
    """Attach generation, free-tier flag and live per-1M prices (USD + ILS) to every model: one source for billing and the UI."""
    from . import budget

    rates = budget.get_all_model_rates([m.id for m in models])
    out = []
    for m in models:
        r = rates[m.id]
        free = r["has_free_tier"] if r["has_free_tier"] is not None else (budget.is_free_model(m.id) if m.id.lower().removeprefix("models/").startswith("gemini") else None)
        out.append(m.model_copy(update={"generation": gen_of(m.id) or None, "free_tier": free, "input_usd": r["input_usd"], "output_usd": r["output_usd"],
                                        "input_ils": r["input_ils"], "output_ils": r["output_ils"]}))
    return out


def resolve_model(model: str | None, client) -> str:
    """An unset model = the highest-ranked live model (`list_models()[0]`), never a hard-coded id."""
    if model:
        return model
    live = client.list_models()
    if not live:
        raise EngineError("E_API_MODEL_UNAVAILABLE", details={"provider": getattr(client, "provider", "")})
    if getattr(client, "paid_routing", False):
        return tier_order(live, getattr(client, "tier", "economy"))[0]      # paid key + budget: the task tier's first live model
    free = free_tier_order(live)                                  # highest-generation free-tier model first; paid only when the key has no free one
    return free[0] if free else live[0].id


def sort_models(models: list[ModelInfo], free_first: bool = False) -> list[ModelInfo]:
    """Display order: newest generation first; plain before `-lite` within a generation; optionally free-tier models ahead of paid ones."""
    return sorted(models, key=lambda m: ((not m.free_tier) if free_first else 0, -gen_of(m.id), 1 if "lite" in m.id.lower() else 0, m.id))


_MODEL_CACHE: dict[tuple[str, str], list[ModelInfo]] = {}
_MODEL_CACHE_TS: dict[tuple[str, str], float] = {}


def _cache_id(provider: str, key: str | None) -> tuple[str, str]:
    return (provider, hashlib.sha256((key or "").encode()).hexdigest()[:12])


def invalidate_model_cache(provider: str | None = None, key: str | None = None) -> None:
    """Drop the cached live model lists (the mode switched free -> paid), or with `key` only that one key's entry (the other key keeps its list)."""
    only = _cache_id(provider or "gemini", key) if key is not None else None
    for k in [k for k in _MODEL_CACHE if (only is None or k == only) and (provider is None or k[0] == provider)]:
        _MODEL_CACHE.pop(k, None)
        _MODEL_CACHE_TS.pop(k, None)


def _free_ok(model_id: str) -> bool:
    """May a free key / Free AI run this model? Not a paid-only name (pricing cache first) and never the retired gemini-4-argon."""
    from . import budget

    return not _RETIRED_RE.search(model_id or "") and budget.is_free_model(model_id)


_STRENGTH = (("lite", 2), ("nano", 2), ("flash", 1), ("mid", 1))            # capability signal from the id; anything else (pro / top / ultra / unknown) = strongest (0)
_RETIRED_RE = re.compile(r"argon", re.I)                                  # gemini-4-argon: retired 2026-12-15 (routes to carbon at $4/$20): only an explicit user model may use it
_FAMILIES = ("neon", "carbon", "helium", "hydrogen")                       # tie-break table only: same generation + strength + price -> this order, then id


def _strength(model_id: str) -> int:
    low = model_id.lower()
    return next((v for k, v in _STRENGTH if k in low), 0)


def _family(model_id: str) -> int:
    low = model_id.lower()
    return next((i for i, f in enumerate(_FAMILIES) if f in low), len(_FAMILIES))


def _price(m: ModelInfo) -> float:
    return round((m.input_usd or 0.0) + (m.output_usd or 0.0), 4)      # combined USD per 1M tokens (input + output), from the pricing cache


def _rank_tail(m: ModelInfo) -> tuple:
    return (_strength(m.id), _family(m.id), -_price(m), m.id)


def _usable(models: list[ModelInfo]) -> list[ModelInfo]:
    """Priced (`enrich`) live models minus the retired ones; unsupported / non-text / deprecated ids are already dropped by `filter_models`."""
    return [m for m in enrich(models) if not _RETIRED_RE.search(m.id)]


def rank_models(models: list[ModelInfo]) -> list[str]:
    """Live models strongest first: capability tier (pro < flash < lite), newest generation, tie-break table, dearer first."""
    return [m.id for m in sorted(_usable(models), key=lambda m: (_strength(m.id), -gen_of(m.id), *_rank_tail(m)[1:]))]


TIERS = ("quality", "paid_economy", "economy")
PAID_FIRST_TIERS = ("quality", "paid_economy")


def price_tiers(models: list[ModelInfo]) -> list[list[str]]:
    """Live models grouped by combined price, cheapest group first; inside a group strongest / newest first. Fully data-driven."""
    groups: dict[float, list[ModelInfo]] = {}
    for m in _usable(models):
        groups.setdefault(_price(m), []).append(m)
    return [[m.id for m in sorted(g, key=lambda m: (_strength(m.id), -gen_of(m.id), *_rank_tail(m)[1:]))] for _, g in sorted(groups.items())]


def _pools(models: list[ModelInfo]) -> tuple[list[ModelInfo], list[str]]:
    """(primary pool, the rest newest-first): primary = latest generation among the usable live models, minus the weak (lite / nano) ones.
    No such model -> everything is primary (the old behaviour)."""
    usable = _usable(models)
    if not usable:
        return [], []
    max_gen = max(gen_of(m.id) for m in usable)
    primary = [m for m in usable if gen_of(m.id) == max_gen and _strength(m.id) < 2]
    if not primary:
        return usable, []
    ids = {m.id for m in primary}
    rest = sorted((m for m in usable if m.id not in ids), key=lambda m: (-gen_of(m.id), _strength(m.id), *_rank_tail(m)[1:]))
    return primary, [m.id for m in rest]


def economy_order(models: list[ModelInfo]) -> list[str]:
    """Latest-generation non-weak models first, cheapest price tier first (same-price siblings before the next tier up); then older generations / lite / nano, newest first."""
    primary, rest = _pools(models)
    return [i for g in price_tiers(primary) for i in g] + rest


def quality_order(models: list[ModelInfo]) -> list[str]:
    """Latest-generation non-weak models only: start at the second-lowest price tier (a single tier: its strongest first), then the cheapest tier,
    then the dearer ones; older generations / lite / nano come last, newest first."""
    primary, rest = _pools(models)
    tiers = price_tiers(primary)
    ordered = [tiers[1], tiers[0], *tiers[2:]] if len(tiers) > 1 else tiers
    return [i for g in ordered for i in g] + rest


def tier_order(models: list[ModelInfo], tier: str = "economy") -> list[str]:
    """Automatic paid selection order for a task tier: quality = `quality_order`; economy / paid_economy = `economy_order` (they differ only in which key goes first)."""
    return quality_order(models) if tier == "quality" else economy_order(models)


_NON_TEXT = ("embed", "imagen", "image", "veo", "video", "tts", "audio", "speech", "aqa", "live", "robotics", "gemma", "learnlm",
             "computer-use", "moderation", "whisper", "transcri", "lyria", "music")


def filter_models(provider: str, raw: list[dict]) -> list[ModelInfo]:
    """Pure: provider payloads (`id`, `display_name`, `input`, `output`, `actions`, optional `description`) -> usable, non-deprecated text-generation models."""
    out: dict[str, ModelInfo] = {}
    for r in raw:
        mid = str(r.get("id", "")).removeprefix("models/")
        low = mid.lower()
        if not MODEL_ID_RE.match(mid) or any(k in low for k in _NON_TEXT):
            continue
        if r.get("deprecated") or "deprecated" in str(r.get("description") or "").lower():
            continue                                            # API metadata marks it retired
        if provider == "gemini":
            if "generateContent" not in (r.get("actions") or []) or not low.startswith("gemini"):
                continue
        elif not low.startswith("claude"):
            continue
        out[mid] = ModelInfo(id=mid, display_name=str(r.get("display_name") or mid), input_token_limit=r.get("input"),
                             output_token_limit=r.get("output"))
    return sorted(out.values(), key=lambda m: m.id)


class ModelTestResult(BaseModel):
    ok: bool
    latency_ms: int | None = None
    error_code: str | None = None
    message_he: str


class _Ping(BaseModel):
    ok: bool


def verify_model(client: LlmClient) -> ModelTestResult:
    """A real, tiny STRUCTURED-OUTPUT call through `generate()`: proves key, quota, model access and JSON-schema support."""
    client.max_retries, client.max_output_tokens = 1, 1024      # headroom for thinking models
    t0 = time.monotonic()
    try:
        out = client.generate('Reply with the JSON object {"ok": true}.', "ping", _Ping, cache=False)
    except EngineError as e:
        return ModelTestResult(ok=False, error_code=e.code, message_he=e.he_message)
    ms = int((time.monotonic() - t0) * 1000)
    if not out.ok:
        return ModelTestResult(ok=False, latency_ms=ms, error_code="E_LLM_INVALID_OUTPUT", message_he=EngineError("E_LLM_INVALID_OUTPUT").he_message)
    return ModelTestResult(ok=True, latency_ms=ms, message_he=f"המודל זמין ותקין ({ms}ms)")


class GeminiClient(LlmClient):
    provider = "gemini"

    def _client(self):
        from google import genai
        from google.genai import types

        return genai.Client(api_key=self._key, http_options=types.HttpOptions(timeout=HTTP_TIMEOUT_SEC * 1000))

    def _list_raw(self) -> list[dict]:
        from google import genai  # noqa: F401

        client = self._client()                                  # a fresh client per call, held for the WHOLE lazy pager (a temporary was GC-closed mid-iteration)
        return [{"id": m.name, "display_name": getattr(m, "display_name", None), "input": getattr(m, "input_token_limit", None),
                 "output": getattr(m, "output_token_limit", None), "actions": list(getattr(m, "supported_actions", None) or []),
                 "description": getattr(m, "description", None)}
                for m in list(client.models.list())]

    SAFETY_CATEGORIES = ("HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT")

    def _config(self, system: str, schema: type[BaseModel], with_schema: bool):
        """The comedy / dating banter of the show must never be cut by the default safety filters: BLOCK_NONE on every category."""
        from google.genai import types

        kw: dict = {"temperature": 0.2, "response_mime_type": "application/json",
                    "safety_settings": [types.SafetySetting(category=c, threshold="BLOCK_NONE") for c in self.SAFETY_CATEGORIES]}
        if with_schema:
            kw["system_instruction"], kw["response_schema"] = system, strip_additional_properties(schema.model_json_schema())
        else:                                                    # the API rejected the schema object: the same contract goes in the prompt (our own validation + repair still apply)
            kw["system_instruction"] = system + "\n\nReply with ONLY a JSON object matching this JSON schema:\n" + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        if self.max_output_tokens:
            kw["max_output_tokens"] = self.max_output_tokens
        if gen_of(self.model) >= 4 and "thinking_level" in types.ThinkingConfig.model_fields:       # Gen-4: low thinking keeps structured JSON calls to seconds (no 504)
            kw["thinking_config"] = types.ThinkingConfig(thinking_level="low")
        return types.GenerateContentConfig(**kw)

    @staticmethod
    def _check_block(resp, model: str) -> str:
        """`E_API_REFUSAL` ONLY when Gemini says it blocked: prompt_feedback.block_reason or finish_reason SAFETY (with the exact reason / ratings)."""
        def name(x):
            return getattr(x, "name", None) or str(x)

        pf = getattr(resp, "prompt_feedback", None)
        block = getattr(pf, "block_reason", None)
        cand = (getattr(resp, "candidates", None) or [None])[0]
        fin = getattr(cand, "finish_reason", None)
        ratings = [f"{name(getattr(r, 'category', ''))}={name(getattr(r, 'probability', ''))}" for r in (getattr(cand, "safety_ratings", None) or getattr(pf, "safety_ratings", None) or [])]
        log("llm", "gemini reply", model=model, finish_reason=name(fin) if fin is not None else None, block_reason=name(block) if block else None)
        if block or (fin is not None and name(fin) == "SAFETY"):
            why = name(block) if block else "SAFETY"
            raise EngineError("E_API_REFUSAL", he_message=f"Gemini חסם את התוכן ({why})",
                              details={"block_reason": why, "safety_ratings": ratings, "model": model, "technical": f"block_reason={why} safety_ratings={ratings}"})
        text = getattr(resp, "text", None)
        if not text:
            raise EngineError("E_API_UNEXPECTED", he_message="Gemini החזיר תשובה ריקה",
                              details={"model": model, "technical": f"empty response finish_reason={name(fin) if fin is not None else None}"})
        return text

    def _call(self, system: str, user: str, schema: type[BaseModel]) -> str:
        from google import genai                                 # lazy: never imported when cloud is off  # noqa: F401

        model = self.model.removeprefix("models/")               # the SDK takes bare ids; the model list returns `models/<id>`
        from . import budget

        fp = key_fingerprint(self._key) if self._key and self.is_paid_key else None
        budget.check(model, self.is_paid_key, fp, self._key_cap() if fp else None)      # hard ₪ cap (global + this key's own): refuse BEFORE any socket is opened
        budget.set_active_model(model)
        client = self._client()
        log("llm", "gemini request", model=model, call=self.calls, schema=schema.__name__)
        try:
            resp = client.models.generate_content(model=model, contents=user, config=self._config(system, schema, True))
        except Exception as raw:                                 # noqa: BLE001
            if classify(raw).status == 400 and re.search(r"schema|additionalProperties|properties|response_mime|unsupported", str(raw), re.I):
                log("llm", "schema rejected by the API: retrying with the schema in the prompt", level="WARN", model=model, error=technical(raw))
                resp = client.models.generate_content(model=model, contents=user, config=self._config(system, schema, False))
            else:
                raise
        text = self._check_block(resp, model)
        um = getattr(resp, "usage_metadata", None)
        try:
            c = budget.record(model, int(getattr(um, "prompt_token_count", 0) or 0), int(getattr(um, "candidates_token_count", 0) or 0)
                              + int(getattr(um, "thoughts_token_count", 0) or 0),
                              int(getattr(um, "cached_content_token_count", 0) or 0), self.is_paid_key, fp)
            log("llm", "gemini cost", model=model, cost_ils=round(c, 4))
        except (OSError, EngineError, TypeError, ValueError) as e:           # accounting must never lose a paid reply
            log("llm", "budget ledger write failed", level="ERROR", exc=e)
        return text


class AnthropicClient(LlmClient):
    provider = "anthropic"

    def _list_raw(self) -> list[dict]:
        import anthropic

        return [{"id": m.id, "display_name": getattr(m, "display_name", None)}
                for m in anthropic.Anthropic(api_key=self._key, timeout=HTTP_TIMEOUT_SEC, max_retries=0).models.list(limit=100)]

    def _call(self, system: str, user: str, schema: type[BaseModel]) -> str:
        import anthropic                                         # lazy

        client = anthropic.Anthropic(api_key=self._key, timeout=HTTP_TIMEOUT_SEC, max_retries=0)      # our own retry loop owns the backoff
        spec = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        resp = client.messages.create(
            model=self.model, max_tokens=self.max_output_tokens or 16000,
            system=[{"type": "text", "text": system + "\n\nReply with ONLY a JSON object matching this JSON schema:\n" + spec,
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}])
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


def gemini_keys(keys: dict[str, str | None]) -> tuple[str | None, str | None]:
    """-> (gemini_free, gemini_paid) for "which keys exist" checks. Legacy: a saved single `gemini` key with neither new field counts as the free slot;
    `make_client` still runs it UNTYPED (is_paid_key=None: billed by model name exactly as before). Nothing is rewritten or wiped."""
    free, paid = keys.get("gemini_free") or None, keys.get("gemini_paid") or None
    return (keys.get("gemini") or None, None) if not free and not paid else (free, paid)


def require_free_key(keys: dict[str, str | None], auto_free: bool) -> None:
    """Free AI mode (`auto_free`) or a ₪0 cap runs on gemini_free only: a paid-only setup is refused up front. No Gemini key at all = the caller's own E_API_KEY_MISSING."""
    from . import budget

    free, paid = gemini_keys(keys)
    if paid and not free and (auto_free or budget.read()["cap_ils"] == 0):
        raise EngineError("E_API_KEY_MISSING", he_message="מצב ה-AI החינמי (או תקרה של ₪0) דורש מפתח Gemini חינמי, וכרגע הוגדר רק מפתח בתשלום. "
                          "הוסיפו מפתח חינמי בהגדרות, או כבו את מצב ה-AI החינמי והגדירו תקרת תקציב גבוהה מ-₪0.",
                          details={"provider": "gemini", "required": "gemini_free"})


def make_client(provider: str, model: str, *, allow_cloud: bool, keys: dict[str, str | None], cache_dir: Path | None,
                key_slot: str | None = None, **kw) -> LlmClient:
    """Gemini: `key_slot` "free" / "paid" picks the real key (default: paid when present); the client keeps both so it can swap on tier / cap."""
    cls = {"gemini": GeminiClient, "anthropic": AnthropicClient}.get(provider)
    if cls is None:
        raise EngineError("E_INVALID_ARGUMENT", details={"provider": provider})
    if provider != "gemini":
        return cls(allow_cloud=allow_cloud, api_key=keys.get(provider), model=model, cache_dir=cache_dir, **kw)
    entries = [e for e in (keys.get("gemini_keys") or []) if isinstance(e, dict) and e.get("key") and e.get("tier") in ("free", "paid")]    # type: ignore[attr-defined]
    if entries:                                                 # the typed list: the first non-cooled key of each tier starts the client
        def pick(tier: str) -> str | None:
            ks = [e["key"] for e in entries if e["tier"] == tier]
            return next((k for k in ks if not key_cooled(k)), ks[0] if ks else None)

        free, paid, legacy = pick("free"), pick("paid"), False
    else:
        free, paid = gemini_keys(keys)
        legacy = not keys.get("gemini_free") and not keys.get("gemini_paid")      # only the old single key: untyped, model-name billing as before
    use_paid = bool(paid) and (key_slot != "free" or not free)
    key = paid if use_paid else free
    c = cls(allow_cloud=allow_cloud, api_key=key, model=model, cache_dir=cache_dir, **kw)
    if not legacy:
        c._free_key, c._paid_key = free, paid
        c.is_paid_key = use_paid if key else None
        c._entries = entries
        c._publish_key()
    for k in (paid, *(e["key"] for e in entries)):
        if k:
            register_secret(k)
    return c


# ------------------------------------------------------------------------------------------------ Free AI (auto)
FREE_PACING_SEC = 4.5
def free_tier_order(models: list[ModelInfo]) -> list[str]:
    """The live models with a free tier (pricing cache; name heuristic until it loads), newest generation first, plain before `-lite`. No fixed list."""
    return [m.id for m in sorted((m for m in _usable(models) if m.free_tier), key=lambda m: (-gen_of(m.id), *_rank_tail(m)))]      # newest generation, then strongest tier


def fallback_chain(models: list[ModelInfo], current: str, paid: bool = False, tier: str = "quality") -> list[str]:
    """Live fallback candidates after `current`: the free-tier models in preference order (paid=True: every live model, strongest first)."""
    cur = current.removeprefix("models/")
    return [i for i in (tier_order(models, tier) if paid else free_tier_order(models)) if i.removeprefix("models/") != cur]


class FreeAutoClient:
    """`auto_free`: discover the key's Flash/Flash-Lite models, fall back to the next on 429/404, pace calls ~4.5 s apart.
    Same `generate()` contract as `LlmClient`; the key stays inside the inner Gemini clients."""
    provider = "gemini"

    def __init__(self, factory: Callable[[str], LlmClient], *, seed_model: str | None = None, on_model: Callable[[str], None] | None = None,
                 pacing_sec: float = FREE_PACING_SEC, clock: Callable[[], float] = time.monotonic):
        self._factory, self._seed, self._on_model = factory, seed_model, on_model
        self._pacing, self._clock = pacing_sec, clock
        self._order: list[str] | None = None
        self._i = 0
        self._last = float("-inf")
        self._sleep: Callable[[float], None] = time.sleep
        self.model = seed_model or ""
        self.calls = 0
        self._announced: str | None = None
        self.on_wait: Callable[[str], None] | None = None

    def set_sleep(self, fn: Callable[[float], None]) -> None:
        self._sleep = fn

    def __repr__(self) -> str:
        return f"FreeAutoClient(model={self.model!r})"

    def _client(self, model: str, last: bool = False) -> LlmClient:
        c = self._factory(model)
        if not last:
            c.max_retries = 1                                   # fall back to the next model instead of waiting minutes on one
        c.set_sleep(self._sleep)
        c.on_wait = self.on_wait
        c.has_outer_fallback = not last
        c.auto_rotate, c.free_only = False, True                # this class rotates keys (after the WHOLE model order); Free AI never runs a paid-only model
        return c

    def _rotate_key(self, spent: LlmClient) -> bool:
        """Every free model of the current key hit its quota: cool the key down and restart the model order on the next non-cooled FREE key (never a paid one)."""
        mark_key_cooldown(getattr(spent, "_key", None))
        try:
            probe = self._factory(self._seed or "gemini-flash-latest")      # a fresh client = the first non-cooled free key
        except EngineError:
            return False
        if not getattr(probe, "_key", None) or key_cooled(probe._key) or probe.is_paid_key is True:
            return False
        log("llm", "free-auto: key exhausted, rotating to the next free key", level="WARN", fingerprint=key_fingerprint(probe._key))
        self._order, self._i, self._announced = None, 0, None
        return True

    def _discover(self) -> list[str]:
        if self._order is None:
            try:
                order = free_tier_order(self._client(self._seed or "gemini-flash-latest").list_models())
            except EngineError as e:
                if e.code in ("E_LOCAL_ONLY", "E_API_KEY_MISSING", "E_API_AUTH"):
                    raise
                order = []
            from . import budget

            if not order and self._seed and _free_ok(self._seed):       # a stale / retired / paid-only seed (e.g. gemini-4-argon) is never a free model
                order = [self._seed]
            if not order:
                raise EngineError("E_API_MODEL_UNAVAILABLE", details={"provider": "gemini", "auto_free": True})
            self._order = order
        return self._order

    def generate(self, system: str, user: str, schema: type[T], *, cache: bool = True) -> T:
        order = self._discover()
        last: EngineError | None = None
        while self._i < len(order):
            model = order[self._i]
            wait = self._last + self._pacing - self._clock()
            if wait > 0:
                self._sleep(wait)
            inner = self._client(model, last=self._i + 1 >= len(order))
            if model != self.model:
                log("llm", "free-auto switching model", model=model, previous=self.model)
                self.model = model
            if model != self._announced:                        # every request start / rotation / fallback announces the exact live model once
                self._announced = model
                from . import budget

                budget.set_active_model(model)
                if self._on_model:
                    self._on_model(model)
            try:
                out = inner.generate(system, user, schema, cache=cache)
            except EngineError as e:
                skip = (e.code in ("E_API_RATE_LIMIT", "E_API_DAILY_QUOTA", "E_API_MODEL_UNAVAILABLE", "E_API_OVERLOADED") or e.details.get("status") in (403, 404)       # 403 = paid-only on a free key
                        or (e.code == "E_BUDGET_CAP_REACHED" and e.details.get("cap_ils") == 0))                                                            # ₪0 gate: not a free model
                if skip and self._i + 1 < len(order):
                    log("llm", f"free-auto: {model} failed ({e.code}); next live model", level="WARN", model=model)
                    last = e
                    self._i += 1
                    self._last = self._clock()
                    continue
                if skip and e.code in ("E_API_RATE_LIMIT", "E_API_DAILY_QUOTA") and self._rotate_key(inner):
                    last = e
                    order = self._discover()                    # the new key's own live model list (cached per key)
                    continue
                if skip and (e.code in ("E_API_RATE_LIMIT", "E_API_DAILY_QUOTA") or (e.code == "E_BUDGET_CAP_REACHED" and e.details.get("cap_ils") == 0)):
                    raise EngineError("E_API_DAILY_QUOTA", details={**e.details, "daily_quota": True, "all_free_exhausted": True}) from None
                raise
            if inner.calls:
                self._last = self._clock()
                self.calls += inner.calls
            return out
        raise last or EngineError("E_API_MODEL_UNAVAILABLE", details={"provider": "gemini", "auto_free": True})
