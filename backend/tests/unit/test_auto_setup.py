"""Tests for one-click Settings full_auto_setup pipeline, cleanup helpers, locking, cancellation, and watchdog heartbeat."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from podcast_engine.core import model_download as md
from podcast_engine.core import paths
from podcast_engine.core.errors import Cancelled, EngineError
from podcast_engine.intelligence import channel as ch
from podcast_engine.intelligence import channel_scrape as cs
from podcast_engine.intelligence import channel_style as sty
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m


def _wait(out: list[dict], typ: str, n: int = 1, t: float = 5.0) -> dict:
    end = time.time() + t
    while time.time() < end:
        got = [x for x in out if x.get("type") == typ]
        if len(got) >= n:
            return got[-1]
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {typ}: {out}")


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "איזור משתמש" / "PodcastStudio"
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(home))
    return home


def test_clean_incomplete_parts_only_removes_part_files(tmp_path):
    models_root = tmp_path / "models" / "עברית"
    sub = models_root / "ivrit-ai--whisper"
    sub.mkdir(parents=True)
    valid = sub / "model.bin"
    cfg = sub / "config.json"
    p1 = sub / "model.bin.part"
    p2 = sub / "nested" / "tokenizer.json.part"
    p2.parent.mkdir(parents=True)
    valid.write_bytes(b"VALID")
    cfg.write_text("{}", encoding="utf-8")
    p1.write_bytes(b"123456")
    p2.write_bytes(b"abcd")

    count, freed = md.clean_incomplete_parts(models_root)
    assert count == 2
    assert freed == 10
    assert not p1.exists() and not p2.exists()
    assert valid.read_bytes() == b"VALID"
    assert cfg.is_file()

    assert md.clean_incomplete_parts(tmp_path / "missing_dir") == (0, 0)


def test_reset_failed_counts_preserves_seen_catalogs_and_sources(isolated_home):
    yt = "https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"
    tt = "https://www.tiktok.com/@einatholland/playlist/%D7%9C%D7%9E%D7%99-7674155325377366805"
    ch.save_sources([yt, tt])
    ch.append_catalog("tiktok", {"id": "tt1", "title": "טיקטוק 1"})
    ch.write_state({
        yt: {"seen_video_ids": ["y1", "y2"], "last_count": 3, "last_synced_at": "2026-01-01T00:00:00Z", "failed": {"y3": 3}},
        tt: {"seen_video_ids": ["tt1"], "last_count": 4, "last_synced_at": "2026-01-01T00:00:00Z", "failed": {"tt2": 3, "tt3": 2}},
    })

    cleared = ch.reset_failed_counts()
    assert cleared == 3
    st = ch.read_state()
    assert st[yt]["failed"] == {}
    assert st[tt]["failed"] == {}
    assert st[yt]["seen_video_ids"] == ["y1", "y2"]
    assert st[tt]["seen_video_ids"] == ["tt1"]
    assert st[yt]["last_count"] == 3
    assert [i["id"] for i in ch.read_catalog("tiktok")] == ["tt1"]
    assert len(ch.read_sources()) == 2
    assert ch.reset_failed_counts() == 0


def test_full_auto_setup_runs_all_four_steps_when_model_present_and_key_set(isolated_home, monkeypatch):
    out: list[dict] = []
    eng = Engine(out.append)
    eng.keys["gemini"] = "AIza-fake-key-for-unit-test"

    # Pre-create valid model matching manifest
    man = md.load_manifest(paths.bundled_profiles_dir() / "asr_model_manifest.json")
    dest = paths.app_dirs().models / man.name.replace("/", "--")
    dest.mkdir(parents=True)
    for fs in man.files:
        p = dest / fs.path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * fs.size)
    stale_part = dest / "extra.bin.part"
    stale_part.write_bytes(b"junk")

    yt = "https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"
    ch.save_sources([yt])
    ch.write_state({yt: {"seen_video_ids": [], "failed": {"old_err": 3}}})

    calls = {"download": 0, "sync": 0, "synth": 0, "rate": 0}
    monkeypatch.setattr(md, "download_model", lambda *a, **k: calls.__setitem__("download", calls["download"] + 1))

    def fake_sync(**kw):
        calls["sync"] += 1
        assert ch.read_state()[yt]["failed"] == {}
        ch.append_catalog("youtube", {"id": "v1", "title": "פרק ראשון", "view_count": 500})
        return {"up_to_date": False, "new": 1, "youtube": 1, "tiktok": 0, "failed": 0, "errors": [], "he_message": "נוספו 1 סרטונים"}

    monkeypatch.setattr(cs, "sync", fake_sync)
    monkeypatch.setattr(cs, "backfill_metadata", lambda **kw: 0)
    monkeypatch.setattr(eng, "_intel_client", lambda auto_free=True: object())
    monkeypatch.setattr(sty, "synthesize", lambda client, prog=None, **kw: calls.__setitem__("synth", calls["synth"] + 1) or ["youtube_style_guide"])
    monkeypatch.setattr(sty, "rate_catalog", lambda client, prog=None, batch=6, cancel=None: calls.__setitem__("rate", calls["rate"] + 1) or {"rated": 1, "remaining": 0})

    eng.handle(m.FullAutoSetup(id="auto-1"))
    done = _wait(out, "auto_setup_done")
    assert calls == {"download": 0, "sync": 1, "synth": 1, "rate": 1}
    assert not stale_part.exists()
    assert done["re"] == "auto-1"
    assert done["ok"] is True
    assert done["cleaned_parts"] == 1
    assert done["reset_failures"] == 1
    assert done["model_downloaded"] is False
    assert done["synced_new"] == 1
    assert done["guides_written"] == ["youtube_style_guide"]
    assert done["rated_count"] == 1
    assert done["ai_skipped_no_key"] is False
    assert [s["status"] for s in done["steps"]] == ["done", "done", "done", "done"]
    assert any(ev["type"] == "intelligence_status" and ev["busy"] is False for ev in out)


def test_full_auto_setup_downloads_missing_model_and_emits_progress(isolated_home, monkeypatch):
    out: list[dict] = []
    eng = Engine(out.append)
    eng.keys["gemini"] = None  # missing key -> step 4 skipped cleanly

    ch.save_sources(["https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"])
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: None)

    def fake_download(man, dest, *, progress=None, cancel=None, status=None):
        progress(man.total_bytes // 2, man.total_bytes, "model.bin")
        progress(man.total_bytes, man.total_bytes, "model.bin")
        return dest

    monkeypatch.setattr(md, "download_model", fake_download)
    monkeypatch.setattr(cs, "sync", lambda **kw: {"up_to_date": True, "new": 0, "youtube": 0, "tiktok": 0, "failed": 0, "errors": [], "he_message": cs.UP_TO_DATE_HE})
    monkeypatch.setattr(cs, "backfill_metadata", lambda **kw: 0)

    eng.handle(m.FullAutoSetup(id="auto-2"))
    done = _wait(out, "auto_setup_done")
    assert done["ok"] is True
    assert done["model_downloaded"] is True
    assert done["ai_skipped_no_key"] is True
    assert "W_AI_SKIPPED_NO_KEY" in done["warnings"]
    assert "Gemini" in done["he_message"]
    assert [s["status"] for s in done["steps"]] == ["done", "done", "done", "skipped"]
    assert any(ev["type"] == "auto_setup_progress" and ev.get("step") == "model" and ev.get("done_bytes") for ev in out)
    assert any(ev["type"] == "model_download" and ev.get("finished") is True for ev in out)


def test_full_auto_setup_surfaces_sync_errors_honestly_without_crashing(isolated_home, monkeypatch):
    out: list[dict] = []
    eng = Engine(out.append)
    eng.keys["gemini"] = None
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: paths.app_dirs().models / "fake")
    man = md.load_manifest(paths.bundled_profiles_dir() / "asr_model_manifest.json")
    dest = paths.app_dirs().models / man.name.replace("/", "--")
    dest.mkdir(parents=True)
    for fs in man.files:
        p = dest / fs.path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * fs.size)
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: dest)

    ch.save_sources(["https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"])
    monkeypatch.setattr(cs, "sync", lambda **kw: {"up_to_date": False, "new": 0, "youtube": 0, "tiktok": 0, "failed": 2, "errors": ["HTTP 403 Forbidden"], "he_message": "הסנכרון נכשל"})
    monkeypatch.setattr(cs, "backfill_metadata", lambda **kw: 0)

    eng.handle(m.FullAutoSetup(id="auto-3"))
    done = _wait(out, "auto_setup_done")
    assert done["ok"] is False
    assert done["synced_failed"] == 2
    assert done["errors"] == ["HTTP 403 Forbidden"]
    assert done["steps"][2]["status"] == "error"
    assert done["steps"][3]["status"] == "skipped"


def test_full_auto_setup_locking_cancellation_and_heartbeat(isolated_home, monkeypatch):
    out: list[dict] = []
    eng = Engine(out.append)
    eng.keys["gemini"] = None

    started = threading.Event()
    gate = threading.Event()
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: None)

    def blocking_download(man, dest, *, progress=None, cancel=None, status=None):
        started.set()
        while not gate.wait(0.02):
            cancel.check("model_download")
        return dest

    monkeypatch.setattr(md, "download_model", blocking_download)

    eng.handle(m.FullAutoSetup(id="auto-lock"))
    assert started.wait(2.0)

    with pytest.raises(EngineError) as e1:
        eng.on_full_auto_setup(m.FullAutoSetup(id="auto-dup"))
    assert e1.value.code == "E_BUSY"

    with pytest.raises(EngineError) as e2:
        eng.on_download_model(m.DownloadModel(id="dl-dup"))
    assert e2.value.code == "E_BUSY"

    with pytest.raises(EngineError) as e3:
        eng.on_sync_playlists(m.SyncPlaylists(id="sync-dup"))
    assert e3.value.code == "E_BUSY"

    eng.handle(m.Cancel(id="cancel-1"))
    err = _wait(out, "error")
    assert err["re"] == "auto-lock" and err["code"] == "E_CANCELLED"

    # Heartbeat _beat must refresh for auto_setup_progress & model_download
    eng._beat = 0.0
    eng.emit("auto_setup_progress", re="x", step="model", step_index=2, text_he="t", steps=[])
    assert eng._beat > 0.0
    eng._beat = 0.0
    eng.emit("model_download", re="x", done_bytes=1, total_bytes=2, file="a")
    assert eng._beat > 0.0


def test_partial_external_model_dir_triggers_download_and_synthesize_honours_cancel(isolated_home, tmp_path, monkeypatch):
    # Partial external model (only model.bin + config.json, missing tokenizer/vocabulary) must NOT pass Step 2
    ext = tmp_path / "partial_hf_cache"
    ext.mkdir()
    man = md.load_manifest(paths.bundled_profiles_dir() / "asr_model_manifest.json")
    for name in ("model.bin", "config.json"):
        spec = next(f for f in man.files if f.path == name)
        (ext / name).write_bytes(b"x" * spec.size)
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: ext)

    dl_calls: list[Path] = []
    monkeypatch.setattr(md, "download_model", lambda m_, d, progress=None, cancel=None, status=None: dl_calls.append(d) or d)
    ch.save_sources([])
    out: list[dict] = []
    eng = Engine(out.append)
    eng.keys["gemini"] = None
    eng.handle(m.FullAutoSetup(id="auto-ext"))
    done = _wait(out, "auto_setup_done")
    assert dl_calls == [paths.app_dirs().models / man.name.replace("/", "--")]
    assert done["model_downloaded"] is True

    # channel_style.synthesize checks CancelToken before generating guides
    from podcast_engine.core.procs import CancelToken

    tok = CancelToken()
    tok.cancel()
    ch.append_catalog("youtube", {"id": "y1", "title": "t"})
    gen_calls = 0

    class DummyClient:
        def generate(self, *a, **k):
            nonlocal gen_calls
            gen_calls += 1
            return NS(markdown="# x")

    with pytest.raises(Cancelled):
        sty.synthesize(DummyClient(), cancel=tok)
    assert gen_calls == 0


def test_rate_catalog_cancel_forwarding_and_partial_quota_error_status(isolated_home, monkeypatch):
    # 1) on_rate_catalog_videos forwards cancel=token and set_sleep(token.sleep)
    seen_cancel: list[object] = []
    seen_sleep: list[object] = []

    class SleepClient:
        def set_sleep(self, fn):
            seen_sleep.append(fn)

    out: list[dict] = []
    eng = Engine(out.append)
    monkeypatch.setattr(eng, "_intel_client", lambda auto_free=True: SleepClient())

    def fake_rate(client, progress=None, *, cancel=None):
        seen_cancel.append(cancel)
        return {"total": 1, "rated": 1, "remaining": 0}

    monkeypatch.setattr(sty, "rate_catalog", fake_rate)
    eng.handle(m.RateCatalogVideos(id="rate-1"))
    done = _wait(out, "learning_catalog")
    assert done["re"] == "rate-1"
    assert len(seen_sleep) == 1 and seen_sleep[0] is not None
    assert len(seen_cancel) == 1 and seen_cancel[0] is not None

    # 2) full_auto_setup marks step 4 as error (without duplicating Hebrew errors) when guides succeed then rate_catalog hits E_API_DAILY_QUOTA
    man = md.load_manifest(paths.bundled_profiles_dir() / "asr_model_manifest.json")
    dest = paths.app_dirs().models / man.name.replace("/", "--")
    dest.mkdir(parents=True, exist_ok=True)
    ch.append_catalog("youtube", {"id": "v1", "title": "פרק"})
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: dest)
    monkeypatch.setattr(md, "is_complete", lambda *a, **k: True)
    monkeypatch.setattr(cs, "sync", lambda *a, **k: {"new": 0, "youtube": 0, "tiktok": 0, "failed": 0, "he_message": "", "errors": []})
    monkeypatch.setattr(sty, "synthesize", lambda *a, **k: ["playbook"])

    def quota_rate(*a, **k):
        raise EngineError("E_API_DAILY_QUOTA")

    monkeypatch.setattr(sty, "rate_catalog", quota_rate)
    out2: list[dict] = []
    eng2 = Engine(out2.append)
    monkeypatch.setattr(eng2, "_intel_client", lambda auto_free=True: SleepClient())
    eng2.handle(m.FullAutoSetup(id="auto-partial-q"))
    res = _wait(out2, "auto_setup_done")
    assert res["ok"] is False
    assert res["steps"][3]["status"] == "error"
    assert "E_API_DAILY_QUOTA" in res["warnings"]
    assert res["errors"] == []


def test_channel_protocol_error_includes_technical_detail_and_auto_setup_emits_sync_percent(isolated_home, monkeypatch):
    import io
    import json
    from podcast_engine.ipc.channel import Channel

    # 1) Invalid incoming command emits E_PROTOCOL with technical_detail populated (never echoing raw input)
    buf_in = io.BytesIO(b'{"type":"unknown_cmd_xyz","id":"bad-1"}\n')
    buf_out = io.BytesIO()
    chan = Channel(buf_in, buf_out)
    assert list(chan.commands()) == []
    ev = json.loads(buf_out.getvalue().decode("utf-8").strip())
    assert ev["type"] == "error" and ev["code"] == "E_PROTOCOL" and ev["re"] == "bad-1"
    assert ev["technical_detail"] and "union_tag_invalid" in ev["technical_detail"]

    # 2) Step 3 of full_auto_setup forwards done_items, total_items, percent (0..100)
    man = md.load_manifest(paths.bundled_profiles_dir() / "asr_model_manifest.json")
    dest = paths.app_dirs().models / man.name.replace("/", "--")
    dest.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: dest)
    monkeypatch.setattr(md, "is_complete", lambda *a, **k: True)
    ch.save_sources(["https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"])

    def fake_sync(*, cancel=None, on_progress=None, **kw):
        if on_progress:
            on_progress("סורק 1/2 פלייליסטים (0%)...", 0, 2)
            on_progress("מסנכרן סרטון 2/5 (20%)...", 1, 5)
            on_progress("סונכרנו 2/5 סרטונים (40%)...", 2, 5)
            on_progress("סונכרנו 5/5 סרטונים (100%)...", 5, 5)
        return {"up_to_date": False, "new": 5, "youtube": 5, "tiktok": 0, "failed": 0, "errors": [], "he_message": "נוספו 5 סרטונים"}

    monkeypatch.setattr(cs, "sync", fake_sync)
    monkeypatch.setattr(cs, "backfill_metadata", lambda **kw: 0)
    out: list[dict] = []
    eng = Engine(out.append)
    eng.keys["gemini"] = None
    eng.handle(m.FullAutoSetup(id="auto-pct"))
    done = _wait(out, "auto_setup_done")
    assert done["ok"] is True
    sync_evs = [e for e in out if e.get("type") == "auto_setup_progress" and e.get("step") == "sync"]
    assert any(e.get("percent") == 40 and e.get("done_items") == 2 and e.get("total_items") == 5 for e in sync_evs)
    assert any(e.get("percent") == 100 for e in sync_evs)


def test_cleanup_keeps_a_valid_partial_of_the_active_model_but_drops_empty_oversized_and_foreign_parts(tmp_path):
    man = md.Manifest("a/b", "r", "https://x/", (md.FileSpec("model.bin", 100, "0" * 64), md.FileSpec("config.json", 5, "1" * 64)))
    root = tmp_path / "models"
    dest = root / "a--b"
    dest.mkdir(parents=True)
    good, empty, big, foreign = dest / "model.bin.part", dest / "config.json.part", root / "old--model" / "model.bin.part", dest / "other.bin.part"
    big.parent.mkdir()
    good.write_bytes(b"x" * 40)
    empty.write_bytes(b"")
    big.write_bytes(b"y" * 10)
    foreign.write_bytes(b"z" * 3)
    count, _ = md.clean_incomplete_parts(root, man, dest)
    assert count == 3 and good.read_bytes() == b"x" * 40 and not empty.exists() and not big.exists() and not foreign.exists()
    good.write_bytes(b"x" * 101)                                                           # bigger than the file: corrupt
    assert md.clean_incomplete_parts(root, man, dest)[0] == 1 and not good.exists()


def test_manual_download_emits_retry_status_then_clears(monkeypatch):
    """on_download_model passes a status= callback: the Hebrew retry notice is emitted (keeping the progress bytes), then cleared."""
    out: list[dict] = []
    eng = Engine(out.append)
    retry = "החיבור נקטע, ממשיך הורדה (ניסיון 2/5)..."

    def fake_download(man, dest, *, progress=None, cancel=None, status=None):
        assert status is not None
        progress(10, 100, "model.bin")
        status(retry)
        status("")
        progress(100, 100, "model.bin")
        return dest

    monkeypatch.setattr(md, "download_model", fake_download)
    eng.on_download_model(m.DownloadModel(id="dl-retry"))
    _wait(out, "model_download", n=1)
    end = time.time() + 5
    while time.time() < end and not any(x.get("finished") for x in out if x.get("type") == "model_download"):
        time.sleep(0.01)
    evs = [x for x in out if x.get("type") == "model_download"]
    notices = [x for x in evs if x.get("status") == retry]
    assert len(notices) == 1 and notices[0]["done_bytes"] == 10 and notices[0]["total_bytes"] == 100
    assert evs[-1]["finished"] is True and not evs[-1].get("status")


def test_auto_setup_sync_step_forwards_item_stage_percent_model_and_clears_them(isolated_home, monkeypatch):
    man = md.load_manifest(paths.bundled_profiles_dir() / "asr_model_manifest.json")
    dest = paths.app_dirs().models / man.name.replace("/", "--")
    dest.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths, "resolve_asr_model", lambda name=paths.MODEL_NAME: dest)
    monkeypatch.setattr(md, "is_complete", lambda *a, **k: True)
    ch.save_sources(["https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"])

    def fake_sync(*, cancel=None, on_progress=None, on_item=None, **kw):
        on_progress("מסנכרן סרטון 1/2 (0%)...", 0, 2)
        on_item("מתמלל", 65, "whisper-test-model")
        on_item("", 0, None)
        return {"up_to_date": False, "new": 2, "youtube": 2, "tiktok": 0, "failed": 0, "errors": [], "he_message": "נוספו 2"}

    monkeypatch.setattr(cs, "sync", fake_sync)
    monkeypatch.setattr(cs, "backfill_metadata", lambda **kw: 0)
    out: list[dict] = []
    eng = Engine(out.append)
    eng.keys["gemini"] = None
    eng.handle(m.FullAutoSetup(id="auto-item"))
    _wait(out, "auto_setup_done")
    sync_evs = [e for e in out if e.get("type") == "auto_setup_progress" and e.get("step") == "sync"]
    live = [e for e in sync_evs if e.get("item_stage") == "מתמלל"]
    assert live and live[0]["item_percent"] == 65 and live[0]["active_model"] == "whisper-test-model"
    after = sync_evs[sync_evs.index(live[-1]) + 1:]
    assert after and all(e.get("item_stage") is None and e.get("active_model") is None for e in after)      # cleared with the next event


def test_new_progress_fields_are_optional_for_existing_callers():
    e1 = m.IntelligenceProgress(text_he="x")
    e2 = m.AutoSetupProgress(step="sync", step_index=3, text_he="x", steps=[])
    for e in (e1, e2):
        assert e.item_stage is None and e.item_percent is None and e.active_model is None


def test_rate_button_end_to_end_runs_the_real_intel_client_on_paid_economy(isolated_home, monkeypatch):
    """`rate_catalog_videos` -> real `_intel_client` -> `paid_economy` -> a rating is written and `intelligence_done` arrives (no silent failure)."""
    from podcast_engine.intelligence import budget, llm_client as lc
    from tests.unit.test_budget import seed_pricing

    seed_pricing({"gemini-4-hydrogen": (1.5, 7.5, True), "gemini-4-neon": (3, 15, False), "gemini-4-carbon": (4, 20, False)})
    lc.invalidate_model_cache()
    budget.set_cap(None)
    models: list[tuple[str, str]] = []
    monkeypatch.setattr(lc.GeminiClient, "_list_raw", lambda self: [{"id": f"models/{i}", "actions": ["generateContent"]} for i in ("gemini-4-neon", "gemini-4-helium", "gemini-4-hydrogen", "gemini-4-carbon")])

    def call(self, system, user, schema):
        models.append((self._key, self.model))
        return '{"items": [{"id": "v1", "ai_rating": 4, "ai_explanation": "טוב"}]}'

    monkeypatch.setattr(lc.GeminiClient, "_call", call)
    ch.append_catalog("youtube", {"id": "v1", "title": "פרק", "description": "d"})
    out: list[dict] = []
    eng = Engine(out.append)
    eng.keys.update({"gemini_free": "KEY-f", "gemini_paid": "KEY-p"})
    eng.gemini_entries = [{"id": "p", "key": "KEY-p", "tier": "paid", "label": ""}, {"id": "f", "key": "KEY-f", "tier": "free", "label": ""}]
    eng.handle(m.RateCatalogVideos(id="rate-e2e", auto_free=False))
    done = _wait(out, "intelligence_done")
    assert done["re"] == "rate-e2e" and done["new"] == 1 and not [e for e in out if e.get("type") == "error"]
    assert models == [("KEY-p", "gemini-4-helium")]


def test_rate_button_with_only_new_videos_says_why_nothing_was_rated(isolated_home, monkeypatch):
    """Regression: every unrated video is < 7 days old -> `unrated()` skips it -> the click used to end with a silent «דורגו 0 סרטונים»."""
    from datetime import datetime, timedelta

    day = (datetime.now() - timedelta(days=2)).strftime("%Y%m%d")
    ch.append_catalog("youtube", {"id": "n1", "title": "חדש", "upload_date": day})
    assert sty.unrated() == []
    calls: list[str] = []

    class C:
        def set_tier(self, t):
            calls.append(t)

        def generate(self, *a, **k):
            raise AssertionError("no model call when nothing is rateable")

    assert sty.rate_catalog(C()) == {"rated": 0, "remaining": 0, "waiting": 1} and calls == []
    out: list[dict] = []
    eng = Engine(out.append)
    monkeypatch.setattr(eng, "_intel_client", lambda auto_free=True: C())
    eng.handle(m.RateCatalogVideos(id="rate-new"))
    done = _wait(out, "intelligence_done")
    assert "חדשים" in done["he_message"] and "7 ימים" in done["he_message"] and done["new"] == 0
