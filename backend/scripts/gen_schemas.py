"""Generate JSON Schemas from the Pydantic contracts into backend/schemas/.

  python scripts/gen_schemas.py          write files
  python scripts/gen_schemas.py --check  exit 1 if any committed schema is stale (CI / pre-commit)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pydantic import TypeAdapter  # noqa: E402

from podcast_engine.models import ipc  # noqa: E402
from podcast_engine.models.assets import AssetsMap  # noqa: E402
from podcast_engine.models.media import MediaInfo  # noqa: E402
from podcast_engine.models.persona import Persona  # noqa: E402
from podcast_engine.models.timeline import Decisions, OffsetMap  # noqa: E402
from podcast_engine.models.state import ProjectMeta, ProjectState, ProjectSummary, Selection  # noqa: E402
from podcast_engine.models.transcript import Transcript  # noqa: E402

OUT = ROOT / "schemas"


def schemas() -> dict[str, dict]:
    out = {
        "ProjectMeta": ProjectMeta.model_json_schema(),
        "Decisions": Decisions.model_json_schema(),
        "OffsetMap": OffsetMap.model_json_schema(),
        "ProjectState": ProjectState.model_json_schema(),
        "ProjectSummary": ProjectSummary.model_json_schema(),
        "Selection": Selection.model_json_schema(),
        "MediaInfo": MediaInfo.model_json_schema(),
        "Transcript": Transcript.model_json_schema(),
        "Persona": Persona.model_json_schema(),
        "AssetsMap": AssetsMap.model_json_schema(),
        "Command": TypeAdapter(ipc.Command).json_schema(),
        "Event": TypeAdapter(ipc.Event).json_schema(),
    }
    return out


def render(schema: dict) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    check = "--check" in sys.argv
    stale: list[str] = []
    OUT.mkdir(exist_ok=True)
    wanted = {f"{name}.schema.json": render(s) for name, s in schemas().items()}
    for fname, text in wanted.items():
        f = OUT / fname
        if check:
            if not f.exists() or f.read_text(encoding="utf-8") != text:
                stale.append(fname)
        else:
            f.write_text(text, encoding="utf-8", newline="\n")
    if check:
        extra = [p.name for p in OUT.glob("*.schema.json") if p.name not in wanted]
        if stale or extra:
            print("stale schemas:", stale, "unexpected files:", extra, file=sys.stderr)
            return 1
        print("schemas up to date")
    else:
        print(f"wrote {len(wanted)} schemas to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
