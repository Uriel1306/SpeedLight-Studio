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
import os
import sys
from pathlib import Path

from . import paths
from .atomic import write_bytes_atomic

PROVIDERS = ("gemini", "anthropic")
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


def load() -> dict[str, str]:
    """-> {provider: key}. A missing, damaged or foreign (other Windows user) file is simply 'no saved keys'."""
    try:
        doc = json.loads(path().read_text(encoding="utf-8"))
        raw = _open(str(doc["enc"]), base64.b64decode(doc["data"]))
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return {p: v for p, v in data.items() if p in PROVIDERS and isinstance(v, str) and v}


def save(keys: dict[str, str | None]) -> None:
    clean = {p: v for p, v in keys.items() if p in PROVIDERS and isinstance(v, str) and v}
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
