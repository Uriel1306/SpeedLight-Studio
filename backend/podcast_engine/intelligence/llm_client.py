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
LONG_RETRY_SEC = 30.0                       # a 429 asking to wait longer than this is a quota, not a blip: switch model now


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
        if not cur or (not self._explicit_model and cur not in live_ids):
            chosen = resolve_model("", self).removeprefix("models/")
            if chosen != cur:
                self.model = chosen
                if self.on_switch:
                    self.on_switch(chosen)
        if not self.fallback_models:
            self.fallback_models = fallback_chain(live, self.model)

    # ------------------------------------------------------------------ public
    def generate(self, system: str, user: str, schema: type[T], *, cache: bool = True) -> T:
        if not self.allow_cloud:
            raise EngineError("E_LOCAL_ONLY")                   # before the cache, the key, the SDK and any socket
        if self._auto_resolve:
            self._resolve_live()
        key = self._cache_key(system, user, schema)
        if cache and self.cache_dir:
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
                return self._watchdog(fn)
            except EngineError:
                raise
            except ImportError as raw:                          # SDK not installed: a packaging bug, not "no network"
                raise EngineError("E_API_SDK_MISSING", details={"provider": self.provider, "module": getattr(raw, "name", None)}) from None
            except Exception as raw:                            # noqa: BLE001 — SDK exceptions are provider specific
                e = classify(raw)
                tech = technical(raw, e.status)
                det = {"status": e.status, "provider": self.provider, "model": self.model, "type": type(raw).__name__, "technical": tech}
                log("llm", f"{self.provider} call failed (attempt {attempt + 1})", level="ERROR", exc=raw, model=self.model, status=e.status, network=e.network)
                if self.fallback_models and (e.status in (403, 404) or daily_quota(raw, e.status, e.retry_after)          # not available / paid-only / zero quota: next model NOW
                                             or (e.status in (503, 504) and attempt + 1 >= QUICK_SWITCH_AFTER)):                           # overloaded / timed out after quick retries
                    nxt = self.fallback_models.pop(0)
                    log("llm", f"{self.model} unusable (HTTP {e.status}); switching to the next live model {nxt}", level="WARN", model=self.model, to=nxt)
                    self.model, attempt = nxt, 0
                    if self.on_switch:
                        self.on_switch(nxt)
                    continue
                if daily_quota(raw, e.status, e.retry_after, include_long_retry=getattr(self, "has_outer_fallback", False)):             # daily/per-day quota exhausted (or >30s cooldown when rotating free models): stop immediately without burning retries
                    raise EngineError("E_API_DAILY_QUOTA", details={**det, "attempts": attempt + 1, "daily_quota": True}) from None
                if e.status in (401, 403) or (e.status == 400 and re.search(r"api[ _-]?key", str(raw), re.I)
                                              and re.search(r"invalid|not valid|expired", str(raw), re.I)):
                    raise EngineError("E_API_AUTH", details=det) from None
                retryable = e.status in (429, 500, 502, 503, 504, 529) or e.network
                if not retryable:
                    # Only an explicit block (see GeminiClient._check_block) is a "refusal". A rejected request is a bad request, anything else unexpected.
                    code = ("E_API_MODEL_UNAVAILABLE" if e.status == 404 else "E_API_BAD_REQUEST" if e.status in (400, 422) else "E_API_UNEXPECTED")
                    raise EngineError(code, he_message=_he_with_type(code, raw, e.status), details=det) from None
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
                    self.on_wait(msg)
                log("llm", f"retrying in {delay:.1f}s", level="WARN", model=self.model, attempt=attempt + 1, of=self.max_retries)
                self._sleep(wait_sec)
                attempt += 1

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
        ck = (self.provider, hashlib.sha256((self._key or "").encode()).hexdigest()[:12])      # the key itself is never stored
        if force_refresh or ck not in _MODEL_CACHE:
            _MODEL_CACHE[ck] = filter_models(self.provider, self._retry(self._list_raw))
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
    free = free_tier_order(live)                                  # highest-generation free-tier model first; paid only when the key has no free one
    return free[0] if free else live[0].id


def sort_models(models: list[ModelInfo], free_first: bool = False) -> list[ModelInfo]:
    """Newest generation first; plain before `-lite` within a generation; optionally free-tier models ahead of paid ones."""
    return sorted(models, key=lambda m: ((not m.free_tier) if free_first else 0, -gen_of(m.id), 1 if "lite" in m.id.lower() else 0, m.id))


_MODEL_CACHE: dict[tuple[str, str], list[ModelInfo]] = {}
_NON_TEXT = ("embed", "imagen", "image", "veo", "video", "tts", "audio", "speech", "aqa", "live", "robotics", "gemma", "learnlm",
             "computer-use", "moderation", "whisper", "transcri", "lyria", "music")


def filter_models(provider: str, raw: list[dict]) -> list[ModelInfo]:
    """Pure: provider payloads (`id`, `display_name`, `input`, `output`, `actions`) -> usable text-generation models."""
    out: dict[str, ModelInfo] = {}
    for r in raw:
        mid = str(r.get("id", "")).removeprefix("models/")
        low = mid.lower()
        if not MODEL_ID_RE.match(mid) or any(k in low for k in _NON_TEXT):
            continue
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
                 "output": getattr(m, "output_token_limit", None), "actions": list(getattr(m, "supported_actions", None) or [])}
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

        budget.check(model)                                      # hard ₪ cap: refuse BEFORE any socket is opened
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
                              + int(getattr(um, "thoughts_token_count", 0) or 0))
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


def make_client(provider: str, model: str, *, allow_cloud: bool, keys: dict[str, str | None], cache_dir: Path | None,
                **kw) -> LlmClient:
    cls = {"gemini": GeminiClient, "anthropic": AnthropicClient}.get(provider)
    if cls is None:
        raise EngineError("E_INVALID_ARGUMENT", details={"provider": provider})
    return cls(allow_cloud=allow_cloud, api_key=keys.get(provider), model=model, cache_dir=cache_dir, **kw)


# ------------------------------------------------------------------------------------------------ Free AI (auto)
FREE_PACING_SEC = 4.5
def free_tier_order(models: list[ModelInfo]) -> list[str]:
    """The live models with a free tier (pricing cache; name heuristic until it loads), newest generation first, plain before `-lite`. No fixed list."""
    return [m.id for m in sort_models([m for m in enrich(models) if m.free_tier])]


def fallback_chain(models: list[ModelInfo], current: str) -> list[str]:
    """Live fallback candidates after `current`: the free-tier models in preference order."""
    cur = current.removeprefix("models/")
    return [i for i in free_tier_order(models) if i.removeprefix("models/") != cur]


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
        return c

    def _discover(self) -> list[str]:
        if self._order is None:
            try:
                order = free_tier_order(self._client(self._seed or "gemini-flash-latest").list_models())
            except EngineError as e:
                if e.code in ("E_LOCAL_ONLY", "E_API_KEY_MISSING", "E_API_AUTH"):
                    raise
                order = []
            from . import budget

            if not order and self._seed and budget.is_free_model(self._seed):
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
                if skip and (e.code in ("E_API_RATE_LIMIT", "E_API_DAILY_QUOTA") or (e.code == "E_BUDGET_CAP_REACHED" and e.details.get("cap_ils") == 0)):
                    raise EngineError("E_API_DAILY_QUOTA", details={**e.details, "daily_quota": True, "all_free_exhausted": True}) from None
                raise
            if inner.calls:
                self._last = self._clock()
                self.calls += inner.calls
            return out
        raise last or EngineError("E_API_MODEL_UNAVAILABLE", details={"provider": "gemini", "auto_free": True})
