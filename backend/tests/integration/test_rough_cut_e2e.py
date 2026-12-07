"""M2 end to end on the real Hebrew clip: transcribe once, then report -> decide -> review -> optimize -> export."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import soundfile as sf

from podcast_engine.core import offsets as off
from podcast_engine.models.timeline import OffsetMap
from podcast_engine.workspace import projects

from .. import helpers as H
from .cli_helpers import cli, events, stage_status


@pytest.fixture(scope="module")
def transcribed(tmp_path_factory, short_clip, tiny_model) -> Path:
    base = tmp_path_factory.mktemp("rc")
    root = base / "סביבה"
    root.mkdir()
    pdir, _ = projects.create_project(root, "רף קאט")
    shutil.copy(short_clip, pdir / "input" / "פרק.mp4")
    env = {"PODCASTSTUDIO_HOME": str(base / "home"), "PODCASTSTUDIO_ASR_MODEL": str(tiny_model), "PODCASTSTUDIO_NO_HOTWORDS": "1", "PODCASTSTUDIO_FAKE_FREE_RAM_GB": "16"}
    r = cli(pdir, "--until", "transcribe", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 0, r.stdout[-500:] + r.stderr[-500:]
    (pdir / "env.json").write_text(json.dumps(env), encoding="utf-8")
    return pdir


@pytest.fixture
def project(transcribed, tmp_path) -> tuple[Path, dict]:
    dst = tmp_path / "עותק"
    shutil.copytree(transcribed, dst)
    return dst, json.loads((dst / "env.json").read_text(encoding="utf-8"))


def n_frames(path: Path) -> int:
    out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries", "stream=nb_read_frames",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return int(out.strip().rstrip(","))


def write_report(pdir: Path, spans=None, extra=None, drift=0.0):
    words = H.load_words(pdir)
    n = len(words)
    spans = spans or [(5, 30), (45, 80), (100, n - 3)]
    (pdir / "input" / "דוח עריכה.txt").write_text(H.make_report(words, spans, extra_after=extra, drift=drift), encoding="utf-8")
    return words, spans


def test_rough_cut_end_to_end(project):
    pdir, env = project
    write_report(pdir)
    src_hash = hashlib.sha256((pdir / "input" / "פרק.mp4").read_bytes()).hexdigest()
    r = cli(pdir, "--until", "rough_cut", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    ev = events(r.stdout)
    st = stage_status(ev)
    assert st["ingest"] == ["skipped_cached"] and st["transcribe"] == ["skipped_cached"]
    assert all(st[s] == ["started", "done"] for s in ("decide", "review", "optimize", "export"))
    done = ev[-1]
    assert done["type"] == "job_done" and {"master", "srt", "txt", "timecodes"} <= {o["kind"] for o in done["outputs"]}

    omap = OffsetMap.model_validate_json((pdir / ".studio" / "offset_map.json").read_text(encoding="utf-8"))
    assert off.check_invariants(omap) == [] and len([s for s in omap.segments if s.kind == "source"]) == 3
    master = pdir / "output" / "Full_Podcast_Clean.mp4"
    assert n_frames(master) == omap.master_frames
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(master)],
                                     capture_output=True, text=True).stdout)
    durs = {s["codec_type"]: float(s["duration"]) for s in info["streams"]}
    assert abs(durs["audio"] - durs["video"]) < 0.05 and abs(durs["video"] - omap.master_frames / 50) < 0.05

    srt = (pdir / "output" / "Full_Podcast_Clean.srt").read_bytes()
    assert srt.startswith(b"\xef\xbb\xbf1\n") and "\u200f".encode() in srt
    assert "K01" in (pdir / "output" / "timecodes_report.txt").read_text(encoding="utf-8")
    dec = json.loads((pdir / ".studio" / "decisions.json").read_text(encoding="utf-8"))
    assert [k["id"] for k in dec["keeps"]] == ["K01", "K02", "K03"] and all(k["confidence"] == "green" for k in dec["keeps"])
    assert hashlib.sha256((pdir / "input" / "פרק.mp4").read_bytes()).hexdigest() == src_hash       # source untouched

    # second run: everything cached; a changed report re-runs only decide..export
    r2 = cli(pdir, "--until", "rough_cut", "--chunk-sec", "30", env_extra=env)
    st2 = stage_status(events(r2.stdout))
    assert all(v == ["skipped_cached"] for v in st2.values()), st2
    write_report(pdir, spans=[(5, 30), (45, 70)])
    r3 = cli(pdir, "--until", "rough_cut", "--chunk-sec", "30", env_extra=env)
    st3 = stage_status(events(r3.stdout))
    assert st3["ingest"] == ["skipped_cached"] and st3["transcribe"] == ["skipped_cached"] and st3["decide"] == ["started", "done"]
    assert n_frames(master) == OffsetMap.model_validate_json((pdir / ".studio" / "offset_map.json").read_text(encoding="utf-8")).master_frames


def test_report_with_a_late_clock_still_aligns(project):
    pdir, env = project
    write_report(pdir, drift=3.0)
    r = cli(pdir, "--until", "decide", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 0, r.stdout[-600:]
    dec = json.loads((pdir / ".studio" / "decisions.json").read_text(encoding="utf-8"))
    assert abs(abs(dec["drift"]["drift_sec"]) - 3.0) < 1.5
    assert [k["w_start"] for k in dec["keeps"]][:2] == [5, 45]


def test_asset_insert_adds_its_length_to_the_master(project, tmp_path):
    pdir, env = project
    assets = pdir / ".studio" / "assets"
    assets.mkdir()
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=2", "-f", "lavfi",
                    "-i", "sine=frequency=880:sample_rate=44100:duration=2", "-c:v", "libx264", "-c:a", "aac", "-shortest",
                    str(assets / "intro.mp4")], check=True)
    (pdir / ".studio" / "assets_map.yaml").write_text(
        'schema_version: 1\nroot: "./assets"\nassets:\n  intro: { file: "intro.mp4", aliases: ["פתיח"], kind: intro, mode: insert_external }\n',
        encoding="utf-8")
    write_report(pdir, extra={0: "פתיח"})
    r = cli(pdir, "--until", "rough_cut", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    omap = OffsetMap.model_validate_json((pdir / ".studio" / "offset_map.json").read_text(encoding="utf-8"))
    kinds = [s.kind for s in omap.segments]
    assert kinds == ["source", "asset", "source", "source"] and omap.segments[1].frames == 100
    master = pdir / "output" / "Full_Podcast_Clean.mp4"
    assert n_frames(master) == omap.master_frames
    x, sr = sf.read(str(pdir / ".studio" / "cache" / "render" / "audio_master.wav"))
    assert len(x) == round(omap.master_frames * 48000 / 50)


def test_missing_report_and_empty_report_are_clean_errors(project):
    pdir, env = project
    r = cli(pdir, "--until", "decide", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 1 and any(e.get("code") == "E_REPORT_MISSING" for e in events(r.stdout))
    (pdir / "input" / "ריק.txt").write_text("   \n", encoding="utf-8")
    r = cli(pdir, "--until", "decide", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 1 and any(e.get("code") in ("E_REPORT_EMPTY", "E_REPORT_MISSING") for e in events(r.stdout))


def test_auto_mode_without_a_key_is_a_clean_error(project):
    pdir, env = project
    r = cli(pdir, "--until", "decide", "--mode", "auto", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 1 and any(e.get("code") == "E_API_KEY_MISSING" for e in events(r.stdout)), r.stdout[-600:]


def test_auto_mode_local_only_cleans_up_without_any_client(project):
    pdir, env = project
    projects.update_meta(pdir, None, False)
    r = cli(pdir, "--until", "decide", "--mode", "auto", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-400:]
    dec = json.loads((pdir / ".studio" / "decisions.json").read_text(encoding="utf-8"))
    assert dec["mode"] == "auto" and dec["keeps"] and dec.get("shorts", []) == []
    assert any(e.get("code") == "W_AUTO_LOCAL_ONLY" for e in events(r.stdout))
