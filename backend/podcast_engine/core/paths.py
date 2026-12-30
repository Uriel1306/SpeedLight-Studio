"""App directories, model location, Hebrew/Windows path helpers, TLS setup (ARCHITECTURE §7.1).

M0 showed every native loader works from Hebrew paths on this machine, so models live in
`%LOCALAPPDATA%\\PodcastStudio\\models` by default. `native_safe()` / the ProgramData directory are
defensive fallbacks for volumes where something does fail.
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
_log = logging.getLogger(__name__)
MODEL_NAME = "ivrit-ai/whisper-large-v3-turbo-ct2"
MODEL_REVISION = "72ad623a"
_JUNK_NAMES = {"thumbs.db", ".ds_store", "desktop.ini"}
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


# --------------------------------------------------------------------------- app dirs
@dataclass(frozen=True)
class AppDirs:
    root: Path

    @property
    def models(self) -> Path:
        return self.root / "models"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def profiles(self) -> Path:
        return self.root / "profiles"

    @property
    def config(self) -> Path:
        return self.root / "config"

    def ensure(self) -> "AppDirs":
        for d in (self.root, self.models, self.logs, self.profiles, self.config):
            d.mkdir(parents=True, exist_ok=True)
        return self


def app_dirs() -> AppDirs:
    """`PODCASTSTUDIO_HOME` overrides (tests, portable installs)."""
    env = os.environ.get("PODCASTSTUDIO_HOME")
    if env:
        return AppDirs(Path(env))
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return AppDirs(Path(base) / "PodcastStudio")


def bundled_profiles_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "profiles"


def profile_dir(profile_id: str = "default") -> Path:
    """The one place that knows where a podcast's own data lives. Only the "default" profile exists today and it is the folder every install already
    has, so nothing moves; a future profile gets a folder of its own."""
    root = app_dirs().profiles
    if profile_id == "default":
        return root
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile_id):
        raise ValueError("invalid profile id")
    return root / "by_id" / profile_id


def local_default(name: str) -> Path | None:
    """`profiles/defaults/<name>`: this machine's own starting profile (placed by hand, never written by the app). None = there is none."""
    f = profile_dir() / "defaults" / name
    return f if f.is_file() else None


def default_profile_file(name: str) -> Path:
    """What an unsaved profile file starts from: the local default, else the neutral bundled example."""
    return local_default(name) or bundled_profiles_dir() / name.replace(".yaml", ".example.yaml")


def programdata_models_dir() -> Path:
    base = os.environ.get("PODCASTSTUDIO_FALLBACK_MODELS") or str(
        Path(os.environ.get("ProgramData", "C:/ProgramData")) / "PodcastStudio" / "models")
    return Path(base)


# --------------------------------------------------------------------------- Hebrew / short paths
def is_ascii(path: str | Path) -> bool:
    return str(path).isascii()


def short_path(path: str | Path) -> str | None:
    """8.3 path via GetShortPathNameW (Windows, path must exist, 8.3 generation enabled on the volume)."""
    if not IS_WINDOWS:
        return None
    p = str(path)
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetShortPathNameW(p, buf, len(buf))  # type: ignore[attr-defined]
    return buf.value if 0 < n < len(buf) else None


def native_safe(path: str | Path) -> str:
    """A string a fragile C++ loader can open: the path itself if ASCII, else its 8.3 form if it is
    ASCII, else the original (callers then fall back to the ASCII model directory)."""
    p = str(path)
    if p.isascii():
        return p
    sp = short_path(p)
    return sp if sp and sp.isascii() else p


def sanitize_project_name(name: str, max_len: int = 80) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)
    s = re.sub(r"\s+", " ", s).strip().rstrip(". ")
    if not s:
        s = "פרויקט חדש"
    if s.split(".")[0].lower() in _RESERVED:
        s = "_" + s
    return s[:max_len].rstrip(". ")


def is_junk(name: str) -> bool:
    n = name.lower()
    return n in _JUNK_NAMES or n.startswith("._") or n.startswith("~$") or n.endswith((".tmp", ".part", ".crdownload"))


def unique_dir(parent: Path, name: str) -> Path:
    cand = parent / name
    i = 2
    while cand.exists():
        cand = parent / f"{name} ({i})"
        i += 1
    return cand


def set_hidden(path: Path) -> None:
    if IS_WINDOWS:
        ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- volumes
def fs_type(path: str | Path) -> str | None:
    """File-system name of the volume holding `path` ('NTFS', 'FAT32', 'exFAT'...). Windows only."""
    if not IS_WINDOWS:
        return None
    p = Path(path).resolve()
    root = p.anchor or str(p)
    name = ctypes.create_unicode_buffer(64)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(  # type: ignore[attr-defined]
        ctypes.c_wchar_p(root), None, 0, None, None, None, name, len(name))
    return name.value if ok else None


def free_bytes(path: str | Path) -> int:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def find_scratch_volume(min_free: int, exclude: Path | None = None) -> Path | None:
    """A fixed local volume (not the one holding `exclude`) with room for caches, or None."""
    import psutil

    ex = Path(exclude).resolve().anchor if exclude else None
    for part in psutil.disk_partitions(all=False):
        if IS_WINDOWS and "fixed" not in part.opts.lower():
            continue
        mp = part.mountpoint
        if ex and Path(mp).resolve().anchor == ex:
            continue
        try:
            if shutil.disk_usage(mp).free >= min_free:
                return Path(mp) / "PodcastStudioScratch"
        except OSError:
            continue
    return None


# --------------------------------------------------------------------------- settle check
def can_open_shared_read(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            f.read(1)
        return True
    except OSError:
        return False


def files_settled(paths: list[Path], stable_sec: float = 5.0, sleep=time.sleep) -> dict[Path, bool]:
    """A file is settled when (size, mtime) do not change over `stable_sec` AND it opens for shared read
    (a copy in progress or an exclusive writer fails one of the two). One shared wait for all files."""
    before: dict[Path, tuple[int, int] | None] = {}
    for p in paths:
        try:
            st = p.stat()
            before[p] = (st.st_size, st.st_mtime_ns)
        except OSError:
            before[p] = None
    if stable_sec > 0:
        sleep(stable_sec)
    out: dict[Path, bool] = {}
    for p in paths:
        try:
            st = p.stat()
            out[p] = before[p] == (st.st_size, st.st_mtime_ns) and can_open_shared_read(p)
        except OSError:
            out[p] = False
    return out


def looks_settled(path: Path, min_age_sec: float = 5.0) -> bool:
    """Non-waiting variant for directory scans: old enough and shared-readable."""
    try:
        return (time.time() - path.stat().st_mtime) >= min_age_sec and can_open_shared_read(path)
    except OSError:
        return False


# --------------------------------------------------------------------------- model location
def _is_model_dir(p: Path) -> bool:
    return (p / "model.bin").is_file() and (p / "config.json").is_file() and not (p / ".download_incomplete").exists()


def model_candidates(name: str = MODEL_NAME) -> list[Path]:
    leaf = name.replace("/", "--")
    out: list[Path] = []
    env = os.environ.get("PODCASTSTUDIO_ASR_MODEL")
    if env:
        out.append(Path(env))
    out += [app_dirs().models / leaf, programdata_models_dir() / leaf]
    return out


def resolve_asr_model(name: str = MODEL_NAME) -> Path | None:
    """First usable model directory: env override → app models dir → ProgramData → local HF cache."""
    for c in model_candidates(name):
        if _is_model_dir(c):
            return c
    try:  # dev machines: the model downloaded by huggingface_hub
        from huggingface_hub import snapshot_download

        p = Path(snapshot_download(name, local_files_only=True))
        if _is_model_dir(p):
            return p
    except ImportError as e:
        _log.debug("huggingface_hub unavailable for %s: %s", name, e)
    except Exception as e:  # noqa: BLE001 - not cached / hub error: logged, then try the plain filesystem
        _log.warning("huggingface_hub cache lookup failed for %s: %s: %s", name, type(e).__name__, e)
    return _hf_cache_snapshot(name)


def _hf_cache_roots() -> list[Path]:
    roots: list[Path] = []
    if os.environ.get("HUGGINGFACE_HUB_CACHE"):
        roots.append(Path(os.environ["HUGGINGFACE_HUB_CACHE"]))
    if os.environ.get("HF_HOME"):
        roots.append(Path(os.environ["HF_HOME"]) / "hub")
    roots.append(Path.home() / ".cache" / "huggingface" / "hub")
    return roots


def _hf_cache_snapshot(name: str) -> Path | None:
    """Direct HF-cache scan (no huggingface_hub import): refs/main snapshot first, then newest-first."""
    repo = "models--" + name.replace("/", "--")
    for root in _hf_cache_roots():
        try:
            base = root / repo
            snaps = base / "snapshots"
            if not snaps.is_dir():
                continue
            cands: list[Path] = []
            ref = base / "refs" / "main"
            if ref.is_file():
                cands.append(snaps / ref.read_text(encoding="utf-8").strip())
            cands += sorted((d for d in snaps.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime, reverse=True)
            for c in cands:
                if _is_model_dir(c):
                    return c
        except OSError as e:
            _log.warning("HF cache scan failed under %s: %s", root, e)
    return None


# --------------------------------------------------------------------------- TLS
_tls_done = False


def inject_truststore() -> bool:
    """Use the OS certificate store for every Python TLS call (M0 F2: the network intercepts TLS)."""
    global _tls_done
    if _tls_done:
        return True
    try:
        import truststore

        truststore.inject_into_ssl()
        _tls_done = True
    except Exception:  # noqa: BLE001
        return False
    return True
