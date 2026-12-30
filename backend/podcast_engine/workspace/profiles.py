"""Where persona / assets_map live and how a job loads them (ARCHITECTURE §6.7, §6.8).

Lookup order: RunSettings path -> `<project>/.studio/<file>` -> saved profile -> `profiles/defaults/` (this machine's own default) -> neutral bundled example.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from ..core import paths
from ..core.errors import EngineError
from ..models.assets import AssetsMap, validate_assets_text
from ..models.persona import Persona, validate_persona_text
from . import projects

PERSONA_FILE, ASSETS_FILE = "editorial_persona.yaml", "assets_map.yaml"


def locate(name: str, project_dir: Path | None = None) -> tuple[Path, str]:
    """-> (file, source): `saved` (the project's or the user's own), `local_default` or `neutral`. The engine and the Settings screen both read through here."""
    for c in ([projects.studio(project_dir) / name] if project_dir else []) + [paths.profile_dir() / name]:
        if c.is_file():
            return c, "saved"
    return paths.default_profile_file(name), "local_default" if paths.local_default(name) else "neutral"


def find(project_dir: Path, name: str, explicit: str | None = None) -> Path:
    for c in ([projects.resolve_path(project_dir, explicit)] if explicit else []) + [locate(name, project_dir)[0]]:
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


def selected_ids(project_dir: Path | None) -> list[str] | None:
    """The project's active library examples; None = all of them (the default)."""
    if project_dir is None:
        return None
    try:
        return projects.load_meta(project_dir).selected_short_example_ids
    except Exception:  # noqa: BLE001 - no/broken project.json: behave like the default
        return None


def library_few_shot(selected: list[str] | None = None) -> list:
    """The global Shorts library as persona `few_shot` entries (capped like the app-persona sync). Never raises: no library = no entries."""
    from ..models.persona import FewShot, pick_library_entries
    from . import shorts_library as lib

    try:
        items = [i for i in lib.read_items() if selected is None or i["id"] in set(selected)]
        ents = pick_library_entries(lib.few_shot_entries(items))
    except Exception:  # noqa: BLE001 - a broken library folder must never break a run
        return []
    out = []
    for e in ents:
        try:
            out.append(FewShot.model_validate(e))
        except ValueError:
            continue
    return out


def library_stamp(selected: list[str] | None = None) -> str:
    """Changes whenever a library item that reaches the prompt changes (part of decide's cache key in auto mode)."""
    return hashlib.sha256(json.dumps([e.model_dump(mode="json") for e in library_few_shot(selected)], sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def load_persona(project_dir: Path, explicit: str | None = None) -> LoadedPersona:
    p = find(project_dir, PERSONA_FILE, explicit)
    raw = p.read_bytes()
    persona, errors = validate_persona_text(raw.decode("utf-8-sig"))
    if persona is None or errors:
        raise EngineError("E_PERSONA_INVALID", details={"errors": errors, "path": str(p)})
    # Every project inherits the global library, even one with its own persona file: library entries are re-read here
    # (replacing any copy synced into the file), hand-written entries stay.
    persona.few_shot = [*[e for e in persona.few_shot if not e.library_id], *library_few_shot(selected_ids(project_dir))]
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
