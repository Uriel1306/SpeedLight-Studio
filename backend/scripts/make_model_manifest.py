"""Build `profiles/asr_model_manifest.json` from a known-good local model directory (sizes + sha256 of every file).

  python scripts/make_model_manifest.py <model_dir> --name ivrit-ai/whisper-large-v3-turbo-ct2 --revision 72ad623a \
         --base-url https://huggingface.co/ivrit-ai/whisper-large-v3-turbo-ct2/resolve/72ad623a/ [--out path]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from podcast_engine.core.model_download import sha256_file  # noqa: E402

SKIP = {".gitattributes", "README.md"}


def build(model_dir: Path, name: str, revision: str, base_url: str) -> dict:
    files = []
    for p in sorted(model_dir.rglob("*")):
        rel = p.relative_to(model_dir).as_posix()
        if p.is_file() and p.name not in SKIP and not rel.startswith(".") and not p.name.endswith((".part", ".lock")):
            files.append({"path": rel, "size": p.stat().st_size, "sha256": sha256_file(p)})
    return {"schema_version": 1, "name": name, "revision": revision, "base_url": base_url, "files": files}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("model_dir", type=Path)
    ap.add_argument("--name", required=True)
    ap.add_argument("--revision", default="")
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--out", type=Path, default=ROOT / "profiles" / "asr_model_manifest.json")
    a = ap.parse_args(argv)
    m = build(a.model_dir, a.name, a.revision, a.base_url)
    a.out.write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(m['files'])} files -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
