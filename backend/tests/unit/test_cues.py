"""Cue extraction on a real generated clip, and the promise that it can never fail an ingest."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.core.procs import Cancelled, find_tool
from podcast_engine.pipeline import cues


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """12 s at 25 fps: test pattern, solid colour, the same test pattern again (cuts at 4.2 s and 8.6 s), under a Hebrew path."""
    d = tmp_path_factory.mktemp("cues") / "תיקייה עם רווח"
    d.mkdir()
    out = d / "וידאו.mp4"
    subprocess.run([str(find_tool("ffmpeg")), "-v", "error", "-y", "-f", "lavfi", "-i", "smptebars=s=640x360:r=25:d=4.2", "-f", "lavfi", "-i", "color=c=white:s=640x360:r=25:d=4.4",
                    "-f", "lavfi", "-i", "smptebars=s=640x360:r=25:d=3.4", "-filter_complex", "[0][1][2]concat=n=3:v=1:a=0,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(out)], check=True)
    return out


def test_scan_finds_the_cuts_tags_the_angles_and_leaves_no_temp_files(clip, tmp_path):
    work = tmp_path / "עבודה"
    cuts, frames = cues.scan_video(clip, work, 10.0)
    assert len(cuts) == 2 and abs(cuts[0]["ts"] - 4.2) <= 0.51 and abs(cuts[1]["ts"] - 8.6) <= 0.51 and all(c["score"] >= 10 for c in cuts)
    assert frames.shape[1:] == (cues.H, cues.W) and 23 <= len(frames) <= 25
    assert list(work.iterdir()) == []
    tags = [t["tag"] for t in cues.tag_angles(cuts, frames, 0.12)]
    assert tags == ["cam_1", "cam_2", "cam_1"]                 # numbered by screen time


def test_refine_finds_the_exact_frame(clip):
    assert cues.refine_cut(clip, 4.5, 25.0) == pytest.approx(4.2, abs=1e-6)
    assert cues.refine_cut(clip, 9.0, 25.0) == pytest.approx(8.6, abs=1e-6)
    assert cues.grab_frame(clip, 2.0).shape == (cues.H, cues.W) and cues.grab_frame(clip, 999.0) is None


def test_hardware_decoding_failure_falls_back_to_the_cpu(clip, tmp_path, monkeypatch):
    real, seen = cues.run, []

    def run(cmd, **kw):
        seen.append("-hwaccel" in cmd)
        if seen[-1]:
            raise EngineError("E_INTERNAL")
        return real(cmd, **kw)
    monkeypatch.setattr(cues, "run", run)
    assert len(cues.scan_video(clip, tmp_path / "w", 10.0)[0]) == 2 and seen == [True, False]


def _ctx(tmp_path):
    studio = tmp_path / ".studio"
    studio.mkdir()
    warned: list = []
    return SimpleNamespace(project_dir=tmp_path, studio=studio, cache_dir=studio / "cache", cancel=None, warn=lambda c, **k: warned.append(c),
                           state=SimpleNamespace(settings=SimpleNamespace(persona_path=None))), warned


def test_a_failed_scan_writes_empty_files_and_a_warning(tmp_path):
    ctx, warned = _ctx(tmp_path)
    assert cues.build(ctx, tmp_path / "missing.mp4", np.zeros(0, np.float32)) is False
    assert warned == ["W_CUES_FAILED"]
    assert [json.loads((ctx.studio / n).read_text(encoding="utf-8")) for n in cues.FILES] == [[], [], cues.EMPTY_PEAKS]


def test_a_failed_scan_is_kept_for_review_and_tried_again_but_a_good_one_is_not(tmp_path, monkeypatch):
    from podcast_engine.pipeline import optimize

    ctx, _ = _ctx(tmp_path)
    ctx.abs = lambda p: tmp_path / p
    ctx.state.stages = {"ingest": SimpleNamespace(artifacts={}, warnings=["W_CUES_FAILED"]), "decide": SimpleNamespace(warnings=[])}
    monkeypatch.setattr(optimize, "load_media_info", lambda c: SimpleNamespace(video=SimpleNamespace(fps_num=25, fps_den=1)))
    monkeypatch.setattr(optimize, "master_video", lambda c, i: "v.mp4")
    runs: list = []

    def scan(*a):
        runs.append(1)
        if len(runs) == 1:
            raise EngineError("E_INTERNAL")
        return [{"ts": 4.0, "score": 20.0}], np.zeros((20, cues.H, cues.W), np.uint8)
    monkeypatch.setattr(cues, "scan_video", scan)
    assert cues.ensure(ctx).scene_cuts == [] and ctx.state.stages["decide"].warnings == ["W_CUES_FAILED"] and ctx.state.stages["ingest"].warnings == []
    assert len(cues.ensure(ctx).scene_cuts) == 1 and len(cues.ensure(ctx).scene_cuts) == 1 and len(runs) == 2


@pytest.mark.parametrize("content", [None, "{broken"])
def test_unreadable_media_info_is_reported_not_silent(tmp_path, content):
    ctx, warned = _ctx(tmp_path)
    ctx.abs = lambda p: tmp_path / p
    if content is not None:
        (tmp_path / "media_info.json").write_text(content, encoding="utf-8")
    ctx.state.stages = {"ingest": SimpleNamespace(artifacts={"media_info": "media_info.json"}, warnings=[]), "decide": SimpleNamespace(warnings=[])}
    assert cues.ensure(ctx).scene_cuts == []
    assert warned == ["W_CUES_FAILED"] and ctx.state.stages["decide"].warnings == ["W_CUES_FAILED"]


def test_cancel_is_not_swallowed(tmp_path, monkeypatch):
    ctx, _ = _ctx(tmp_path)

    def boom(*a, **k):
        raise Cancelled()
    monkeypatch.setattr(cues, "scan_video", boom)
    with pytest.raises(Cancelled):
        cues.build(ctx, tmp_path / "x.mp4", np.zeros(0, np.float32))


def test_loudness_peaks_and_silences():
    env = np.full(3000, 0.05, np.float32)
    env[1000:1200] = 0.5                                                             # a 2 s loud burst
    env[2000:2300] = 1e-5                                                            # a 3 s silence
    p = cues.audio_peaks(env)
    assert len(p["laughter"]) == 1 and 9.7 <= p["laughter"][0]["start"] <= 10.1 and len(p["spikes"]) == 1
    assert len(p["silences"]) == 1 and 2.5 <= p["silences"][0]["end"] - p["silences"][0]["start"] <= 3.2
