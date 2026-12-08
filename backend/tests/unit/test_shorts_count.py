"""The project card counts exported Short videos only: .mp4 files of output/Shorts, not .srt/.ass/.jpg sidecars."""
from __future__ import annotations

from podcast_engine.workspace import projects


def test_shorts_count_is_the_mp4_files_only(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    pdir, _ = projects.create_project(root, "פרק")
    d = pdir / "output" / "Shorts"
    d.mkdir(parents=True)
    for n in (1, 2, 3):
        (d / f"Short_0{n}.mp4").write_bytes(b"v")
        (d / f"Short_0{n}.srt").write_text("x", encoding="utf-8")
        (d / f"Short_0{n}.ass").write_text("x", encoding="utf-8")
    (d / "Short_01.jpg").write_bytes(b"j")
    assert projects.list_projects(root)[0].shorts_count == 3
    assert projects.summarize(pdir).shorts_count == 3
