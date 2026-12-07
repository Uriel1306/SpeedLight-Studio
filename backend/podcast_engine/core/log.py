"""Console diagnostics (stderr, never the protocol fd): one timestamped line per event, secrets scrubbed, tracebacks never swallowed."""
from __future__ import annotations

import re
import sys
import time
import traceback

# Provider keys in any shape an SDK echoes back: Google `AIza...`, Anthropic `sk-ant-...`, `key=...` query values, `Bearer ...` headers.
_PATTERNS = [re.compile(p) for p in (r"AIza[0-9A-Za-z_\-]{20,}", r"sk-[A-Za-z0-9_\-]{16,}", r"(?i)(?<=key=)[^&\s'\"]+",
                                     r"(?i)(?<=bearer )[A-Za-z0-9._\-]{12,}", r"(?i)(?<=x-api-key[\"':= ]{2})[^\s'\",]+")]
_known: set[str] = set()


def register_secret(key: str | None) -> None:
    if key and len(key) >= 8:
        _known.add(key)


def scrub(text: object, extra: tuple[str | None, ...] = ()) -> str:
    s = str(text)
    for k in (*_known, *extra):
        if k and len(k) >= 8:
            s = s.replace(k, "***")
    for p in _PATTERNS:
        s = p.sub("***", s)
    return s


def log(stage: str, msg: str, *, level: str = "INFO", exc: BaseException | None = None, **fields: object) -> None:
    """`2026-05-01 12:00:00 ERROR [decide] message k=v` + the full traceback of `exc` (scrubbed)."""
    extra = " ".join(f"{k}={scrub(v)}" for k, v in fields.items() if v is not None)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {level:<5} [{stage}] {scrub(msg)}{(' ' + extra) if extra else ''}"
    try:
        print(line, file=sys.stderr, flush=True)
        if exc is not None:
            print(scrub("".join(traceback.format_exception(type(exc), exc, exc.__traceback__))), file=sys.stderr, flush=True)
    except (OSError, ValueError):                 # a closed stderr must never take the engine down
        pass


def technical(exc: BaseException, status: int | None = None) -> str:
    """`ConnectionError (status 503): <scrubbed message>` for the UI's collapsible technical section."""
    st = f" (status {status})" if status is not None else ""
    return scrub(f"{type(exc).__name__}{st}: {exc}")[:600]
