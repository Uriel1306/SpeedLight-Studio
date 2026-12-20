"""Regression tests for the Final System Auditor's verified findings."""
from __future__ import annotations

import io
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from podcast_engine.core import hardware, model_download as md, paths
from podcast_engine.core.atomic import write_json_atomic
from podcast_engine.core.errors import EngineError
from podcast_engine.ipc.channel import Channel, MAX_LINE_BYTES
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.models.state import LlmRef, RunSettings
from podcast_engine.workspace import projects

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))


def test_every_frontend_source_file_is_tracked_not_ignored():
    """A `.gitignore` template rule (`lib/`) once hid frontend/src/lib/tauriBridge.ts from git: a fresh clone could not build."""
    r = subprocess.run(["git", "ls-files", "frontend/src/lib/tauriBridge.ts"], cwd=REPO, capture_output=True, text=True)
    assert r.stdout.strip() == "frontend/src/lib/tauriBridge.ts"
    files = [str(p.relative_to(REPO)).replace("\\", "/") for p in (REPO / "frontend" / "src").rglob("*") if p.is_file()]
    ign = subprocess.run(["git", "check-ignore", *files], cwd=REPO, capture_output=True, text=True)
    assert ign.stdout.strip() == ""


def test_preview_text_is_scoped_to_connected_workspaces_not_to_any_root_a_command_names(tmp_path):
    secret = tmp_path / "outside" / "secret.json"
    secret.parent.mkdir()
    secret.write_text("{}", encoding="utf-8")
    out: list[dict] = []
    e = Engine(out.append)
    e.handle(m.ListProjects(id="l1", root=str(secret.parent)))
    e.handle(m.PreviewText(id="p1", path=str(secret)))
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_PATH_POLICY"


def test_llm_ref_without_a_model_still_carries_the_provider():
    s = RunSettings(llm=LlmRef(provider="anthropic"))
    assert s.llm.provider == "anthropic" and s.llm.model is None
    from podcast_engine.intelligence import auto_edit
    from podcast_engine.models.persona import Persona
    import yaml
    persona = Persona.model_validate(yaml.safe_load((Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")))
    eff = auto_edit.effective(persona, s)
    assert eff.llm.provider == "anthropic" and eff.llm.anthropic.model == persona.llm.anthropic.model


def test_invalid_stage_names_are_protocol_errors_not_internal_errors():
    with pytest.raises(Exception):
        m.StartJob(project_dir="x", from_stage="nonsense")
    assert m.StartJob(project_dir="x", from_stage="review").from_stage == "review"


def test_a_half_downloaded_model_dir_is_not_a_model(tmp_path, monkeypatch):
    d = tmp_path / "מודל"
    d.mkdir()
    (d / "model.bin").write_bytes(b"x")
    (d / "config.json").write_text("{}", encoding="utf-8")
    assert paths._is_model_dir(d)
    (d / md.INCOMPLETE).write_text("x", encoding="utf-8")
    assert not paths._is_model_dir(d)
    with pytest.raises(EngineError) as e:
        hardware.preflight(project_dir=tmp_path, sources=[], asr_model=d, free_bytes_fn=lambda p: 1 << 40, fs_type_fn=lambda p: "NTFS")
    assert e.value.code == "E_MODEL_MISSING"


def test_auto_without_a_key_fails_in_preflight_but_local_only_auto_does_not():
    with pytest.raises(EngineError) as e:
        hardware.preflight(project_dir=Path("."), sources=[], needs_llm=True, allow_cloud=True, llm_key_present=False, provider="anthropic", check_model=False)
    assert e.value.code == "E_API_KEY_MISSING" and e.value.details["provider"] == "anthropic"


def test_concurrent_atomic_writes_to_one_path_never_collide(tmp_path):
    p = tmp_path / "state.json"
    errs: list[BaseException] = []

    def hammer(n: int) -> None:
        try:
            for i in range(40):
                write_json_atomic(p, {"w": n, "i": i}, keep_bak=False)
        except BaseException as ex:  # noqa: BLE001
            errs.append(ex)

    ts = [threading.Thread(target=hammer, args=(n,)) for n in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errs == []


def test_oversized_ipc_line_is_reported_without_killing_the_stream():
    big = b'{"type":"ping","pad":"' + b"x" * (MAX_LINE_BYTES + 10) + b'"}\n'
    good = b'{"v":1,"id":"a","type":"ping"}\n'
    sent = io.BytesIO()
    ch = Channel(io.BytesIO(big + good), sent)
    cmds = list(ch.commands())
    assert [c.type for c in cmds] == ["ping"] and b"E_PROTOCOL" in sent.getvalue()


def test_the_engine_data_dir_is_local_not_roaming():
    src = (REPO / "frontend" / "src-tauri" / "src" / "sidecar.rs").read_text(encoding="utf-8")
    assert "app_local_data_dir()" in src and "app_data_dir()" not in src


def test_release_gate_fails_an_lgpl_label_with_gpl_libs_inside_the_sidecar(tmp_path):
    import json

    import verify_release as vr

    ff, side = tmp_path / "ffmpeg", tmp_path / "podcast_engine"
    ff.mkdir()
    (side / "av.libs").mkdir(parents=True)
    (side / "av.libs" / "libx264-164.dll").write_bytes(b"x")
    (ff / "LICENSE.txt").write_text("l", encoding="utf-8")
    (ff / "BUILD_INFO.json").write_text(json.dumps({"variant": "lgpl", "nonfree": False}), encoding="utf-8")
    name, ok, detail = vr.check_ffmpeg_separation(tmp_path)
    assert ok is False and "LGPL" in detail
    (ff / "BUILD_INFO.json").write_text(json.dumps({"variant": "gpl", "nonfree": False}), encoding="utf-8")
    assert vr.check_ffmpeg_separation(tmp_path)[1] is True


def test_start_job_is_refused_while_a_model_download_is_running(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק")
    out: list[dict] = []
    e = Engine(out.append)
    gate = threading.Event()
    t = threading.Thread(target=gate.wait, args=(5,), daemon=True)
    t.start()
    e._download = (None, t)  # type: ignore[assignment]
    e.handle(m.StartJob(id="j", project_dir=str(pdir)))
    gate.set()
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_BUSY"


def test_a_new_preview_cancels_the_previous_one_and_clean_blocks_previews(tmp_path, monkeypatch):
    import podcast_engine.export.preview as pv

    root = tmp_path / "ws"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק")
    tokens = []
    gate = threading.Event()

    def fake(project_dir, a, b, cancel=None):
        tokens.append(cancel)
        gate.wait(3)
        cancel.check("preview")
        return Path("x.mp4"), a, b

    monkeypatch.setattr(pv, "preview_clip", fake)
    out: list[dict] = []
    e = Engine(out.append)
    e.handle(m.PreviewRequest(id="a", project_dir=str(pdir), src_in=0, src_out=5))
    e.handle(m.PreviewRequest(id="b", project_dir=str(pdir), src_in=1, src_out=6))
    assert tokens[0].cancelled if hasattr(tokens[0], "cancelled") else tokens[0].is_set()
    gate.set()
    e._cleaning.add("x")
    e.handle(m.PreviewRequest(id="c", project_dir=str(pdir), src_in=2, src_out=7))
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_BUSY"


def _speechlike(seconds: float, sr: int, seed: int = 1):
    import numpy as np

    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * sr)) / sr
    return (rng.standard_normal(len(t)) * (0.2 + 0.8 * (np.sin(2 * np.pi * 0.7 * t) > 0))).astype("float64")


@pytest.mark.parametrize("rec_start", [0.0, 8.766, 12.5, 17.0])
def test_external_audio_is_aligned_by_cross_correlation(rec_start):
    """The camera heard x[10 s..40 s]; the recorder file starts at x[rec_start]. Expected: trim (negative) when the recorder
    started earlier than the camera, delay (positive) when it started later."""
    from podcast_engine.pipeline import audio_sync as asy

    sr = asy.SYNC_SR
    x = _speechlike(80, sr)
    cam = x[10 * sr: 40 * sr]
    rec = x[int(rec_start * sr): int(rec_start * sr) + 45 * sr]
    off, conf = asy.estimate_offset(cam, rec, sr)
    assert abs(off - (rec_start - 10.0)) < 2 / sr and conf > asy.MIN_CONFIDENCE


def test_unrelated_audio_has_low_confidence():
    from podcast_engine.pipeline import audio_sync as asy

    sr = asy.SYNC_SR
    assert asy.estimate_offset(_speechlike(20, sr, 1), _speechlike(30, sr, 2), sr)[1] < asy.MIN_CONFIDENCE


def test_persona_hotwords_reach_the_asr_worker_and_the_cache_key(tmp_path):
    import inspect
    from types import SimpleNamespace

    from podcast_engine.pipeline import asr_worker, transcribe

    pdir = tmp_path / "p"
    (pdir / ".studio").mkdir(parents=True)
    src = (Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")
    (pdir / ".studio" / "editorial_persona.yaml").write_text(src, encoding="utf-8")
    ctx = SimpleNamespace(project_dir=pdir, state=SimpleNamespace(settings=SimpleNamespace(persona_path=None)))
    assert transcribe.hotwords_of(ctx) == ["עינת", "אלי", "למי אכפת", "סופר-פארם", "ההסתדרות", "מעוניין"]
    (pdir / ".studio" / "editorial_persona.yaml").write_text("nonsense: [", encoding="utf-8")
    assert transcribe.hotwords_of(ctx) == []
    assert "--hotwords-file" in inspect.getsource(asr_worker.main) and "hotwords=hot" in inspect.getsource(asr_worker.main)
    assert "--hotwords-file" in inspect.getsource(transcribe)


def test_cloud_sync_folders_are_recognised(tmp_path):
    from podcast_engine.workspace import root as ws

    c = ws.cloud_sync_provider
    assert c("C:/Users/אורי/OneDrive/פודקאסטים") == "OneDrive"
    assert c("C:/Users/אורי/OneDrive - Contoso/x") == "OneDrive"
    assert c("D:/Dropbox/ep") == "Dropbox"
    assert c("C:/Users/אורי/Documents/boxing") is None and c("D:/podcasts") is None

    for sub in ("OneDrive/Desktop", "OneDrive/Documents", "OneDrive - Work/פודקאסטים"):
        d = tmp_path / sub
        d.mkdir(parents=True)
        info = ws.connect(d, create_marker=True)
        assert info.marker_present is True and info.created_marker is True
        assert ws.cloud_sync_provider(info.path) == "OneDrive"


def test_beam_size_is_configurable_validated_and_part_of_the_cache_key(tmp_path):
    from types import SimpleNamespace

    from podcast_engine.models.persona import Persona
    from podcast_engine.pipeline import transcribe

    assert Persona.model_validate({"schema_version": 1, "show": {"name": "x", "language": "he", "hosts": []}}).asr.beam_size == 5
    for bad in (0, 11):
        with pytest.raises(Exception):
            Persona.model_validate({"schema_version": 1, "show": {"name": "x", "language": "he", "hosts": []}, "asr": {"beam_size": bad}})
    pdir = tmp_path / "p"
    (pdir / ".studio").mkdir(parents=True)
    src = (Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")
    f = pdir / ".studio" / "editorial_persona.yaml"
    f.write_text(src, encoding="utf-8")
    ctx = SimpleNamespace(project_dir=pdir, state=SimpleNamespace(settings=SimpleNamespace(persona_path=None)))
    assert transcribe.beam_size_of(ctx) == 5
    f.write_text(src.replace("beam_size: 5", "beam_size: 1"), encoding="utf-8")
    assert transcribe.beam_size_of(ctx) == 1
    assert '"--beam", str(beam_size_of(ctx))' in Path(transcribe.__file__).read_text(encoding="utf-8")


def test_every_concat_list_goes_through_the_escaping_helper():
    src = (Path(__file__).resolve().parents[2] / "podcast_engine" / "export" / "master_render.py").read_text(encoding="utf-8")
    assert "file '{" not in src and src.count("concat_line(p)") == 2


ENCODERS = """ Encoders:
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC (codec h264)
 V....D libopenh264          OpenH264 H.264 / AVC (codec h264)
 V....D h264_mf              H264 via MediaFoundation (codec h264)
 A....D aac                  AAC
"""


def test_h264_encoder_selection_for_gpl_and_lgpl_builds(monkeypatch):
    from podcast_engine.core import encoders as enc

    monkeypatch.delenv("PODCASTSTUDIO_H264_ENCODER", raising=False)
    have = enc.parse_encoders(ENCODERS)
    assert have == {"libx264", "libopenh264", "h264_mf"}                      # audio encoders are not video encoders
    assert enc.pick(have) == "libx264"
    assert enc.pick(have - {"libx264"}) == "libopenh264"                      # the shipped LGPL build has no libx264
    assert enc.pick({"h264_mf"}) == "h264_mf"
    with pytest.raises(EngineError) as e:
        enc.pick({"mpeg4"})
    assert e.value.code == "E_ENCODER_MISSING"
    assert enc.h264_args("master", encoder="libx264") == ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high", "-pix_fmt", "yuv420p"]
    assert enc.h264_args("preview", encoder="libopenh264") == ["-c:v", "libopenh264", "-b:v", "2M"]
    monkeypatch.setenv("PODCASTSTUDIO_H264_ENCODER", "h264_mf")
    assert enc.pick(set()) == "h264_mf"


def test_no_module_hardcodes_libx264_any_more():
    base = Path(__file__).resolve().parents[2] / "podcast_engine"
    bad = [str(p.relative_to(base)) for p in base.rglob("*.py") if p.name != "encoders.py" and "libx264" in p.read_text(encoding="utf-8")]
    assert bad == []
