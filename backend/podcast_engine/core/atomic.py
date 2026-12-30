"""Atomic JSON/bytes writes with .bak fallback, plus the per-project lock file (ARCHITECTURE §5.3)."""
from __future__ import annotations

import json
import os
import threading
import socket
import time
from pathlib import Path
from typing import Any

import psutil

from .errors import EngineError

_RETRY_DELAYS = (0.02, 0.05, 0.1, 0.2, 0.4, 0.8)  # Windows: AV scanners / Explorer briefly hold files


def replace_with_retry(src: Path, dst: Path) -> None:
    """Atomic replace with short backoff for transient Windows Defender / Explorer / OneDrive locks."""
    for i, delay in enumerate((0.0,) + _RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == len(_RETRY_DELAYS):
                raise
        except FileNotFoundError:
            raise


_replace_with_retry = replace_with_retry


def write_bytes_atomic(path: Path, data: bytes, *, keep_bak: bool = False) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if keep_bak and path.exists():
            bak = path.with_name(path.name + ".bak")
            bak_tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.baktmp")
            bak_tmp.write_bytes(path.read_bytes())
            replace_with_retry(bak_tmp, bak)
        replace_with_retry(tmp, path)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        if not path.parent.exists():
            raise EngineError("E_STORAGE_UNAVAILABLE", details={"path": str(path)}) from e
        raise
    # best-effort directory fsync (no-op on Windows)
    try:
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def write_json_atomic(path: Path, obj: Any, *, keep_bak: bool = True, indent: int | None = 1) -> None:
    data = json.dumps(obj, ensure_ascii=False, indent=indent, sort_keys=False).encode("utf-8")
    write_bytes_atomic(path, data, keep_bak=keep_bak)


def read_json(path: Path) -> Any:
    """Read JSON; if the file is missing/corrupt fall back to `<name>.bak`; else E_STATE_CORRUPT."""
    path = Path(path)
    bak = path.with_name(path.name + ".bak")
    errors = []
    for candidate in (path, bak):
        try:
            return json.loads(candidate.read_text(encoding="utf-8-sig"))      # a file placed by hand on Windows may carry a BOM
        except FileNotFoundError as e:
            errors.append(f"{candidate.name}: missing")
            if candidate is path and not bak.exists():
                raise
            _ = e
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            errors.append(f"{candidate.name}: {e}")
    raise EngineError("E_STATE_CORRUPT", details={"path": str(path), "errors": errors})


# ------------------------------------------------------------------ project lock
class ProjectLock:
    """`.studio/.lock` = {host, pid, created}. Taken with O_EXCL; a lock whose pid is dead on this
    host is stale and silently taken over (crash recovery)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.held = False

    @staticmethod
    def _owner_alive(info: dict) -> bool:
        if info.get("host") != socket.gethostname():
            return True  # another machine: cannot tell, assume alive
        pid = info.get("pid")
        if not isinstance(pid, int) or not psutil.pid_exists(pid):
            return False
        try:
            return psutil.Process(pid).create_time() <= info.get("created", time.time()) + 2
        except psutil.Error:
            return False

    def read(self) -> dict | None:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def acquire(self) -> "ProjectLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"host": socket.gethostname(), "pid": os.getpid(), "created": time.time()}).encode()
        for _ in range(3):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                info = self.read()
                if info and self._owner_alive(info) and info.get("pid") != os.getpid():
                    raise EngineError("E_PROJECT_LOCKED", details={"host": info.get("host"), "pid": info.get("pid")})
                try:  # stale (dead owner), unreadable, or ours from a previous job: take over
                    self.path.unlink()
                except FileNotFoundError:
                    pass
                continue
            with os.fdopen(fd, "wb") as f:
                f.write(payload)
            self.held = True
            return self
        raise EngineError("E_PROJECT_LOCKED")

    def release(self) -> None:
        if self.held:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            self.held = False

    def __enter__(self) -> "ProjectLock":
        return self.acquire()

    def __exit__(self, *exc) -> None:
        self.release()
