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
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from ..core.errors import EngineError

T = TypeVar("T", bound=BaseModel)

MODEL_ID_RE = re.compile(r"^(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
MAX_RETRIES = 5
BASE_DELAY = 1.0
MAX_DELAY = 60.0
HTTP_TIMEOUT_SEC = 120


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
    net = status is None and any(k in name for k in ("timeout", "connection", "network", "connect"))
    return TransportError(status, str(exc)[:200], ra, net)


class LlmClient(ABC):
    provider = "base"

    def __init__(self, *, allow_cloud: bool, api_key: str | None, model: str, cache_dir: Path | None = None,
                 sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None):
        self._allow = allow_cloud                                # bool, or a callable re-read before EVERY call (live NDA switch)
        self._key, self.model = api_key, model
        self.cache_dir, self._sleep, self._rng = cache_dir, sleep, rng or random.Random(0)
        self.calls = 0                                          # real provider calls (cache hits excluded)
        self.max_retries = MAX_RETRIES
        self.max_output_tokens: int | None = None               # None = provider default (tests of a model use a tiny cap)

    @property
    def allow_cloud(self) -> bool:
        return bool(self._allow() if callable(self._allow) else self._allow)

    def set_sleep(self, fn: Callable[[float], None]) -> None:
        """Cancellable backoff: the job passes a sleeper that raises when the user cancels."""
        self._sleep = fn

    def __repr__(self) -> str:                                  # never print the key
        return f"{type(self).__name__}(model={self.model!r}, allow_cloud={self.allow_cloud})"

    # ------------------------------------------------------------------ public
    def generate(self, system: str, user: str, schema: type[T], *, cache: bool = True) -> T:
        if not self.allow_cloud:
            raise EngineError("E_LOCAL_ONLY")                   # before the cache, the key, the SDK and any socket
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
                return fn()
            except EngineError:
                raise
            except ImportError as raw:                          # SDK not installed: a packaging bug, not "no network"
                raise EngineError("E_API_SDK_MISSING", details={"provider": self.provider, "module": getattr(raw, "name", None)}) from None
            except Exception as raw:                            # noqa: BLE001 — SDK exceptions are provider specific
                e = classify(raw)
                if e.status in (401, 403) or (e.status == 400 and re.search(r"api[ _-]?key", str(raw), re.I)
                                              and re.search(r"invalid|not valid|expired", str(raw), re.I)):
                    raise EngineError("E_API_AUTH", details={"provider": self.provider}) from None
                retryable = e.status in (429, 500, 502, 503, 504, 529) or e.network
                if not retryable:
                    raise EngineError("E_API_MODEL_UNAVAILABLE" if e.status == 404 else
                                      "E_API_REFUSAL" if e.status in (400, 422) else "E_API_NETWORK",
                                      details={"status": e.status, "provider": self.provider}) from None
                if attempt >= self.max_retries:
                    code = "E_API_RATE_LIMIT" if e.status == 429 else "E_API_OVERLOADED" if e.status else "E_API_NETWORK"
                    raise EngineError(code, details={"status": e.status, "attempts": attempt + 1}) from None
                delay = min(MAX_DELAY, e.retry_after) if e.retry_after is not None else min(MAX_DELAY, BASE_DELAY * 2 ** attempt)
                self._sleep(delay + self._rng.random() * 0.25 * delay)
                attempt += 1

    def _cache_key(self, system: str, user: str, schema: type[BaseModel]) -> str:
        blob = json.dumps([self.provider, self.model, system, user, schema.model_json_schema()], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]

    def _dump(self, key: str, system: str, user: str, reply: str) -> None:
        if not self.cache_dir:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        (self.cache_dir / f"{key}.json").write_text(
            json.dumps({"provider": self.provider, "model": self.model, "system": system, "user": user, "reply": _strip_fence(reply)},
                       ensure_ascii=False, indent=1), encoding="utf-8")

    # ------------------------------------------------------------------ live model discovery
    def list_models(self, force_refresh: bool = False) -> list["ModelInfo"]:
        """Text/reasoning models the key can use (embedding/image/video/audio/TTS excluded). Cached per session."""
        self._guard()
        ck = (self.provider, hashlib.sha256((self._key or "").encode()).hexdigest()[:12])      # the key itself is never stored
        if not force_refresh and ck in _MODEL_CACHE:
            return list(_MODEL_CACHE[ck])
        out = filter_models(self.provider, self._retry(self._list_raw))
        _MODEL_CACHE[ck] = out
        return list(out)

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

        return [{"id": m.name, "display_name": getattr(m, "display_name", None), "input": getattr(m, "input_token_limit", None),
                 "output": getattr(m, "output_token_limit", None), "actions": list(getattr(m, "supported_actions", None) or [])}
                for m in self._client().models.list()]

    def _call(self, system: str, user: str, schema: type[BaseModel]) -> str:
        from google import genai                                 # lazy: never imported when cloud is off
        from google.genai import types

        client = self._client()
        resp = client.models.generate_content(
            model=self.model, contents=user,
            config=types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                               response_schema=schema, temperature=0.2,
                                               **({"max_output_tokens": self.max_output_tokens} if self.max_output_tokens else {})))
        if not getattr(resp, "text", None):
            raise TransportError(400, "empty or blocked response")
        return resp.text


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
_FREE_RE = re.compile(r"flash", re.I)
_PAID_RE = re.compile(r"pro|ultra|opus|exp-", re.I)


def free_tier_order(models: list[ModelInfo]) -> list[str]:
    """Gemini Flash / Flash-Lite ids only (never Pro/Ultra), newest version first, plain Flash before Flash-Lite of the same version."""
    def key(mid: str) -> tuple[float, int, str]:
        m = re.search(r"(\d+(?:\.\d+)?)", mid)
        return (-(float(m.group(1)) if m else 0.0), 1 if "lite" in mid.lower() else 0, mid)

    return sorted((m.id for m in models if _FREE_RE.search(m.id) and not _PAID_RE.search(m.id)), key=key)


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

    def set_sleep(self, fn: Callable[[float], None]) -> None:
        self._sleep = fn

    def __repr__(self) -> str:
        return f"FreeAutoClient(model={self.model!r})"

    def _client(self, model: str, last: bool = False) -> LlmClient:
        c = self._factory(model)
        if not last:
            c.max_retries = 1                                   # fall back to the next model instead of waiting minutes on one
        c.set_sleep(self._sleep)
        return c

    def _discover(self) -> list[str]:
        if self._order is None:
            try:
                order = free_tier_order(self._client(self._seed or "gemini-flash-latest").list_models())
            except EngineError as e:
                if e.code in ("E_LOCAL_ONLY", "E_API_KEY_MISSING", "E_API_AUTH"):
                    raise
                order = []
            if not order and self._seed and _FREE_RE.search(self._seed) and not _PAID_RE.search(self._seed):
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
                self.model = model
                if self._on_model:
                    self._on_model(model)
            try:
                out = inner.generate(system, user, schema, cache=cache)
            except EngineError as e:
                if e.code in ("E_API_RATE_LIMIT", "E_API_MODEL_UNAVAILABLE", "E_API_OVERLOADED") and self._i + 1 < len(order):
                    last = e
                    self._i += 1
                    self._last = self._clock()
                    continue
                raise
            if inner.calls:
                self._last = self._clock()
                self.calls += inner.calls
            return out
        raise last or EngineError("E_API_MODEL_UNAVAILABLE", details={"provider": "gemini", "auto_free": True})
