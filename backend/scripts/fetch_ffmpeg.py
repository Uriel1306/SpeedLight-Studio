"""Fetch FFmpeg for the installer, kept in its OWN folder (`binaries/ffmpeg/`) next to — never inside — the sidecar
bundle, with its licence texts and a BUILD_INFO.json that records whether the build is GPL or LGPL (ARCHITECTURE §7.5).

  python scripts/fetch_ffmpeg.py --url <zip url> --sha256 <hex> [--variant gpl|lgpl] [--dest <dir>]
  python scripts/fetch_ffmpeg.py --from-zip <local.zip> --sha256 <hex> ...

`--variant lgpl` (commercial) REFUSES a build that reports `--enable-gpl` / `--enable-nonfree`.
The URL and hash are explicit arguments on purpose: nothing is trusted that was not pinned by the release engineer.
"""
from __future__ import annotations

import argparse
import os
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
DEFAULT_DEST = REPO / "frontend" / "src-tauri" / "binaries" / "ffmpeg"
WANTED = ("ffmpeg.exe", "ffprobe.exe")
LICENSE_HINTS = ("license", "licence", "copying", "readme")


class FetchError(Exception):
    pass


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def classify_build(version_text: str) -> dict:
    """Parse `ffmpeg -version` output -> {variant, nonfree, version}. GPL if configured with --enable-gpl."""
    conf = re.search(r"configuration:(.*)", version_text)
    flags = conf.group(1) if conf else ""
    ver = re.search(r"ffmpeg version (\S+)", version_text)
    gpl, nonfree = "--enable-gpl" in flags, "--enable-nonfree" in flags
    return {"variant": "gpl" if gpl or nonfree else "lgpl", "gpl": gpl, "nonfree": nonfree, "version": ver.group(1) if ver else None}


def safe_members(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    out = []
    for i in z.infolist():
        n = i.filename.replace("\\", "/")
        if n.startswith("/") or ".." in n.split("/") or re.match(r"^[A-Za-z]:", n):
            raise FetchError(f"unsafe path in archive: {i.filename}")
        out.append(i)
    return out


def extract(zip_path: Path, dest: Path) -> list[str]:
    """Pull ffmpeg.exe / ffprobe.exe (any depth) and licence files into `dest`; nothing else."""
    dest.mkdir(parents=True, exist_ok=True)
    got: list[str] = []
    with zipfile.ZipFile(zip_path) as z:
        for i in safe_members(z):
            base = Path(i.filename).name
            if i.is_dir():
                continue
            low = base.lower()
            is_license = any(h in low for h in LICENSE_HINTS) and Path(low).suffix in {".txt", ".md", ""} and i.file_size < 2_000_000
            if low in WANTED or is_license:
                name = base
                n = 1
                while (dest / name).exists():                 # same-named licences from different folders must not overwrite each other
                    n += 1
                    name = f"{Path(base).stem}.{n}{Path(base).suffix}"
                with z.open(i) as src, open(dest / name, "wb") as out:
                    shutil.copyfileobj(src, out)
                got.append(name)
    missing = [w for w in WANTED if w not in got]
    if missing:
        raise FetchError(f"archive lacks {missing}")
    return got


def download(url: str, out: Path) -> None:
    if not url.startswith("https://"):
        raise FetchError("only https URLs are accepted")
    with urllib.request.urlopen(url, timeout=60) as r, open(out, "wb") as f:      # noqa: S310 - scheme checked above
        shutil.copyfileobj(r, f)


def build_info(dest: Path, variant_wanted: str, archive_sha: str, source: str) -> dict:
    out = subprocess.run([str(dest / "ffmpeg.exe"), "-version"], capture_output=True, text=True, timeout=30, check=False).stdout
    info = classify_build(out)
    if variant_wanted == "lgpl" and info["variant"] != "lgpl":
        raise FetchError("variant lgpl requested but this FFmpeg build is GPL/nonfree (--enable-gpl); refusing")
    if info["nonfree"]:
        raise FetchError("--enable-nonfree builds are not redistributable; refusing")
    return {**info, "archive_sha256": archive_sha, "source": source,
            "notice": "FFmpeg is a separate program (not linked into the app). Source: https://ffmpeg.org/ — see the licence files in this folder."}


def run(args: argparse.Namespace) -> Path:
    dest = Path(args.dest)
    tmp = dest.parent / "_ffmpeg_download.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if args.from_zip:
        zip_path, source = Path(args.from_zip), str(args.from_zip)
    else:
        if not args.url:
            raise FetchError("--url or --from-zip required")
        download(args.url, tmp)
        zip_path, source = tmp, args.url
    try:
        got = sha256_of(zip_path)
        if got.lower() != args.sha256.lower():
            raise FetchError(f"sha256 mismatch: expected {args.sha256}, got {got}")
        staging = dest.parent / "_ffmpeg_staging"                 # a failed refetch must never destroy the last good build
        shutil.rmtree(staging, ignore_errors=True)
        try:
            extract(zip_path, staging)
            info = build_info(staging, args.variant, got, source)
            (staging / "BUILD_INFO.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
            if dest.exists():
                shutil.rmtree(dest)
            os.replace(staging, dest)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url")
    ap.add_argument("--from-zip")
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--variant", choices=("gpl", "lgpl"), default="lgpl")      # decision: ship an LGPL FFmpeg (no --enable-gpl)
    ap.add_argument("--dest", default=str(DEFAULT_DEST))
    try:
        d = run(ap.parse_args(argv))
    except FetchError as e:
        print(f"fetch_ffmpeg: {e}", file=sys.stderr)
        return 1
    print(f"ffmpeg ready in {d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
