import json
import subprocess
import sys
from pathlib import Path

import pytest

from podcast_engine.core.errors import CATALOG, WARNINGS, EngineError
from podcast_engine.models.assets import validate_assets_text
from podcast_engine.models.ipc import COMMAND_ADAPTER, EVENT_ADAPTER
from podcast_engine.models.persona import validate_persona_text
from podcast_engine.models.state import ProjectMeta, ProjectState, STAGES
from podcast_engine.models.transcript import Sentence

BACKEND = Path(__file__).resolve().parents[2]
PERSONA = (BACKEND / "tests" / "fixtures" / "show_persona.yaml").read_text(encoding="utf-8")
ASSETS = (BACKEND / "tests" / "fixtures" / "show_assets.yaml").read_text(encoding="utf-8")


def test_committed_schemas_are_current():
    r = subprocess.run([sys.executable, "scripts/gen_schemas.py", "--check"], cwd=BACKEND, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_schema_set_and_shape():
    names = {p.name for p in (BACKEND / "schemas").glob("*.schema.json")}
    assert {"ProjectMeta", "ProjectState", "Persona", "AssetsMap", "Command", "Event", "Transcript"} <= {n.split(".")[0] for n in names}
    meta = json.loads((BACKEND / "schemas" / "ProjectMeta.schema.json").read_text(encoding="utf-8"))
    assert "allow_cloud" in meta["properties"]
    state = json.loads((BACKEND / "schemas" / "ProjectState.schema.json").read_text(encoding="utf-8"))
    flat = json.dumps(state)
    assert "persona_path" in flat and "assets_map_path" in flat


def test_the_bundled_neutral_profiles_validate(tmp_path):
    p, errs = validate_persona_text((BACKEND / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8"))
    assert p is not None and errs == []
    amap, errs, avail = validate_assets_text((BACKEND / "profiles" / "assets_map.example.yaml").read_text(encoding="utf-8"), tmp_path)
    assert amap is not None and errs == [] and avail == {}


def test_example_profiles_validate(tmp_path):
    p, errs = validate_persona_text(PERSONA)
    assert p is not None and errs == []
    amap, errs, avail = validate_assets_text(ASSETS, tmp_path)
    assert amap is not None and errs == []
    assert set(avail) == {"meunyan_beat"}


@pytest.mark.parametrize("old,new,code", [
    ("min_count: 3", "min_count: 9", "SHORTS_COUNT_RANGE"),
    ("max_duration_sec: 95", "max_duration_sec: 35", "SHORTS_DURATION_GAP"),
    ("pads: { before_ms: 150, after_ms: 200 }", "pads: { before_ms: 150, after_ms: 20 }", "PADS_TOO_SHORT"),
])
def test_persona_cross_field_rules(old, new, code):
    p, errs = validate_persona_text(PERSONA.replace(old, new))
    assert p is None and code in {e["code"] for e in errs}
    assert all(e["he_message"] for e in errs)


def test_persona_rejects_unknown_keys_and_bad_yaml():
    p, errs = validate_persona_text(PERSONA + "\nmystery: 1\n")
    assert p is None and errs
    p, errs = validate_persona_text("a: [unclosed")
    assert errs[0]["code"] == "YAML_SYNTAX"
    p, errs = validate_persona_text("- a\n- b")
    assert errs[0]["code"] == "YAML_NOT_MAPPING"


def test_persona_has_no_allow_cloud():
    p, errs = validate_persona_text(PERSONA.replace("provider: gemini", "provider: gemini\n  allow_cloud: false"))
    assert p is None          # allow_cloud belongs to project.json only


def test_assets_modes_and_duplicate_alias():
    amap, errs, _ = validate_assets_text(ASSETS)
    assert amap.assets["meunyan_beat"].mode == "insert_external"
    amap, errs, _ = validate_assets_text(ASSETS.replace("insert_external   #", "source_segment   #"))
    assert amap.assets["meunyan_beat"].mode == "source_segment"
    amap, errs, _ = validate_assets_text(ASSETS.replace("insert_external   #", "bogus   #", 1))
    assert amap is None and errs
    amap, errs, _ = validate_assets_text(ASSETS + '  other:\n    file: "x.mp4"'+'\n    aliases: ["ביט מעוניין"]\n')
    assert amap is None and any(e["code"] == "ALIAS_DUPLICATE" for e in errs)


def test_assets_escape_root_is_error(tmp_path):
    amap, errs, avail = validate_assets_text(ASSETS.replace('"meunyan_beat.mp4"', '"../../evil.mp4"'), tmp_path)
    assert errs or avail.get("meunyan_beat") is False


def test_sentence_id_pattern():
    Sentence(id="U0001", w0=1, w1=2, start=0, end=1, text="x")
    with pytest.raises(ValueError):
        Sentence(id="S1", w0=1, w1=2, start=0, end=1, text="x")


def test_state_defaults():
    st = ProjectState(project_id="0" * 26)
    assert set(st.stages) == set(STAGES) and all(s.status == "pending" for s in st.stages.values())
    ProjectMeta(project_id="0" * 26, display_name="x", created_at="t")


def test_every_error_code_has_hebrew_message():
    for code, (msg, retry) in CATALOG.items():
        assert msg and any("\u0590" <= ch <= "\u05ff" for ch in msg), code
        assert isinstance(retry, bool)
    for code, msg in WARNINGS.items():
        assert any("\u0590" <= ch <= "\u05ff" for ch in msg), code
    e = EngineError("E_DISK_SPACE", details={"x": 1})
    assert e.to_payload()["he_message"] and e.code == "E_DISK_SPACE"
    assert EngineError("E_NOPE_UNKNOWN").he_message == CATALOG["E_INTERNAL"][0]


def test_codes_used_in_source_exist_in_catalog():
    import re
    src = "\n".join(p.read_text(encoding="utf-8") for p in (BACKEND / "podcast_engine").rglob("*.py")
                    if p.name != "errors.py")
    used = set(re.findall(r'"(E_[A-Z_]+)"', src))
    assert used - set(CATALOG) == set()
    warns = set(re.findall(r'"(W_[A-Z_]+)"', src))
    assert warns - set(WARNINGS) == set()


def test_command_and_event_unions_parse():
    c = COMMAND_ADAPTER.validate_python({"type": "list_projects"})
    assert c.root is None
    with pytest.raises(ValueError):
        COMMAND_ADAPTER.validate_python({"type": "nope"})
    EVENT_ADAPTER.validate_python({"type": "pong"})
