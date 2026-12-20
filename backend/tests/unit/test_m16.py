"""M16: a raw video picked from anywhere is copied into <project>/input/ (progress, free-disk check, atomic, cancel-safe)."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from podcast_engine.core import paths
from podcast_engine.core.errors import Cancelled, EngineError
from podcast_engine.core.procs import CancelToken
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.workspace import projects


@pytest.fixture()
def proj(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק בדיקה")
    return pdir


def video(tmp_path, name="סרטון גולמי.mp4", size=3000):
    p = tmp_path / "elsewhere" / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(os.urandom(size))
    return p


def test_a_video_from_anywhere_is_copied_into_input(proj, tmp_path):
    src = video(tmp_path)
    seen = []
    rel, inside = projects.import_input_video(proj, str(src), progress=lambda d, t, n: seen.append((d, t, n)))
    assert not inside and rel == "input/סרטון גולמי.mp4"
    assert (proj / rel).read_bytes() == src.read_bytes() and src.exists()          # the original is never touched
    assert seen[-1][0] == seen[-1][1] == 3000
    assert not list((proj / ".studio" / "cache").glob("*.partial"))
    assert any(i.kind == "video" for i in projects.list_inputs(proj))              # settled at once (mtime kept)


def test_a_video_already_in_input_is_not_copied_again(proj, tmp_path):
    f = proj / "input" / "a.mp4"
    f.write_bytes(b"x" * 10)
    assert projects.import_input_video(proj, str(f)) == ("input/a.mp4", True)
    assert [p.name for p in (proj / "input").iterdir() if p.is_file()] == ["a.mp4"]


def test_a_name_collision_gets_a_number_never_an_overwrite(proj, tmp_path):
    (proj / "input" / "v.mp4").write_bytes(b"old")
    src = video(tmp_path, "v.mp4")
    assert projects.import_input_video(proj, str(src))[0] == "input/v (2).mp4"
    assert (proj / "input" / "v.mp4").read_bytes() == b"old"


@pytest.mark.parametrize("bad", ["relative.mp4", "Z:/nope/missing.mp4"])
def test_missing_or_relative_sources_are_refused(proj, bad):
    with pytest.raises(EngineError) as e:
        projects.import_input_video(proj, bad)
    assert e.value.code == "E_SOURCE_NOT_FOUND"


def test_only_video_files_and_never_empty_ones(proj, tmp_path):
    t = tmp_path / "notes.txt"
    t.write_text("x")
    with pytest.raises(EngineError) as e:
        projects.import_input_video(proj, str(t))
    assert e.value.code == "E_INVALID_ARGUMENT"
    z = video(tmp_path, "z.mp4", 0)
    with pytest.raises(EngineError) as e2:
        projects.import_input_video(proj, str(z))
    assert e2.value.code == "E_EMPTY_INPUT"


def test_not_enough_free_disk_refuses_before_writing_anything(proj, tmp_path, monkeypatch):
    src = video(tmp_path)
    monkeypatch.setattr(paths, "free_bytes", lambda p: 1000)
    with pytest.raises(EngineError) as e:
        projects.import_input_video(proj, str(src))
    assert e.value.code == "E_DISK_SPACE"
    assert not [x for x in (proj / "input").iterdir() if x.is_file()] and not list((proj / ".studio" / "cache").glob("*.partial"))


def test_cancel_leaves_neither_a_partial_nor_a_half_video(proj, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "COPY_CHUNK", 1000)
    src = video(tmp_path, size=5000)
    tok = CancelToken()

    def prog(d, t, n):
        if d >= 2000:
            tok.cancel()
    with pytest.raises(Cancelled):
        projects.import_input_video(proj, str(src), progress=prog, cancel=tok)
    assert not [x for x in (proj / "input").iterdir() if x.is_file()] and not list((proj / ".studio" / "cache").glob("*.partial"))


def test_the_engine_command_emits_progress_then_the_copied_video_and_summary(proj, tmp_path):
    paths.app_dirs().ensure()
    out: list[dict] = []
    e = Engine(out.append)
    e.on_import_input_video(m.ImportInputVideo(id="c1", project_dir=str(proj), source=str(video(tmp_path))))
    for _ in range(100):
        if any(x["type"] in ("input_copied", "error") for x in out):
            break
        time.sleep(0.05)
    done = [x for x in out if x["type"] == "input_copied"]
    assert done and done[0]["path"] == "input/סרטון גולמי.mp4" and not done[0]["already_inside"]
    assert any(i["kind"] == "video" for i in done[0]["summary"]["inputs"])
    assert any(x["type"] == "input_copy_progress" for x in out)
    e._import[1].join(2)
    assert not e._import[1].is_alive()                                           # the slot is free again for the job


def test_the_engine_refuses_a_copy_while_a_job_runs_and_bad_paths_fast(proj, tmp_path):
    paths.app_dirs().ensure()
    e = Engine(lambda _x: None)
    with pytest.raises(EngineError) as a:
        e.on_import_input_video(m.ImportInputVideo(project_dir=str(proj), source="Z:/nope/x.mp4"))
    assert a.value.code == "E_SOURCE_NOT_FOUND"
    e._job = ("j", CancelToken(), threading.Thread(target=time.sleep, args=(1,)))
    e._job[2].start()
    with pytest.raises(EngineError) as b:
        e.on_import_input_video(m.ImportInputVideo(project_dir=str(proj), source=str(video(tmp_path))))
    assert b.value.code == "E_BUSY"


def test_the_same_recording_picked_twice_is_not_copied_twice_and_dot_underscore_names_stay_visible(proj, tmp_path):
    src = video(tmp_path)
    first = projects.import_input_video(proj, str(src))
    assert projects.import_input_video(proj, str(src)) == (first[0], True)
    assert len([x for x in (proj / "input").iterdir() if x.is_file()]) == 1
    hidden = video(tmp_path, "._raw.mov", 99)
    rel, _ = projects.import_input_video(proj, str(hidden))
    assert not Path(rel).name.startswith(".") and any(i.name == Path(rel).name for i in projects.list_inputs(proj, 0.0))


def test_the_cache_clean_refuses_while_a_copy_runs(proj, tmp_path):
    paths.app_dirs().ensure()
    e = Engine(lambda _x: None)
    e._import = (CancelToken(), threading.Thread(target=time.sleep, args=(1,)))
    e._import[1].start()
    with pytest.raises(EngineError) as b:
        e.on_clean_project_cache(m.CleanProjectCache(project_dir=str(proj)))
    assert b.value.code == "E_BUSY"


def test_parse_youtube_video_url_handles_playlist_video_links_and_rejects_bad_urls():
    for raw in (
        "https://www.youtube.com/watch?v=7GOjkJK6748",
        "https://www.youtube.com/watch?v=7GOjkJK6748&list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I&index=2",
        "https://youtu.be/7GOjkJK6748?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I",
        "https://www.youtube.com/shorts/7GOjkJK6748",
        "https://m.youtube.com/live/7GOjkJK6748",
    ):
        assert projects.parse_youtube_video_url(raw) == ("7GOjkJK6748", "https://www.youtube.com/watch?v=7GOjkJK6748")

    for bad in (
        "https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I",
        "https://www.tiktok.com/@a/video/123",
        "https://localhost/watch?v=7GOjkJK6748",
        "https://user:pw@youtube.com/watch?v=7GOjkJK6748",
        "https://www.youtube.com/watch?v=short",
        "https://[invalid/watch?v=7GOjkJK6748",
        "https://youtube.com]foo/watch?v=7GOjkJK6748",
    ):
        with pytest.raises(EngineError) as ei:
            projects.parse_youtube_video_url(bad)
        assert ei.value.code == "E_INVALID_ARGUMENT"

    assert projects.is_url('"https://youtu.be/7GOjkJK6748"') is True
    assert projects.is_url("C:\\Users\\user\\video.mp4") is False


def test_import_youtube_video_uses_no_playlist_reports_progress_and_cleans_temp(proj, monkeypatch):
    from podcast_engine.core import procs
    from podcast_engine.core.procs import Result
    from podcast_engine.workspace import shorts_library as lib

    monkeypatch.setattr(lib, "ytdlp_cmd", lambda: ["yt-dlp-test"])
    monkeypatch.setattr(procs, "find_tool", lambda n: "C:/ff/ffmpeg.exe")
    seen_cmd: list[str] = []
    prog: list[tuple[int, int, str]] = []

    def fake_run(cmd, **kw):
        seen_cmd.extend(cmd)
        out_tmpl = Path(cmd[cmd.index("-o") + 1])
        kw["on_stdout_line"]("PS_PROG 100 NA 456.78")
        (out_tmpl.parent / "פרק 81.mp4").write_bytes(b"mp4data")
        return Result(0, b"", b"")

    rel, inside = projects.import_youtube_video(
        proj,
        "https://www.youtube.com/watch?v=7GOjkJK6748&list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I",
        progress=lambda d, t, n: prog.append((d, t, n)),
        runner=fake_run,
    )
    assert inside is False and rel == "input/פרק 81.mp4"
    assert (proj / rel).read_bytes() == b"mp4data"
    assert "--no-playlist" in seen_cmd and "--ffmpeg-location" in seen_cmd
    assert seen_cmd[seen_cmd.index("--ffmpeg-location") + 1] in ("C:\\ff", "C:/ff")
    assert "--merge-output-format" in seen_cmd and "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best" in seen_cmd
    assert seen_cmd[-2:] == ["--", "https://www.youtube.com/watch?v=7GOjkJK6748"]
    assert (100, 456, "YouTube (7GOjkJK6748)") in prog and prog[-1] == (7, 7, "פרק 81.mp4")
    assert not any(p.name.startswith(".yt_") for p in (proj / ".studio" / "cache").iterdir())
    assert any(i.path == "input/פרק 81.mp4" and i.settled for i in projects.list_inputs(proj))

    # Reserved Windows filename after stripping leading `._~ ` (e.g. `._CON.mp4`) keeps `_` prefix, and missing ffmpeg falls back to single-file mp4 format
    monkeypatch.setattr(procs, "find_tool", lambda n: (_ for _ in ()).throw(EngineError("E_UNSUPPORTED_MEDIA")))
    seen_no_ff: list[str] = []

    def fake_no_ff(cmd, **kw):
        seen_no_ff.extend(cmd)
        out_tmpl = Path(cmd[cmd.index("-o") + 1])
        (out_tmpl.parent / "._CON.mp4").write_bytes(b"x")
        return Result(0, b"", b"")

    rel_con, _ = projects.import_youtube_video(proj, "https://youtu.be/7GOjkJK6748", runner=fake_no_ff)
    assert rel_con == "input/_CON.mp4"
    assert "--merge-output-format" not in seen_no_ff and "best[ext=mp4]/best" in seen_no_ff

    # Title made only of underscores falls back to youtube_<vid>.mp4 instead of "פרויקט חדש.mp4"
    rel_dots, _ = projects.import_youtube_video(
        proj,
        "https://youtu.be/7GOjkJK6748",
        runner=lambda cmd, **kw: ((Path(cmd[cmd.index("-o") + 1]).parent / "____.mp4").write_bytes(b"y"), Result(0, b"", b""))[-1],
    )
    assert rel_dots == "input/youtube_7GOjkJK6748.mp4"


def test_import_youtube_video_handles_errors_and_ipc_download_phase(proj, monkeypatch):
    from podcast_engine.core import procs
    from podcast_engine.core.procs import Result
    from podcast_engine.workspace import shorts_library as lib

    monkeypatch.setattr(lib, "ytdlp_cmd", lambda: ["yt-dlp-test"])
    monkeypatch.setattr(procs, "find_tool", lambda n: "C:/ff/ffmpeg.exe")
    with pytest.raises(EngineError) as e_block:
        projects.import_youtube_video(proj, "https://youtu.be/7GOjkJK6748", runner=lambda *a, **k: Result(1, b"", b"HTTP Error 403"))
    assert e_block.value.code == "E_DOWNLOAD_BLOCKED"
    assert not any(p.name.startswith(".yt_") for p in (proj / ".studio" / "cache").iterdir())

    # CancelToken cleanup + disk space preflight
    tok = CancelToken()

    def cancelled_run(cmd, **kw):
        out_tmpl = Path(cmd[cmd.index("-o") + 1])
        (out_tmpl.parent / "partial.mp4.part").write_bytes(b"123")
        tok.cancel()
        raise Cancelled("input_copy")

    with pytest.raises(Cancelled):
        projects.import_youtube_video(proj, "https://youtu.be/7GOjkJK6748", cancel=tok, runner=cancelled_run)
    assert not any(p.name.startswith(".yt_") for p in (proj / ".studio" / "cache").iterdir())

    monkeypatch.setattr(paths, "free_bytes", lambda p: 1000)
    with pytest.raises(EngineError) as e_disk:
        projects.import_youtube_video(proj, "https://youtu.be/7GOjkJK6748")
    assert e_disk.value.code == "E_DISK_SPACE"
    monkeypatch.undo()

    paths.app_dirs().ensure()
    out: list[dict] = []
    e = Engine(out.append)
    with pytest.raises(EngineError) as bad:
        e.on_import_input_video(m.ImportInputVideo(id="y0", project_dir=str(proj), source="https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I"))
    assert bad.value.code == "E_INVALID_ARGUMENT"

    monkeypatch.setattr(projects, "import_youtube_video", lambda pdir, url, progress=None, cancel=None: (
        progress(10, 20, "YouTube (7GOjkJK6748)") if progress else None,
        (Path(pdir) / "input" / "dl.mp4").write_bytes(b"ok"),
        ("input/dl.mp4", False),
    )[-1])
    e.on_import_input_video(m.ImportInputVideo(id="y1", project_dir=str(proj), source="https://www.youtube.com/watch?v=7GOjkJK6748&list=PLabc"))
    e._import[1].join(5)
    prog_evs = [x for x in out if x["type"] == "input_copy_progress"]
    done_evs = [x for x in out if x["type"] == "input_copied"]
    assert prog_evs and prog_evs[0]["phase"] == "download"
    assert done_evs and done_evs[0]["path"] == "input/dl.mp4"
