from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
SAMPLE = next((BACKEND.parent / "training").glob("*.mp4"), None)
TINY_MODEL = Path("C:/ProgramData/PodcastStudioDev/models/tiny-src")


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(tmp_path / "app_home"))
    monkeypatch.delenv("PODCASTSTUDIO_ASR_MODEL", raising=False)


@pytest.fixture(scope="session")
def tiny_model() -> Path:
    if not (TINY_MODEL / "model.bin").is_file():
        pytest.skip("tiny whisper model not installed at C:/ProgramData/PodcastStudioDev/models/tiny-src")
    return TINY_MODEL


@pytest.fixture(scope="session")
def short_clip(tmp_path_factory) -> Path:
    """100 s of the real Hebrew sample (re-muxed copy, ASCII path)."""
    if SAMPLE is None or shutil.which("ffmpeg") is None:
        pytest.skip("sample clip or ffmpeg missing")
    out = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", "5", "-t", "100", "-i", str(SAMPLE),
                    "-c", "copy", str(out)], check=True)
    return out


@pytest.fixture
def hebrew_project(tmp_path, short_clip):
    """workspace with a Hebrew name + a Hebrew-named project containing the short clip."""
    from podcast_engine.workspace import projects

    root = tmp_path / "סביבת עבודה"
    root.mkdir()
    pdir, meta = projects.create_project(root, "פרק בדיקה")
    shutil.copy(short_clip, pdir / "input" / "פרק.mp4")
    return pdir


@pytest.fixture(autouse=True)
def _no_live_pricing(monkeypatch):
    """Tests never touch the network for model prices; they write `pricing_cache.json` themselves when they need rates."""
    from podcast_engine.intelligence import budget

    def offline() -> str:
        raise OSError("pricing fetch disabled in tests")

    monkeypatch.setattr(budget, "_fetch_pricing_page", offline)
