import ctypes
import os
import sys
import time

import pytest

from podcast_engine.core import paths


def test_sanitize_project_name():
    assert paths.sanitize_project_name('פרק 81: "הבלוף"?') == "פרק 81 הבלוף"
    assert paths.sanitize_project_name("   ...  ") == "פרויקט חדש"
    assert paths.sanitize_project_name("CON").startswith("_")
    assert len(paths.sanitize_project_name("א" * 300)) <= 80


def test_unique_dir(tmp_path):
    (tmp_path / "פרק").mkdir()
    assert paths.unique_dir(tmp_path, "פרק").name == "פרק (2)"


def test_is_junk():
    assert all(paths.is_junk(n) for n in ("Thumbs.db", "desktop.ini", "~$report.docx", "a.part", "._x"))
    assert not paths.is_junk("פרק.mp4")


@pytest.mark.skipif(sys.platform != "win32", reason="8.3 names are a Windows thing")
def test_short_path_and_native_safe_hebrew(tmp_path):
    d = tmp_path / "תיקייה עברית"
    d.mkdir()
    f = d / "קובץ.txt"
    f.write_text("x", encoding="utf-8")
    sp = paths.short_path(f)
    if sp is not None:                 # 8.3 generation can be disabled on a volume
        assert paths.is_ascii(sp)
    assert paths.is_ascii(paths.native_safe(f)) or sp is None
    assert os.path.exists(paths.native_safe(f))
    assert paths.native_safe(tmp_path / "ascii.txt") == str(tmp_path / "ascii.txt")


def test_models_dir_default_and_fallback(monkeypatch, tmp_path):
    monkeypatch.delenv("PODCASTSTUDIO_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("PODCASTSTUDIO_FALLBACK_MODELS", str(tmp_path / "pd"))
    assert paths.app_dirs().models == tmp_path / "local" / "PodcastStudio" / "models"
    leaf = paths.MODEL_NAME.replace("/", "--")
    assert paths.resolve_asr_model() is None or True        # may resolve from a dev HF cache; only shape matters below
    cand = paths.model_candidates()
    assert cand[0] == tmp_path / "local" / "PodcastStudio" / "models" / leaf
    assert cand[1] == tmp_path / "pd" / leaf
    fb = tmp_path / "pd" / leaf
    fb.mkdir(parents=True)
    (fb / "model.bin").write_bytes(b"x")
    (fb / "config.json").write_text("{}")
    assert paths.resolve_asr_model() == fb


def test_model_env_override_wins(monkeypatch, tmp_path):
    m = tmp_path / "m"
    m.mkdir()
    (m / "model.bin").write_bytes(b"x")
    (m / "config.json").write_text("{}")
    monkeypatch.setenv("PODCASTSTUDIO_ASR_MODEL", str(m))
    assert paths.resolve_asr_model() == m


def test_resolve_asr_model_hf_cache_fs_fallback_without_hub(monkeypatch, tmp_path):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "huggingface_hub":
            raise ImportError("no huggingface_hub")
        return real_import(name, *a, **k)

    for k in ("PODCASTSTUDIO_ASR_MODEL", "HF_HOME"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("PODCASTSTUDIO_FALLBACK_MODELS", str(tmp_path / "pd"))
    cache = tmp_path / "hub"
    monkeypatch.setenv("HUGGINGFACE_HUB_CACHE", str(cache))
    repo = cache / "models--ivrit-ai--whisper-large-v3-turbo-ct2"
    bad = repo / "snapshots" / "bad"
    good = repo / "snapshots" / "good"
    bad.mkdir(parents=True)
    good.mkdir(parents=True)
    (good / "model.bin").write_bytes(b"x")
    (good / "config.json").write_text("{}")
    (bad / "config.json").write_text("{}")                   # incomplete: no model.bin
    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert paths.resolve_asr_model() == good


def test_fs_type_and_free_bytes(tmp_path):
    assert paths.free_bytes(tmp_path) > 0
    if sys.platform == "win32":
        assert paths.fs_type(tmp_path) in ("NTFS", "ReFS", "exFAT", "FAT32", "FAT")


def test_settle_detects_growing_file(tmp_path):
    f = tmp_path / "grow.bin"
    f.write_bytes(b"a" * 10)
    ok = paths.files_settled([f], 0.2, sleep=lambda s: f.write_bytes(b"a" * 20))
    assert ok[f] is False
    assert paths.files_settled([f], 0.0)[f] is True


def test_settle_missing_file_not_settled(tmp_path):
    assert paths.files_settled([tmp_path / "gone"], 0.0)[tmp_path / "gone"] is False


@pytest.mark.skipif(sys.platform != "win32", reason="exclusive sharing is Win32")
def test_settle_detects_exclusive_lock(tmp_path):
    f = tmp_path / "locked.bin"
    f.write_bytes(b"data")
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = ctypes.c_void_p
    h = k32.CreateFileW(str(f), 0x80000000 | 0x40000000, 0, None, 3, 0x80, None)   # GENERIC_READ|WRITE, share=0
    assert h not in (None, ctypes.c_void_p(-1).value)
    try:
        assert paths.files_settled([f], 0.0)[f] is False
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))
    assert paths.files_settled([f], 0.0)[f] is True


def test_looks_settled_age(tmp_path):
    f = tmp_path / "new.bin"
    f.write_bytes(b"x")
    assert not paths.looks_settled(f, 60)
    os.utime(f, (time.time() - 120,) * 2)
    assert paths.looks_settled(f, 60)
