from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def cli(project: Path, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONUTF8": "1", **(env_extra or {})}
    return subprocess.run([sys.executable, "-m", "podcast_engine", "run", str(project), "--settle-sec", "0", *args], cwd=BACKEND,
                          env=env, capture_output=True, text=True, encoding="utf-8")


def events(stdout: str) -> list[dict]:
    return [json.loads(l) for l in stdout.splitlines() if l.startswith("{")]


def stage_status(evs: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for e in evs:
        if e["type"] == "stage":
            out.setdefault(e["stage"], []).append(e["status"])
    return out
