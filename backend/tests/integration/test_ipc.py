import time
from pathlib import Path

import psutil
import pytest

from .ipc_client import EngineProc

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture
def engine(tmp_path):
    e = EngineProc({"PODCASTSTUDIO_TEST_NOISE": "1", "PODCASTSTUDIO_HOME": str(tmp_path / "home")})
    yield e
    e.close()


def test_hello_first_noise_never_reaches_protocol_stream(engine, tmp_path):
    hello = engine.wait_for(lambda e: e["type"] == "hello", 20)
    assert hello["protocol"] == 1 and psutil.pid_exists(hello["pid"])
    root = tmp_path / "סביבת עבודה"
    root.mkdir()
    info = engine.request("workspace_connect", path=str(root), create_marker=True)
    assert info["type"] == "workspace_info" and info["created_marker"]
    created = engine.request("create_project", display_name="פרק בדיקה")           # root omitted: uses the connected one
    assert created["type"] == "project_created" and created["dir"].endswith("פרק בדיקה")
    listed = engine.request("list_projects")
    assert [i["display_name"] for i in listed["items"]] == ["פרק בדיקה"]
    assert engine.request("ping")["type"] == "pong"
    assert engine.close() == 0
    time.sleep(0.2)
    # every protocol line is pure-ASCII JSON, even though names are Hebrew; the noise went to stderr
    assert engine.raw and all(line.isascii() for line in engine.raw)
    out = b"".join(engine.raw)
    assert b"stray print" not in out and b"raw fd1 noise" not in out and b"C-level noise" not in out
    assert b"stray print" in engine.stderr and b"raw fd1 noise" in engine.stderr


def test_protocol_errors_do_not_kill_the_engine(engine):
    engine.wait_for(lambda e: e["type"] == "hello", 20)
    engine.send_raw(b"this is not json\n")
    assert engine.wait_for(lambda e: e["type"] == "error")["code"] == "E_PROTOCOL"
    engine.send_raw(b'{"v":1,"id":"x1","type":"no_such_command"}\n')
    err = engine.wait_for(lambda e: e["type"] == "error")
    assert err["code"] == "E_PROTOCOL" and err["re"] == "x1"
    engine.send_raw(b"\n\n")
    assert engine.request("ping")["type"] == "pong"
    e = engine.request("submit_review", review={})
    assert e["type"] == "error" and e["code"] == "E_INVALID_ARGUMENT" and e["he_message"]


def test_init_reports_hardware_and_keys_never_echoed(engine):
    engine.wait_for(lambda e: e["type"] == "hello", 20)
    hw = engine.request("init", gemini_api_key="SECRET-KEY-123", anthropic_api_key=None)
    assert hw["type"] == "hardware" and hw["memory_tier"] in ("low", "standard", "high")
    engine.request("ping")
    assert b"SECRET-KEY-123" not in b"".join(engine.raw) and b"SECRET-KEY-123" not in engine.stderr


def test_persona_and_assets_roundtrip(engine, tmp_path):
    engine.wait_for(lambda e: e["type"] == "hello", 20)
    p = engine.request("get_persona")
    assert p["type"] == "persona" and p["is_default"] and p["errors"] == [] and p["source"] == "neutral" and p["parsed"]["show"]["name"] == ""
    assert engine.request("get_assets_map")["parsed"]["assets"] == {}
    local = tmp_path / "home" / "profiles" / "defaults"                                  # this machine's own default profile, placed by hand
    local.mkdir(parents=True)
    for name, src in (("editorial_persona.yaml", "show_persona.yaml"), ("assets_map.yaml", "show_assets.yaml")):
        (local / name).write_bytes((FIXTURES / src).read_bytes())
    p = engine.request("get_persona")
    assert p["is_default"] and p["errors"] == [] and p["source"] == "local_default" and p["parsed"]["show"]["name"]
    bad = engine.request("validate_persona", yaml_text=p["yaml_text"].replace("min_count: 3", "min_count: 9"))
    assert bad["ok"] is False and bad["errors"][0]["code"] == "SHORTS_COUNT_RANGE"
    err = engine.request("save_persona", yaml_text="not: valid")
    assert err["type"] == "error" and err["code"] == "E_PERSONA_INVALID"
    saved = engine.request("save_persona", yaml_text=p["yaml_text"])
    assert saved["type"] == "persona_saved" and len(saved["sha256"]) == 64
    again = engine.request("get_persona")
    assert again["is_default"] is False and again["source"] == "saved"
    a = engine.request("get_assets_map")
    assert a["type"] == "assets_map" and a["parsed"]["assets"]["meunyan_beat"]["mode"] == "insert_external"


def test_preview_text_is_confined_to_workspace(engine, tmp_path):
    engine.wait_for(lambda e: e["type"] == "hello", 20)
    root = tmp_path / "ws"
    root.mkdir()
    (root / "דוח.txt").write_text("שלום", encoding="utf-8")
    outside = tmp_path / "secret.txt"
    outside.write_text("x")
    engine.request("workspace_connect", path=str(root))
    assert engine.request("preview_text", path=str(root / "דוח.txt"))["content"] == "שלום"
    assert engine.request("preview_text", path=str(outside))["code"] == "E_PATH_POLICY"
    assert engine.request("preview_text", path=str(root / ".." / "secret.txt"))["code"] == "E_PATH_POLICY"


def test_heartbeat_flows(tmp_path):
    e = EngineProc({"PODCASTSTUDIO_HOME": str(tmp_path / "h")}, heartbeat=0.3)
    try:
        hb = e.wait_for(lambda ev: ev["type"] == "heartbeat", 10)
        assert hb["rss_mb"] > 0
    finally:
        e.close()


def test_start_job_is_non_blocking_and_cancellable_during_preflight(hebrew_project, tmp_path, tiny_model):
    e = EngineProc({"PODCASTSTUDIO_HOME": str(tmp_path / "h"), "PODCASTSTUDIO_ASR_MODEL": str(tiny_model)})
    try:
        e.wait_for(lambda ev: ev["type"] == "hello", 20)
        t0 = time.monotonic()
        cid = e.send("start_job", project_dir=str(hebrew_project), until_stage="transcribe",
                     settings={"preflight_settle_sec": 4})            # preflight will sleep ~4 s in the worker
        ack = e.wait_for(lambda ev: ev.get("re") == cid)
        assert ack["type"] == "ack" and time.monotonic() - t0 < 1.5
        t1 = time.monotonic()
        assert e.request("ping", timeout=2)["type"] == "pong" and time.monotonic() - t1 < 1.0
        busy = e.request("start_job", project_dir=str(hebrew_project))
        assert busy["type"] == "error" and busy["code"] == "E_BUSY"
        e.request("cancel")
        done = e.wait_for(lambda ev: ev["type"] in ("job_cancelled", "job_done", "error") and ev.get("job"), 15)
        assert done["type"] == "job_cancelled"
        lock = hebrew_project / ".studio" / ".lock"
        deadline = time.monotonic() + 3          # released in the worker's `finally`, just after the final event
        while lock.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not lock.exists()
    finally:
        e.close()


def test_cancel_during_asr_is_fast_and_leaves_no_orphans(hebrew_project, tmp_path, tiny_model):
    e = EngineProc({"PODCASTSTUDIO_HOME": str(tmp_path / "h"), "PODCASTSTUDIO_ASR_MODEL": str(tiny_model)})
    try:
        hello = e.wait_for(lambda ev: ev["type"] == "hello", 20)
        e.send("start_job", project_dir=str(hebrew_project), until_stage="transcribe",
               settings={"preflight_settle_sec": 0, "asr_chunk_sec": 30})
        e.wait_for(lambda ev: ev["type"] == "progress" and ev["stage"] == "transcribe", 120)
        engine = psutil.Process(hello["pid"])   # the venv launcher shim on Windows has a different pid
        assert any("asr_worker" in " ".join(c.cmdline()) for c in engine.children(recursive=True))
        t0 = time.monotonic()
        e.send("cancel")
        e.wait_for(lambda ev: ev["type"] == "job_cancelled", 10)
        assert time.monotonic() - t0 <= 2.0
        time.sleep(0.3)
        assert engine.children(recursive=True) == []
        assert e.request("ping")["type"] == "pong"
    finally:
        e.close()
