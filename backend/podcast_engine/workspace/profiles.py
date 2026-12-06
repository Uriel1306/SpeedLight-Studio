"""Where persona / assets_map live and how a job loads them (ARCHITECTURE §6.7, §6.8).

Lookup order: RunSettings path -> `<project>/.studio/<file>` -> app profiles dir -> bundled example.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from ..core import paths
from ..core.errors import EngineError
from ..models.assets import AssetsMap, validate_assets_text
from ..models.persona import Persona, validate_persona_text
from . import projects

PERSONA_FILE, ASSETS_FILE = "editorial_persona.yaml", "assets_map.yaml"


def find(project_dir: Path, name: str, explicit: str | None = None) -> Path:
    cands = ([projects.resolve_path(project_dir, explicit)] if explicit else []) + [
        projects.studio(project_dir) / name, paths.app_dirs().profiles / name,
        paths.bundled_profiles_dir() / name.replace(".yaml", ".example.yaml")]
    for c in cands:
        if c.is_file():
            return c
    raise EngineError("E_PERSONA_INVALID" if name == PERSONA_FILE else "E_ASSETS_INVALID", details={"missing": name})


@dataclass
class LoadedPersona:
    persona: Persona
    path: Path
    sha256: str


@dataclass
class LoadedAssets:
    assets: AssetsMap
    path: Path
    sha256: str
    files: dict[str, Path]          # key -> resolved asset file (exists or not)
    available: dict[str, bool]


def load_persona(project_dir: Path, explicit: str | None = None) -> LoadedPersona:
    p = find(project_dir, PERSONA_FILE, explicit)
    raw = p.read_bytes()
    persona, errors = validate_persona_text(raw.decode("utf-8-sig"))
    if persona is None or errors:
        raise EngineError("E_PERSONA_INVALID", details={"errors": errors, "path": str(p)})
    return LoadedPersona(persona, p, hashlib.sha256(raw).hexdigest())


def load_assets(project_dir: Path, explicit: str | None = None) -> LoadedAssets:
    p = find(project_dir, ASSETS_FILE, explicit)
    raw = p.read_bytes()
    amap, errors, avail = validate_assets_text(raw.decode("utf-8-sig"), p.parent)
    if amap is None or errors:
        raise EngineError("E_ASSETS_INVALID", details={"errors": errors, "path": str(p)})
    root = (p.parent / amap.root).resolve()
    files = {k: root / a.file for k, a in amap.assets.items()}
    inserts = projects.studio(project_dir).parent / "input" / "inserts"      # project inserts override same-key assets
    for k in amap.assets:
        for ext in (".mp4", ".mov", ".mkv"):
            cand = inserts / f"{k}{ext}"
            if cand.is_file():
                files[k] = cand
                avail[k] = True
                break
    return LoadedAssets(amap, p, hashlib.sha256(raw).hexdigest(), files, {k: files[k].is_file() for k in files})
