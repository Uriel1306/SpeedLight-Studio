"""Build the engine sidecar with PyInstaller (onedir) into `frontend/src-tauri/binaries/podcast_engine/`.

  python scripts/bundle_sidecar.py [--dry-run] [--max-mb 380]

Models and FFmpeg are NOT bundled (model = first-run download; ffmpeg = separate folder, see fetch_ffmpeg.py).
The installer budget is 450 MB total; this script enforces a smaller share for the sidecar.
"""
from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
OUT_DIR = REPO / "frontend" / "src-tauri" / "binaries"
NAME = "podcast_engine"
ENTRY = ROOT / "scripts" / "engine_entry.py"      # absolute-import launcher (the package __main__ uses relative imports)
HIDDEN = ["podcast_engine.pipeline.asr_worker", "truststore", "ruamel.yaml", "charset_normalizer", "smartcut",
          "google.genai", "google.genai.types", "anthropic", "httpx", "httpcore", "anyio", "h11"]
COLLECT_ALL = ["faster_whisper", "ctranslate2", "onnxruntime", "tokenizers"]      # native libs/assets hooks may miss
COLLECT_SUBMODULES = ["yt_dlp"]                                     # compile into PYZ; avoid copying raw .py sources
COLLECT_DATA = ["yt_dlp"]                                           # non-py vendor .js files only
COLLECT_BINARIES = ["av"]
EXCLUDES = ["tkinter", "matplotlib", "IPython", "pytest", "hypothesis", "opentimelineio", "torch", "tensorflow", "scipy.tests"]
DATA = [(ROOT / "profiles", "profiles"), (ROOT / "schemas", "schemas")]
FORBIDDEN_NAMES = (".env", "secrets", "credentials")           # nothing like these may be shipped
MODEL_SUFFIXES = (".bin", ".safetensors", ".gguf", ".onnx", ".pt")      # models are downloaded on first run, never bundled
MODEL_LIMIT_BYTES = 50 << 20


def pyinstaller_available() -> bool:
    return importlib.util.find_spec("PyInstaller") is not None


def build_command(out_dir: Path = OUT_DIR, work: Path | None = None) -> list[str]:
    work = work or ROOT / "build" / "pyinstaller"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--console", "--name", NAME,
           "--distpath", str(out_dir), "--workpath", str(work), "--specpath", str(work)]
    for h in HIDDEN:
        cmd += ["--hidden-import", h]
    for c in COLLECT_ALL:
        cmd += ["--collect-all", c]
    for c in COLLECT_SUBMODULES:
        cmd += ["--collect-submodules", c]
    for c in COLLECT_DATA:
        cmd += ["--collect-data", c]
    for c in COLLECT_BINARIES:
        cmd += ["--collect-binaries", c]
    for e in EXCLUDES:
        cmd += ["--exclude-module", e]
    for src, dst in DATA:
        cmd += ["--add-data", f"{src}{';' if sys.platform == 'win32' else ':'}{dst}"]
    cmd += ["--paths", str(ROOT), str(ENTRY)]
    return cmd


def dir_size_mb(d: Path) -> float:
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) / (1 << 20)


def audit_bundle(d: Path) -> list[str]:
    """Problems that must block a release: forbidden files, bundled models, missing exe."""
    bad: list[str] = []
    if not (d / f"{NAME}.exe").is_file() and not (d / NAME).is_file():
        bad.append(f"missing {NAME} executable")
    for f in d.rglob("*"):
        if not f.is_file():
            continue
        low = f.name.lower()
        if any(low == n or low.startswith(n + ".") for n in FORBIDDEN_NAMES):
            bad.append(f"forbidden file: {f.relative_to(d)}")
        if low.endswith(MODEL_SUFFIXES) and f.stat().st_size > MODEL_LIMIT_BYTES:
            bad.append(f"model weights bundled: {f.relative_to(d)}")
        if "ffmpeg" in low and low.endswith(".exe"):
            bad.append(f"ffmpeg must live in binaries/ffmpeg, not in the sidecar: {f.relative_to(d)}")
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-mb", type=float, default=380.0)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    a = ap.parse_args(argv)
    cmd = build_command(a.out)
    if a.dry_run:
        print(" ".join(cmd))
        return 0
    if not pyinstaller_available():
        print("bundle_sidecar: PyInstaller is not installed (uv pip install pyinstaller)", file=sys.stderr)
        return 2
    target = a.out / NAME
    shutil.rmtree(target, ignore_errors=True)
    if subprocess.run(cmd, check=False).returncode != 0:
        return 1
    problems = audit_bundle(target)
    size = dir_size_mb(target)
    if size > a.max_mb:
        problems.append(f"sidecar is {size:.0f} MB, over the {a.max_mb:.0f} MB budget")
    for p in problems:
        print(f"bundle_sidecar: {p}", file=sys.stderr)
    print(f"sidecar: {size:.0f} MB in {target}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
