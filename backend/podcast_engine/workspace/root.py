"""Workspace Root marker, connect and drive-letter relocation (ARCHITECTURE §3, blueprint §1.9)."""
from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..core.atomic import write_json_atomic
from ..core.errors import EngineError
from ..core.ids import new_ulid

MARKER = ".podcaststudio-workspace.json"
_BIDI_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
              "system volume information", "appdata", "node_modules", ".git"}


def normalize_path(path: str | Path) -> Path:
    """Clean quotes, BiDi marks, file:// URIs, env/user prefixes, and short verbatim prefixes."""
    s = _BIDI_RE.sub("", str(path)).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = _BIDI_RE.sub("", s[1:-1]).strip()
    if s.lower().startswith("file://"):
        u = urllib.parse.urlparse(s)
        decoded = urllib.request.url2pathname(u.path)
        if len(u.netloc) == 2 and u.netloc[1] == ":" and u.netloc[0].isalpha():
            decoded = f"{u.netloc}{decoded or os.sep}"
        elif u.netloc and u.netloc.lower() != "localhost":
            decoded = f"\\\\{u.netloc}" + (decoded if decoded.startswith(("\\", "/")) else "\\" + decoded)
        s = decoded
    s = os.path.expandvars(os.path.expanduser(s)).strip()
    if sys.platform == "win32":
        if s.lower().startswith("\\\\?\\unc\\"):
            s = "\\\\" + s[8:]
        elif s.startswith("\\\\?\\") and len(s[4:]) < 248:
            s = s[4:]
    if not s.strip():
        raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": str(path)})
    return Path(s)


def ensure_dir(root: Path, expected_workspace_id: str | None = None) -> None:
    if not str(root).strip():
        raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": str(root), "workspace_id": expected_workspace_id})
    if root.is_dir():
        return
    if sys.platform == "win32":
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(root))  # type: ignore[attr-defined]
        if attrs != -1 and (attrs & 0xFFFFFFFF) != 0xFFFFFFFF and (attrs & 0x10):
            try:
                with os.scandir(root) as it:
                    next(it, None)
                return
            except (FileNotFoundError, NotADirectoryError):
                pass
            except OSError as e:
                raise EngineError("E_WORKSPACE_NOT_WRITABLE", details={"path": str(root), "technical": str(e)}) from e
    raise EngineError("E_WORKSPACE_NOT_FOUND", details={"path": str(root), "workspace_id": expected_workspace_id})


def is_accessible_dir(root: Path) -> bool:
    try:
        ensure_dir(root)
        return True
    except EngineError:
        return False


@dataclass
class WorkspaceInfo:
    path: Path
    workspace_id: str | None
    marker_present: bool
    created_marker: bool = False


CLOUD_SYNC_FOLDERS = {"onedrive": "OneDrive", "dropbox": "Dropbox", "google drive": "Google Drive", "googledrive": "Google Drive",
                      "icloud": "iCloud", "box": "Box", "pcloud": "pCloud", "mega": "MEGA"}


def cloud_sync_provider(path: str | Path) -> str | None:
    """Name of a cloud-sync client whose folder contains `path` (a syncing workspace corrupts big in-flight writes)."""
    for part in Path(path).parts:
        low = part.lower()
        for key, name in CLOUD_SYNC_FOLDERS.items():
            if low == key or low.startswith(key + " ") or low.startswith(key + "-"):
                return name
    return None


def read_marker(root: Path) -> dict | None:
    try:
        data = json.loads((root / MARKER).read_text(encoding="utf-8"))
        return data if isinstance(data.get("workspace_id"), str) else None
    except (OSError, json.JSONDecodeError, AttributeError):
        return None


def _check_writable(root: Path) -> None:
    probe = root / f".write-probe-{os.getpid()}"
    try:
        probe.write_bytes(b"x")
        probe.unlink()
    except OSError as e:
        raise EngineError("E_WORKSPACE_NOT_WRITABLE", details={"path": str(root)}) from e


def connect(path: str | Path, expected_workspace_id: str | None = None, create_marker: bool = False) -> WorkspaceInfo:
    root = normalize_path(path)
    ensure_dir(root, expected_workspace_id)
    marker = read_marker(root)
    if marker is not None:
        if expected_workspace_id and marker["workspace_id"] != expected_workspace_id:
            raise EngineError("E_WORKSPACE_MARKER_MISMATCH",
                              details={"found": marker["workspace_id"], "expected": expected_workspace_id})
        return WorkspaceInfo(root, marker["workspace_id"], True)
    if expected_workspace_id and not create_marker:
        # the folder exists but is not the workspace we remember (wrong drive letter reassignment)
        raise EngineError("E_WORKSPACE_MARKER_MISMATCH", details={"found": None, "expected": expected_workspace_id})
    _check_writable(root)
    if not create_marker:
        return WorkspaceInfo(root, None, False)
    wid = expected_workspace_id or new_ulid()
    write_json_atomic(root / MARKER, {"workspace_id": wid, "schema_version": 1,
                                      "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                      keep_bak=False)
    return WorkspaceInfo(root, wid, True, created_marker=True)


def default_search_roots() -> list[Path]:
    import psutil

    roots = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts.lower():
            continue
        roots.append(Path(part.mountpoint))
    return roots


def locate(workspace_id: str, search_roots: list[Path] | None = None, depth: int = 2) -> Path | None:
    """Find the folder whose marker carries `workspace_id`, scanning each volume root and `depth` levels
    below it (the usual 'D:\\Podcast_Projects' shape). Used after the drive letter changed."""
    for base in search_roots or default_search_roots():
        stack = [(Path(base), 0)]
        while stack:
            cur, d = stack.pop()
            m = read_marker(cur)
            if m and m["workspace_id"] == workspace_id:
                return cur
            if d >= depth:
                continue
            try:
                for child in os.scandir(cur):
                    if child.is_dir(follow_symlinks=False) and child.name.lower() not in _SKIP_DIRS \
                            and not child.name.startswith("."):
                        stack.append((Path(child.path), d + 1))
            except OSError:
                continue
    return None
