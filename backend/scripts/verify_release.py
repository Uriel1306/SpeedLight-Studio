"""Release verification: run on the build machine (static checks) and on a clean Windows VM (`--smoke`).

  python scripts/verify_release.py [--installer <setup.exe>] [--smoke] [--hebrew-user-dir <dir>]

Exit code 0 only if every check passes. Each check is a small pure function so it can be unit-tested.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
FRONT = REPO / "frontend"
TAURI = FRONT / "src-tauri"
BIN = TAURI / "binaries"
MAX_INSTALLER_MB = 450
SECRET_PATTERNS = [re.compile(p) for p in (r"AIza[0-9A-Za-z_\-]{35}", r"sk-ant-[A-Za-z0-9_\-]{20,}", r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----")]
TEXT_SUFFIXES = {".js", ".json", ".html", ".css", ".txt", ".yaml", ".yml", ".toml", ".md", ".py", ".rs", ".log", ".map"}

Check = tuple[str, bool, str]


def check_versions(tauri_conf: Path, package_json: Path, cargo_toml: Path) -> Check:
    v = {"tauri.conf.json": json.loads(tauri_conf.read_text(encoding="utf-8"))["version"],
         "package.json": json.loads(package_json.read_text(encoding="utf-8"))["version"],
         "Cargo.toml": tomllib.loads(cargo_toml.read_text(encoding="utf-8"))["package"]["version"]}
    return "versions match", len(set(v.values())) == 1, str(v)


GPL_LIB_RE = re.compile(r"(avcodec|avformat|avutil|avfilter|swresample|swscale|postproc|x264|x265)", re.I)


def gpl_libs(sidecar: Path) -> list[str]:
    """FFmpeg-family DLLs bundled through the PyAV wheel (smartcut). Not the separate ffmpeg.exe, but still LGPL/GPL material."""
    return sorted(str(f.relative_to(sidecar)) for f in sidecar.rglob("*.dll") if GPL_LIB_RE.search(f.name))


def check_installer_config(tauri_conf: Path) -> Check:
    c = json.loads(tauri_conf.read_text(encoding="utf-8"))
    b = c.get("bundle", {})
    res = json.dumps(b.get("resources", {}))
    problems = []
    if "nsis" not in b.get("targets", []):
        problems.append("no nsis target")
    for need in ("binaries/podcast_engine", "binaries/ffmpeg"):
        if need not in res:
            problems.append(f"resource {need} missing")
    nsis = b.get("windows", {}).get("nsis", {})
    if "Hebrew" not in nsis.get("languages", []):
        problems.append("installer lacks Hebrew")
    csp = c.get("app", {}).get("security", {}).get("csp", "")
    if "unsafe-eval" in csp or not csp:
        problems.append("CSP missing or allows unsafe-eval")
    if c.get("app", {}).get("withGlobalTauri") is not False:
        problems.append("withGlobalTauri must be false")
    return "installer config", not problems, "; ".join(problems) or "ok"


def check_installer_size(installer: Path, max_mb: float = MAX_INSTALLER_MB) -> Check:
    if not installer.is_file():
        return "installer size", False, f"installer not found: {installer}"
    mb = installer.stat().st_size / (1 << 20)
    return "installer size", mb <= max_mb, f"{mb:.0f} MB (limit {max_mb:.0f})"


def check_ffmpeg_separation(bin_dir: Path) -> Check:
    ff, sidecar = bin_dir / "ffmpeg", bin_dir / "podcast_engine"
    problems = []
    info = ff / "BUILD_INFO.json"
    if not info.is_file():
        problems.append("ffmpeg/BUILD_INFO.json missing")
    else:
        d = json.loads(info.read_text(encoding="utf-8"))
        if d.get("nonfree"):
            problems.append("ffmpeg is nonfree")
    if not any("licen" in f.name.lower() or "copying" in f.name.lower() for f in ff.glob("*")):
        problems.append("no ffmpeg licence text")
    if sidecar.is_dir() and any(f.name.lower().startswith(("ffmpeg", "ffprobe")) for f in sidecar.rglob("*.exe")):
        problems.append("ffmpeg executable inside the sidecar bundle")
    libs = gpl_libs(sidecar) if sidecar.is_dir() else []
    note = f" | NOTE: {len(libs)} FFmpeg/x264 libs ship inside the sidecar via PyAV (GPL; ship their licence text)" if libs else ""
    try:
        variant = json.loads(info.read_text(encoding="utf-8")).get("variant")
    except (OSError, ValueError):
        variant = None
    if libs and variant == "lgpl":
        problems.append("release is labelled LGPL but GPL FFmpeg/x264 libs ship inside the sidecar (PyAV)")
    return "ffmpeg kept separate", not problems, ("; ".join(problems) or "ok") + note


BINARY_SUFFIXES = {".pyz", ".exe", ".pyd", ".dll", ".pyc"}
BYTE_PATTERNS = [re.compile(p.pattern.encode()) for p in SECRET_PATTERNS]


def scan_for_secrets(root: Path, limit_bytes: int = 64 << 20) -> list[str]:
    hits: list[str] = []
    for f in root.rglob("*"):
        if f.is_file() and f.suffix.lower() in BINARY_SUFFIXES and f.stat().st_size <= limit_bytes:
            try:
                data = f.read_bytes()
            except OSError:
                continue
            if any(p.search(data) for p in BYTE_PATTERNS):
                hits.append(str(f))
            continue
        if f.is_file() and f.suffix.lower() in TEXT_SUFFIXES and f.stat().st_size <= limit_bytes:
            try:
                t = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if any(p.search(t) for p in SECRET_PATTERNS):
                hits.append(str(f))
        if f.is_file() and f.name.lower() in {".env", "credentials.json"}:
            hits.append(str(f))
    return hits


def check_no_secrets(*roots: Path) -> Check:
    hits = [h for r in roots if r.is_dir() for h in scan_for_secrets(r)]
    return "no secrets shipped", not hits, ", ".join(hits[:5]) or "ok"


def check_model_manifest(manifest: Path) -> Check:
    sys.path.insert(0, str(ROOT))
    from podcast_engine.core.errors import EngineError
    from podcast_engine.core.model_download import load_manifest

    if not manifest.is_file():
        return "model manifest", False, "profiles/asr_model_manifest.json missing (run make_model_manifest.py)"
    try:
        m = load_manifest(manifest)
    except (EngineError, KeyError, ValueError) as e:
        return "model manifest", False, f"invalid: {e}"
    return "model manifest", True, f"{len(m.files)} files, {m.total_bytes / (1 << 20):.0f} MB"


def smoke_sidecar(exe: Path, cwd: Path, timeout: float = 20.0) -> Check:
    """Start the frozen engine, require `hello` within the timeout, then shut it down cleanly."""
    import threading

    p = subprocess.Popen([str(exe), "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=cwd, text=True, encoding="utf-8")
    got: list[str] = []
    t = threading.Thread(target=lambda: got.append(p.stdout.readline()), daemon=True)  # type: ignore[union-attr]
    t.start()
    t.join(timeout)
    ok = False
    try:
        ok = bool(got) and json.loads(got[0]).get("type") == "hello"
        if ok:
            p.stdin.write(json.dumps({"v": 1, "type": "shutdown", "id": "s"}) + "\n")  # type: ignore[union-attr]
            p.stdin.flush()  # type: ignore[union-attr]
            p.wait(10)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        ok = False
    finally:
        if p.poll() is None:
            p.kill()
    return "sidecar hello", ok, "hello received" if ok else "no hello"


def run_checks(a: argparse.Namespace) -> list[Check]:
    out = [check_versions(TAURI / "tauri.conf.json", FRONT / "package.json", TAURI / "Cargo.toml"),
           check_installer_config(TAURI / "tauri.conf.json"),
           check_model_manifest(ROOT / "profiles" / "asr_model_manifest.json")]
    if BIN.is_dir():
        out.append(check_ffmpeg_separation(BIN))
        sys.path.insert(0, str(Path(__file__).parent))
        from bundle_sidecar import audit_bundle

        side = BIN / "podcast_engine"
        probs = audit_bundle(side) if side.is_dir() else ["sidecar not built"]
        out.append(("sidecar bundle audit", not probs, "; ".join(probs) or "ok"))
    out.append(check_no_secrets(FRONT / "dist", BIN))
    if a.installer:
        out.append(check_installer_size(Path(a.installer)))
    if a.smoke:
        exe = BIN / "podcast_engine" / "podcast_engine.exe"
        out.append(smoke_sidecar(exe, Path(a.hebrew_user_dir) if a.hebrew_user_dir else Path.cwd()))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--installer")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--hebrew-user-dir", help="run the smoke test with this working dir (e.g. C:\\Users\\<hebrew name>\\...)")
    results = run_checks(ap.parse_args(argv))
    for name, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
