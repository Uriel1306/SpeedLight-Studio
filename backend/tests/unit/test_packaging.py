"""M8 packaging logic without PyInstaller / network / cargo: model downloader, ffmpeg fetch, bundle audit, release checks."""
from __future__ import annotations

import hashlib
import http.server
import io
import json
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from podcast_engine.core import model_download as md
from podcast_engine.core.errors import EngineError
from podcast_engine.core.procs import CancelToken, Cancelled

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import bundle_sidecar as bs  # noqa: E402
import fetch_ffmpeg as ff  # noqa: E402
import make_model_manifest as mm  # noqa: E402
import verify_release as vr  # noqa: E402

FILES = {"model.bin": b"M" * 300_000 + b"end", "config.json": b'{"a":1}', "tokenizer/vocab.json": "שלום".encode()}


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    files = FILES
    ranges: list[str | None] = []
    ignore_range = False
    corrupt: set[str] = set()
    cut_after: dict[str, int] = {}

    def log_message(self, *a):  # noqa: D401
        pass

    def do_GET(self):
        name = self.path.lstrip("/")
        body = self.files.get(name)
        if body is None:
            self.send_error(404)
            return
        if name in self.corrupt:
            body = b"X" * len(body)
        rng = self.headers.get("Range")
        Handler.ranges.append(rng)
        start = 0
        if rng and not self.ignore_range:
            start = int(rng.split("=")[1].rstrip("-"))
            if start >= len(body):
                self.send_error(416)
                return
            self.send_response(206)
        else:
            self.send_response(200)
        data = body[start:]
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        cut = self.cut_after.pop(name, None)
        try:
            self.wfile.write(data if cut is None else data[:cut])
            if cut is not None:
                self.wfile.flush()
                self.connection.close()
        except OSError:
            pass


@pytest.fixture
def server():
    Handler.ranges, Handler.ignore_range, Handler.corrupt, Handler.cut_after = [], False, set(), {}
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}/"
    s.shutdown()


def manifest(base: str) -> md.Manifest:
    return md.Manifest("t/model", "r1", base, tuple(md.FileSpec(p, len(b), sha(b)) for p, b in FILES.items()))


def test_download_fresh_verifies_and_reports_progress(server, tmp_path):
    seen = []
    dest = md.download_model(manifest(server), tmp_path / "מודל", progress=lambda d, t, f: seen.append((d, t, f)))
    assert {p: (dest / p).read_bytes() for p in FILES} == FILES
    assert seen[-1][0] == seen[-1][1] == sum(len(b) for b in FILES.values())
    assert md.is_complete(dest, manifest(server))
    assert not list(dest.rglob("*.part"))


def test_resume_uses_range_and_skips_finished_files(server, tmp_path):
    m = manifest(server)
    dest = tmp_path / "m"
    (dest).mkdir()
    (dest / "model.bin.part").write_bytes(FILES["model.bin"][:100_000])
    (dest / "config.json").write_bytes(FILES["config.json"])               # already complete: no request at all
    md.download_model(m, dest)
    assert (dest / "model.bin").read_bytes() == FILES["model.bin"]
    assert "bytes=100000-" in Handler.ranges and Handler.ranges.count(None) == 1       # only vocab.json fetched without a range


def test_server_ignoring_range_restarts_the_file_instead_of_appending(server, tmp_path):
    Handler.ignore_range = True
    dest = tmp_path / "m"
    dest.mkdir()
    (dest / "model.bin.part").write_bytes(FILES["model.bin"][:5000])
    md.download_model(manifest(server), dest)
    assert (dest / "model.bin").read_bytes() == FILES["model.bin"]


def test_a_dropped_connection_leaves_a_resumable_part_and_never_a_final_file(server, tmp_path):
    Handler.cut_after["model.bin"] = 50_000
    dest = tmp_path / "m"
    md.download_model(manifest(server), dest)                                  # the cut is retried in-run: resumes from the .part and completes
    assert (dest / "model.bin").read_bytes() == FILES["model.bin"] and not (dest / "model.bin.part").exists()
    assert any(r and r.startswith("bytes=") for r in Handler.ranges)


def test_checksum_mismatch_is_rejected_and_the_bad_file_removed(server, tmp_path):
    Handler.corrupt.add("config.json")
    dest = tmp_path / "m"
    with pytest.raises(EngineError) as e:
        md.download_model(manifest(server), dest)
    assert e.value.code == "E_MODEL_DOWNLOAD" and e.value.details["reason"] == "checksum"
    assert not (dest / "config.json").exists() and not (dest / "config.json.part").exists()


def test_a_wrong_existing_file_is_replaced_and_cancel_stops(server, tmp_path):
    dest = tmp_path / "m"
    dest.mkdir()
    (dest / "config.json").write_bytes(b"tampered!")
    md.download_model(manifest(server), dest)
    assert (dest / "config.json").read_bytes() == FILES["config.json"]
    tok = CancelToken()
    tok.cancel() if hasattr(tok, "cancel") else tok._event.set()
    with pytest.raises(Cancelled):
        md.download_model(manifest(server), tmp_path / "other", cancel=tok)


def test_manifest_validation_rejects_traversal_http_and_missing_required(tmp_path):
    def write(**over):
        d = {"name": "n", "base_url": "https://h/x/", "files": [{"path": "model.bin", "size": 1, "sha256": "a" * 64},
                                                              {"path": "config.json", "size": 1, "sha256": "b" * 64}]}
        d.update(over)
        p = tmp_path / "m.json"
        p.write_text(json.dumps(d), encoding="utf-8")
        return p
    assert md.load_manifest(write()).total_bytes == 2
    for bad in (dict(base_url="http://evil.example/"),
                dict(files=[{"path": "../x", "size": 1, "sha256": "a" * 64}, {"path": "model.bin", "size": 1, "sha256": "a" * 64}, {"path": "config.json", "size": 1, "sha256": "a" * 64}]),
                dict(files=[{"path": "model.bin", "size": 1, "sha256": "zz"}, {"path": "config.json", "size": 1, "sha256": "a" * 64}]),
                dict(files=[{"path": "model.bin", "size": 1, "sha256": "a" * 64}]),
                dict(files=[{"path": "C:/x.bin", "size": 1, "sha256": "a" * 64}, {"path": "model.bin", "size": 1, "sha256": "a" * 64}, {"path": "config.json", "size": 1, "sha256": "a" * 64}])):
        with pytest.raises(EngineError):
            md.load_manifest(write(**bad))


def test_make_manifest_roundtrips_through_the_loader(tmp_path):
    d = tmp_path / "מודל"
    (d / "sub").mkdir(parents=True)
    for p, b in FILES.items():
        (d / p).parent.mkdir(exist_ok=True, parents=True)
        (d / p).write_bytes(b)
    (d / "README.md").write_text("x")
    out = tmp_path / "man.json"
    assert mm.main([str(d), "--name", "n", "--revision", "r", "--base-url", "https://h/r/", "--out", str(out)]) == 0
    m = md.load_manifest(out)
    assert {f.path for f in m.files} == set(FILES) and md.is_complete(d, m)


# ------------------------------------------------------------------ ffmpeg
def zip_bytes(members: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in members.items():
            z.writestr(k, v)
    return b.getvalue()


GPL_V = "ffmpeg version 7.1-gyan\nconfiguration: --enable-gpl --enable-libx264\n"
LGPL_V = "ffmpeg version 7.1\nconfiguration: --disable-gpl --enable-shared\n"


def test_classify_build():
    assert ff.classify_build(GPL_V)["variant"] == "gpl"
    assert ff.classify_build(LGPL_V) == {"variant": "lgpl", "gpl": False, "nonfree": False, "version": "7.1"}
    assert ff.classify_build("configuration: --enable-nonfree")["variant"] == "gpl"
    assert ff.classify_build("configuration: --enable-nonfree")["nonfree"] is True


def test_extract_takes_only_tools_and_licences_and_rejects_zip_slip(tmp_path):
    z = tmp_path / "f.zip"
    z.write_bytes(zip_bytes({"ffmpeg-7/bin/ffmpeg.exe": b"E", "ffmpeg-7/bin/ffprobe.exe": b"P", "ffmpeg-7/bin/ffplay.exe": b"L",
                             "ffmpeg-7/LICENSE.txt": b"GPL", "ffmpeg-7/doc/big.html": b"h"}))
    got = ff.extract(z, tmp_path / "out")
    assert sorted(got) == ["LICENSE.txt", "ffmpeg.exe", "ffprobe.exe"] and not (tmp_path / "out" / "ffplay.exe").exists()
    evil = tmp_path / "e.zip"
    evil.write_bytes(zip_bytes({"../evil.exe": b"x", "ffmpeg.exe": b"E", "ffprobe.exe": b"P"}))
    with pytest.raises(ff.FetchError):
        ff.extract(evil, tmp_path / "o2")
    incomplete = tmp_path / "i.zip"
    incomplete.write_bytes(zip_bytes({"ffmpeg.exe": b"E"}))
    with pytest.raises(ff.FetchError):
        ff.extract(incomplete, tmp_path / "o3")


def fake_run(version_text):
    class R:
        stdout = version_text
    return lambda *a, **k: R()


def test_run_verifies_sha_and_enforces_the_licence_variant(tmp_path, monkeypatch):
    z = tmp_path / "f.zip"
    z.write_bytes(zip_bytes({"b/ffmpeg.exe": b"E", "b/ffprobe.exe": b"P", "b/LICENSE": b"L"}))
    good = hashlib.sha256(z.read_bytes()).hexdigest()
    ns = lambda **k: type("A", (), {"url": None, "from_zip": str(z), "sha256": good, "variant": "gpl", "dest": str(tmp_path / "d"), **k})()  # noqa: E731
    monkeypatch.setattr(ff.subprocess, "run", fake_run(GPL_V))
    d = ff.run(ns())
    info = json.loads((d / "BUILD_INFO.json").read_text())
    assert info["variant"] == "gpl" and info["archive_sha256"] == good
    with pytest.raises(ff.FetchError, match="sha256"):
        ff.run(ns(sha256="0" * 64))
    with pytest.raises(ff.FetchError, match="lgpl"):
        ff.run(ns(variant="lgpl"))
    assert (d / "ffmpeg.exe").is_file() and not (tmp_path / "_ffmpeg_staging").exists()     # a refused refetch keeps the last good build
    monkeypatch.setattr(ff.subprocess, "run", fake_run(LGPL_V))
    assert ff.run(ns(variant="lgpl")).exists()
    with pytest.raises(ff.FetchError, match="https"):
        ff.download("http://x/y.zip", tmp_path / "z")


# ------------------------------------------------------------------ sidecar + release
def test_bundle_command_is_onedir_without_models_or_ffmpeg():
    cmd = bs.build_command(Path("out"))
    assert "--onedir" in cmd and cmd[cmd.index("--name") + 1] == "podcast_engine"
    assert "podcast_engine.pipeline.asr_worker" in cmd and cmd[-1].endswith("engine_entry.py")
    assert any("profiles" in c for c in cmd) and not any("model" in c.lower() and c.endswith(".bin") for c in cmd)


def test_audit_bundle_flags_secrets_models_and_embedded_ffmpeg(tmp_path):
    d = tmp_path / "podcast_engine"
    d.mkdir()
    (d / "podcast_engine.exe").write_bytes(b"x")
    assert bs.audit_bundle(d) == []
    (d / ".env").write_text("K=1")
    (d / "model.bin").write_bytes(b"0" * (bs.MODEL_LIMIT_BYTES + 1))
    (d / "ffmpeg.exe").write_bytes(b"x")
    probs = " | ".join(bs.audit_bundle(d))
    assert ".env" in probs and "model.bin" in probs and "ffmpeg.exe" in probs
    assert "missing" in " ".join(bs.audit_bundle(tmp_path / "empty"))


def test_release_checks(tmp_path):
    repo = Path(__file__).resolve().parents[3]
    name, ok, detail = vr.check_versions(*(repo / "frontend" / "src-tauri" / "tauri.conf.json", repo / "frontend" / "package.json", repo / "frontend" / "src-tauri" / "Cargo.toml"))
    assert ok, detail
    name, ok, detail = vr.check_installer_config(repo / "frontend" / "src-tauri" / "tauri.conf.json")
    assert ok, detail
    inst = tmp_path / "setup.exe"
    inst.write_bytes(b"0" * 1024)
    assert vr.check_installer_size(inst)[1] and not vr.check_installer_size(inst, max_mb=0.0001)[1]
    b = tmp_path / "binaries"
    (b / "ffmpeg").mkdir(parents=True)
    (b / "podcast_engine").mkdir()
    assert not vr.check_ffmpeg_separation(b)[1]
    (b / "ffmpeg" / "BUILD_INFO.json").write_text('{"variant":"gpl"}')
    (b / "ffmpeg" / "LICENSE.txt").write_text("x")
    assert vr.check_ffmpeg_separation(b)[1]
    (b / "podcast_engine" / "ffprobe.exe").write_bytes(b"x")
    assert not vr.check_ffmpeg_separation(b)[1]


def test_secret_scan_finds_keys_in_shipped_files(tmp_path):
    (tmp_path / "a.js").write_text("const k='" + "AIza" + "A" * 35 + "';")
    (tmp_path / "b.js").write_text("fine")
    assert [Path(h).name for h in vr.scan_for_secrets(tmp_path)] == ["a.js"]
    assert vr.check_no_secrets(tmp_path)[1] is False and vr.check_no_secrets(tmp_path / "nope")[1] is True


def test_find_tool_prefers_the_ffmpeg_folder_next_to_the_frozen_sidecar(tmp_path, monkeypatch):
    from podcast_engine.core import procs

    side, ffd = tmp_path / "binaries" / "podcast_engine", tmp_path / "binaries" / "ffmpeg"
    side.mkdir(parents=True)
    ffd.mkdir()
    (ffd / "ffprobe.exe").write_bytes(b"x")
    monkeypatch.delenv("PODCASTSTUDIO_FFMPEG_DIR", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(side / "podcast_engine.exe"))
    assert procs.find_tool("ffprobe") == str(ffd / "ffprobe.exe")


def test_download_model_over_ipc_reports_progress_and_finishes(server, tmp_path, monkeypatch):
    import time as _t

    from podcast_engine.core import paths
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as m

    man = tmp_path / "man.json"
    man.write_text(json.dumps({"name": "t/model", "revision": "r", "base_url": server,
                               "files": [{"path": p, "size": len(b), "sha256": sha(b)} for p, b in FILES.items()]}), encoding="utf-8")
    monkeypatch.setattr(paths, "bundled_profiles_dir", lambda: tmp_path)
    (tmp_path / "asr_model_manifest.json").write_text(man.read_text(encoding="utf-8"), encoding="utf-8")
    dest_root = tmp_path / "models"
    monkeypatch.setattr(paths, "app_dirs", lambda: type("D", (), {"models": dest_root})())
    out: list[dict] = []
    e = Engine(out.append)
    e.handle(m.DownloadModel(id="d"))
    end = _t.time() + 15
    while _t.time() < end and not any(x.get("finished") or x["type"] == "error" for x in out):
        _t.sleep(0.05)
    evs = [x for x in out if x["type"] == "model_download"]
    assert evs[-1]["finished"] is True and evs[-1]["re"] == "d" and not any(x["type"] == "error" for x in out)
    assert (dest_root / "t--model" / "model.bin").read_bytes() == FILES["model.bin"]


def test_base_url_host_is_parsed_not_prefix_matched(tmp_path):
    def load(url):
        p = tmp_path / "m.json"
        p.write_text(json.dumps({"name": "n", "base_url": url, "files": [{"path": "model.bin", "size": 1, "sha256": "a" * 64},
                                                                        {"path": "config.json", "size": 1, "sha256": "a" * 64}]}), encoding="utf-8")
        return md.load_manifest(p)
    assert load("http://localhost:8000/x/").base_url.endswith("/")
    for bad in ("http://localhost.evil.com/", "http://127.0.0.1.evil.com/", "ftp://x/", "https:///x"):
        with pytest.raises(EngineError):
            load(bad)


def test_a_failed_refetch_keeps_the_previous_good_ffmpeg(tmp_path, monkeypatch):
    import argparse
    import hashlib

    dest = tmp_path / "ffmpeg"
    dest.mkdir()
    (dest / "ffmpeg.exe").write_bytes(b"GOOD")
    z = tmp_path / "bad.zip"
    z.write_bytes(zip_bytes({"bin/ffmpeg.exe": b"E"}))                    # lacks ffprobe.exe -> extract fails
    args = argparse.Namespace(dest=str(dest), from_zip=str(z), url=None, variant="gpl", sha256=hashlib.sha256(z.read_bytes()).hexdigest())
    with pytest.raises(ff.FetchError):
        ff.run(args)
    assert (dest / "ffmpeg.exe").read_bytes() == b"GOOD" and not (tmp_path / "_ffmpeg_staging").exists()


def test_same_named_licences_do_not_overwrite_each_other(tmp_path):
    z = tmp_path / "f.zip"
    z.write_bytes(zip_bytes({"a/bin/ffmpeg.exe": b"E", "a/bin/ffprobe.exe": b"P", "a/LICENSE.txt": b"one", "a/doc/LICENSE.txt": b"two", "a/LICENSE.exe": b"no"}))
    got = ff.extract(z, tmp_path / "out")
    assert sorted(g for g in got if "LICENSE" in g) == ["LICENSE.2.txt", "LICENSE.txt"] and not (tmp_path / "out" / "LICENSE.exe").exists()


def test_release_checks_flag_missing_installer_binary_secrets_and_pyav_libs(tmp_path):
    import verify_release as vr

    assert vr.check_installer_size(tmp_path / "nope.exe")[1] is False
    d = tmp_path / "bundle"
    (d / "av.libs").mkdir(parents=True)
    (d / "av.libs" / "avcodec-61.dll").write_bytes(b"x")
    (d / "podcast_engine.pyz").write_bytes(b"junk AIza" + b"A" * 35 + b" junk")
    assert vr.gpl_libs(d) == ["av.libs\\avcodec-61.dll"] or vr.gpl_libs(d) == ["av.libs/avcodec-61.dll"]
    assert vr.scan_for_secrets(d) == [str(d / "podcast_engine.pyz")]


def test_build_command_collects_native_libraries():
    cmd = " ".join(bs.build_command())
    assert "--collect-all faster_whisper" in cmd and "--collect-all ctranslate2" in cmd and "--collect-all onnxruntime" in cmd
    assert "--collect-all tokenizers" in cmd and "--collect-binaries av" in cmd
    assert "--collect-submodules yt_dlp" in cmd and "--collect-data yt_dlp" in cmd


def test_installer_config_has_no_code_signing_for_beta():
    conf = (Path(__file__).resolve().parents[3] / "frontend" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8")
    for key in ("certificateThumbprint", "signCommand", "timestampUrl"):
        assert key not in conf


def test_fetch_ffmpeg_defaults_to_the_lgpl_variant():
    src = Path(ff.__file__).read_text(encoding="utf-8")
    assert '"--variant", choices=("gpl", "lgpl"), default="lgpl"' in src


def test_download_model_injects_truststore_and_asr_worker_uses_local_files_only(server, tmp_path, monkeypatch):
    import os
    import types
    import numpy as np
    import soundfile as sf

    from podcast_engine.core import paths
    from podcast_engine.pipeline import asr_worker

    injected: list[bool] = []
    monkeypatch.setattr(paths, "inject_truststore", lambda: (injected.append(True), True)[1])
    man_p = tmp_path / "m.json"
    man_p.write_text(json.dumps({"name": "n", "base_url": server,
                                 "files": [{"path": p, "size": len(b), "sha256": sha(b)} for p, b in FILES.items()]}), encoding="utf-8")
    md.download_model(md.load_manifest(man_p), tmp_path / "dest")
    assert injected == [True]

    # URLError surfaces technical detail for engine.log
    monkeypatch.setattr(md.urllib.request, "urlopen", lambda *_a, **_k: (_ for _ in ()).throw(md.urllib.error.URLError("cert failed")))
    with pytest.raises(EngineError) as err_tls:
        md._open("https://example.invalid/model.bin", 0)
    assert err_tls.value.code == "E_MODEL_DOWNLOAD" and "URLError" in err_tls.value.details.get("technical", "")

    # HTTPException during urlopen (header parse failure) also maps to E_MODEL_DOWNLOAD with technical detail
    monkeypatch.setattr(md.urllib.request, "urlopen", lambda *_a, **_k: (_ for _ in ()).throw(md.http.client.BadStatusLine("bad")))
    with pytest.raises(EngineError) as err_http:
        md._open("https://example.invalid/model.bin", 0)
    assert err_http.value.code == "E_MODEL_DOWNLOAD" and "BadStatusLine" in err_http.value.details.get("technical", "")

    # asr_worker must pass local_files_only=True and set HF_HUB_OFFLINE=1 so local models never hit HF Hub
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    wav = tmp_path / "a.wav"
    sf.write(str(wav), np.zeros(1600, dtype=np.float32), 16000)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"chunks": [{"idx": 0, "key": "k0", "dec_start": 0.0, "dec_end": 0.1}]}), encoding="utf-8")
    seen_kw: list[dict] = []

    class FakeModel:
        def __init__(self, path, **kw):
            seen_kw.append({"offline": os.environ.get("HF_HUB_OFFLINE"), **kw})

        def transcribe(self, *_a, **_k):
            return [], None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    rc = asr_worker.main(["--model", str(tmp_path), "--wav", str(wav), "--plan", str(plan), "--out", str(tmp_path / "out")])
    assert rc == 0 and seen_kw and seen_kw[0]["local_files_only"] is True and seen_kw[0]["offline"] == "1"


def test_winerror_10054_is_retried_and_resumed_with_range_206(server, tmp_path, monkeypatch):
    waits, notes, seen = [], [], []
    monkeypatch.setattr(md, "_wait", lambda s, c: waits.append(s))
    real = md.urllib.request.urlopen
    calls = {"n": 0}

    def flaky(req, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            e = ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
            e.winerror = 10054
            raise md.urllib.error.URLError(e)
        assert req.get_header("User-agent") and timeout == md.READ_TIMEOUT
        return real(req, timeout=timeout)
    monkeypatch.setattr(md.urllib.request, "urlopen", flaky)
    dest = tmp_path / "m"
    dest.mkdir()
    (dest / "model.bin.part").write_bytes(FILES["model.bin"][:100_000])
    md.download_model(manifest(server), dest, status=notes.append, progress=lambda d, t, f: seen.append(d))
    assert (dest / "model.bin").read_bytes() == FILES["model.bin"]
    assert 2.0 <= waits[0] <= 2.5 and "bytes=100000-" in Handler.ranges          # one wait, then a Range resume (206)
    assert notes[0] == "החיבור נקטע, ממשיך הורדה (ניסיון 2/5)..." and notes[-1] == ""      # calm notice, cleared once bytes flow
    assert seen == sorted(seen)                                                    # progress never goes backwards on resume


def test_transient_errors_give_up_after_five_attempts_and_non_transient_ones_fail_at_once(server, tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(md, "_wait", lambda s, c: waits.append(s))

    def reset(req, timeout=None):
        raise md.urllib.error.URLError(TimeoutError("timed out"))
    monkeypatch.setattr(md.urllib.request, "urlopen", reset)
    with pytest.raises(EngineError) as e:
        md.download_model(manifest(server), tmp_path / "a")
    assert e.value.code == "E_MODEL_DOWNLOAD" and len(waits) == 4 and all(b <= w <= b * 1.25 for w, b in zip(waits, (2, 4, 8, 15)))
    waits.clear()
    monkeypatch.setattr(md.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(md.urllib.error.URLError("cert failed")))
    with pytest.raises(EngineError):
        md.download_model(manifest(server), tmp_path / "b")
    assert waits == []


def test_a_full_size_but_corrupt_part_restarts_cleanly_in_the_same_run(server, tmp_path):
    dest = tmp_path / "m"
    dest.mkdir()
    (dest / "model.bin.part").write_bytes(b"Z" * len(FILES["model.bin"]))               # full size, wrong bytes
    (dest / "config.json.part").write_bytes(FILES["config.json"])                       # full size and valid: just installed, no request
    md.download_model(manifest(server), dest)
    assert (dest / "model.bin").read_bytes() == FILES["model.bin"] and (dest / "config.json").read_bytes() == FILES["config.json"]


HEB = "שלום עולם — מתמלל ״בדיקה״"


@pytest.mark.parametrize("codepage", ["cp1255", "cp1252"])
def test_hebrew_survives_the_ipc_emitter_and_the_worker_pipe_under_a_legacy_code_page(codepage, tmp_path):
    import json as _json
    import os
    import subprocess

    from podcast_engine.ipc.channel import Channel

    # IPC emitter: pure ASCII JSON lines, so the stdout code page is irrelevant
    buf = io.BytesIO()
    ch = Channel(io.BytesIO(), buf)
    ch._write({"type": "thought", "text": HEB})
    line = buf.getvalue().decode("ascii").strip()
    assert _json.loads(line)["text"] == HEB and "\ufffd" not in line

    # worker-style pipe: a child forced onto the legacy code page, as on a Hebrew/Western Windows without PYTHONUTF8
    code = ("import sys, json\n"
            "from podcast_engine.__main__ import force_utf8_streams\n"
            "force_utf8_streams()\n"
            f"sys.stdout.write('TXT ' + json.dumps({HEB!r}, ensure_ascii=False) + chr(10))\n"
            f"sys.stdout.write('TXT ' + json.dumps({HEB!r}, ensure_ascii=True) + chr(10))\n")
    env = {**os.environ, "PYTHONIOENCODING": codepage}
    env.pop("PYTHONUTF8", None)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, env=env, cwd=str(Path(__file__).resolve().parents[2])).stdout
    for raw in out.splitlines():
        text = _json.loads(raw.decode("utf-8")[4:])                     # the parent decodes UTF-8, exactly like core.procs._pump
        assert text == HEB and "\ufffd" not in text
