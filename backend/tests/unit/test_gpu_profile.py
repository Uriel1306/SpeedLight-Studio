"""GPU capability prober, quality-first presets and the automatic software fallback."""
from __future__ import annotations

import json

import pytest

from podcast_engine import hardware as hw
from podcast_engine.core import encoders as enc
from podcast_engine.core import procs
from podcast_engine.core.errors import EngineError

ALL = {"libx264", "h264_nvenc", "h264_qsv", "h264_amf"}


def runner(*, nvsmi="", wmi=None, ok=()):
    """A fake process runner: `ok` = the encoders the 'machine' can really encode with."""
    def run(cmd, timeout=20.0):
        if cmd[0] == "nvidia-smi":
            return (0, nvsmi) if nvsmi else (1, "")
        if cmd[0] == "powershell":
            return (0, json.dumps(wmi)) if wmi is not None else (1, "")
        if "-c:v" in cmd:
            e = cmd[cmd.index("-c:v") + 1]
            if "-look_ahead" in cmd and e == "h264_qsv" and "qsv_no_la" in ok:
                return 1, ""
            return (0, "") if e in ok else (1, "")
        return 1, ""
    return run


def prof(run, **kw):
    return hw.build_profile(run, ffmpeg="ffmpeg", installed=kw.pop("installed", ALL), ram_gb=32.0, cuda_devices=kw.pop("cuda", 0), cpu_threads=8, **kw)


@pytest.fixture(autouse=True)
def on_windows(monkeypatch):
    monkeypatch.setattr(hw.sys, "platform", "win32")


def test_nvidia_uses_nvidia_smi_nvenc_and_cuda_only_when_ctranslate2_sees_it():
    r = runner(nvsmi="NVIDIA GeForce RTX 4070, 12282, 551.23\n", ok={"h264_nvenc", "libx264"})
    p = prof(r, cuda=1)
    assert (p.vendor, p.gpu_name, p.video_encoder, p.hw_accel, p.asr_device, p.asr_label) == ("nvidia", "NVIDIA GeForce RTX 4070", "h264_nvenc", True, "cuda", "CUDA")
    assert p.memory_label == "12 GB VRAM" and p.gpu_detected and p.quality_tier == "high" and p.fallback_encoder == "libx264"
    assert prof(r, cuda=0).asr_device == "cpu"                                    # an NVIDIA name alone never means CUDA


def test_intel_arc_uses_qsv_with_look_ahead_only_when_the_probe_accepts_it_and_reports_shared_memory():
    wmi = [{"Name": "Microsoft Basic Display Adapter", "AdapterCompatibility": "Microsoft", "AdapterRAM": 0},
           {"Name": "Intel(R) Arc(TM) 140T GPU", "AdapterCompatibility": "Intel Corporation", "DriverVersion": "32.0.1", "AdapterRAM": 2147479552}]
    p = prof(runner(wmi=wmi, ok={"h264_qsv", "libx264"}))
    assert (p.vendor, p.gpu_name, p.video_encoder, p.qsv_look_ahead) == ("intel", "Intel(R) Arc(TM) 140T GPU", "h264_qsv", True)
    assert "32 GB" in p.memory_label and p.asr_device == "cpu" and p.asr_label.startswith("CPU")
    assert prof(runner(wmi=wmi, ok={"h264_qsv", "qsv_no_la", "libx264"})).qsv_look_ahead is False


def test_amd_and_the_wmi_4gb_cap_never_prints_a_wrong_vram_number():
    wmi = {"Name": "AMD Radeon RX 7800 XT", "AdapterCompatibility": "Advanced Micro Devices", "AdapterRAM": 4293918720}
    p = prof(runner(wmi=wmi, ok={"h264_amf", "libx264"}))
    assert (p.vendor, p.video_encoder, p.hw_accel) == ("amd", "h264_amf", True) and "4 GB" not in p.memory_label.replace("4 GB+", "")


def test_a_listed_but_unusable_hardware_encoder_is_skipped_and_cpu_only_is_honest():
    wmi = [{"Name": "Intel(R) UHD Graphics", "AdapterCompatibility": "Intel", "AdapterRAM": 1}]
    p = prof(runner(wmi=wmi, ok={"libx264"}))                                     # h264_qsv is listed by ffmpeg but fails the 1-frame test
    assert p.video_encoder == "libx264" and p.hw_accel is False and p.gpu_detected is True
    none = prof(runner(wmi=[], ok={"libx264"}))
    assert (none.gpu_detected, none.vendor, none.video_encoder, none.gpu_name) == (False, "cpu", "libx264", "")
    virtual = prof(runner(wmi=[{"Name": "Parsec Virtual Display Adapter"}], ok={"libx264"}))
    assert virtual.gpu_detected is False


def test_quality_first_presets():
    assert enc.quality_args("h264_nvenc") == ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "19", "-preset", "p5", "-profile:v", "high", "-pix_fmt", "yuv420p"]
    assert enc.quality_args("h264_qsv", look_ahead=True)[:6] == ["-c:v", "h264_qsv", "-global_quality", "19", "-preset", "medium"] and "-look_ahead" in enc.quality_args("h264_qsv", look_ahead=True)
    assert "-look_ahead" not in enc.quality_args("h264_qsv")
    assert enc.quality_args("h264_amf") == ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", "19", "-qp_p", "19", "-quality", "quality", "-profile:v", "high", "-pix_fmt", "yuv420p"]
    assert enc.quality_args("libx264")[2:6] == ["-preset", "medium", "-crf", "18"]
    assert enc.lanczos_scale(1080, 1921) == "scale=1080:1920:flags=lanczos" and enc.lanczos_scale(-2, 480) == "scale=-2:480:flags=lanczos"


def test_a_failing_hardware_encode_is_retried_once_on_the_software_encoder(monkeypatch, capsys):
    monkeypatch.setattr(enc, "software_encoder", lambda: "libx264")
    monkeypatch.setattr(procs, "find_tool", lambda n: "ffmpeg")
    monkeypatch.setattr(procs, "_ffmpeg_threads", 0)
    hwargs = enc.h264_args("master", encoder="h264_nvenc")
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        if "h264_nvenc" in cmd:
            raise EngineError("E_INTERNAL", details={"stderr": "10-bit not supported"})
        return "ok"
    monkeypatch.setattr(procs, "run", fake_run)
    assert procs.run_ffmpeg(["-i", "in.mp4", *hwargs, "out.mp4"]) == "ok"
    assert len(seen) == 2 and "libx264" in seen[1] and "-crf" in seen[1] and "h264_nvenc" not in seen[1]
    assert seen[1][-2:] == ["-pix_fmt", "yuv420p"][:0] or seen[1][-1] == "out.mp4"
    assert "[ffmpeg] WARN hardware encode failed" in capsys.readouterr().err
    seen.clear()

    def always(cmd, **kw):
        raise EngineError("E_INTERNAL", details={"stderr": "disk"})
    monkeypatch.setattr(procs, "run", always)
    with pytest.raises(EngineError):                                               # a software encode that fails is a real failure: no endless retry
        procs.run_ffmpeg(["-i", "in.mp4", *enc.h264_args("master", encoder="libx264"), "out.mp4"])


def test_health_reports_the_cached_profile(monkeypatch):
    import threading

    for t in threading.enumerate():                          # an earlier test's engine start leaves a `hw-probe` thread that would overwrite `_cached` mid-test
        if t.name == "hw-probe":
            t.join(60)
    p = hw.HardwareProfile(gpu_detected=True, gpu_name="X", vendor="intel", video_encoder="h264_qsv", hw_accel=True)
    monkeypatch.setattr(hw, "_cached", p)
    assert hw.cached() is p and hw.probe() is p
