"""VFR -> CFR normalisation in ingest: exact grid, content stays on its own time, audio stays in sync."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import av
import numpy as np
import pytest
import soundfile as sf

from podcast_engine.pipeline import ingest
from podcast_engine.workspace import projects

from .cli_helpers import cli, events


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def vfr_clip(tmp_path_factory) -> Path:
    """4 s, 25 fps source, 2 of every 5 frames dropped with original timestamps kept => genuinely VFR.
    Luma encodes the frame's own time (T/4*255) so we can check each output frame shows the right moment."""
    d = tmp_path_factory.mktemp("vfr")
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=4", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
       "-vf", "geq=lum='255*T/4':cb=128:cr=128,select='lt(mod(n,5),3)'", "-vsync", "vfr", "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "vfr.mp4"))
    return d / "vfr.mp4"


@pytest.fixture(scope="module")
def late_audio_clip(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("late")
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=4", "-itsoffset", "0.5", "-f", "lavfi", "-i",
       "sine=frequency=440:sample_rate=48000:duration=3.5", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", str(d / "late.mp4"))
    return d / "late.mp4"


def project_with(tmp_path: Path, clip: Path) -> Path:
    root = tmp_path / "סביבה"
    root.mkdir()
    pdir, _ = projects.create_project(root, "וי אף אר")
    (pdir / "input" / "קליפ.mp4").write_bytes(clip.read_bytes())
    return pdir


def luma_by_frame(path: Path) -> list[float]:
    out = []
    with av.open(str(path)) as c:
        for f in c.decode(video=0):
            y = f.to_ndarray(format="gray")
            out.append(float(y[40:200, 40:280].mean()))
    return out


def source_frames(path: Path) -> list[tuple[float, float]]:
    with av.open(str(path)) as c:
        return [(float(f.pts * f.time_base), float(f.to_ndarray(format="gray")[40:200, 40:280].mean())) for f in c.decode(video=0)]


def test_probe_detects_vfr_and_cfr(vfr_clip, tmp_path):
    assert ingest.probe(vfr_clip).video.is_cfr is False
    cfr = tmp_path / "c.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2", "-c:v", "libx264", str(cfr))
    assert ingest.probe(cfr).video.is_cfr is True


def test_vfr_is_conformed_to_an_exact_grid_and_stays_in_sync(vfr_clip, tmp_path):
    pdir = project_with(tmp_path, vfr_clip)
    r = cli(pdir, "--until", "ingest")
    assert r.returncode == 0, r.stdout[-600:] + r.stderr[-600:]
    codes = [e["code"] for e in events(r.stdout) if e["type"] == "warning"]
    assert "W_VFR_DETECTED" in codes and "W_VFR_CONFORMED" in codes
    cache = pdir / ".studio" / "cache"
    mi = json.loads((cache / "media_info.json").read_text(encoding="utf-8"))
    assert mi["source_was_vfr"] is True and mi["conformed_path"] == ".studio/cache/video_cfr.mp4"
    assert mi["video"]["is_cfr"] is True and mi["path"].endswith("קליפ.mp4")        # the original is untouched, just referenced
    conf = pdir / mi["conformed_path"]
    assert ingest.probe(conf).video.is_cfr is True
    fps = mi["video"]["fps_num"] / mi["video"]["fps_den"]
    luma = luma_by_frame(conf)
    assert abs(len(luma) - 4 * fps) <= 1.5                                           # duration preserved on the new grid
    src = source_frames(vfr_clip)                                                    # [(pts_sec, luma)] of the VFR original
    err = []
    for k, got in enumerate(luma):
        # grid slot k must show the latest source frame whose (rounded) slot is <= k: its own moment, never a neighbour's
        shown = [lm for t, lm in src if round(t * fps) <= k]
        err.append(abs(got - (shown[-1] if shown else src[0][1])))
    assert max(err) < 6, f"frames show the wrong moment (max luma error {max(err):.1f})"
    wav = sf.info(str(cache / "audio_48k.wav"))
    assert abs(wav.duration - len(luma) / fps) < 0.1                                 # audio and video end together
    # artifacts clean: only the documented files, no half-written parts
    assert not list(cache.glob("*.part*"))
    assert (pdir / "input" / "קליפ.mp4").read_bytes() == vfr_clip.read_bytes()


def test_cfr_source_is_not_reencoded(tmp_path, short_clip):
    pdir = project_with(tmp_path, short_clip)
    r = cli(pdir, "--until", "ingest")
    assert r.returncode == 0
    mi = json.loads((pdir / ".studio" / "cache" / "media_info.json").read_text(encoding="utf-8"))
    assert mi["conformed_path"] is None and not (pdir / ".studio" / "cache" / "video_cfr.mp4").exists()


def test_late_starting_audio_is_placed_on_the_video_clock(late_audio_clip, tmp_path):
    pdir = project_with(tmp_path, late_audio_clip)
    assert cli(pdir, "--until", "ingest").returncode == 0
    mi = json.loads((pdir / ".studio" / "cache" / "media_info.json").read_text(encoding="utf-8"))
    assert 0.3 < mi["audio_offset_sec"] < 0.7
    x, sr = sf.read(str(pdir / ".studio" / "cache" / "audio_48k.wav"), dtype="float32")
    x = x.reshape(len(x), -1)[:, 0]
    assert np.abs(x[: int(0.4 * sr)]).max() < 0.02          # silence until the audio really starts
    assert np.abs(x[int(0.6 * sr): int(0.9 * sr)]).max() > 0.08


def test_audio_offset_filter():
    assert ingest._audio_offset_filter(0.0) == []
    assert ingest._audio_offset_filter(0.5) == ["-af", "adelay=500:all=1"]
    assert ingest._audio_offset_filter(-0.25)[1].startswith("atrim=start=0.25")


def test_external_recorder_audio_is_synced_to_the_camera_by_cross_correlation(tmp_path):
    from podcast_engine.models.state import Selection

    d = tmp_path / "gen"
    d.mkdir()
    ff("-f", "lavfi", "-i", "anoisesrc=d=20:c=pink:r=48000:a=0.5:seed=7", "-c:a", "pcm_s16le", str(d / "noise.wav"))
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=14", "-ss", "1.5", "-i", str(d / "noise.wav"), "-t", "14", "-map", "0:v", "-map", "1:a",
       "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-shortest", str(d / "cam.mp4"))
    root = tmp_path / "סביבה"
    root.mkdir()
    pdir, _ = projects.create_project(root, "מקליט חיצוני")
    (pdir / "input" / "מצלמה.mp4").write_bytes((d / "cam.mp4").read_bytes())
    (pdir / "input" / "מקליט.wav").write_bytes((d / "noise.wav").read_bytes())
    projects.select_inputs(pdir, Selection(video=["input/מצלמה.mp4"], audio=["input/מקליט.wav"]))
    assert cli(pdir, "--until", "ingest").returncode == 0
    mi = json.loads((pdir / ".studio" / "cache" / "media_info.json").read_text(encoding="utf-8"))
    assert mi["audio_sync_method"] == "xcorr" and mi["audio_sync_confidence"] > 9
    assert abs(mi["audio_offset_sec"] - (-1.5)) < 0.01
