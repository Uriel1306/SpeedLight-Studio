"""Unit tests for the Hebrew normalizer, report lexer, Quote Snapper and executor (M0)."""
from __future__ import annotations

import pytest

from podcast_engine.core.hardware import ComputeTypeUnavailable, select_compute_type
from podcast_engine.pipeline.rough_cut.executor import execute
from podcast_engine.pipeline.rough_cut.hebrew_norm import base_norm, collapse, skeleton
from podcast_engine.pipeline.rough_cut.lexer import TS_RE, parse_ts, structure
from podcast_engine.pipeline.rough_cut.snapper import Anchor, Word, snap_all


# ---------- normalization ----------
@pytest.mark.parametrize("a,b,fn", [
    ("כעעןןןן", "כן", skeleton),
    ("סוסוסוסופר פארם", "סופר-פארם", collapse),
    ("שָׁלוֹם", "שלום", base_norm),
    ("‏ההסתדרות״", "ההסתדרות", base_norm),
    ("ממש", "ממש", collapse),
    ("צחוקקקק", "צחוק", collapse),
])
def test_norm_equivalences(a, b, fn):
    assert fn(a) == fn(b)


def test_sofiyot_mapped():
    assert base_norm("ךםןףץ") == "כמנפצ"


# ---------- timestamps ----------
@pytest.mark.parametrize("s,sec", [
    ("08:35", 515), ("8:35", 515), ("1:10:14", 4214), ("01:10:14", 4214), ("75:30", 4530),
])
def test_parse_ts(s, sec):
    assert parse_ts(TS_RE.search(s)) == sec


def test_ts_inside_bidi_marks_and_range():
    cmds = structure("‏08:35‏–‏09:10 להוריד מ\"אחת\" עד \"שתיים\"")
    assert cmds[0].action == "cut" and cmds[0].t_in == 515 and cmds[0].t_out == 550
    assert cmds[0].quote_in == "אחת" and cmds[0].quote_out == "שתיים"


def test_structure_classification():
    text = "\n".join([
        "פתיח בהתחלה",
        "00:17 להוריד את הטייק הראשון \"אז מה שרציתי\"",
        "00:31 - 00:43 חסות \"בחסות סופר פארם\" עד \"הנחה\" - לא לגעת",
        "00:44 \"עכשיו בואו נדבר\" עינת בשני הפריימים",
        "01:14 ביט מעוניין לפני \"בואו נעבור\"",
        "01:51 לסיים ב\"נתראה בפרק הבא\"",
        "סתם שורה בלי זמן",
    ])
    cmds = structure(text, {"intro": ["פתיח"], "meunyan_beat": ["ביט מעוניין"]})
    kinds = [(c.action, c.position) for c in cmds]
    assert kinds == [("insert_asset", "at_start"), ("cut", None), ("sponsor", None), ("marker", None),
                     ("insert_asset", "before"), ("keep", "at_end"), ("note", None)]
    assert cmds[1].prefer == "first"
    assert "both_frames" in cmds[3].tags


# ---------- snapper ----------
def _words(text: str, t0: float = 0.0, step: float = 0.4) -> list[Word]:
    out = []
    for i, w in enumerate(text.split()):
        out.append(Word(i, w, round(t0 + i * step, 3), round(t0 + i * step + 0.3, 3)))
    return out


TRANSCRIPT = (
    "שלום לכולם וברוכים הבאים אז מה שרציתי להגיד זה אז מה שרציתי להגיד זה שהשבוע היה מטורף "
    "כן באמת לא האמנתי הפרק בחסות סופר פארם עשרים אחוז הנחה עכשיו בואו נדבר על ההסתדרות ועל השביתה "
    + " ".join(f"מילה{i}" for i in range(60)) +
    " בואו נעבור לנושא הבא תודה ונתראה בפרק הבא"
)


def test_snap_phonetic_and_glued_quotes():
    words = _words(TRANSCRIPT)
    anchors = [  # report order == time order, as in a real report
        Anchor("c", "ואז מה שרציתי", 2.0, "in", prefer="last"),
        Anchor("a", "סוסוסוסופר-פארם", 9.0, "in"),
        Anchor("b", "ההסתדרותועל השביתה", 11.0, "in"),
    ]
    snaps, _ = snap_all(anchors, words)
    got = {s.anchor.key: words[s.word_idx].text for s in snaps}
    assert got["a"] == "סופר"
    assert got["b"] == "ההסתדרות"
    assert got["c"] == "אז" and snaps[0].word_idx == 9  # second take ("last")
    assert not any("order violation" in n for s in snaps for n in s.notes)


def test_retake_prefers_first_for_cut():
    words = _words(TRANSCRIPT)
    snaps, _ = snap_all([Anchor("x", "אז מה שרציתי להגיד זה", 2.0, "in", prefer="first")], words)
    assert snaps[0].word_idx == 4


def test_drift_is_estimated_and_used():
    words = _words(TRANSCRIPT, t0=30.0)  # transcript is 30 s later than the report clock
    anchors = [Anchor(f"k{i}", q, t, "in") for i, (q, t) in enumerate([
        ("שלום לכולם וברוכים", 0.0), ("שהשבוע היה מטורף", 5.6), ("עשרים אחוז הנחה", 9.6),
        ("עכשיו בואו נדבר", 10.8), ("בואו נעבור לנושא הבא", 36.0)])]
    snaps, drift = snap_all(anchors, words, window=35.0)
    assert 28 <= drift["drift_sec"] <= 32
    assert all(s.confidence in ("green", "yellow") for s in snaps)


def test_missing_quote_is_red():
    words = _words(TRANSCRIPT)
    snaps, _ = snap_all([Anchor("m", "משפט שלא נאמר בכלל בפרק", 5.0, "in")], words)
    assert snaps[0].confidence == "red"


def test_low_information_quote_capped_yellow():
    words = _words(TRANSCRIPT)
    snaps, _ = snap_all([Anchor("y", "כעעןןןן", 6.8, "in")], words)
    assert words[snaps[0].word_idx].text == "כן" and snaps[0].confidence == "yellow"


def test_executor_cut_list_to_keep_intervals():
    words = _words(TRANSCRIPT)
    text = "\n".join([
        "00:00 להתחיל מ\"שלום לכולם\"",
        "00:02 להוריד את הטייק הראשון \"אז מה שרציתי להגיד זה\"",
        "00:34 לסיים ב\"ונתראה בפרק הבא\"",
    ])
    res = execute(structure(text), words)
    assert res.semantics == "cut-list"
    spans = [(k.w_start, k.w_end) for k in res.keeps]
    assert spans == [(0, 3), (9, len(words) - 1)]


# ---------- compute type ----------
def test_compute_type_preferences():
    assert select_compute_type("cpu", {"float32", "int16", "int8", "int8_float32"}) == "int8"
    assert select_compute_type("cuda", {"float16", "int8_float16", "int8"}) == "int8_float16"
    assert select_compute_type("cuda", {"float16", "float32"}) == "float16"
    with pytest.raises(ComputeTypeUnavailable):
        select_compute_type("cpu", {"int16"})


def test_numbers_digits_vs_words():
    assert base_norm("וקבלו 20 % הנחה") == base_norm("וקבלו עשרים אחוז הנחה")


def test_rotated_retake_span_does_not_score_perfect():
    # regression (M0): order-insensitive scoring let "רציתי להגיד זה אז מה" match "אז מה שרציתי להגיד זה"
    words = _words("אז מה אשר רציתי להגיד זה אז מה אשר רציתי להגיד זה שהשבוע")
    snaps, _ = snap_all([Anchor("i", "אז מה שרציתי להגיד זה", 0.5, "in", prefer="first"),
                         Anchor("o", "אז מה שרציתי להגיד זה", 0.5, "out", prefer="first", not_before="i")], words)
    assert (snaps[0].word_idx, snaps[1].word_idx) == (0, 5)
