"""M18: video stills for the project card and the Review playlist; `/media` serves them; the importer keeps stars + reasons."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import BaseModel

from podcast_engine.core.errors import EngineError

from podcast_engine import devserver
from podcast_engine.export import thumbs
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.workspace import profiles, projects
from podcast_engine.workspace import shorts_library as lib
from tests.unit.test_more_shorts import done_project  # noqa: F401  (fixture)

JPEG = b"\xff\xd8"
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")


@pytest.fixture(autouse=True)
def _unlimited_budget():
    """These tests exercise the Gemini call path itself: the default ₪0 cap (free models only) is covered in test_budget.py."""
    from podcast_engine.intelligence import budget

    budget.set_cap(None)



@pytest.fixture()
def clip(tmp_path) -> Path:
    """A 4 s 320x180 test pattern inside a Hebrew folder (the real paths are Hebrew)."""
    d = tmp_path / "פרק בדיקה"
    d.mkdir()
    v = d / "וידאו.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=4",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    return v


@needs_ffmpeg
def test_project_still_is_one_jpeg_frame_written_atomically(clip, tmp_path):
    studio = tmp_path / "proj" / ".studio"
    assert thumbs.project_thumb(studio, clip, 4.0)
    out = studio / thumbs.PROJECT_THUMB
    assert out.read_bytes()[:2] == JPEG
    assert not list(studio.glob("*.partial*"))                                   # nothing half-written is left behind
    assert thumbs.project_thumb_rel(tmp_path / "proj") == ".studio/thumb.jpg"


@needs_ffmpeg
def test_short_stills_are_named_by_number_and_pruned_on_a_new_decide(clip, tmp_path):
    studio = tmp_path / "proj" / ".studio"
    done = thumbs.short_thumbs(studio, clip, [("Short_01", 0.5, 2.5), ("Short_02", 1.0, 3.5), ("bad id", 0, 1)])
    assert done == ["Short_01", "Short_02"]
    assert sorted(p.name for p in (studio / "thumbs").iterdir()) == ["short_01.jpg", "short_02.jpg"]
    thumbs.short_thumbs(studio, clip, [("Short_02", 1.0, 3.5)], prune=True)
    assert sorted(p.name for p in (studio / "thumbs").iterdir()) == ["short_02.jpg"]
    assert thumbs.short_thumb_rel(tmp_path / "proj", "Short_02") == ".studio/thumbs/short_02.jpg"
    assert thumbs.short_thumb_rel(tmp_path / "proj", "Short_01") is None


@needs_ffmpeg
def test_a_seek_past_the_end_or_a_missing_video_is_not_an_error(clip, tmp_path):
    out = tmp_path / "x" / "t.jpg"
    assert thumbs.make_thumb(clip, 60.0, out) is False and not out.exists()
    assert thumbs.make_thumb(tmp_path / "אין.mp4", 1.0, out) is False and not out.exists()


def test_the_project_list_and_the_review_payload_carry_the_still_paths(done_project):  # noqa: F811
    assert projects.summarize(done_project).thumbnail_path is None             # an older project: the UI shows its placeholder
    studio = projects.studio(done_project)
    (studio / "thumb.jpg").write_bytes(JPEG + b"x")
    assert projects.summarize(done_project).thumbnail_path == ".studio/thumb.jpg"
    out: list[dict] = []
    e = Engine(out.append)
    e.on_get_review(m.GetReview(id="r", project_dir=str(done_project)))
    assert out[-1]["shorts"][0]["id"] == "Short_01" and out[-1]["shorts"][0]["thumbnail_path"] is None
    (studio / "thumbs").mkdir()
    (studio / "thumbs" / "short_01.jpg").write_bytes(JPEG + b"x")
    e.on_get_review(m.GetReview(id="r2", project_dir=str(done_project)))
    ev = out[-1]
    assert ev["shorts"][0]["thumbnail_path"] == ".studio/thumbs/short_01.jpg"
    m.ReviewDataEv.model_validate(ev)                                            # still a valid event


def test_the_dev_media_endpoint_serves_stills_only_inside_the_workspace(tmp_path):
    ws = tmp_path / "סביבת עבודה"
    (ws / "פרק" / ".studio").mkdir(parents=True)
    still = ws / "פרק" / ".studio" / "thumb.jpg"
    still.write_bytes(JPEG)
    assert devserver.media_path(str(still), [ws]) == still.resolve()
    outside = tmp_path / "other.jpg"
    outside.write_bytes(JPEG)
    assert devserver.media_path(str(outside), [ws]) is None
    assert devserver.MEDIA_TYPES[".jpg"] == "image/jpeg"


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTSTUDIO_HOME", str(tmp_path / "app"))
    from podcast_engine.core import paths

    paths.app_dirs().ensure()
    return tmp_path


def test_each_imported_short_keeps_its_own_stars_and_reason_in_metadata_and_the_persona(home):
    words = [{"text": "שלום", "start": 0.0, "end": 0.3, "prob": 0.9}]
    made = []
    for name, rating, reason in (("עבד", 5, "פתיח חזק בשנייה הראשונה"), ("לא עבד", 2, "איטי מדי בהתחלה")):
        v = home / f"{name}.mp4"
        v.write_bytes(b"x")
        made.append(lib.import_one(m.ShortSource(source=str(v), display_name=name, rating=rating, reason=reason).model_dump(exclude_unset=True),
                                   transcriber=lambda *a: (words, 9.0)))
    for it, (rating, reason) in zip(made, ((5, "פתיח חזק בשנייה הראשונה"), (2, "איטי מדי בהתחלה"))):
        meta = json.loads((lib.lib_dir() / it["id"] / "metadata.json").read_text(encoding="utf-8"))
        assert (meta["rating"], meta["reason"]) == (rating, reason)
    root = home / "ws"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק")
    shots = {e.library_id: e for e in profiles.load_persona(pdir).persona.few_shot if e.library_id}
    good, bad = shots[made[0]["id"]], shots[made[1]["id"]]
    assert (good.rating, good.is_good, good.why_it_worked) == (5, True, "פתיח חזק בשנייה הראשונה")
    assert (bad.rating, bad.is_good, bad.why_it_failed) == (2, False, "איטי מדי בהתחלה")
    lib.update_item(made[1]["id"], {"rating": 4, "reason": "בעצם עבד"})          # still editable on the saved card
    meta = json.loads((lib.lib_dir() / made[1]["id"] / "metadata.json").read_text(encoding="utf-8"))
    assert (meta["rating"], meta["reason"], meta["is_good"]) == (4, "בעצם עבד", True)


# ----------------------------------------------------------------------------- Gemini errors: real classification, safety, logs
def _gemini(monkeypatch, generate):
    import sys, types
    from podcast_engine.intelligence import llm_client as lc

    seen: list[dict] = []

    class Models:
        def generate_content(self, **kw):
            seen.append(kw)
            return generate(kw, len(seen))

    class Client:
        models = Models()

    c = lc.GeminiClient(allow_cloud=True, api_key="AIzaSyFAKEKEYFAKEKEY1234567890", model="models/gemini-2.5-flash", sleep=lambda s: None)
    monkeypatch.setattr(c, "_client", lambda: Client())
    return c, seen


class Resp:
    def __init__(self, text="{}", block=None, finish=None):
        N = type("E", (), {})
        self.text = text
        self.prompt_feedback = type("P", (), {"block_reason": type("B", (), {"name": block})() if block else None, "safety_ratings": []})()
        self.candidates = [type("C", (), {"finish_reason": type("F", (), {"name": finish})() if finish else None, "safety_ratings": []})()]


class Out(BaseModel):
    ok: bool = True



def test_gemini_call_uses_a_bare_model_id_json_schema_and_block_none_on_every_category(monkeypatch):
    c, seen = _gemini(monkeypatch, lambda kw, n: Resp('{"ok": true}'))
    assert c.generate("sys", "user", Out, cache=False).ok
    kw = seen[0]
    assert kw["model"] == "gemini-2.5-flash"                                     # `models/` prefix stripped
    cfg = kw["config"]
    assert cfg.response_mime_type == "application/json" and cfg.response_schema["title"] == "Out"
    got = {s.category.name if hasattr(s.category, "name") else str(s.category): str(getattr(s.threshold, "name", s.threshold)) for s in cfg.safety_settings}
    assert set(got) == set(c.SAFETY_CATEGORIES) and set(got.values()) == {"BLOCK_NONE"}


def test_only_an_explicit_block_is_a_refusal_and_it_carries_the_reason(monkeypatch):
    c, _ = _gemini(monkeypatch, lambda kw, n: Resp("", block="PROHIBITED_CONTENT"))
    with pytest.raises(EngineError) as e:
        c.generate("s", "u", Out, cache=False)
    assert e.value.code == "E_API_REFUSAL" and e.value.details["block_reason"] == "PROHIBITED_CONTENT"
    c2, _ = _gemini(monkeypatch, lambda kw, n: Resp("", finish="SAFETY"))
    with pytest.raises(EngineError) as e2:
        c2.generate("s", "u", Out, cache=False)
    assert e2.value.code == "E_API_REFUSAL" and e2.value.details["block_reason"] == "SAFETY"
    c3, _ = _gemini(monkeypatch, lambda kw, n: Resp("", finish="MAX_TOKENS"))        # empty for another reason: NOT a refusal
    with pytest.raises(EngineError) as e3:
        c3.generate("s", "u", Out, cache=False)
    assert e3.value.code == "E_API_UNEXPECTED" and "MAX_TOKENS" in e3.value.details["technical"]


@pytest.mark.parametrize("status,msg,code", [(400, "API key not valid. Please pass a valid API key.", "E_API_AUTH"), (403, "forbidden", "E_API_AUTH"),
                                             (404, "model not found", "E_API_MODEL_UNAVAILABLE"), (400, "bad thing", "E_API_BAD_REQUEST")])
def test_sdk_http_errors_are_never_mislabelled_as_refusals(monkeypatch, status, msg, code):
    class ClientError(Exception):
        pass

    def boom(kw, n):
        e = ClientError(msg)
        e.code = status
        raise e
    c, _ = _gemini(monkeypatch, boom)
    with pytest.raises(EngineError) as e:
        c.generate("s", "u", Out, cache=False)
    assert e.value.code == code and e.value.code != "E_API_REFUSAL"
    assert "AIzaSyFAKEKEY" not in e.value.to_payload()["technical_detail"]
    assert e.value.to_payload()["error_code"] == code


def test_a_rejected_schema_is_retried_once_with_the_schema_in_the_prompt(monkeypatch, capsys):
    class ClientError(Exception):
        code = 400

    def gen(kw, n):
        if n == 1:
            raise ClientError("Invalid JSON payload: unknown field additionalProperties in response_schema")
        return Resp('{"ok": true}')
    c, seen = _gemini(monkeypatch, gen)
    assert c.generate("sys", "u", Out, cache=False).ok and len(seen) == 2
    assert seen[1]["config"].response_schema is None and "JSON schema" in seen[1]["config"].system_instruction
    err = capsys.readouterr().err
    assert "[llm]" in err and "gemini request" in err and "schema rejected" in err and "AIzaSyFAKEKEY" not in err


def test_a_socket_error_is_a_network_error_with_the_real_cause_and_a_scrubbed_traceback(monkeypatch, capsys):
    class SSLError(Exception):
        pass
    c, _ = _gemini(monkeypatch, lambda kw, n: (_ for _ in ()).throw(SSLError("handshake failed key=AIzaSyFAKEKEYFAKEKEY1234567890")))
    c.max_retries = 1
    with pytest.raises(EngineError) as e:
        c.generate("s", "u", Out, cache=False)
    p = e.value.to_payload()
    assert p["code"] == "E_API_NETWORK" and "SSLError" in p["message_he"] and "SSLError" in p["technical_detail"]
    assert "AIzaSyFAKEKEY" not in p["technical_detail"] and "AIzaSyFAKEKEY" not in capsys.readouterr().err
    c2, _ = _gemini(monkeypatch, lambda kw, n: (_ for _ in ()).throw(TypeError("weird sdk bug")))
    with pytest.raises(EngineError) as e2:
        c2.generate("s", "u", Out, cache=False)
    assert e2.value.code == "E_API_UNEXPECTED"                                  # a bug is not "no internet"


def test_a_failed_stage_names_the_stage_and_carries_technical_detail():
    from podcast_engine.core.errors import EngineError as E
    p = E("E_API_NETWORK", details={"technical": "ConnectionError: boom"}).to_payload()
    assert p["error_code"] == "E_API_NETWORK" and p["message_he"] == p["he_message"] and p["technical_detail"] == "ConnectionError: boom"


def test_submit_review_reads_the_real_transcript_json(done_project):  # noqa: F811
    state = projects.load_state(done_project)
    assert state.stages["transcribe"].artifacts.get("transcript")               # the NameError only fired when a transcript existed
    out: list[dict] = []
    Engine(out.append).on_submit_review(m.SubmitReview(id="s", review={"project_dir": str(done_project), "drop_keeps": [], "drop_shorts": []}))
    assert out[-1]["type"] == "ack"


def test_rolling_captions_are_short_one_or_two_line_cues():
    from fractions import Fraction as F

    from podcast_engine.export import captions_writer as cw

    words = [(F(i, 3), F(i + 1, 3), w, 0) for i, w in enumerate(("זה משפט ארוך מאוד שמדבר על כל מיני דברים שונים ומשונים בלי הפסקה אחת ויוצא החוצה").split())]
    cues = cw.build_cues(words)
    assert len(cues) >= 3
    for a, b, lines in cues:
        assert 1 <= len(lines) <= 2 and len(" ".join(lines)) <= cw.CUE_MAX_CHARS + 12   # a single over-long word may exceed
        assert float(b - a) <= cw.CUE_MAX_SEC + 1.5
    assert " ".join(" ".join(c[2]) for c in cues).split() == [w[2] for w in words]      # no word lost or reordered


def test_dev_media_answers_a_range_with_at_most_2mb(tmp_path):
    assert devserver.RANGE_CAP == 2 * 1024 * 1024 and devserver.CHUNK >= 1024 * 1024


def test_edit_sheet_is_the_hebrew_rough_cut_format():
    from types import SimpleNamespace as NS

    from podcast_engine.export import edit_sheet as es

    words = [NS(text=t, start=float(i * 10), end=float(i * 10 + 5)) for i, t in enumerate("אחד שניים שלושה ארבעה חמישה שישה שבעה שמונה תשעה עשרה".split())]
    words[8].start, words[9].end = 3600 + 614.0, 3600 + 700.0                       # 01:10:14 .. 01:11:40
    tr = NS(words=words)
    keeps = [NS(id="K1", w_start=0, w_end=5, tags=[]), NS(id="K2", w_start=8, w_end=9, tags=["sponsor"]), NS(id="K3", w_start=6, w_end=7, tags=[])]
    out = es.render("למי אכפת – פרק 81", keeps, tr, drop={"K3"})
    assert out.splitlines()[:3] == ["למי אכפת – פרק 81", "עריכה מהראף", ""]
    assert "להיכנס 00:00 ״אחד שניים שלושה ארבעה״" in out
    assert "לצאת 00:55 אחרי ״שלושה ארבעה חמישה שישה״" in out
    assert "חסות\nלהיכנס 01:10:14 ״תשעה עשרה״" in out and "לצאת 01:11:40 אחרי ״תשעה עשרה״" in out
    assert "K3" not in out and "שבעה" not in out                                      # dropped keep is not listed
    assert out.rstrip().endswith("סגיר 💌")
    assert es.clock(59.9) == "00:59" and es.clock(3600) == "01:00:00"
