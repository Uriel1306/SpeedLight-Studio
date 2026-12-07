"""Second self-audit (30 questions): regression tests for what the audit found."""
from __future__ import annotations

import json
import re
from pathlib import Path

from test_auto_edit import FakeClient, persona, transcript

from podcast_engine import devserver as ds
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "backend" / "podcast_engine"


def test_api_keys_are_scrubbed_from_internal_errors_and_stderr(capsys, monkeypatch):
    out: list[dict] = []
    e = Engine(out.append)
    e.keys["gemini"] = "AIzaSyDUMMY-SECRET-KEY-1234"
    monkeypatch.setattr(e, "on_ping", lambda c: (_ for _ in ()).throw(RuntimeError("request failed: ?key=AIzaSyDUMMY-SECRET-KEY-1234")))
    e.handle(m.Ping(id="p"))
    blob = json.dumps(out) + capsys.readouterr().err
    assert "SECRET-KEY" not in blob and out[-1]["code"] == "E_INTERNAL" and "***" in blob


def test_every_command_the_ui_sends_exists_in_the_protocol_and_has_a_handler():
    sent: set[str] = set()
    for p in (ROOT / "frontend" / "src").rglob("*.ts*"):
        if ".test." in p.name or "generated" in p.parts or p.name == "protocol.ts":
            continue
        sent |= set(re.findall(r'engine\.send\(\{ type: "([a-z_]+)"', p.read_text(encoding="utf-8")))
        sent |= set(re.findall(r'send\(\{ type: "([a-z_]+)"', p.read_text(encoding="utf-8")))
        sent |= set(re.findall(r'request\(\{ type: "([a-z_]+)"', p.read_text(encoding="utf-8")))
    names = set(re.findall(r'type: Literal\["([a-z_]+)"\] = "', (PKG / "models" / "ipc.py").read_text(encoding="utf-8")))
    assert sent and sent <= names, sent - names
    for t in sent:
        assert hasattr(Engine, f"on_{t}"), t


def test_rust_forwarded_commands_match_the_python_models():
    rust = (ROOT / "frontend" / "src-tauri" / "src" / "commands.rs").read_text(encoding="utf-8")
    for body, model in (("list_models", m.ListModels), ("test_model", m.TestModel)):
        sent = set(re.findall(r'"(\w+)":', re.search(rf'"type": "{body}".*', rust).group(0))) - {"v", "type"}
        assert sent <= set(model.model_fields), (body, sent - set(model.model_fields))


def test_installer_config_is_self_contained_and_csp_lets_the_player_read_assets():
    conf = json.loads((ROOT / "frontend" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert conf["bundle"]["windows"]["webviewInstallMode"]["type"] in ("embedBootstrapper", "offlineInstaller")      # no WebView2 prerequisite
    csp = conf["app"]["security"]["csp"]
    assert re.search(r"connect-src[^;]*asset:", csp) and re.search(r"media-src[^;]*blob:", csp) and "'unsafe-eval'" not in csp
    assert set(conf["bundle"]["resources"]) == {"binaries/podcast_engine/", "binaries/ffmpeg/"}


def test_every_h264_site_is_yuv420p_and_ingest_conforms_to_cfr():
    for p in (PKG / "export" / "master_render.py", PKG / "export" / "preview.py", PKG / "export" / "assets_conform.py", PKG / "pipeline" / "ingest.py"):
        assert "yuv420p" in p.read_text(encoding="utf-8"), p.name
    ing = (PKG / "pipeline" / "ingest.py").read_text(encoding="utf-8")
    assert 'vsync_flag(), "cfr"' in ing and "+faststart" in ing
    assert "+faststart" in (PKG / "export" / "master_render.py").read_text(encoding="utf-8")


def test_a_stalled_sse_subscriber_is_cut_off_instead_of_silently_losing_events():
    hub = ds.Hub()
    q = hub.subscribe()
    for i in range(5001):
        hub.send({"type": "progress", "i": i})
    assert getattr(q, "dead", False) is True


def test_the_browser_cannot_issue_rust_only_commands():
    app = ds.App(0)
    app.command({"type": "set_api_keys", "id": "x", "gemini_api_key": "AIzaSyDUMMY-1234567"})
    assert app.engine.keys["gemini"] is None


def test_zero_shorts_requested_means_no_shorts_and_no_candidate_ask():
    p = persona(shorts={"min_count": 0, "max_count": 0})
    c = FakeClient()
    dec, warns = ae.run(transcript(), p, c)
    assert dec.shorts == [] and all("מועמדי קליפים" not in u for u in c.seen) and ae.ShortsPlan not in c.schemas


def test_a_review_nudge_flows_into_the_offset_map_and_every_nle_file_with_exact_frames(tmp_path):
    """Q3: +-1 word edits go through load_decisions -> offset map -> the four interchange files, all frame-exact."""
    from test_nle import PROJECT, SRC_FRAMES
    from test_optimize import PERSONA, transcript

    from podcast_engine.core import timebase as tb
    from podcast_engine.export import edl_markers, fcpxml_writer, nle_common as nc, otio_writer, xmeml_writer
    from podcast_engine.models.timeline import Decisions, Keep
    from podcast_engine.pipeline import review_data as rd
    from podcast_engine.pipeline.optimize import build_offset_map

    dec = Decisions(keeps=[Keep(id=f"K{i + 1:02d}", w_start=a, w_end=b, confidence="green") for i, (a, b) in enumerate([(10, 60), (100, 140)])])
    st = tmp_path / ".studio"
    st.mkdir()
    (st / "decisions.json").write_text(dec.model_dump_json(), encoding="utf-8")
    rd.write_overrides(st, {"edges": {"K02": {"start": 101, "end": 141}}}, dec, "k", 400)
    edited = rd.load_decisions(st, st / "decisions.json", "k")
    assert [(k.w_start, k.w_end) for k in edited.keeps] == [(10, 60), (101, 141)]
    rate = tb.Rate(50, 1)
    build = lambda d: build_offset_map(d, transcript(), rate, 50 * 300, "v.mp4", "a.wav", PERSONA, {})         # noqa: E731
    before, after = build(dec), build(edited)
    assert after.segments[-1].src_in == before.segments[-1].src_in + 25 and after.master_frames == before.master_frames      # one word = 0.5 s = 25 frames
    tl = nc.build(after, PROJECT, "Full_Podcast_Clean", SRC_FRAMES, (1920, 1080), 1)
    assert sum(e.length for e in tl.events) == after.master_frames == tl.frames
    assert [e.v_in for e in tl.events if e.kind == "source"][-1] == after.segments[-1].src_in
    assert b"%D7%A2%D7%95%D7%96%D7%A8" in xmeml_writer.write(tl) and b"file:///" in fcpxml_writer.write(tl)
    assert otio_writer.write(tl) and edl_markers.write(tl)
