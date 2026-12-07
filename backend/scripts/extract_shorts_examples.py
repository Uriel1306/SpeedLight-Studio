"""Draft `shorts.few_shot` examples from a folder of existing Shorts (MP4), fully local (ingest + transcribe, no cloud).

  python scripts/extract_shorts_examples.py --input-dir <folder with .mp4 Shorts> --output few_shot_draft.yaml [--good|--bad]

Every Short becomes one `few_shot` entry: title (file name), duration, hook (first sentence) and a transcript excerpt.
`is_good` follows --good (default) / --bad; `why_it_worked` / `why_it_failed` is left EMPTY on purpose: fill it in, then paste the
list into editorial_persona.yaml (top-level `few_shot:` key) (an empty reason is rejected by the persona validator, so a draft can never slip in unreviewed).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv"}
EXCERPT_CHARS = 300


def entry_from_transcript(name: str, tr: dict, good: bool) -> dict:
    """Pure: one few-shot dict from a Short's transcript.json content."""
    sentences = [s["text"].strip() for s in tr.get("sentences", []) if s.get("text", "").strip()]
    if not sentences:
        sentences = [" ".join(w["text"] for w in tr.get("words", [])[:25])]
    excerpt = ""
    for s in sentences:
        if len(excerpt) + len(s) > EXCERPT_CHARS and excerpt:
            break
        excerpt = f"{excerpt} {s}".strip()
    return {"is_good": good, "title": name, "duration_sec": max(5, min(180, round(float(tr.get("audio_sec", 0)) or 5))),
            "hook": sentences[0][:160], "transcript_excerpt": excerpt[:EXCERPT_CHARS],
            "why_it_worked" if good else "why_it_failed": ""}


def render_yaml(entries: list[dict]) -> str:
    from ruamel.yaml import YAML
    import io

    y = YAML()
    y.allow_unicode = True
    y.default_flow_style = False
    y.width = 4096
    buf = io.StringIO()
    buf.write("# טיוטת few_shot: השלימו את ״למה עבד / למה נכשל״ בכל דוגמה והעתיקו לתוך editorial_persona.yaml (המפתח few_shot ברמה העליונה)\n")
    y.dump({"few_shot": entries}, buf)
    return buf.getvalue()


def transcribe_one(video: Path, workdir: Path) -> dict:
    from podcast_engine.core.procs import CancelToken
    from podcast_engine.models.state import RunSettings
    from podcast_engine.pipeline import jobs
    from podcast_engine.workspace import projects

    pdir, _ = projects.create_project(workdir, video.stem[:40] or "short")
    shutil.copy2(video, pdir / "input" / video.name)
    res = jobs.execute_job(pdir, job_id="x" + video.stem[:6], emit=lambda *a, **k: None, cancel=CancelToken(), mode="rough_cut",
                           settings=RunSettings(), until="transcribe", force=False)
    if res != "done":
        raise RuntimeError(f"transcribe {res}")
    return json.loads((pdir / ".studio" / "transcript.json").read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--output", required=True)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--good", dest="good", action="store_true", default=True)
    g.add_argument("--bad", dest="good", action="store_false")
    a = ap.parse_args(argv)
    src = Path(a.input_dir)
    videos = sorted(p for p in src.iterdir() if p.suffix.lower() in VIDEO_SUFFIXES) if src.is_dir() else []
    if not videos:
        print(f"לא נמצאו קבצי וידאו בתיקייה: {src}", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    entries: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="shorts_examples_") as tmp:
        for i, v in enumerate(videos, 1):
            print(f"[{i}/{len(videos)}] {v.name}", flush=True)
            entries.append(entry_from_transcript(v.stem, transcribe_one(v, Path(tmp)), a.good))
    Path(a.output).write_text(render_yaml(entries), encoding="utf-8")
    print(f"נכתבה טיוטה עם {len(entries)} דוגמאות אל {a.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
