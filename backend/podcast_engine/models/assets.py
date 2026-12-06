"""`assets_map.yaml` (ARCHITECTURE §6.8)."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .base import Model

AssetMode = Literal["insert_external", "source_segment"]


class Asset(Model):
    file: str
    aliases: list[str] = []
    kind: Literal["intro", "beat", "transition", "outro", "bumper"] = "beat"
    gain_db: float = 0.0
    mode: AssetMode = "insert_external"       # source_segment: keep the source range + BEAT marker, insert nothing
    duck_under_ms: int = Field(0, ge=0)


class AssetDefaults(Model):
    insert_intro_at_start: bool = True


class AssetsMap(Model):
    schema_version: int = 1
    root: str = "./assets"
    assets: dict[str, Asset] = {}
    defaults: AssetDefaults = AssetDefaults()

    @model_validator(mode="after")
    def _unique_aliases(self) -> "AssetsMap":
        seen: dict[str, str] = {}
        for key, a in self.assets.items():
            for alias in a.aliases:
                if alias in seen and seen[alias] != key:
                    raise ValueError(f"ALIAS_DUPLICATE|assets.{key}.aliases|הכינוי ״{alias}״ מופיע בשני נכסים ({seen[alias]}, {key})")
                seen[alias] = key
        return self

    def aliases(self) -> dict[str, list[str]]:
        return {k: [k, *a.aliases] for k, a in self.assets.items()}


def validate_assets_text(text: str, base_dir: Path | None = None) -> tuple[AssetsMap | None, list[dict], dict[str, bool]]:
    """-> (map, errors, availability{key: file exists inside root}). Files escaping `root` are errors."""
    try:
        data = YAML(typ="safe").load(text)
    except YAMLError as e:
        return None, [{"path": "", "code": "YAML_SYNTAX", "he_message": f"שגיאת תחביר ב-YAML: {str(e).splitlines()[0]}"}], {}
    if not isinstance(data, dict):
        return None, [{"path": "", "code": "YAML_NOT_MAPPING", "he_message": "מפת הנכסים חייבת להיות אובייקט YAML"}], {}
    try:
        amap = AssetsMap.model_validate(data)
    except ValidationError as e:
        errs = []
        for err in e.errors():
            msg = err["msg"].removeprefix("Value error, ")
            if err["type"] == "value_error" and "|" in msg:
                code, path, he = msg.split("|", 2)
                errs.append({"path": path, "code": code, "he_message": he})
            else:
                errs.append({"path": ".".join(str(x) for x in err["loc"]), "code": err["type"].upper(),
                             "he_message": f"ערך לא תקין: {msg}"})
        return None, errs, {}
    errors: list[dict] = []
    availability: dict[str, bool] = {}
    if base_dir is not None:
        root = (Path(base_dir) / amap.root).resolve()
        for key, a in amap.assets.items():
            f = (root / a.file).resolve()
            if root != f and root not in f.parents:
                errors.append({"path": f"assets.{key}.file", "code": "E_PATH_POLICY",
                               "he_message": "קובץ הנכס חייב להיות בתוך תיקיית root"})
                availability[key] = False
            else:
                availability[key] = f.is_file()
    return (None if errors else amap), errors, availability
