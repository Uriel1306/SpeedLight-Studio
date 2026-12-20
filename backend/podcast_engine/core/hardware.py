"""Hardware profiling and explicit CTranslate2 compute-type selection (blueprint §0.2 #2).

No silent fallbacks: we choose from an ordered preference list intersected with what CTranslate2
reports as supported for the device, and the caller passes the result explicitly to the model.
If nothing in the list is supported we raise instead of letting CTranslate2 pick a different type.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

import ctypes
import os
import sys

import psutil

from . import paths
from .errors import EngineError

COMPUTE_PREFERENCES: dict[str, tuple[str, ...]] = {
    # CUDA: int8 weights with fp16 activations is the fastest/leanest; fp16 next.
    "cuda": ("int8_float16", "float16", "int8_float32", "int8"),
    # CPU: int8 (== int8 weights, fp32 activations on x86) first; never request fp16 types on CPU.
    "cpu": ("int8", "int8_float32", "float32"),
}


class ComputeTypeUnavailable(RuntimeError):
    pass


def supported_compute_types(device: str) -> set[str]:
    import ctranslate2

    return set(ctranslate2.get_supported_compute_types(device))


def select_compute_type(device: str, supported: set[str] | None = None) -> str:
    if device not in COMPUTE_PREFERENCES:
        raise ValueError(f"unknown device {device!r}")
    supported = supported_compute_types(device) if supported is None else supported
    for ct in COMPUTE_PREFERENCES[device]:
        if ct in supported:
            return ct
    raise ComputeTypeUnavailable(
        f"none of {COMPUTE_PREFERENCES[device]} supported on {device}; supported={sorted(supported)}")


def _cuda_runtime_available() -> bool:
    if sys.platform != "win32":
        return True
    import _ctypes

    for mode in (None, 0):
        dll = None
        try:
            dll = ctypes.WinDLL("cublas64_12.dll", winmode=mode)
            return True
        except OSError:
            continue
        finally:
            handle = getattr(dll, "_handle", None)
            if handle:
                try:
                    _ctypes.FreeLibrary(handle)
                except OSError:
                    pass
    return False


def cuda_device_count() -> int:
    try:
        import ctranslate2

        n = ctranslate2.get_cuda_device_count()
        return n if n > 0 and _cuda_runtime_available() else 0
    except Exception:  # noqa: BLE001 - CUDA runtime absent or broken → treat as no GPU
        return 0


# --------------------------------------------------------------------------- memory tiers (ARCHITECTURE §7.4)
class MemoryTier(str, Enum):
    LOW = "low"
    STANDARD = "standard"
    HIGH = "high"


TIER_LOW_BELOW_GB = 2.5
TIER_HIGH_FROM_GB = 10.0


@dataclass(frozen=True)
class TierPlan:
    tier: MemoryTier
    ram_free_gb: float
    cpu_threads: int
    asr_chunk_min: int
    pcm_block_sec: int
    shorts_workers: int
    warm_asr_worker: bool
    eta_pessimism: float
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        d = asdict(self)
        d["tier"] = self.tier.value
        d["warnings"] = list(self.warnings)
        return d


def memory_tier(ram_free_gb: float) -> MemoryTier:
    if ram_free_gb < TIER_LOW_BELOW_GB:
        return MemoryTier.LOW
    if ram_free_gb < TIER_HIGH_FROM_GB:
        return MemoryTier.STANDARD
    return MemoryTier.HIGH


def tier_plan(ram_free_gb: float, physical_cores: int) -> TierPlan:
    """Pure function: free RAM + cores -> the knobs. Changes throughput only, never results."""
    tier = memory_tier(ram_free_gb)
    cores = max(1, physical_cores)
    if tier is MemoryTier.LOW:
        return TierPlan(tier, ram_free_gb, max(1, cores - 2), 10, 10, 1, False, 2.0, ("W_LOW_RAM",))
    if tier is MemoryTier.STANDARD:
        return TierPlan(tier, ram_free_gb, max(1, cores - 1), 10, 10, 1, False, 1.0)
    return TierPlan(tier, ram_free_gb, cores, 25, 60, 3, True, 1.0)


def headroom_threads() -> int:
    """Heavy local CPU work (CPU-mode ASR, FFmpeg) leaves two logical CPUs free so Windows and other apps stay responsive."""
    return max(1, (os.cpu_count() or 2) - 2)


def ffmpeg_threads_for(plan: TierPlan) -> int:
    """FFmpeg thread cap: an 8 GB laptop (LOW/STANDARD tier) must not get 16 decoder+encoder+filter pools of its own."""
    if plan.tier is MemoryTier.LOW:
        n = min(2, plan.cpu_threads)
    elif plan.tier is MemoryTier.STANDARD:
        n = min(4, plan.cpu_threads)
    else:
        n = plan.cpu_threads
    return max(1, min(n, headroom_threads()))


FAKE_RAM_ENV = "PODCASTSTUDIO_FAKE_FREE_RAM_GB"      # test hook: pretend this much RAM is free (e.g. a 32 GB machine)


def free_ram_gb() -> float:
    fake = os.environ.get(FAKE_RAM_ENV)
    if fake:
        try:
            return float(fake)
        except ValueError:
            pass
    return psutil.virtual_memory().available / 2**30


def current_plan(ram_free_gb: float | None = None) -> TierPlan:
    physical = psutil.cpu_count(logical=False) or 1
    return tier_plan(free_ram_gb() if ram_free_gb is None else ram_free_gb, physical)


@dataclass(frozen=True)
class HardwareProfile:
    device: str
    compute_type: str
    physical_cores: int
    logical_cores: int
    ram_total_gb: float
    ram_available_gb: float
    cpu_threads: int
    memory_tier: str = "standard"

    def badge(self) -> str:
        return f"{self.device.upper()} {self.compute_type} · {round(self.ram_total_gb)}GB RAM"

    def as_dict(self) -> dict:
        return asdict(self)


def profile(prefer_gpu: bool = True) -> HardwareProfile:
    device = "cuda" if prefer_gpu and cuda_device_count() > 0 else "cpu"
    vm = psutil.virtual_memory()
    physical = psutil.cpu_count(logical=False) or 1
    logical = psutil.cpu_count(logical=True) or physical
    plan = tier_plan(free_ram_gb(), physical)
    return HardwareProfile(
        device=device,
        compute_type=select_compute_type(device),
        physical_cores=physical,
        logical_cores=logical,
        ram_total_gb=round(vm.total / 2**30, 1),
        ram_available_gb=round(vm.available / 2**30, 2),
        cpu_threads=plan.cpu_threads,
        memory_tier=plan.tier.value,
    )


# --------------------------------------------------------------------------- preflight (ARCHITECTURE §7.4)
GiB = 2**30
FAT_LIMIT = 4 * GiB - 1


@dataclass
class PreflightResult:
    plan: TierPlan
    warnings: list[dict] = field(default_factory=list)   # {"code", "args"}
    scratch_dir: Path | None = None


def required_bytes(source_bytes: int, duration_sec: float | None) -> tuple[int, int]:
    """(output bytes on the project volume, cache bytes). Master ~1.2x source; caches ~1 GB per audio hour + 0.5 GB."""
    hours = (duration_sec / 3600) if duration_sec else max(0.25, source_bytes / (8 * GiB))  # unknown: guess from size
    return int(1.2 * source_bytes), int(hours * GiB + 0.5 * GiB)


def preflight(*, project_dir: Path, sources: list[Path], duration_sec: float | None = None,
              needs_llm: bool = False, allow_cloud: bool = True, llm_key_present: bool = True,
              provider: str = "gemini", asr_model: Path | None = None, stable_sec: float = 5.0,
              ram_free_gb: float | None = None, free_bytes_fn: Callable[[Path], int] = paths.free_bytes,
              fs_type_fn: Callable[[Path], str | None] = paths.fs_type,
              scratch_finder: Callable[..., Path | None] = paths.find_scratch_volume,
              sleep=None, check_model: bool = True) -> PreflightResult:
    """Everything that can refuse a job before any work. Raises EngineError; returns warnings + tier plan.
    Runs in the job worker thread (never on the IPC dispatcher)."""
    import time as _time

    # 1. cloud policy first: cheapest, and an NDA project must never get further
    if needs_llm and not allow_cloud:
        raise EngineError("E_LOCAL_ONLY")
    if needs_llm and not llm_key_present:
        raise EngineError("E_API_KEY_MISSING", details={"provider": provider})

    # 2. sources exist and are settled
    for s in sources:
        if not Path(s).exists():
            raise EngineError("E_SOURCE_NOT_FOUND", details={"path": str(s)})
    settled = paths.files_settled([Path(s) for s in sources], stable_sec, sleep or _time.sleep)
    bad = [str(p) for p, ok in settled.items() if not ok]
    if bad:
        raise EngineError("E_INPUT_NOT_SETTLED", details={"files": bad})

    empty = [str(s) for s in sources if Path(s).stat().st_size == 0]
    if empty:
        raise EngineError("E_EMPTY_INPUT", details={"files": empty})

    # 3. model
    if check_model and (asr_model is None or not (Path(asr_model) / "model.bin").is_file()
                        or (Path(asr_model) / ".download_incomplete").exists()):
        raise EngineError("E_MODEL_MISSING", details={"model": paths.MODEL_NAME})

    # 4. file system + disk
    src_bytes = max((Path(s).stat().st_size for s in sources), default=0)
    out_need, cache_need = required_bytes(src_bytes, duration_sec)
    fs = fs_type_fn(project_dir)
    if fs and fs.upper() in ("FAT", "FAT32") and out_need > FAT_LIMIT:
        raise EngineError("E_FS_UNSUPPORTED", details={"fs": fs, "need_gb": round(out_need / GiB, 1)})
    warnings: list[dict] = []
    scratch: Path | None = None
    free = free_bytes_fn(project_dir)
    if free < out_need + cache_need:
        if free >= out_need:
            scratch = scratch_finder(cache_need, project_dir)
        if scratch is None:
            raise EngineError("E_DISK_SPACE", details={"need_gb": round((out_need + cache_need) / GiB, 1),
                                                       "free_gb": round(free / GiB, 1)})
        warnings.append({"code": "W_CACHE_REDIRECTED", "args": {"scratch_dir": str(scratch)}})

    # 5. RAM tier
    plan = current_plan(ram_free_gb)
    for code in plan.warnings:
        warnings.append({"code": code, "args": {"ram_free_gb": round(plan.ram_free_gb, 2)}})
    return PreflightResult(plan, warnings, scratch)
