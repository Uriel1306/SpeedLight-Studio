"""Consumer-laptop crash vectors: 8 GB RAM, no GPU, bad inputs, full disk, Hebrew names (all structured Hebrew errors, never a traceback)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from podcast_engine.core import encoders as enc
from podcast_engine.core import hardware, procs
from podcast_engine.core.errors import CATALOG, EngineError
from podcast_engine.pipeline import ingest


@pytest.fixture(autouse=True)
def _reset_threads():
    yield
    procs.set_ffmpeg_threads(None)


def test_eight_gb_laptop_gets_small_chunks_and_capped_threads():
    for free, tier in ((4.0, "standard"), (1.8, "low")):                 # 8 GB total: 2-5 GB free is typical
        plan = hardware.tier_plan(free, 4)
        assert plan.tier.value == tier and plan.asr_chunk_min == 10 and plan.pcm_block_sec == 10 and plan.shorts_workers == 1
        assert plan.cpu_threads < 4 and not plan.warm_asr_worker
        assert hardware.ffmpeg_threads_for(plan) <= 4
    assert hardware.ffmpeg_threads_for(hardware.tier_plan(1.8, 4)) <= 2
    assert hardware.ffmpeg_threads_for(hardware.tier_plan(1.8, 1)) == 1


def test_ffmpeg_gets_thread_caps_and_encoder_threads(monkeypatch):
    seen = {}
    monkeypatch.setattr(procs, "run", lambda cmd, **k: seen.setdefault("cmd", list(map(str, cmd))))
    monkeypatch.setattr(procs, "find_tool", lambda n: n)
    procs.set_ffmpeg_threads(2)
    procs.run_ffmpeg(["-i", "a.mp4", "out.mp4"])
    cmd = seen["cmd"]
    assert cmd[cmd.index("-filter_threads") + 1] == "2" and cmd[cmd.index("-filter_complex_threads") + 1] == "2"
    assert enc.h264_args("master", encoder="libx264")[-2:] == ["-threads", "2"]
    procs.set_ffmpeg_threads(None)
    assert "-threads" not in enc.h264_args("master", encoder="libx264")


def test_listed_but_unusable_hardware_encoders_are_skipped(monkeypatch):
    monkeypatch.delenv("PODCASTSTUDIO_H264_ENCODER", raising=False)
    monkeypatch.setattr(enc, "find_tool", lambda n: "ffmpeg")
    tried = []

    def works(_ff, name):
        tried.append(name)
        return name == "h264_mf"                      # an Intel-iGPU laptop: nvenc/qsv are compiled in but cannot open
    monkeypatch.setattr(enc, "_works", works)
    have = {"h264_nvenc", "h264_qsv", "h264_amf", "h264_mf"}
    assert enc.pick(have, verify=True) == "h264_mf"
    assert tried == ["h264_nvenc", "h264_qsv", "h264_amf", "h264_mf"]
    monkeypatch.setattr(enc, "_works", lambda *_: False)
    with pytest.raises(EngineError) as ei:
        enc.pick(have, verify=True)
    assert ei.value.code == "E_ENCODER_MISSING"


def test_new_codes_have_hebrew_text():
    for code in ("E_NO_AUDIO", "E_EMPTY_INPUT", "E_CORRUPT_MEDIA", "E_DISK_SPACE", "E_ENCODER_MISSING"):
        assert any("\u05d0" <= ch <= "\u05ea" for ch in CATALOG[code][0])


def test_video_without_audio_is_a_clear_error():
    ctx = SimpleNamespace(state=SimpleNamespace(inputs=SimpleNamespace(audio=[], audio_stream=0, video=[SimpleNamespace(path="v.mp4")])), abs=lambda p: p)
    with pytest.raises(EngineError) as ei:
        ingest.audio_source(ctx, SimpleNamespace(audio=[]))
    assert ei.value.code == "E_NO_AUDIO"


def test_zero_byte_and_corrupt_inputs_are_structured_errors(tmp_path):
    empty = tmp_path / "שלום עולם ' & (1).mp4"                      # Hebrew + quote + ampersand + parens
    empty.write_bytes(b"")
    with pytest.raises(EngineError) as ei:
        procs.ffprobe_json(empty)
    assert ei.value.code == "E_EMPTY_INPUT"
    junk = tmp_path / "פרק ראשון [חדש] #2.mp4"
    junk.write_bytes(b"this is not media" * 100)
    with pytest.raises(EngineError) as ei:
        procs.ffprobe_json(junk)
    assert ei.value.code == "E_CORRUPT_MEDIA"
    with pytest.raises(EngineError) as ei:                           # preflight refuses before any work
        hardware.preflight(project_dir=tmp_path, sources=[empty], stable_sec=0, check_model=False,
                           free_bytes_fn=lambda p: 10**12, fs_type_fn=lambda p: "NTFS", ram_free_gb=4.0, sleep=lambda s: None)
    assert ei.value.code == "E_EMPTY_INPUT"


def test_preflight_refuses_when_disk_is_too_small_before_any_work(tmp_path):
    src = tmp_path / "a.mp4"
    src.write_bytes(b"x" * 1024)
    with pytest.raises(EngineError) as ei:
        hardware.preflight(project_dir=tmp_path, sources=[src], duration_sec=7200, stable_sec=0, check_model=False,
                           free_bytes_fn=lambda p: 1024, fs_type_fn=lambda p: "NTFS", ram_free_gb=4.0,
                           scratch_finder=lambda *a, **k: None, sleep=lambda s: None)
    assert ei.value.code == "E_DISK_SPACE"


def test_disk_full_during_render_becomes_disk_space_error(monkeypatch):
    def boom(cmd, **k):
        raise EngineError("E_INTERNAL", details={"stderr": "av_interleaved_write_frame(): No space left on device"})
    monkeypatch.setattr(procs, "run", boom)
    monkeypatch.setattr(procs, "find_tool", lambda n: n)
    with pytest.raises(EngineError) as ei:
        procs.run_ffmpeg(["-i", "a", "b"], stage="export")
    assert ei.value.code == "E_DISK_SPACE"


def test_cpu_headroom_cap_leaves_two_logical_cpus(monkeypatch):
    from podcast_engine.pipeline import asr_worker

    monkeypatch.setattr("os.cpu_count", lambda: 8)
    assert hardware.headroom_threads() == 6
    assert hardware.ffmpeg_threads_for(hardware.tier_plan(32.0, 16)) == 6           # HIGH tier: 16 cores capped to 6
    assert asr_worker.cpu_threads_for("cpu", 16) == 6 and asr_worker.cpu_threads_for("cpu", 3) == 3
    assert asr_worker.cpu_threads_for("cuda", 16) == 16                              # GPU mode untouched
    monkeypatch.setattr("os.cpu_count", lambda: 2)
    assert hardware.headroom_threads() == 1 and asr_worker.cpu_threads_for("cpu", 4) == 1
    monkeypatch.setattr("os.cpu_count", lambda: None)
    assert hardware.headroom_threads() == 1
