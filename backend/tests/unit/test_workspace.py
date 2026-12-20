import os

import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.models.state import Selection
from podcast_engine.workspace import projects, root as ws


def test_connect_creates_marker_and_detects_mismatch(tmp_path):
    info = ws.connect(tmp_path, create_marker=True)
    assert info.created_marker and info.workspace_id and info.marker_present
    again = ws.connect(tmp_path)
    assert again.workspace_id == info.workspace_id and not again.created_marker
    with pytest.raises(EngineError) as e:
        ws.connect(tmp_path, expected_workspace_id="01WRONG")
    assert e.value.code == "E_WORKSPACE_MARKER_MISMATCH"


def test_connect_missing_and_unmarked_expected(tmp_path):
    with pytest.raises(EngineError) as e:
        ws.connect(tmp_path / "gone")
    assert e.value.code == "E_WORKSPACE_NOT_FOUND"
    with pytest.raises(EngineError) as e:       # a different drive took the old letter: folder exists, no marker
        ws.connect(tmp_path, expected_workspace_id="01ABC")
    assert e.value.code == "E_WORKSPACE_MARKER_MISMATCH"
    assert ws.connect(tmp_path).marker_present is False


def test_locate_after_relocation(tmp_path):
    new = tmp_path / "drive_d" / "Podcast_Projects"
    new.mkdir(parents=True)
    wid = ws.connect(new, create_marker=True).workspace_id
    assert ws.locate(wid, [tmp_path]) == new
    assert ws.locate("01NOPE", [tmp_path]) is None


def test_create_project_scaffolding_hebrew(tmp_path):
    pdir, meta = projects.create_project(tmp_path, 'פרק 81: "הבלוף"?', "WS1")
    assert pdir.name == "פרק 81 הבלוף"
    for sub in ("input", "input/inserts", "output", ".studio/logs", ".studio/cache"):
        assert (pdir / sub).is_dir()
    assert projects.load_meta(pdir).project_id == meta.project_id and meta.workspace_id == "WS1"
    assert projects.load_state(pdir).project_id == meta.project_id
    pdir2, _ = projects.create_project(tmp_path, 'פרק 81: "הבלוף"?')
    assert pdir2.name == "פרק 81 הבלוף (2)"


def test_inventory_filters_junk_and_flags_unsettled(tmp_path):
    pdir, _ = projects.create_project(tmp_path, "פרויקט")
    v = pdir / "input" / "סרטון.mp4"
    v.write_bytes(b"x" * 100)
    os.utime(v, (1, 1))
    (pdir / "input" / "Thumbs.db").write_bytes(b"j")
    (pdir / "input" / "~$דוח.docx").write_bytes(b"j")
    fresh = pdir / "input" / "חדש.mp4"
    fresh.write_bytes(b"y")
    (pdir / "input" / "דוח.docx").write_bytes(b"d")
    infos = {i.name: i for i in projects.list_inputs(pdir, min_age_sec=5)}
    assert set(infos) == {"סרטון.mp4", "חדש.mp4", "דוח.docx"}
    assert infos["סרטון.mp4"].kind == "video" and infos["סרטון.mp4"].settled
    assert infos["חדש.mp4"].settled is False
    assert infos["דוח.docx"].kind == "report"


def test_select_inputs_fingerprints_and_rejects_missing(tmp_path):
    pdir, _ = projects.create_project(tmp_path, "פרויקט")
    (pdir / "input" / "a.mp4").write_bytes(b"x" * 1000)
    projects.select_inputs(pdir, Selection(video=["input/a.mp4"]))
    st = projects.load_state(pdir)
    assert st.inputs.video[0].fingerprint.size == 1000
    with pytest.raises(EngineError) as e:
        projects.select_inputs(pdir, Selection(video=["input/none.mp4"]))
    assert e.value.code == "E_SOURCE_NOT_FOUND"


def test_list_projects_and_summary_stage(tmp_path):
    p1, _ = projects.create_project(tmp_path, "אחד")
    (p1 / "input" / "v.mp4").write_bytes(b"x")
    projects.create_project(tmp_path, "שניים")
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "Thumbs.db").write_bytes(b"x")
    items = {s.display_name: s for s in projects.list_projects(tmp_path)}
    assert set(items) == {"אחד", "שניים"}
    assert items["אחד"].stage == "ready" and items["שניים"].stage == "awaiting_input"


def test_update_meta_allow_cloud(tmp_path):
    pdir, meta = projects.create_project(tmp_path, "x")
    m2 = projects.update_meta(pdir, "שם חדש", False)
    assert m2.display_name == "שם חדש" and m2.allow_cloud is False and m2.project_id == meta.project_id
    assert projects.load_meta(pdir).allow_cloud is False


def test_normalize_path_and_connect_windows_onedrive_hebrew(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from podcast_engine.ipc.handlers import Engine

    od_dir = tmp_path / "OneDrive" / "פודקאסט בעברית"
    od_dir.mkdir(parents=True)
    # Quotes + invisible BiDi/BOM marks (Explorer "Copy as path" / RTL copy-paste)
    dirty = f'\u202a"{od_dir}\u200f"\ufeff'
    info = ws.connect(dirty, create_marker=True)
    assert info.path == od_dir and info.created_marker
    assert ws.cloud_sync_provider(info.path) == "OneDrive"

    # file:/// percent-encoded Hebrew URI & 2-slash file://C:/... URI
    info2 = ws.connect(od_dir.as_uri())
    assert info2.path == od_dir and info2.workspace_id == info.workspace_id
    monkeypatch.setattr(ws.sys, "platform", "win32")
    assert str(ws.normalize_path("file://C:/Users/עוזר/פרויקטים")) == r"C:\Users\עוזר\פרויקטים"
    assert str(ws.normalize_path(f"\\\\?\\{od_dir}")) == str(od_dir)
    assert str(ws.normalize_path(r"\\?\UNC\server\share\פרקים")) == r"\\server\share\פרקים"

    # Empty, whitespace, quotes-only, and bare file:// must never resolve to CWD (.)
    for empty in ("", "   ", '""', "''", '\u200f" "\u202c', "file://"):
        with pytest.raises(EngineError) as err_empty:
            ws.connect(empty, create_marker=True)
        assert err_empty.value.code == "E_WORKSPACE_NOT_FOUND"

    # Broken junction / dangling directory symlink (attrs has FILE_ATTRIBUTE_DIRECTORY, scandir raises FileNotFoundError) -> E_WORKSPACE_NOT_FOUND
    missing = tmp_path / "broken_junction"
    fake_k32 = SimpleNamespace(GetFileAttributesW=lambda _p: 0x410, SetFileAttributesW=lambda *_a: 1)
    monkeypatch.setattr(ws.ctypes, "windll", SimpleNamespace(kernel32=fake_k32), raising=False)
    with pytest.raises(EngineError) as err_junc:
        ws.connect(missing)
    assert err_junc.value.code == "E_WORKSPACE_NOT_FOUND"

    # Windows OneDrive Files On-Demand: Path.is_dir() returns False (WinError 1920), GetFileAttributesW sees FILE_ATTRIBUTE_DIRECTORY
    pdir, _ = projects.create_project(od_dir, "פרק בענן")
    (pdir / "input" / "ep.mp4").write_bytes(b"v")
    orig_is_dir = Path.is_dir
    cloud_dirs = {od_dir, pdir, pdir / "input"}
    monkeypatch.setattr(Path, "is_dir", lambda self, **kw: False if self in cloud_dirs else orig_is_dir(self, **kw))
    fake_k32_dir = SimpleNamespace(GetFileAttributesW=lambda _p: 0x10, SetFileAttributesW=lambda *_a: 1)
    monkeypatch.setattr(ws.ctypes, "windll", SimpleNamespace(kernel32=fake_k32_dir), raising=False)
    info3 = ws.connect(od_dir)
    assert info3.path == od_dir
    eng = Engine(lambda _ev: None)
    assert eng._root(str(od_dir)) == od_dir
    listed = projects.list_projects(od_dir)
    assert [s.display_name for s in listed] == ["פרק בענן"]
    created_dir, _ = projects.create_project(od_dir, "פרק חדש בענן")
    assert created_dir.parent == od_dir

    # Directory attribute set, but scandir fails with PermissionError -> E_WORKSPACE_NOT_WRITABLE rather than E_WORKSPACE_NOT_FOUND
    monkeypatch.setattr(ws.os, "scandir", lambda _p: (_ for _ in ()).throw(PermissionError("access denied")))
    with pytest.raises(EngineError) as err_perm:
        ws.connect(od_dir)
    assert err_perm.value.code == "E_WORKSPACE_NOT_WRITABLE"


def test_list_projects_skips_inaccessible_children(tmp_path, monkeypatch):
    from pathlib import Path

    p_ok, _ = projects.create_project(tmp_path, "פרק תקין")
    (p_ok / "input" / "v.mp4").write_bytes(b"x")
    blocked = tmp_path / "My Videos"
    blocked.mkdir()

    orig_is_dir = Path.is_dir

    def guarded_is_dir(self: Path, **kw) -> bool:
        if self == blocked:
            raise PermissionError("Windows junction ACL")
        return orig_is_dir(self, **kw)

    monkeypatch.setattr(Path, "is_dir", guarded_is_dir)
    listed = projects.list_projects(tmp_path)
    assert [s.display_name for s in listed] == ["פרק תקין"]
