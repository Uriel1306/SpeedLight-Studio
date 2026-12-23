"""Global Shorts library: URL safety, yt-dlp errors, persistent folders, rename/update/delete, persona sync, IPC."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.core.procs import Result
from podcast_engine.models.persona import validate_persona_text
from podcast_engine.workspace import shorts_library as lib

EXAMPLE = (Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")


_real_assert = lib.assert_public_host


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    monkeypatch.setattr(lib, "assert_public_host", lambda url, resolver=None: None)
    monkeypatch.setattr(lib, "resolve_redirects", lambda url, *a, **k: url)             # never touch the network in unit tests


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(tmp_path / "app"))
    from podcast_engine.core import paths

    paths.app_dirs().ensure()
    return tmp_path


WORDS = [{"text": t, "start": i * 0.4, "end": i * 0.4 + 0.3, "prob": 0.9} for i, t in enumerate("שלום לכולם היום נדבר על דבר מפתיע ממש.".split())]


def fake_asr(video, work, cancel):
    assert video.name == "video.mp4" and video.is_file()
    return list(WORDS), 12.0


def fake_dl(url, dest, cancel):
    (dest / "video.mp4").write_bytes(b"\x00video")
    return {"title": "כותרת מטיקטוק", "view_count": 1234, "uploader": "someone", "secret": "dropped"}


def local_mp4(tmp_path, name="סרטון (1).mp4"):
    p = tmp_path / name
    p.write_bytes(b"\x00local")
    return str(p)


@pytest.mark.parametrize("bad", ["", "ftp://x.com/a", "file:///etc/passwd", "javascript:alert(1)", "http://localhost/a", "http://127.0.0.1/a",
                                 "https://192.168.1.5/x", "http://[::1]/x", "https://user:pw@tiktok.com/x", "https://a.com/\x00", "https://" + "a" * 3000,
                                 "https://tiktok.com/a b", "http://foo.local/x", "http://2130706433/", "http://127.1/", "http://0x7f.0.0.1/", "http://0177.0.0.1/", "http://localhost./a",
                                 "\\\\server\\share\\x.mp4", "//server/share/x.mp4"])
def test_unsafe_sources_are_rejected(bad):
    with pytest.raises(EngineError) as ei:
        lib.classify_source(bad)
    assert ei.value.code in ("E_INVALID_ARGUMENT",)


def test_good_sources(tmp_path):
    assert lib.classify_source("https://vt.tiktok.com/ZSsTXmYpe/") == ("url", "https://vt.tiktok.com/ZSsTXmYpe/")
    assert lib.classify_source(local_mp4(tmp_path))[0] == "file"
    assert lib.platform_of("https://vt.tiktok.com/x") == "tiktok" and lib.platform_of("https://youtu.be/x") == "youtube"
    with pytest.raises(EngineError) as ei:
        lib.classify_source(str(tmp_path / "x.exe"))
    assert ei.value.code == "E_UNSUPPORTED_MEDIA"
    with pytest.raises(EngineError) as ei:
        lib.classify_source(str(tmp_path / "missing.mp4"))
    assert ei.value.code == "E_SOURCE_NOT_FOUND"


def test_ytdlp_missing_and_blocked(monkeypatch, tmp_path):
    monkeypatch.setattr(lib.shutil, "which", lambda n: None)
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", lambda n: None)
    with pytest.raises(EngineError) as ei:
        lib.ytdlp_cmd()
    assert ei.value.code == "E_YTDLP_MISSING" and "MP4" in ei.value.he_message
    monkeypatch.setattr(lib, "ytdlp_cmd", lambda: ["yt-dlp"])
    monkeypatch.setattr(lib, "find_tool", lambda n: "C:/ff/ffmpeg.exe")
    seen = {}

    def blocked(cmd, **k):
        seen["cmd"] = cmd
        return Result(1, b"", b"ERROR: HTTP Error 403: Forbidden")
    with pytest.raises(EngineError) as ei:
        lib.download_url("https://vt.tiktok.com/ZSsTXmYpe/", tmp_path, runner=blocked)
    assert ei.value.code == "E_DOWNLOAD_BLOCKED" and ei.value.details["blocked_hint"] is True
    cmd = seen["cmd"]
    assert cmd[-2:] == ["--", "https://vt.tiktok.com/ZSsTXmYpe/"] and "--no-playlist" in cmd and "--no-config" in cmd   # one argv element after `--`, never a shell


def test_ytdlp_cmd_frozen_and_dev_resolution(monkeypatch, tmp_path):
    import importlib.util
    import sys

    monkeypatch.delenv("PODCASTSTUDIO_YTDLP", raising=False)
    monkeypatch.setattr(lib.shutil, "which", lambda n: None)
    monkeypatch.setattr(importlib.util, "find_spec", lambda n: object() if n == "yt_dlp" else None)

    # Non-frozen: invokes our worker subcommand (injects truststore TLS)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert lib.ytdlp_cmd() == [sys.executable, "-m", "podcast_engine", "yt-dlp"]

    # Frozen without external yt-dlp.exe: re-enters the frozen exe with `yt-dlp`
    bin_dir = tmp_path / "binaries" / "podcast_engine"
    bin_dir.mkdir(parents=True)
    exe = bin_dir / "podcast_engine.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert lib.ytdlp_cmd() == [str(exe), "yt-dlp"]

    # Frozen with adjacent yt-dlp.exe: external override wins
    ext = bin_dir / "yt-dlp.exe"
    ext.write_bytes(b"")
    assert lib.ytdlp_cmd() == [str(ext)]

    # Frozen with neither yt-dlp.exe nor bundled yt_dlp: raises E_YTDLP_MISSING
    ext.unlink()
    monkeypatch.setattr(importlib.util, "find_spec", lambda n: None)
    with pytest.raises(EngineError) as ei:
        lib.ytdlp_cmd()
    assert ei.value.code == "E_YTDLP_MISSING"


def test_ytdlp_subcommand_writes_string_system_exit_to_stderr(monkeypatch, capsys):
    import sys
    import types
    from podcast_engine import __main__ as entry

    fake = types.ModuleType("yt_dlp")
    fake.main = lambda args: (_ for _ in ()).throw(SystemExit("ERROR: boom"))
    monkeypatch.setitem(sys.modules, "yt_dlp", fake)
    rc = entry.main(["yt-dlp", "--version"])
    assert rc == 1
    assert "ERROR: boom" in capsys.readouterr().err


def test_download_ok_uses_a_list_argv_and_parses_json(monkeypatch, tmp_path):
    monkeypatch.setattr(lib, "ytdlp_cmd", lambda: ["yt-dlp"])
    monkeypatch.setattr(lib, "find_tool", lambda n: "C:/ff/ffmpeg.exe")

    def ok(cmd, **k):
        assert isinstance(cmd, list)
        (tmp_path / "video.mp4").write_bytes(b"v")
        return Result(0, json.dumps({"title": "T", "view_count": 5}).encode(), b"")
    assert lib.download_url("https://x.com/a;rm -rf /", tmp_path, runner=ok)["title"] == "T"


def test_import_creates_the_persistent_folder_and_index(home, tmp_path):
    meta = lib.import_one({"source": "https://vt.tiktok.com/ZSsTXmYpe/", "is_good": True, "note": "פתיח חזק"}, transcriber=fake_asr, downloader=fake_dl)
    d = lib.lib_dir() / meta["id"]
    assert meta["id"] == "short_001" and meta["platform"] == "tiktok" and meta["display_name"] == "כותרת מטיקטוק"
    assert (d / "video.mp4").is_file() and (d / "metadata.json").is_file() and (d / "transcript.json").is_file()
    m = json.loads((d / "metadata.json").read_text(encoding="utf-8"))
    assert m["stats"] == {"view_count": 1234, "uploader": "someone"} and m["hook"].startswith("שלום") and m["reason"] == "פתיח חזק" and m["rating"] == 5
    tr = json.loads((d / "transcript.json").read_text(encoding="utf-8"))
    assert tr["words"][0]["text"] == "שלום" and tr["sentences"]
    idx = json.loads((lib.lib_dir() / "index.json").read_text(encoding="utf-8"))
    assert [i["id"] for i in idx["items"]] == ["short_001"]
    local = lib.import_one({"source": local_mp4(tmp_path), "is_good": False, "display_name": "  שורט   חלש "}, transcriber=fake_asr)
    assert local["id"] == "short_002" and local["display_name"] == "שורט חלש" and local["platform"] == "local" and local["source_url"] is None
    assert not [p for p in lib.lib_dir().iterdir() if p.name.startswith(".import-")]            # no temp folders left


def test_failed_import_leaves_nothing_behind(home, tmp_path):
    def boom(*a):
        raise EngineError("E_NO_AUDIO")
    with pytest.raises(EngineError):
        lib.import_one({"source": local_mp4(tmp_path)}, transcriber=boom)
    assert not any(lib.lib_dir().iterdir()) and lib.read_items() == []


def test_update_delete_and_persona_sync(home, tmp_path):
    persona = home / "app" / "profiles" / "editorial_persona.yaml"
    a = lib.import_one({"source": local_mp4(tmp_path, "a.mp4"), "is_good": True, "display_name": "טוב"}, transcriber=fake_asr)
    b = lib.import_one({"source": local_mp4(tmp_path, "b.mp4"), "is_good": False, "display_name": "רע", "note": "איטי מדי"}, transcriber=fake_asr)
    assert lib.sync_persona(persona, lambda: EXAMPLE)
    text = persona.read_text(encoding="utf-8")
    p, errs = validate_persona_text(text)
    assert p and not errs and "# 5 = best Hebrew accuracy" in text                                  # comments survive
    lib_entries = {e.library_id: e for e in p.few_shot if e.library_id}
    assert set(lib_entries) == {a["id"], b["id"]} and lib_entries[a["id"]].is_good and not lib_entries[b["id"]].is_good
    assert lib_entries[b["id"]].why_it_failed == "איטי מדי" and lib_entries[a["id"]].why_it_worked and lib_entries[b["id"]].rating == 2
    manual = [e for e in p.few_shot if not e.library_id]
    lib.update_item(a["id"], {"display_name": "שם חדש", "rating": 1, "reason": "ארוך מדי"})
    m = json.loads((lib.lib_dir() / a["id"] / "metadata.json").read_text(encoding="utf-8"))
    assert m["display_name"] == "שם חדש" and m["is_good"] is False and m["rating"] == 1 and m["reason"] == "ארוך מדי"
    lib.sync_persona(persona, lambda: EXAMPLE)
    p2, _ = validate_persona_text(persona.read_text(encoding="utf-8"))
    assert {e.library_id: e.is_good for e in p2.few_shot if e.library_id} == {a["id"]: False, b["id"]: False}
    assert [e for e in p2.few_shot if not e.library_id] == manual                                  # hand-written examples are never touched
    lib.delete_item(b["id"])
    assert not (lib.lib_dir() / b["id"]).exists()
    lib.sync_persona(persona, lambda: EXAMPLE)
    p3, _ = validate_persona_text(persona.read_text(encoding="utf-8"))
    assert [e.library_id for e in p3.few_shot if e.library_id] == [a["id"]]
    assert [i["id"] for i in json.loads((lib.lib_dir() / "index.json").read_text(encoding="utf-8"))["items"]] == [a["id"]]
    for bad in ("../x", "short_1", "..", "short_001/../../x"):
        with pytest.raises(EngineError):
            lib.delete_item(bad)
    with pytest.raises(EngineError):
        lib.update_item(a["id"], {"source_url": "x"})


def test_persona_sync_changes_the_decide_cache_input(home, tmp_path):
    persona = home / "app" / "profiles" / "editorial_persona.yaml"
    before = None
    lib.sync_persona(persona, lambda: EXAMPLE)
    before = persona.read_bytes()
    lib.import_one({"source": local_mp4(tmp_path), "display_name": "x"}, transcriber=fake_asr)
    lib.sync_persona(persona, lambda: EXAMPLE)
    assert persona.read_bytes() != before                  # decide's cache key hashes this file (decide.cache_key -> _fsha(persona))


def test_media_path_allows_the_library_only_inside_it(home, tmp_path):
    from podcast_engine import devserver as ds

    meta = lib.import_one({"source": local_mp4(tmp_path)}, transcriber=fake_asr)
    vid = lib.lib_dir() / meta["id"] / "video.mp4"
    assert ds.media_path(str(vid), []) == vid.resolve()
    assert ds.media_path(str(lib.lib_dir() / meta["id"] / ".." / ".." / "x.mp4"), []) is None
    assert ds.media_path(str(lib.lib_dir() / meta["id"] / "metadata.json"), []) is None               # only media types
    other = tmp_path / "outside.mp4"
    other.write_bytes(b"x")
    assert ds.media_path(str(other), []) is None


def test_ipc_import_cycle_progress_errors_and_busy(home, tmp_path, monkeypatch):
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as mi

    monkeypatch.setattr(lib, "transcribe_clip", fake_asr)
    monkeypatch.setattr(lib, "download_url", lambda url, dest, cancel: (_ for _ in ()).throw(EngineError("E_DOWNLOAD_BLOCKED")))
    out: list[dict] = []
    eng = Engine(out.append)
    eng.handle(mi.ImportShortExamples(id="i0", items=[mi.ShortSource(source="ftp://x")]))
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_INVALID_ARGUMENT"                        # validated before anything starts
    eng.handle(mi.ImportShortExamples(id="i1", items=[mi.ShortSource(source=local_mp4(tmp_path), is_good=True, display_name="א"),
                                                      mi.ShortSource(source="https://vt.tiktok.com/ZSsTXmYpe/", is_good=False)]))
    eng._import[1].join(20)
    done = [e for e in out if e["type"] == "short_import_done"][-1]
    assert done["imported"] == ["short_001"] and done["failed"][0]["code"] == "E_DOWNLOAD_BLOCKED" and done["failed"][0]["he_message"]
    assert [e["index"] for e in out if e["type"] == "short_import_progress"][:2] == [1, 1] and any("נשמר בספרייה" in e["text_he"] for e in out if e["type"] == "short_import_progress")
    lst = [e for e in out if e["type"] == "short_examples"][-1]
    assert [i["id"] for i in lst["items"]] == ["short_001"]
    eng.handle(mi.UpdateShortExample(id="u", short_id="short_001", fields={"display_name": "שם"}))
    assert [e for e in out if e["type"] == "short_examples"][-1]["items"][0]["display_name"] == "שם"
    persona_text = (home / "app" / "profiles" / "editorial_persona.yaml").read_text(encoding="utf-8")
    assert "short_001" in persona_text                                                                  # every project inherits it
    eng.handle(mi.DeleteShortExample(id="d", short_id="short_001"))
    assert [e for e in out if e["type"] == "short_examples"][-1]["items"] == []
    eng.handle(mi.UpdateShortExample(id="u2", short_id="short_999", fields={"display_name": "x"}))
    assert out[-1]["code"] == "E_INVALID_ARGUMENT"


def test_ai_distillation_is_optional_and_never_loses_the_short(home, tmp_path):
    class Client:
        def generate(self, system, user, schema, *, cache=True):
            assert "תמלול" in user and "JSON" in system
            return schema(why="פתיח חזק ושאלה בשנייה הראשונה", rules=["  פתח בשאלה ", "קצר", "", "a", "b", "c"])

    ins = lib.distill(Client(), "טקסט", True, "")
    assert ins.rules[0] == "פתח בשאלה" and len(ins.rules) <= 5
    m = lib.import_one({"source": local_mp4(tmp_path), "is_good": True}, transcriber=fake_asr, ai=lambda t, g, n: ins)
    assert m["reason"] == "פתיח חזק ושאלה בשנייה הראשונה" and m["suggested_rules"][0] == "פתח בשאלה"
    m2 = lib.import_one({"source": local_mp4(tmp_path, "z.mp4"), "is_good": False}, transcriber=fake_asr, ai=lambda t, g, n: None)
    assert m2["reason"] == "" and m2["suggested_rules"] == []


def test_dns_names_pointing_at_private_addresses_are_blocked():
    import socket

    def fake(addr):
        return lambda host, port: [(socket.AF_INET, 0, 0, "", (addr, 0))]
    for bad in ("127.0.0.1", "169.254.169.254", "10.0.0.5", "100.64.0.1"):
        with pytest.raises(EngineError):
            _real_assert("https://x.127.0.0.1.nip.io/a", fake(bad))
    _real_assert("https://vt.tiktok.com/a", fake("93.184.216.34"))


def test_cancel_keeps_what_was_saved_and_start_job_waits_for_an_import(home, tmp_path, monkeypatch):
    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as mi

    gate = threading.Event()

    def slow(video, work, cancel):
        if video.parent.name and gate.is_set():
            cancel.cancel()
        gate.set()
        return fake_asr(video, work, cancel)
    monkeypatch.setattr(lib, "transcribe_clip", slow)
    out: list[dict] = []
    eng = Engine(out.append)
    eng.handle(mi.ImportShortExamples(id="c", items=[mi.ShortSource(source=local_mp4(tmp_path, "1.mp4")), mi.ShortSource(source=local_mp4(tmp_path, "2.mp4")),
                                                     mi.ShortSource(source=local_mp4(tmp_path, "3.mp4"))]))
    eng._import[1].join(20)
    done = [e for e in out if e["type"] == "short_import_done"][-1]
    assert done["imported"]                                                                              # saved items are reported and synced
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_CANCELLED"
    assert "short_001" in (home / "app" / "profiles" / "editorial_persona.yaml").read_text(encoding="utf-8")
    eng._import = (eng._import[0], threading.Thread(target=lambda: time.sleep(0.5)))
    eng._import[1].start()
    eng.handle(mi.StartJob(id="s", project_dir=str(tmp_path)))
    assert out[-1]["code"] in ("E_BUSY", "E_WORKSPACE_NOT_FOUND")


def test_unique_names_stars_and_the_prompt_selection(home, tmp_path):
    a = lib.import_one({"source": local_mp4(tmp_path, "1.mp4"), "display_name": "פתיח", "rating": 5}, transcriber=fake_asr)
    b = lib.import_one({"source": local_mp4(tmp_path, "2.mp4"), "display_name": " פתיח ", "rating": 1, "reason": "משעמם"}, transcriber=fake_asr)
    c = lib.import_one({"source": local_mp4(tmp_path, "3.mp4"), "display_name": "פתיח", "rating": 3}, transcriber=fake_asr)
    assert [a["display_name"], b["display_name"], c["display_name"]] == ["פתיח", "פתיח (2)", "פתיח (3)"]
    with pytest.raises(EngineError) as ei:
        lib.update_item(c["id"], {"display_name": "פתיח (2)"})                       # manual rename onto an existing name
    assert ei.value.code == "E_DUPLICATE_NAME" and "בחרו שם אחר" in ei.value.he_message
    lib.update_item(c["id"], {"display_name": "פתיח (3)"})                           # keeping its own name is fine
    for bad in (0, 6, True, "5", 2.5):
        with pytest.raises(EngineError):
            lib.update_item(c["id"], {"rating": bad})
    # 3 stars teach nothing: only 4-5 and 1-2 reach the prompt, with their stars and the editor's words
    from podcast_engine.workspace import profiles

    got = {e.library_id: e for e in profiles.library_few_shot()}
    assert set(got) == {a["id"], b["id"]} and got[a["id"]].rating == 5 and got[b["id"]].why_it_failed == "משעמם" and not got[b["id"]].is_good
    from podcast_engine.intelligence.auto_edit import persona_block

    p = validate_persona_text(EXAMPLE)[0]
    p.few_shot = list(got.values())
    assert "דירוג העורכת: 5 מתוך 5" in persona_block(p) and "דירוג העורכת: 1 מתוך 5" in persona_block(p) and "משעמם" in persona_block(p)


def test_older_items_without_a_rating_still_load(home, tmp_path):
    d = lib.lib_dir() / "short_007"
    d.mkdir(parents=True)
    (d / "metadata.json").write_text(json.dumps({"id": "short_007", "display_name": "ישן", "is_good": False, "why_it_failed": "איטי", "hook": "x", "duration_sec": 20}, ensure_ascii=False), encoding="utf-8")
    it = lib.read_items()[0]
    assert it["rating"] == 2 and it["is_good"] is False and it["reason"] == "איטי"


def test_library_ai_resolves_model_without_name_error(home, monkeypatch):
    from podcast_engine.intelligence import llm_client
    from podcast_engine.ipc.handlers import Engine

    resolved: list[str] = []

    routed: list[bool] = []

    class DummyClient:
        model = ""

        def configure_routing(self, paid_allowed):
            routed.append(paid_allowed)

    monkeypatch.setattr(llm_client, "make_client", lambda *a, **k: DummyClient())
    monkeypatch.setattr(llm_client, "resolve_model", lambda model, client: (resolved.append("ok"), "gemini-2.5-flash")[1])
    monkeypatch.setattr(lib, "distill", lambda client, text, good, note: {"model": client.model, "good": good})

    eng = Engine(lambda _ev: None)
    eng.keys["gemini"] = "AIza-test-key"
    ai = eng._library_ai(True)
    assert ai is not None and resolved == ["ok"] and routed == [False]      # Free AI default: the budget gate is wired and says free-only
    assert ai("טקסט", True, "הערה") == {"model": "gemini-2.5-flash", "good": True}
