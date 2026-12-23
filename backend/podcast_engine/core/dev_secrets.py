"""API keys for the loopback DEV server only, so a restart / browser refresh does not ask for them again.

The desktop app never uses this: it keeps keys in the OS credential manager (Rust `keyring`) and hands them to the sidecar's memory.
Here the file lives in the user's app-data (`%LOCALAPPDATA%/PodcastStudio/config/dev_secrets.json`), never inside the repository.
Windows: encrypted with DPAPI (bound to this Windows user: other accounts and copies on other PCs cannot read it; any program running
as the same user can). If DPAPI fails nothing is written (the key still works until the dev server stops).
Elsewhere: no OS-bound encryption is available without extra packages, so the file is only base64-encoded with owner-only permissions.
Persisting a key never changes the privacy rules: `allow_cloud: false` still stops every cloud call (E_LOCAL_ONLY) in the LLM client.
"""
from __future__ import annotations

import base64
import json
import math
import os
import sys
from pathlib import Path

from . import paths
from .atomic import write_bytes_atomic

PROVIDERS = ("gemini", "gemini_free", "gemini_paid", "anthropic")      # `gemini` = the legacy single key (read as the free key, never wiped on load)
FILE = "dev_secrets.json"


def path() -> Path:
    return paths.app_dirs().config / FILE


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData   # type: ignore[attr-defined]
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("dpapi failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)                        # type: ignore[attr-defined]


def _seal(raw: bytes) -> tuple[str, bytes]:
    if sys.platform == "win32":
        return "dpapi", _dpapi(raw, True)            # never fall back to a readable file on Windows: an OSError means "not saved"
    return "plain", raw


def _open(kind: str, blob: bytes) -> bytes:
    if kind == "dpapi":
        return _dpapi(blob, False)
    return blob


def _entries(v: object) -> list[dict[str, str]]:
    """The `gemini_keys` list: only well-formed {id, key, tier, label, cap_ils} entries with a non-empty key survive.
    `cap_ils`: free = 0.0; paid = its finite number >= 0, else None (a legacy entry without one keeps working: the global cap applies; nothing is wiped)."""
    out: list[dict[str, object]] = []
    for e in v if isinstance(v, list) else []:
        if isinstance(e, dict) and all(isinstance(e.get(f), str) for f in ("id", "key")) and e["key"] and e.get("tier") in ("free", "paid"):
            cap = e.get("cap_ils")
            ok = isinstance(cap, (int, float)) and not isinstance(cap, bool) and math.isfinite(cap) and cap >= 0
            out.append({"id": e["id"], "key": e["key"], "tier": e["tier"], "label": str(e.get("label") or ""),
                        "cap_ils": 0.0 if e["tier"] == "free" else (float(cap) if ok else None)})
    return out


def load() -> dict[str, object]:
    """-> {provider: key} (+ `gemini_keys`: list of entries). A missing, damaged or foreign (other Windows user) file is simply 'no saved keys'."""
    try:
        doc = json.loads(path().read_text(encoding="utf-8"))
        raw = _open(str(doc["enc"]), base64.b64decode(doc["data"]))
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    out: dict[str, object] = {p: v for p, v in data.items() if p in PROVIDERS and isinstance(v, str) and v}
    if _entries(data.get("gemini_keys")):
        out["gemini_keys"] = _entries(data["gemini_keys"])
    return out


def save(keys: dict[str, object]) -> None:
    clean: dict[str, object] = {p: v for p, v in keys.items() if p in PROVIDERS and isinstance(v, str) and v}
    if _entries(keys.get("gemini_keys")):
        clean["gemini_keys"] = _entries(keys["gemini_keys"])
    f = path()
    if not clean:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    enc, blob = _seal(json.dumps(clean).encode("utf-8"))
    write_bytes_atomic(f, json.dumps({"v": 1, "enc": enc, "data": base64.b64encode(blob).decode("ascii")}).encode("utf-8"))
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
