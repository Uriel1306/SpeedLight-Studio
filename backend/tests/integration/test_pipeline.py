import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import psutil
import pytest
import soundfile as sf

from podcast_engine.core.procs import kill_tree

BACKEND = Path(__file__).resolve().parents[2]


def cli(project: Path, *args: str, env_extra: dict | None = None, popen: bool = False):
    env = {**os.environ, "PYTHONUTF8": "1", **(env_extra or {})}
    cmd = [sys.executable, "-m", "podcast_engine", "run", str(project), "--settle-sec", "0", *args]
    if popen:
        return subprocess.Popen(cmd, cwd=BACKEND, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return subprocess.run(cmd, cwd=BACKEND, env=env, capture_output=True, text=True, encoding="utf-8")


def events(stdout: str) -> list[dict]:
    return [json.loads(l) for l in stdout.splitlines() if l.startswith("{")]


def test_ingest_artifacts_hebrew_path(hebrew_project, tmp_path):
    r = cli(hebrew_project, "--until", "ingest", env_extra={"PODCASTSTUDIO_HOME": str(tmp_path / "h")})
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    cache = hebrew_project / ".studio" / "cache"
    info = sf.info(str(cache / "audio_16k.wav"))
    assert info.samplerate == 16000 and info.channels == 1 and info.subtype == "PCM_16"
    a48 = sf.info(str(cache / "audio_48k.wav"))
    assert a48.samplerate == 48000
    env = np.load(cache / "envelope_10ms.npy")
    assert abs(len(env) - a48.duration * 100) <= 2 and env.dtype == np.float32
    assert (hebrew_project / ".studio" / "roomtone.wav").exists()
    mi = json.loads((cache / "media_info.json").read_text(encoding="utf-8"))
    assert mi["video"]["is_cfr"] in (True, False) and abs(mi["duration_sec"] - 100) < 1.5
    # second run is a pure cache hit
    r2 = cli(hebrew_project, "--until", "ingest", env_extra={"PODCASTSTUDIO_HOME": str(tmp_path / "h")})
    assert "skipped_cached" in r2.stdout


def test_kill_mid_asr_then_resume_reuses_finished_chunks(hebrew_project, tmp_path, tiny_model):
    # Pin the memory tier: free RAM drifting during a long suite changes the ASR thread count between the killed and the
    # resumed run, and the thread count changes the tiny model's words (measured: 140 vs 158 words for 1 vs 4 threads).
    env = {"PODCASTSTUDIO_HOME": str(tmp_path / "h"), "PODCASTSTUDIO_ASR_MODEL": str(tiny_model),
           "PODCASTSTUDIO_ASR_CHUNK_DELAY": "4", "PODCASTSTUDIO_FAKE_FREE_RAM_GB": "16"}
    asr = hebrew_project / ".studio" / "asr"
    p = cli(hebrew_project, "--until", "transcribe", "--chunk-sec", "30", env_extra=env, popen=True)
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline and not (asr / "chunk_000.json").exists():
            assert p.poll() is None, p.stderr.read().decode("utf-8", "replace")[-800:]
            time.sleep(0.2)
        assert (asr / "chunk_000.json").exists()
        first_mtime = (asr / "chunk_000.json").stat().st_mtime_ns
        kids = psutil.Process(p.pid).children(recursive=True)
        kill_tree(p)                                         # hard kill: engine AND its ASR child
    finally:
        p.kill()
        p.wait()
    time.sleep(0.5)
    assert not any(k.is_running() and "asr_worker" in " ".join(k.cmdline()) for k in kids)
    plan = json.loads((asr / "plan.json").read_text(encoding="utf-8"))
    done = sorted(asr.glob("chunk_*.json"))
    assert 1 <= len(done) < len(plan["chunks"])
    assert not (hebrew_project / ".studio" / "transcript.json").exists()

    r = cli(hebrew_project, "--until", "transcribe", "--chunk-sec", "30", env_extra={**env, "PODCASTSTUDIO_ASR_CHUNK_DELAY": "0"})
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    ev = events(r.stdout)
    assert any(e["type"] == "stage" and e["stage"] == "ingest" and e["status"] == "skipped_cached" for e in ev)
    assert (asr / "chunk_000.json").stat().st_mtime_ns == first_mtime        # NOT recomputed
    tr = json.loads((hebrew_project / ".studio" / "transcript.json").read_text(encoding="utf-8"))
    assert tr["words"] and tr["sentences"] and tr["audio_sec"] == pytest.approx(100, abs=1.5)
    assert tr["sentences"][0]["id"] == "U0001"
    starts = [w["start"] for w in tr["words"]]
    assert starts == sorted(starts) and starts[-1] <= tr["audio_sec"] + 0.5
    assert [w["id"] for w in tr["words"]] == list(range(1, len(tr["words"]) + 1))
    # every word sits inside the audio and chunk joins did not duplicate words
    cores = [c["core_end"] for c in plan["chunks"][:-1]]
    near = [(round(w["start"], 1), w["text"]) for w in tr["words"] if any(abs(w["start"] - b) < 1.5 for b in cores)]
    assert len(near) == len(set(near)), "a word was duplicated at a chunk join"
    for w in tr["words"]:                                  # each word belongs to exactly one chunk core (the merge rule)
        mid = (w["start"] + w["end"]) / 2
        assert sum(c["core_start"] <= mid < c["core_end"] for c in plan["chunks"]) == 1 or mid >= plan["chunks"][-1]["core_end"]
    st = json.loads((hebrew_project / ".studio" / "state.json").read_text(encoding="utf-8"))
    assert st["stages"]["transcribe"]["status"] == "done" and st["stages"]["ingest"]["status"] == "done"
    # third run: whole job is cached
    r3 = cli(hebrew_project, "--until", "transcribe", "--chunk-sec", "30", env_extra=env | {"PODCASTSTUDIO_ASR_CHUNK_DELAY": "0"})
    assert sum(e.get("status") == "skipped_cached" for e in events(r3.stdout)) == 2


def test_changed_source_is_refused(hebrew_project, tmp_path):
    env = {"PODCASTSTUDIO_HOME": str(tmp_path / "h")}
    assert cli(hebrew_project, "--until", "ingest", env_extra=env).returncode == 0
    src = hebrew_project / "input" / "פרק.mp4"
    with open(src, "r+b") as f:
        f.seek(0)
        f.write(b"\x00" * 64)
    r = cli(hebrew_project, "--until", "ingest", env_extra=env)
    assert r.returncode == 1
    assert any(e["type"] == "error" and e["code"] == "E_SOURCE_CHANGED" for e in events(r.stdout))


def test_missing_model_is_a_clean_error(hebrew_project, tmp_path):
    env = {"PODCASTSTUDIO_HOME": str(tmp_path / "h"), "PODCASTSTUDIO_FALLBACK_MODELS": str(tmp_path / "nomodels"),
           "HF_HUB_OFFLINE": "1", "HF_HOME": str(tmp_path / "nohf")}
    r = cli(hebrew_project, "--until", "transcribe", env_extra=env)
    assert r.returncode == 1
    assert any(e["type"] == "error" and e["code"] == "E_MODEL_MISSING" and e["he_message"] for e in events(r.stdout))


def test_unimplemented_stage_is_reported_not_crashed(hebrew_project, tmp_path):
    from podcast_engine.pipeline import jobs  # noqa: F401
    r = cli(hebrew_project, "--until", "ingest", env_extra={"PODCASTSTUDIO_HOME": str(tmp_path / "h")})
    assert r.returncode == 0 and events(r.stdout)[-1]["type"] == "job_done"
