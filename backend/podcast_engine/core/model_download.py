"""First-run ASR model download: resumable (HTTP Range), every file sha256-verified, atomic (`.part` -> final),
cancellable, and never trusting a partial or mismatching file. Pure stdlib + truststore (corporate TLS interception).

Manifest (`backend/profiles/asr_model_manifest.json`, produced by `scripts/make_model_manifest.py` from a known-good
local copy):  {"name": "...", "revision": "...", "base_url": "https://.../resolve/<rev>/", "files": [{"path","size","sha256"}]}
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import random
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import paths
from .errors import EngineError
from .log import log
from .procs import CancelToken

CHUNK = 1 << 20
SAFE_REL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")
REQUIRED = ("model.bin", "config.json")


@dataclass(frozen=True)
class FileSpec:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Manifest:
    name: str
    revision: str
    base_url: str
    files: tuple[FileSpec, ...]

    @property
    def total_bytes(self) -> int:
        return sum(f.size for f in self.files)


def load_manifest(p: Path) -> Manifest:
    raw = json.loads(Path(p).read_text(encoding="utf-8"))
    files = []
    for f in raw["files"]:
        rel = f["path"]
        if not SAFE_REL.match(rel) or ".." in rel.split("/"):          # the manifest names files we write under dest
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "manifest.path", "path": rel})
        if not re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) or int(f["size"]) < 0:
            raise EngineError("E_INVALID_ARGUMENT", details={"field": "manifest.file", "path": rel})
        files.append(FileSpec(rel, int(f["size"]), f["sha256"]))
    base = raw["base_url"]
    u = urlparse(base)
    if not (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "::1"))) or not u.hostname:
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "manifest.base_url"})
    if not all(any(f.path == r for f in files) for r in REQUIRED):
        raise EngineError("E_INVALID_ARGUMENT", details={"field": "manifest.files"})
    return Manifest(raw["name"], raw.get("revision", ""), base if base.endswith("/") else base + "/", tuple(files))


def sha256_file(p: Path, cancel: CancelToken | None = None) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(CHUNK):
            if cancel:
                cancel.check()
            h.update(chunk)
    return h.hexdigest()


INCOMPLETE = ".download_incomplete"


def is_complete(dest: Path, m: Manifest, *, verify_hash: bool = True) -> bool:
    for f in m.files:
        p = dest / f.path
        if not p.is_file() or p.stat().st_size != f.size:
            return False
        if verify_hash and sha256_file(p) != f.sha256:
            return False
    return True


ATTEMPTS = 5
RETRY_DELAYS = (2.0, 4.0, 8.0, 15.0, 30.0)               # jittered +0..25%; the Nth failed attempt waits RETRY_DELAYS[N-1]
READ_TIMEOUT = 30                                         # socket timeout for connect and every read
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PodcastStudioAI-model-fetch"


def _is_transient(e: BaseException) -> bool:
    """A dropped/overloaded connection worth retrying (WinError 10054, reset, timeout, IncompleteRead, RemoteDisconnected, HTTP 502/503/504)."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code in (502, 503, 504)
    if isinstance(e, urllib.error.URLError):
        r = e.reason
        return _is_transient(r) if isinstance(r, BaseException) else any(k in str(r).lower() for k in ("reset", "timed out", "forcibly closed"))
    if isinstance(e, (ConnectionError, TimeoutError, http.client.IncompleteRead, http.client.RemoteDisconnected)):
        return True
    return getattr(e, "winerror", None) in (10053, 10054, 10060)


def _wait(seconds: float, cancel: CancelToken | None) -> None:
    cancel.sleep(seconds) if cancel else time.sleep(seconds)


def _err(e: BaseException, **extra) -> EngineError:
    return EngineError("E_MODEL_DOWNLOAD", details={"error": type(e).__name__, "technical": f"{type(e).__name__}: {e}"[:300], "transient": _is_transient(e), **extra})


def _open(url: str, start: int):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if start:
        req.add_header("Range", f"bytes={start}-")
    try:
        return urllib.request.urlopen(req, timeout=READ_TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code == 416:                                   # asked past the end: the caller decides whether the .part is already complete
            return None
        raise _err(e, status=e.code) from e
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as e:
        raise _err(e) from e


def _fetch(spec: FileSpec, url: str, final: Path, on_bytes: Callable[[int], None], cancel: CancelToken | None,
           status: Callable[[str], None] | None = None) -> None:
    """Download with up to ATTEMPTS tries; every retry resumes from the bytes already in the `.part` file. `on_bytes` gets the ABSOLUTE position."""
    part = final.with_name(final.name + ".part")
    final.parent.mkdir(parents=True, exist_ok=True)
    retrying = False
    for attempt in range(1, ATTEMPTS + 1):
        have = part.stat().st_size if part.is_file() else 0
        if have > spec.size:                                # corrupt leftover: restart this file
            part.unlink()
            have = 0
        if have == spec.size:
            if sha256_file(part, cancel) == spec.sha256:
                break                                       # already complete: installed below
            part.unlink()                                   # full size but corrupt: restart this file cleanly
            continue
        try:
            resp = _open(url, have)
            if resp is None:                                # 416: complete already, or a stale .part that must restart cleanly
                if have and sha256_file(part, cancel) == spec.sha256:
                    break
                part.unlink(missing_ok=True)
                continue
            with resp:
                if have and resp.status != 206:             # 200 = server ignored Range: truncate and start over rather than append garbage
                    have = 0
                with open(part, "ab" if have else "wb") as out:
                    on_bytes(have)
                    while chunk := resp.read(CHUNK):
                        if cancel:
                            cancel.check()
                        if retrying and status:
                            status("")                      # bytes flow again: clear the retry notice
                            retrying = False
                        out.write(chunk)
                        have += len(chunk)
                        on_bytes(have)
                if have < spec.size:                        # a silently truncated body (peer closed early): keep the .part, resume
                    raise http.client.IncompleteRead(b"", spec.size - have)
            break
        except EngineError as e:
            if not e.details.get("transient") or attempt >= ATTEMPTS:
                raise
            err = e
        except (OSError, http.client.HTTPException) as e:   # reset / timeout / IncompleteRead mid-body: the .part stays and is resumed
            if not _is_transient(e) or attempt >= ATTEMPTS:
                raise _err(e, attempts=attempt) from e
            err = _err(e)
        delay = RETRY_DELAYS[attempt - 1] * (1 + random.random() * 0.25)
        log("model_download", f"transient download error, retry {attempt + 1}/{ATTEMPTS} in {delay:.1f}s", level="WARN", file=spec.path, technical=err.details.get("technical"))
        if status:
            status(f"החיבור נקטע, ממשיך הורדה (ניסיון {attempt + 1}/{ATTEMPTS})...")
        retrying = True
        _wait(delay, cancel)
    if not part.is_file() or part.stat().st_size != spec.size or sha256_file(part, cancel) != spec.sha256:
        part.unlink(missing_ok=True)                        # never keep a file that failed verification
        raise EngineError("E_MODEL_DOWNLOAD", details={"file": spec.path, "reason": "checksum"})
    os.replace(part, final)


def download_model(m: Manifest, dest: Path, *, progress: Callable[[int, int, str], None] | None = None,
                   cancel: CancelToken | None = None, status: Callable[[str], None] | None = None) -> Path:
    """Fetch every missing/invalid file into `dest`. Safe to re-run after a crash, a cancel or a lost connection."""
    paths.inject_truststore()
    dest = Path(dest)
    total, done = m.total_bytes, 0
    dest.mkdir(parents=True, exist_ok=True)
    (dest / INCOMPLETE).write_text("download in progress", encoding="utf-8")   # preflight refuses a half-downloaded model dir
    for spec in m.files:
        final = dest / spec.path
        if final.is_file() and final.stat().st_size == spec.size and sha256_file(final, cancel) == spec.sha256:
            done += spec.size
            if progress:
                progress(done, total, spec.path)
            continue
        final.unlink(missing_ok=True)                       # present but wrong: replace

        base = done

        def on_bytes(pos: int) -> None:                     # absolute position inside this file (a resume reports the bytes already on disk)
            if progress:
                progress(base + min(pos, spec.size), total, spec.path)
        _fetch(spec, m.base_url + spec.path, final, on_bytes, cancel, status)
        done += spec.size
    (dest / INCOMPLETE).unlink(missing_ok=True)
    return dest


def clean_incomplete_parts(models_root: Path, keep: Manifest | None = None, keep_dest: Path | None = None) -> tuple[int, int]:
    """Delete stale `.part` files under `models_root` while keeping valid files untouched. -> (count, freed_bytes).
    With `keep` (the active model's manifest) + `keep_dest`, a non-empty `.part` of one of ITS files that is not larger than the file is kept, so a retry resumes."""
    root = Path(models_root)
    if not root.is_dir():
        return 0, 0
    resumable = {Path(keep_dest) / (f.path + ".part"): f.size for f in keep.files} if keep and keep_dest else {}
    removed, freed = 0, 0
    for p in list(root.rglob("*.part")):
        if not p.is_file():
            continue
        try:
            sz = p.stat().st_size
            if 0 < sz <= resumable.get(p, -1):
                continue
            p.unlink(missing_ok=True)
            removed += 1
            freed += sz
        except OSError as e:
            log("model_download", "could not remove stale .part file", level="WARN", path=str(p), error=str(e))
    return removed, freed
