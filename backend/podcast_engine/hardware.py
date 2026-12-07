"""GPU capability prober (cached, never blocks a request): which GPU is there, which H.264 encoder REALLY works, and the ASR device.

Never trusts a name alone: every candidate encoder must pass a 1-frame FFmpeg null encode. Zero heavy dependencies
(`nvidia-smi`, PowerShell `Get-CimInstance`, `ffmpeg`). The probe runs once; `cached()` is what `/health` and the heartbeat read."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from typing import Callable, Literal

import psutil
from pydantic import BaseModel

from .core import encoders
from .core.procs import find_tool

HW_ORDER = encoders.HW_ORDER                      # h264_nvenc -> h264_qsv -> h264_amf, then the software fallback
_VIRTUAL = re.compile(r"basic (display|render)|virtual|remote|hyper-v|parsec|citrix|vnc|mirror|indirect|displaylink|meta ", re.I)
_CAPPED_RAM = 4_000_000_000                         # WMI AdapterRAM is a 32-bit field: >= ~4 GB means "unknown / capped"
Vendor = Literal["nvidia", "intel", "amd", "cpu"]


class HardwareProfile(BaseModel):
    gpu_detected: bool = False
    gpu_name: str = ""
    vendor: Vendor = "cpu"
    driver: str = ""
    memory_label: str = ""
    video_encoder: str = encoders.FALLBACK        # the encoder every export really uses
    hw_accel: bool = False                         # video_encoder is a GPU encoder
    asr_device: Literal["cuda", "cpu"] = "cpu"
    asr_label: str = "CPU int8"
    cpu_threads: int = 0
    qsv_look_ahead: bool = False
    fallback_encoder: str = encoders.FALLBACK
    quality_tier: Literal["high"] = "high"


Runner = Callable[[list[str], float], "tuple[int, str]"]


def _run(cmd: list[str], timeout: float = 20.0) -> tuple[int, str]:
    flags = 0x0800_0000 if sys.platform == "win32" else 0
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False,
                           stdin=subprocess.DEVNULL, creationflags=flags)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _vendor(name: str, maker: str = "") -> Vendor:
    s = f"{name} {maker}".lower()
    if "nvidia" in s:
        return "nvidia"
    if "amd" in s or "radeon" in s or "advanced micro" in s:
        return "amd"
    if "intel" in s:
        return "intel"
    return "cpu"


def _gb(n: float) -> str:
    return f"{n:.0f} GB" if n >= 10 or n == int(n) else f"{n:.1f} GB"


def detect_gpu(run: Runner, ram_gb: float) -> dict:
    """-> {name, vendor, driver, memory_label} ('cpu' vendor = nothing usable). NVIDIA first via nvidia-smi, then WMI."""
    rc, out = run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"], 10)
    if rc == 0 and out.strip():
        parts = [p.strip() for p in out.strip().splitlines()[0].split(",")]
        try:
            mem = f"{_gb(float(parts[1]) / 1024)} VRAM"
        except (IndexError, ValueError):
            mem = ""
        return {"name": parts[0], "vendor": "nvidia", "driver": parts[2] if len(parts) > 2 else "", "memory_label": mem}
    if sys.platform != "win32" and run is _run:
        return {"name": "", "vendor": "cpu", "driver": "", "memory_label": ""}
    rc, out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                   "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterCompatibility,DriverVersion,AdapterRAM | ConvertTo-Json -Compress"], 25)
    try:
        rows = json.loads(out) if rc == 0 and out.strip() else []
    except ValueError:
        rows = []
    rows = [rows] if isinstance(rows, dict) else rows
    cards = [r for r in rows if isinstance(r, dict) and r.get("Name") and not _VIRTUAL.search(str(r["Name"]))]
    if not cards:
        return {"name": "", "vendor": "cpu", "driver": "", "memory_label": ""}
    rank = {"nvidia": 0, "amd": 1, "intel": 2, "cpu": 3}
    best = min(cards, key=lambda r: rank[_vendor(str(r["Name"]), str(r.get("AdapterCompatibility", "")))])
    vendor = _vendor(str(best["Name"]), str(best.get("AdapterCompatibility", "")))
    ram = best.get("AdapterRAM")
    if isinstance(ram, (int, float)) and 0 < ram < _CAPPED_RAM and vendor != "intel":
        label = f"{_gb(ram / 2**30)} VRAM"
    elif vendor == "intel":
        label = f"משותף עם זיכרון המערכת ({_gb(ram_gb)})"           # integrated: no dedicated memory
    else:
        label = f"4 GB+ (WMI מדווח ערך חסום, מערכת: {_gb(ram_gb)})"     # the 32-bit AdapterRAM cap: never print a wrong number
    return {"name": str(best["Name"]).strip(), "vendor": vendor, "driver": str(best.get("DriverVersion", "") or ""), "memory_label": label}


def encode_works(ffmpeg: str, enc: str, extra: list[str] | None = None, run: Runner = _run) -> bool:
    """1-frame null encode (256x256 black): the only proof that an encoder is usable on THIS machine."""
    rc, _ = run([ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.04", "-frames:v", "1",
                 "-pix_fmt", "yuv420p", "-c:v", enc, *(extra or []), "-f", "null", "-"], 30)
    return rc == 0


def build_profile(run: Runner = _run, *, ffmpeg: str | None = None, installed: set[str] | None = None, ram_gb: float | None = None,
                  cuda_devices: int | None = None, cpu_threads: int | None = None) -> HardwareProfile:
    ram = ram_gb if ram_gb is not None else psutil.virtual_memory().total / 2**30
    gpu = detect_gpu(run, ram)
    try:
        ff = ffmpeg or find_tool("ffmpeg")
        have = installed if installed is not None else set(encoders._installed(ff))
    except Exception:  # noqa: BLE001 — no ffmpeg: the profile still reports the GPU, the export will explain the rest
        ff, have = "", set()
    chosen, look_ahead = "", False
    for enc in (*HW_ORDER, encoders.FALLBACK):
        if enc in have and ff and encode_works(ff, enc, run=run):
            chosen = enc
            break
    if chosen == "h264_qsv":
        look_ahead = encode_works(ff, chosen, ["-look_ahead", "1"], run)
    if not chosen:                                   # LGPL build (no GPL software encoder): the shipped software encoders, via the existing picker
        try:
            chosen = encoders.pick(have or None, verify=bool(ff))
        except Exception:  # noqa: BLE001
            chosen = encoders.FALLBACK
    if cuda_devices is None:
        from .core import hardware as core_hw

        cuda_devices = core_hw.cuda_device_count() if gpu["vendor"] == "nvidia" else 0
    from .core import hardware as core_hw

    cuda = gpu["vendor"] == "nvidia" and cuda_devices > 0
    threads = cpu_threads if cpu_threads is not None else core_hw.current_plan().cpu_threads
    return HardwareProfile(
        gpu_detected=gpu["vendor"] != "cpu", gpu_name=gpu["name"], vendor=gpu["vendor"], driver=gpu["driver"], memory_label=gpu["memory_label"],
        video_encoder=chosen, hw_accel=chosen in HW_ORDER, asr_device="cuda" if cuda else "cpu",
        asr_label="CUDA" if cuda else f"CPU {core_hw.select_compute_type('cpu')}", cpu_threads=threads, qsv_look_ahead=look_ahead)


_lock = threading.Lock()
_cached: HardwareProfile | None = None


def cached() -> HardwareProfile | None:
    return _cached


def probe(force: bool = False) -> HardwareProfile:
    """Blocking, once per process (the first export or `warm()` pays; everything else reads the cache)."""
    global _cached
    with _lock:
        if _cached is None or force:
            from .core.log import log

            _cached = build_profile()
            log("hardware", "profile ready", gpu=_cached.gpu_name or "-", vendor=_cached.vendor, encoder=_cached.video_encoder, asr=_cached.asr_device)
        return _cached


def warm() -> None:
    """Start the probe in the background at engine start (never raises)."""
    def go() -> None:
        try:
            probe()
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=go, name="hw-probe", daemon=True).start()
