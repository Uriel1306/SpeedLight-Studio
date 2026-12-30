"""System rules, structured settings and personal data stay apart: a fresh install is neutral, this machine's own default profile pre-fills, and a failed
sync or an unreadable file never costs the user what was already learned."""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from podcast_engine.core import paths
from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.intelligence import channel as ch
from podcast_engine.intelligence import channel_scrape as cs
from podcast_engine.intelligence import channel_style as sty
from podcast_engine.intelligence import topic_pipeline as tp
from podcast_engine.ipc.handlers import Engine
from podcast_engine.models import ipc as m
from podcast_engine.models.persona import default_editor_prompt, patch_persona_text, validate_persona_text
from podcast_engine.workspace import profiles, projects
from tests.unit.test_auto_edit import long_transcript
from tests.unit.test_channel_intelligence import TT, YT, _yt_runner
from tests.unit.test_decide import key_of  # noqa: F401 - fixture
from tests.unit.test_topic_pipeline import Client, topics

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SHOW_TEXT = (FIXTURES / "show_persona.yaml").read_text(encoding="utf-8")
SHOW = validate_persona_text(SHOW_TEXT)[0]
SHOW_TERMS = [SHOW.show.name, *(h.name for h in SHOW.show.hosts), *SHOW.asr.hotwords, *(t for s in SHOW.sponsors for t in (s.name, *s.terms)), "meunyan_beat", "ביט מעוניין"]
OLD_SEED = "איך לחשוב כעורך"                               # the title of the removed built-in playbook


def clean(text: str) -> bool:
    """Whole words only (with Hebrew one-letter prefixes): a host's short name is also a part of ordinary words."""
    return not [t for t in SHOW_TERMS if re.search(rf"(?<!\w)[ושהכלבמ]{{0,2}}{re.escape(t)}(?!\w)", text)]


@pytest.fixture
def project(tmp_path):
    return projects.create_project(tmp_path, "פרק")[0]


def default_text() -> str:
    return (paths.bundled_profiles_dir() / "editorial_persona.example.yaml").read_text(encoding="utf-8")


def place_defaults() -> Path:
    d = paths.app_dirs().profiles / "defaults"
    d.mkdir(parents=True, exist_ok=True)
    (d / "editorial_persona.yaml").write_bytes((FIXTURES / "show_persona.yaml").read_bytes())
    (d / "assets_map.yaml").write_bytes((FIXTURES / "show_assets.yaml").read_bytes())
    (d / "sources.json").write_text(json.dumps({"urls": [TT, YT]}), encoding="utf-8")
    return d


# ------------------------------------------------------------------------------------------------ nothing entered
def test_the_show_terms_are_a_real_check():
    assert len(SHOW_TERMS) > 6 and all(len(t) > 1 for t in SHOW_TERMS) and not clean(SHOW_TEXT)


def test_a_fresh_install_has_no_show_data_in_its_profile_or_its_prompts(project):
    p = profiles.load_persona(project).persona
    for name in (profiles.PERSONA_FILE, profiles.ASSETS_FILE):
        f, source = profiles.locate(name, project)
        assert source == "neutral" and clean(f.read_text(encoding="utf-8"))
    assert p.show.name == "" and p.asr.hotwords == [] and p.sponsors == [] and clean(default_editor_prompt())
    assert ch.read_sources() == [] and sty.channel_context() == "" and not any(sty.stage_context(s) for s in sty.STAGE_GUIDE)

    t = long_transcript(80)
    cl = Client(TopicMap=topics(t, [0, 15, 30, 45, 60]))
    tp.run(t, p, cl)
    assert {n for n, *_ in cl.prompts} >= {"TopicMap", "EpisodeCut", "ReelPlan"}
    short = Client()
    ae.map_reduce(long_transcript(8), p, short)
    assert short.prompts
    for _, system, user in cl.prompts + short.prompts:
        assert clean(system) and OLD_SEED not in system + user


def test_the_code_itself_names_no_show():
    names = [SHOW.show.name, *(s.name for s in SHOW.sponsors), "SEED_PLAYBOOK"]
    root = Path(paths.__file__).resolve().parents[2]
    files = [*(root / "podcast_engine").rglob("*.py"), *(root / "profiles").iterdir(), *(f for f in (root.parent / "frontend" / "src").rglob("*.ts*") if ".test." not in f.name)]
    assert len(files) > 60
    assert [(f.name, n) for f in files for n in names if n in f.read_text(encoding="utf-8")] == []


# ------------------------------------------------------------------------------------------------ this machine's own default
def test_the_local_default_profile_fills_everything_and_saved_values_win(project):
    d = place_defaults()
    lp = profiles.load_persona(project)
    assert lp.path == d / "editorial_persona.yaml" and lp.path.read_bytes() == (FIXTURES / "show_persona.yaml").read_bytes()      # optimize hashes the bytes
    assert lp.persona == SHOW and profiles.locate(profiles.PERSONA_FILE)[1] == "local_default"
    assert ch.read_sources() == [TT, YT] and not (ch.ci_dir() / "sources.json").exists()
    out: list[dict] = []
    Engine(out.append).handle(m.PatchPersona(id="1", fields={"show.name": "שם אחר"}))
    assert profiles.load_persona(project).persona.show.name == "שם אחר" and profiles.locate(profiles.PERSONA_FILE)[1] == "saved"
    assert (d / "editorial_persona.yaml").read_bytes() == (FIXTURES / "show_persona.yaml").read_bytes()                           # never written by the app
    ch.save_sources([])
    assert ch.read_sources() == []                                                                                               # an emptied list stays empty


def test_the_local_default_gives_the_same_decide_key_as_the_same_text_saved(project, monkeypatch):
    from podcast_engine.models.state import RunSettings
    from podcast_engine.pipeline import decide

    monkeypatch.setattr(decide, "load_transcript", lambda ctx: NS(words=[NS(end=7200.0)]))
    st = NS(mode="auto", inputs=NS(report=None), settings=RunSettings(), stages={"transcribe": NS(cache_key="TR")})
    key = lambda: decide.cache_key(NS(project_dir=project, state=st, abs=Path))  # noqa: E731
    neutral = key()
    place_defaults()
    from_default = key()
    saved = paths.app_dirs().profiles / "editorial_persona.yaml"
    saved.write_bytes((FIXTURES / "show_persona.yaml").read_bytes())
    assert key() == from_default != neutral


def test_a_profile_id_cannot_leave_its_folder():
    assert paths.profile_dir() == paths.app_dirs().profiles and paths.profile_dir("abc").parent.name == "by_id"
    for bad in ("", "../x", "a/b", "C:"):
        with pytest.raises(ValueError):
            paths.profile_dir(bad)


# ------------------------------------------------------------------------------------------------ the new Settings fields
@pytest.mark.parametrize("field, value", [("show.name", "אחר"), ("sponsors", ["חברה חדשה"]), ("episode.mode", "ai_decides"), ("episode.min_minutes", 40), ("episode.max_minutes", 62)])
def test_every_new_settings_field_changes_the_decide_key(key_of, field, value):  # noqa: F811
    p, errs = validate_persona_text(patch_persona_text(SHOW_TEXT, {field: value}))
    assert p and not errs and key_of(p) != key_of()


def test_sponsors_keep_their_terms_by_name_and_the_target_follows_the_range():
    first = SHOW.sponsors[0]
    p, errs = validate_persona_text(patch_persona_text(SHOW_TEXT, {"sponsors": [first.name, " חדש ", "חדש", ""], "episode.min_minutes": 20, "episode.max_minutes": 30}))
    assert not errs and p.sponsors[0] == first and [(s.name, s.terms) for s in p.sponsors[1:]] == [("חדש", ["חדש"])]
    assert p.episode.target_minutes == 25


def test_a_sponsor_name_with_odd_spaces_or_a_comma_keeps_its_entry_and_junk_is_ignored():
    text = 'schema_version: 1\nshow: {name: x}\nsponsors:\n  - {name: "A  B, C", terms: ["real term"], policy: protect_allow_internal_cleanup}\n'
    before = validate_persona_text(text)[0].sponsors[0]
    p, errs = validate_persona_text(patch_persona_text(text, {"sponsors": ["A  B, C", None, 3]}))
    assert not errs and p.sponsors == [before]


def test_the_show_name_reaches_the_prompts_of_long_and_short_episodes():
    p = validate_persona_text(patch_persona_text(default_text(), {"show.name": "שם ייחודי"}))[0]
    t = long_transcript(80)
    cl = Client(TopicMap=topics(t, [0, 15, 30, 45, 60]))
    tp.run(t, p, cl)
    assert any("תוכנית: שם ייחודי" in system + user for n, system, user in cl.prompts if n == "EpisodeCut")
    short = Client()
    ae.map_reduce(long_transcript(8), p, short)
    assert any("תוכנית: שם ייחודי" in system + user for _, system, user in short.prompts)
    assert "תוכנית:" not in ae.persona_block(validate_persona_text(default_text())[0])              # no name entered: no empty line


def test_the_new_defaults_do_not_change_a_persona_that_never_named_them():
    assert validate_persona_text("schema_version: 1\nshow: {name: x}\n")[0].cleanup.filler_words == []
    assert validate_persona_text(default_text())[0].cleanup.filler_words == ["אממ", "אהה"]


# ------------------------------------------------------------------------------------------------ failures never cost learned data
def test_a_bad_playlist_or_an_empty_one_is_reported_and_the_rest_continues():
    empty = "https://www.youtube.com/playlist?list=PLaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    ch.write_guide("youtube_style_guide", "# מדריך")
    guide = ch.ci_dir() / "youtube_style_guide.md"
    before = guide.read_bytes()
    ch.save_sources([empty, YT])
    good, none = _yt_runner(["v1", "bad"], []), _yt_runner([], [])
    out = cs.sync(runner=lambda cmd, **kw: (none if empty in cmd else good)(cmd, **kw), sleep=lambda s: None)
    assert out["new"] == 1 and out["listing_failed"] == 1 and len(out["errors"]) == 2
    assert guide.read_bytes() == before


def test_videos_given_up_after_repeat_failures_are_mentioned():
    ch.save_sources([YT])
    ch.append_catalog("youtube", {"id": "v1", "title": "t"})
    ch.write_state({YT: {"seen_video_ids": ["v1"], "failed": {"v2": ch.MAX_FAILURES}, "last_count": 2, "last_synced_at": None}})
    out = cs.sync(runner=_yt_runner(["v1", "v2"], []), sleep=lambda s: None)
    assert out["new"] == 0 and "1 סרטונים לא ינוסו שוב" in out["he_message"]


@pytest.mark.parametrize("answer", ["", "  \n "])
def test_an_empty_guide_never_replaces_a_valid_one(answer):
    ch.write_guide("youtube_style_guide", "# מדריך טוב")
    f = ch.ci_dir() / "youtube_style_guide.md"
    before = f.read_bytes()
    with pytest.raises(EngineError):
        ch.write_guide("youtube_style_guide", answer)
    assert f.read_bytes() == before


def test_a_corrupt_catalog_is_never_overwritten():
    f = ch.ci_dir() / "youtube_catalog.json"
    for x in (f, f.with_name(f.name + ".bak")):
        x.write_text("{broken", encoding="utf-8")
    for write in (lambda: ch.append_catalog("youtube", {"id": "a", "title": "t"}), lambda: ch.update_catalog_item("youtube", "a", {"title": "x"})):
        with pytest.raises(EngineError):
            write()
    ch.save_sources([YT])
    out = cs.sync(runner=_yt_runner(["v1"], []), sleep=lambda s: None)
    assert out["new"] == 0 and out["errors"] and f.read_text(encoding="utf-8") == "{broken"


def test_a_corrupt_playlist_list_is_an_error_not_somebody_elses_playlists():
    f = ch.ci_dir() / "sources.json"
    f.write_text("{broken", encoding="utf-8")
    out: list[dict] = []
    Engine(out.append).handle(m.GetIntelligenceStatus(id="1"))
    assert [x["code"] for x in out if x["type"] == "error"] == ["E_STATE_CORRUPT"]
    assert next(x for x in out if x["type"] == "intelligence_status")["sources"] == [] and f.read_text(encoding="utf-8") == "{broken"


def test_a_reset_with_one_corrupt_catalog_changes_nothing():
    ch.append_catalog("youtube", {"id": "a", "title": "t", "ai_rating": 5})
    good, bad = ch.ci_dir() / "youtube_catalog.json", ch.ci_dir() / "tiktok_catalog.json"
    bad.write_text("{broken", encoding="utf-8")
    ch.write_guide("youtube_style_guide", "# מדריך")
    before = good.read_bytes()
    with pytest.raises(EngineError):
        ch.reset_ai_insights()
    assert good.read_bytes() == before and (ch.ci_dir() / "youtube_style_guide.md").is_file()


def test_a_corrupt_playlist_list_does_not_stop_the_metadata_refresh():
    ch.append_catalog("youtube", {"id": "v1", "title": "old"})
    ch.append_catalog("tiktok", {"id": "9", "title": "t", "transcript": "x", "url": "https://www.tiktok.com/@a/video/9"})
    (ch.ci_dir() / "sources.json").write_text("{broken", encoding="utf-8")
    cs.backfill_metadata(force=True, runner=_yt_runner([], []), sleep=lambda s: None, fetch=lambda u: "")
    assert next(i for i in ch.read_catalog("youtube") if i["id"] == "v1")["view_count"] == 5


def test_a_hand_placed_playlist_file_may_carry_a_bom():
    d = place_defaults()
    (d / "sources.json").write_text(json.dumps({"urls": [YT]}), encoding="utf-8-sig")
    assert ch.read_sources() == [YT]


# ------------------------------------------------------------------------------------------------ tiers and the old built-in playbook
def test_tiers_come_from_the_effective_rating():
    got = [ch.tier_of(i) for i in ({"editor_rating": 5, "ai_rating": 1}, {"ai_rating": 4}, {"ai_rating": 3}, {"ai_rating": 2}, {})]
    assert got == ["top", "top", "mid", "avoid", None]


def test_an_old_installs_built_in_playbook_is_not_used_until_something_was_learned():
    ch.write_guide("editor_thinking_playbook", "# טקסט מובנה ישן")
    assert sty.stage_context("reel") == "" and sty.channel_context() == ""
    ch.write_guide("tiktok_shorts_insights", "# תובנות")
    assert "טקסט מובנה ישן" in sty.stage_context("reel") and "טקסט מובנה ישן" not in sty.stage_context("topic_map")
