"""M18: video stills for the project card and the Review playlist; `/media` serves them; the importer keeps stars + reasons."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from podcast_engine import devserver
from podcast_engine.export import thumbs
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.workspace import profiles, projects
from podcast_engine.workspace import shorts_library as lib
from tests.unit.test_more_shorts import done_project  # noqa: F401  (fixture)

JPEG = b"\xff\xd8"
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")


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
