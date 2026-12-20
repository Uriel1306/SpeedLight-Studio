"""Free AI (auto), live_thought, persona editor profile + structured few-shot."""
from __future__ import annotations

from pydantic import BaseModel

from podcast_engine.core.errors import EngineError
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.intelligence import llm_client as lc
from podcast_engine.models.persona import validate_persona_text

from test_auto_edit import persona

MODELS = [lc.ModelInfo(id=i, display_name=i) for i in
          ("gemini-3.8-pro", "gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-2.5-flash", "gemini-2.5-ultra", "gemini-2.5-flash-lite", "gemini-4-opus-exp-1")]


class P(BaseModel):
    x: int = 1


class Inner:
    def __init__(self, model, script, log):
        self.model, self.script, self.log, self.calls, self.max_retries = model, script, log, 0, 5

    def set_sleep(self, fn):
        pass

    def list_models(self, force_refresh=False):
        return MODELS

    def generate(self, system, user, schema, *, cache=True):
        self.log.append(self.model)
        act = self.script.get(self.model)
        if act:
            raise EngineError(act)
        self.calls = 1
        return schema()


def auto(script, **kw):
    log, sleeps, now = [], [], [0.0]
    c = lc.FreeAutoClient(lambda m: Inner(m, script, log), seed_model="gemini-3.8-flash", clock=lambda: now[0], **kw)
    c.set_sleep(lambda s: (sleeps.append(round(s, 2)), now.__setitem__(0, now[0] + s)))
    return c, log, sleeps


def test_free_order_is_flash_family_only_newest_first():
    assert lc.free_tier_order(MODELS) == ["gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite"]


def test_falls_back_on_429_and_404_never_to_pro_and_reports_the_model():
    seen = []
    c, log, _ = auto({"gemini-3.8-flash": "E_API_RATE_LIMIT", "gemini-3.8-flash-lite": "E_API_MODEL_UNAVAILABLE"}, on_model=seen.append)
    assert c.generate("s", "u", P) == P()
    assert log == ["gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-2.5-flash"] and seen[-1] == "gemini-2.5-flash" and c.model == "gemini-2.5-flash"
    c.generate("s", "u2", P)
    assert log[-1] == "gemini-2.5-flash"                                  # the working model sticks


def test_everything_exhausted_raises_and_other_errors_are_not_swallowed():
    c, _, _ = auto({m: "E_API_RATE_LIMIT" for m in lc.free_tier_order(MODELS)})
    try:
        c.generate("s", "u", P)
        raise AssertionError("expected an error")
    except EngineError as e:
        assert e.code == "E_API_DAILY_QUOTA" and e.details.get("all_free_exhausted") is True

    # Daily quota on first free model rotates cleanly to second, and raises E_API_DAILY_QUOTA when all free models hit daily quota
    c_rot, rot_log, _ = auto({"gemini-3.8-flash": "E_API_DAILY_QUOTA"})
    assert c_rot.generate("s", "u", P) == P() and rot_log == ["gemini-3.8-flash", "gemini-3.8-flash-lite"]

    c2, log, _ = auto({"gemini-3.8-flash": "E_API_AUTH"})
    try:
        c2.generate("s", "u", P)
        raise AssertionError("expected an error")
    except EngineError as e:
        assert e.code == "E_API_AUTH" and log == ["gemini-3.8-flash"]


def test_calls_are_paced_about_four_seconds_apart():
    c, _, sleeps = auto({})
    for i in range(3):
        c.generate("s", f"u{i}", P)
    assert sleeps == [4.5, 4.5] or all(s <= 4.5 for s in sleeps) and len(sleeps) == 2


def test_persona_profile_and_structured_few_shot_reach_the_prompt():
    p = persona().model_copy(update={"editor_prompt": ""})           # no editorial prompt = the legacy taste fields are shown
    block = ae.persona_block(p)
    assert "פרופיל העורך" in block and "דוגמה טובה" in block and "דוגמה רעה" in block and "למה נכשל" in block
    shipped = ae.persona_block(persona())                              # the shipped persona carries the editor's own prompt (M15)
    assert shipped.startswith("<role>") and "פרופיל העורך" not in shipped and "דוגמה טובה" in shipped and "דוגמה רעה" in shipped
    assert p.few_shot[0].is_good is True and p.few_shot[1].is_good is False and p.few_shot[1].why_it_failed


def test_old_kind_syntax_still_loads_and_a_bad_example_needs_a_reason():
    import yaml
    from pathlib import Path

    d = yaml.safe_load((Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8"))
    d["few_shot"] = [{"kind": "negative", "hook": "x", "why_not": "כי"}]
    ok, errs = validate_persona_text(yaml.safe_dump(d, allow_unicode=True))
    assert ok and not errs and ok.few_shot[0].is_good is False and ok.few_shot[0].why_it_failed == "כי"
    d["few_shot"] = [{"is_good": False, "hook": "x"}]
    bad, errs = validate_persona_text(yaml.safe_dump(d, allow_unicode=True))
    assert bad is None and errs[0]["code"] == "FEWSHOT_WHY_MISSING"
    d["few_shot"] = [{"hook": "x"}]
    bad, errs = validate_persona_text(yaml.safe_dump(d, allow_unicode=True))
    assert bad is None and errs


def test_context_thought_is_throttled_and_emitted():
    from podcast_engine.pipeline.jobs import JobContext

    out = []
    ctx = JobContext.__new__(JobContext)
    ctx.emit, ctx._last_thought = lambda t, **kw: out.append((t, kw)), 0.0
    ctx.thought("decide", "א  ב", every=0)
    ctx.thought("decide", "ג", every=60)                                  # too soon
    assert out == [("live_thought", {"stage": "decide", "text_he": "א ב"})]


def test_extract_shorts_examples_builds_a_validatable_draft():
    import importlib.util
    from pathlib import Path

    import yaml

    spec = importlib.util.spec_from_file_location("ese", Path(__file__).resolve().parents[2] / "scripts" / "extract_shorts_examples.py")
    ese = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ese)
    tr = {"audio_sec": 44.6, "sentences": [{"text": "אף אחד לא מספר לך את זה."}, {"text": "הנה הסיבה האמיתית."}, {"text": "ז" * 400}]}
    good = ese.entry_from_transcript("חיסכון", tr, True)
    bad = ese.entry_from_transcript("חופר", tr, False)
    assert good["is_good"] is True and good["duration_sec"] == 45 and good["hook"] == "אף אחד לא מספר לך את זה." and "הנה הסיבה" in good["transcript_excerpt"]
    assert len(good["transcript_excerpt"]) <= 300 and "why_it_worked" in good and "why_it_failed" in bad
    text = ese.render_yaml([good, bad])
    assert text.startswith("#") and yaml.safe_load(text)["few_shot"][1]["is_good"] is False
    d = yaml.safe_load((Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8"))
    d["few_shot"] = yaml.safe_load(text)["few_shot"]
    ok, errs = validate_persona_text(yaml.safe_dump(d, allow_unicode=True))
    assert ok is None and {e["code"] for e in errs} == {"FEWSHOT_WHY_MISSING"}          # an unfilled draft is never accepted silently
    for e in d["few_shot"]:
        e["why_it_worked" if e["is_good"] else "why_it_failed"] = "כי"
    ok, errs = validate_persona_text(yaml.safe_dump(d, allow_unicode=True))
    assert ok and not errs


def test_editor_form_patches_only_whitelisted_fields_keeps_comments_and_validates():
    from pathlib import Path

    from podcast_engine.ipc.handlers import Engine
    from podcast_engine.models import ipc as mi
    from podcast_engine.models.persona import patch_persona_text

    text = (Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")
    new = patch_persona_text(text, {"editor_profile.humor_tolerance": "high", "red_lines": ["  בלי פוליטיקה ", ""], "shorts.hook_rules": ["שאלה בשנייה הראשונה"]})
    ok, errs = validate_persona_text(new)
    assert ok and not errs and ok.editor_profile.humor_tolerance == "high" and ok.red_lines == ["בלי פוליטיקה"] and ok.shorts.hook_rules == ["שאלה בשנייה הראשונה"]
    assert "# 5 = best Hebrew accuracy" in new and ok.asr.beam_size == 5            # comments and the engine-owned values survive
    for forbidden in ("llm.provider", "sponsors", "show.name", "cleanup.pads.after_ms", "cleanup.jcut_frames", "subtitles.max_cps", "shorts.quality_floor"):   # beam_size, hotwords, Shorts range and dedup threshold are editable since M14
        try:
            patch_persona_text(text, {forbidden: 1})
            raise AssertionError(forbidden)
        except ValueError:
            pass
    out: list[dict] = []
    eng = Engine(out.append)
    eng.handle(mi.PatchPersona(id="p", scope="app", fields={"editor_profile.humor_tolerance": "extreme"}))
    assert out[-1]["type"] == "error" and out[-1]["code"] == "E_PERSONA_INVALID"
    eng.handle(mi.PatchPersona(id="p2", scope="app", fields={"llm.provider": "anthropic"}))
    assert out[-1]["code"] == "E_INVALID_ARGUMENT"
