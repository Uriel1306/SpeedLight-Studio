"""M5 end to end on the real Hebrew clip with a MOCKED LLM: auto-edit + Shorts + every deliverable, Hebrew-named workspace."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from podcast_engine.core import offsets as off
from podcast_engine.core.procs import CancelToken
from podcast_engine.intelligence import auto_edit as ae
from podcast_engine.models.state import RunSettings
from podcast_engine.models.timeline import OffsetMap
from podcast_engine.models.transcript import Transcript
from podcast_engine.pipeline import jobs
from podcast_engine.workspace import projects

from .test_rough_cut_e2e import n_frames, project, transcribed  # noqa: F401  (fixtures)

PERSONA = """schema_version: 1
show: { name: "בדיקה", language: he, hosts: [{ id: A, name: "א", channel: left }] }
cleanup: { max_silence_ms: 700, filler_words: ["אממ"] }
shorts: { min_count: 1, max_count: 2, min_duration_sec: 10, max_duration_sec: 25, quality_floor: 0 }
sponsors: []
"""


class Mock:
    """Scripted provider with the LlmClient.generate contract; records every prompt it was shown."""

    def __init__(self, tr: Transcript):
        self.tr, self.prompts = tr, []
        ids = [s.id for s in tr.sentences]
        self.ids = ids

    def generate(self, system, user, schema, *, cache=True):
        self.prompts.append(user)
        n = len(self.ids)
        if schema is ae.WindowPlan:
            return ae.WindowPlan(
                removals=[ae.Removal(from_id=self.ids[3], to_id=self.ids[3], reason="retake")],
                chapters=[ae.ChapterOut(at_id=self.ids[0], title_he="פתיחה"), ae.ChapterOut(at_id=self.ids[n // 2], title_he="אמצע")],
                shorts=[ae.ShortOut(from_id=self.ids[1], to_id=self.ids[min(n - 1, 8)], virality=90, title_he="קליפ א", hook="הוק א", why_he="פתיחה חזקה"),
                        ae.ShortOut(from_id=self.ids[n // 2], to_id=self.ids[min(n - 1, n // 2 + 7)], virality=80, title_he="קליפ ב", hook="הוק ב", why_he="סיום טוב"),
                        ae.ShortOut(from_id=self.ids[2], to_id=self.ids[7], virality=70, title_he="חופף", hook="", why_he="")],
                summary="סיכום.")
        raise AssertionError(schema)


def run_job(pdir: Path, env: dict, monkeypatch, mock=None, **kw) -> list[dict]:
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    out: list[dict] = []
    res = jobs.execute_job(pdir, job_id="t", emit=lambda t, **k: out.append({"type": t, **k}), cancel=CancelToken(), mode="auto",
                           settings=RunSettings(asr_chunk_sec=30, preflight_settle_sec=0), keys={"gemini": "FAKE-KEY"},
                           llm_factory=(lambda p, mdl: mock) if mock else None, **kw)
    out.append({"type": "_result", "res": res})
    return out


def test_auto_edit_and_shorts_end_to_end(project, monkeypatch):
    pdir, env = project
    (pdir / ".studio" / "editorial_persona.yaml").write_text(PERSONA, encoding="utf-8")
    tr = Transcript.model_validate_json((pdir / ".studio" / "transcript.json").read_text(encoding="utf-8"))
    mock = Mock(tr)
    ev = run_job(pdir, env, monkeypatch, mock)
    assert ev[-1]["res"] == "done", [e for e in ev if e["type"] in ("error", "warning")]
    assert mock.prompts and all("U0001" in p for p in mock.prompts[:1])

    out = pdir / "output"
    for f in ["Full_Podcast_Clean.mp4", "Full_Podcast_Clean.srt", "Full_Podcast_Transcript.txt", "timecodes_report.txt", "Edit_Timeline_Premiere.xml",
              "Edit_Timeline.fcpxml", "Edit_Timeline.otio", "Markers_Resolve.edl", "Shorts_Rationale.md"]:
        assert (out / f).is_file() and (out / f).stat().st_size > 0, f
    dec = json.loads((pdir / ".studio" / "decisions.json").read_text(encoding="utf-8"))
    assert dec["mode"] == "auto" and 1 <= len(dec["shorts"]) <= 2
    assert [c["title_he"] for c in dec["chapters"]] == ["פתיחה", "אמצע"] and dec["cut_reasons"]["retake"] == 1

    for s in dec["shorts"]:
        mp4, srt = out / "Shorts" / f"{s['id']}.mp4", out / "Shorts" / f"{s['id']}.srt"
        assert mp4.is_file() and srt.read_bytes().startswith(b"\xef\xbb\xbf1\n")
        info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(mp4)],
                                         capture_output=True, text=True).stdout)
        d = {x["codec_type"]: float(x["duration"]) for x in info["streams"]}
        assert abs(d["audio"] - d["video"]) < 0.06 and 8 <= d["video"] <= 27, d

    omap = OffsetMap.model_validate_json((pdir / ".studio" / "offset_map.json").read_text(encoding="utf-8"))
    assert off.check_invariants(omap) == [] and n_frames(out / "Full_Podcast_Clean.mp4") == omap.master_frames

    md = (out / "Shorts_Rationale.md").read_text(encoding="utf-8")
    assert "Short_01" in md and "פתיחה חזקה" in md or "סיום טוב" in md
    assert "מועמדים מובילים שנדחו" in md                                  # the overlapping third candidate was rejected by the guardrails
    met = json.loads((pdir / ".studio" / "Episode_Metrics.json").read_text(encoding="utf-8"))
    assert met["shorts_count"] == len(dec["shorts"]) and met["clean_duration_sec"] < met["raw_duration_sec"] and met["cuts_by_reason"]["retake"] == 1
    assert met["stages"]["transcribe"]["cached"] is True
    assert any(o["kind"] == "episode_metrics" for o in ev[-2]["outputs"]) and any(o["kind"].startswith("short:") for o in ev[-2]["outputs"])
    assert any(o["kind"] == "shorts_rationale" for o in ev[-2]["outputs"])
    assert "FAKE-KEY" not in "".join(p.read_text(encoding="utf-8", errors="ignore") for p in (pdir / ".studio").rglob("*.json"))

    # second run: nothing re-runs; a changed provider/model/privacy switch re-plans from decide on
    ev2 = run_job(pdir, env, monkeypatch, mock)
    stages = {e["stage"]: e["status"] for e in ev2 if e["type"] == "stage"}
    assert set(stages.values()) == {"skipped_cached"}, stages


def test_local_only_runs_without_any_llm_and_without_shorts(project, monkeypatch):
    pdir, env = project
    projects.update_meta(pdir, None, False)
    called = []
    ev = run_job(pdir, env, monkeypatch, type("X", (), {"generate": lambda *a, **k: called.append(1)})())
    assert ev[-1]["res"] == "done" and called == []
    assert any(e["type"] == "warning" and e["code"] == "W_AUTO_LOCAL_ONLY" for e in ev)
    out = pdir / "output"
    assert (out / "Full_Podcast_Clean.mp4").is_file() and not (out / "Shorts").exists()
    assert "לא נבחרו קליפים" in (out / "Shorts_Rationale.md").read_text(encoding="utf-8")
    met = json.loads((pdir / ".studio" / "Episode_Metrics.json").read_text(encoding="utf-8"))
    assert met["shorts_count"] == 0


def test_stale_shorts_are_removed_when_the_plan_changes(project, monkeypatch):
    pdir, env = project
    (pdir / ".studio" / "editorial_persona.yaml").write_text(PERSONA, encoding="utf-8")
    tr = Transcript.model_validate_json((pdir / ".studio" / "transcript.json").read_text(encoding="utf-8"))
    run_job(pdir, env, monkeypatch, Mock(tr))
    assert list((pdir / "output" / "Shorts").glob("*.mp4"))
    projects.update_meta(pdir, None, False)                                # privacy switch -> new plan without Shorts
    ev = run_job(pdir, env, monkeypatch, None)
    assert ev[-1]["res"] == "done" and not list((pdir / "output" / "Shorts").glob("*"))
