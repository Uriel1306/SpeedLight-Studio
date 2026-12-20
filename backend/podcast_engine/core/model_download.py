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
import re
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


def _open(url: str, start: int):
    req = urllib.request.Request(url, headers={"User-Agent": "PodcastStudioAI-model-fetch"})
    if start:
        req.add_header("Range", f"bytes={start}-")
    try:
        return urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as e:
        if e.code == 416:                                   # asked past the end: the .part is already full-size
            return None
        raise EngineError("E_MODEL_DOWNLOAD", details={"status": e.code, "technical": f"HTTP {e.code}: {e}"[:300]}) from e
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as e:
        raise EngineError("E_MODEL_DOWNLOAD", details={"error": type(e).__name__, "technical": f"{type(e).__name__}: {e}"[:300]}) from e


def _fetch(spec: FileSpec, url: str, final: Path, on_bytes: Callable[[int], None], cancel: CancelToken | None) -> None:
    part = final.with_name(final.name + ".part")
    final.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.is_file() else 0
    if have > spec.size:                                    # corrupt leftover: restart this file
        part.unlink()
        have = 0
    if have < spec.size:
        resp = _open(url, have)
        if resp is not None:
            try:
                with resp:
                    if have and resp.status != 206:         # server ignored Range: start over rather than append garbage
                        have = 0
                    with open(part, "ab" if have else "wb") as out:
                        if have:
                            on_bytes(have)
                        while chunk := resp.read(CHUNK):
                            if cancel:
                                cancel.check()
                            out.write(chunk)
                            on_bytes(len(chunk))
            except (OSError, http.client.HTTPException) as e:   # reset / timeout / IncompleteRead: the .part stays, a re-run resumes
                raise EngineError("E_MODEL_DOWNLOAD", details={"error": type(e).__name__, "technical": f"{type(e).__name__}: {e}"[:300]}) from e
    if part.stat().st_size != spec.size or sha256_file(part, cancel) != spec.sha256:
        part.unlink(missing_ok=True)                        # never keep a file that failed verification
        raise EngineError("E_MODEL_DOWNLOAD", details={"file": spec.path, "reason": "checksum"})
    os.replace(part, final)


def download_model(m: Manifest, dest: Path, *, progress: Callable[[int, int, str], None] | None = None,
                   cancel: CancelToken | None = None) -> Path:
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

        def on_bytes(n: int, _b=[0]) -> None:               # noqa: B006 - per-file running counter
            _b[0] += n
            if progress:
                progress(base + min(_b[0], spec.size), total, spec.path)
        _fetch(spec, m.base_url + spec.path, final, on_bytes, cancel)
        done += spec.size
    (dest / INCOMPLETE).unlink(missing_ok=True)
    return dest


def clean_incomplete_parts(models_root: Path) -> tuple[int, int]:
    """Delete any incomplete `.part` files under `models_root` while keeping valid files untouched. -> (count, freed_bytes)."""
    root = Path(models_root)
    if not root.is_dir():
        return 0, 0
    removed, freed = 0, 0
    for p in list(root.rglob("*.part")):
        if not p.is_file():
            continue
        try:
            sz = p.stat().st_size
            p.unlink(missing_ok=True)
            removed += 1
            freed += sz
        except OSError as e:
            log("model_download", "could not remove stale .part file", level="WARN", path=str(p), error=str(e))
    return removed, freed
