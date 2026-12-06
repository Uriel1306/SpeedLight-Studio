"""Golden: the verbatim Episode 81 editor report (PRD v3 Appendix A) must parse deterministically.

Structure is asserted exactly. Execution runs against the mock transcript from spikes/dry_run_ep81.py
(report quotes at report time + 4.3 s drift); replace with the real Episode 81 transcript when available.
"""
from __future__ import annotations

import sys
from pathlib import Path

from podcast_engine.pipeline.rough_cut.executor import execute
from podcast_engine.pipeline.rough_cut.lexer import load_report, structure

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "spikes"))
from dry_run_ep81 import ASSETS, SPONSORS, mock_transcript  # noqa: E402

REPORT = ROOT / "tests/golden/fixtures/ep81_report.txt"


def _cmds():
    return structure(load_report(REPORT), ASSETS, sponsor_terms=SPONSORS)


def test_ep81_structure():
    cmds = _cmds()
    kinds = [c.action for c in cmds]
    assert kinds.count("keep") == 28 and kinds.count("insert_asset") == 2 and kinds.count("marker") == 5
    assert kinds.count("cut") == 0 and kinds.count("sponsor") == 0
    assert not any("unpaired" in c.tags for c in cmds)
    keeps = [c for c in cmds if c.action == "keep"]
    assert all(c.t_in is not None and c.t_out is not None and c.t_in < c.t_out for c in keeps)
    assert [c.t_in for c in keeps] == sorted(c.t_in for c in keeps)
    first, last = keeps[0], keeps[-1]
    assert (first.t_in, first.t_out, first.quote_in, first.quote_out) == (515, 570, "יש לי את הכוס הכחולה", "על זה")
    assert (last.t_in, last.t_out) == (6520, 6843)  # 01:48:40 → 01:54:03 (HH:MM:SS after MM:SS)


def test_ep81_edge_cases():
    cmds = _cmds()
    by_in = {c.t_in: c for c in cmds if c.action == "keep"}
    # keywords inside quotes are content, not instructions: "...רוצה לצאת לחסות?" is a keep, not exit/sponsor
    assert by_in[4338].quote_in == "וואו איזה כבד את רוצה לצאת לחסות?" and "sponsor" not in by_in[4338].tags
    assert "laughter" in by_in[4338].tags                      # ״כעעןןןן״+צחוק עינת
    assert by_in[1833].quote_in == "זה יותר העניין שאת"         # ellipsis: in-anchor is the head
    assert "sponsor" in by_in[1960].tags                      # בחסות סוסוסוסופר פארם
    beat = next(c for c in cmds if c.asset_key == "meunyan_beat")
    assert beat.position == "between" and beat.asset_slot == (6240, 6264)
    assert by_in[6238].t_out == 6240 and by_in[6238].quote_out is None  # exit by time only
    intro = next(c for c in cmds if c.asset_key == "intro")
    assert intro.position == "between" and intro.line_no == 7
    markers = [c for c in cmds if c.action == "marker"]
    assert all("both_frames" in m.tags and m.position == "between" for m in markers)


def test_ep81_execution_on_mock_transcript():
    cmds = _cmds()
    words = mock_transcript(cmds, drift=4.3)
    res = execute(cmds, words)
    d = res.drift["drift_sec"]
    assert 3.8 <= d <= 4.8
    assert res.semantics == "keep-list" and len(res.keeps) == 28 and not res.unresolved
    assert not any(s.confidence == "red" for s in res.snaps)
    by_line = {c.line_no: c for c in cmds}
    for k in res.keeps:  # every boundary within 1 s of the report time after drift correction
        c = by_line[k.provenance[0]]
        assert abs(words[k.w_start].start - d - c.t_in) < 1.0
        assert abs(words[k.w_end].end - d - c.t_out) < 1.0
    blocks = [(round(words[x].start - d), round(words[y].end - d)) for x, y, _ in res.sponsor_blocks]
    assert blocks == [(1960, 2005), (4846, 5227)]  # 32:40–33:25 and 01:20:46–01:27:07
    assert [i.asset_key for i in res.inserts] == ["intro", "meunyan_beat"]
    assert all(i.at_word is not None for i in res.inserts) and all(m.at_word is not None for m in res.markers)


def test_ep81_real_asr_excerpt():
    """Real ivrit ASR words from the Episode 81 excerpt in training/ (clip t=0 ≈ report 08:34).
    The report's first three anchors must land on the right words; the editor's "בדיוק על הגישה" vs. ASR
    "על הגישה" must be yellow (edge word dropped), not red, and nothing may be wrong-but-green."""
    import json

    from podcast_engine.pipeline.rough_cut.executor import build_anchors
    from podcast_engine.pipeline.rough_cut.snapper import Word, snap_all

    raw = json.loads((ROOT / "tests/golden/fixtures/ep81_clip_words_0-120s.json").read_text(encoding="utf-8"))
    words = [Word(i, w["text"], w["start"] + 514.0, w["end"] + 514.0) for i, w in enumerate(raw["words"])]
    anchors = [a for a in build_anchors(_cmds()) if a.t_report is not None and a.t_report <= 600]
    snaps, _ = snap_all(anchors, words)
    got = {s.anchor.key: (words[s.word_idx].text, round(words[s.word_idx].start - 514, 1), s.confidence) for s in snaps}
    assert got["L5.keep.in"] == ("יש", 0.0, "green")
    assert got["L5.keep.out"][0].startswith("זה") and got["L5.keep.out"][1] == 55.5   # "ונהיה על זה." before the intro
    assert got["L8.keep.in"] == ("על", 69.7, "yellow")                                 # "בדיוק" not in ASR
