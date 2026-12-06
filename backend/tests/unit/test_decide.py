"""M2 alignment: report -> snapped keeps -> decisions.json, incl. drift, spelling variants, notes and asset modes."""
from __future__ import annotations

import pytest

from podcast_engine.models.assets import validate_assets_text
from podcast_engine.pipeline.decide import build_decisions
from podcast_engine.pipeline.rough_cut.executor import execute
from podcast_engine.pipeline.rough_cut.lexer import clean_text, structure
from podcast_engine.pipeline.rough_cut.snapper import Word

SYL = ["בר", "גל", "דן", "הם", "זך", "חל", "טם", "יס"]
STEP = 0.5


def vocab(i: int) -> str:
    return SYL[i % 8] + SYL[(i // 8) % 8] + SYL[(i // 64) % 8]


def make_words(n=420, variants: dict[int, str] | None = None) -> list[Word]:
    return [Word(i, (variants or {}).get(i, vocab(i)), i * STEP, i * STEP + 0.4) for i in range(n)]


def mmss(t: float) -> str:
    return f"{int(t) // 60:02d}:{int(t) % 60:02d}"


def q(words: list[Word], a: int, b: int) -> str:
    return "״" + " ".join(w.text for w in words[a:b + 1]) + "״"


def report(words: list[Word], drift: float = 0.0, beat: bool = True) -> str:
    t = lambda i, end=False: mmss(words[i].end + drift if end else words[i].start + drift)  # noqa: E731
    L = [f"להיכנס {t(10)} {q(words, 10, 12)}", f"לצאת {t(39, True)} אחרי {q(words, 37, 39)}",
         "עינת בשני הפריימים סומכת עלייך",
         f"להיכנס {t(60)} {q(words, 60, 62)}", f"לצאת {t(99, True)} אחרי {q(words, 97, 99)}",
         "פתיח",
         f"להיכנס {t(120)} {q(words, 120, 122)}"]
    L.append(f"לצאת לביט מעוניין {mmss(90 + drift)} עד {mmss(110 + drift)}" if beat else f"לצאת {t(179, True)} אחרי {q(words, 177, 179)}")
    L += [f"להיכנס {t(240)} {q(words, 240, 242)}", f"לצאת {t(300, True)} אחרי {q(words, 298, 300)}"]
    return "\n".join(L) + "\n"


def assets(mode: str):
    amap, errs, _ = validate_assets_text(f"""
schema_version: 1
root: "./assets"
assets:
  intro: {{ file: "intro.mp4", aliases: ["פתיח"], kind: intro, mode: insert_external }}
  meunyan_beat: {{ file: "b.mp4", aliases: ["ביט מעוניין"], kind: beat, mode: {mode} }}
""")
    assert errs == []
    return amap


def decide(words, text, mode="insert_external"):
    amap = assets(mode)
    res = execute(structure(clean_text(text), amap.aliases()), words)
    return build_decisions(res, words, amap)


def test_basic_keeps_are_numbered_ordered_and_green():
    words = make_words()
    dec, warns = decide(words, report(words, beat=False))
    assert [k.id for k in dec.keeps] == ["K01", "K02", "K03", "K04"]
    assert [(k.w_start, k.w_end) for k in dec.keeps[:2]] == [(10, 39), (60, 99)]
    assert all(k.confidence == "green" for k in dec.keeps) and "W_ANCHORS_NEED_REVIEW" not in warns
    assert dec.keeps[0].provenance[0].lines


def test_both_frames_note_attaches_to_the_next_keep():
    words = make_words()
    dec, _ = decide(words, report(words))
    cam = [m for m in dec.markers if m.category == "CAM"]
    assert len(cam) == 1 and cam[0].at_word == 60 and "בשני הפריימים" in cam[0].note


def test_asset_insert_external_keeps_slot_as_exact_fraction():
    words = make_words()
    dec, _ = decide(words, report(words), "insert_external")
    beat = [i for i in dec.inserts if i.asset == "meunyan_beat"][0]
    assert beat.mode == "insert_external" and beat.slot_report == ["90/1", "110/1"]
    third = next(k for k in dec.keeps if k.id == beat.after_keep)
    assert 175 <= third.w_end <= 182                      # the keep ends where the slot starts (90 s = word 180)
    assert not [m for m in dec.markers if m.category == "BEAT"]
    intro = [i for i in dec.inserts if i.asset == "intro"][0]
    assert intro.after_keep == "K02"


def test_asset_source_segment_extends_keep_and_adds_beat_marker():
    words = make_words()
    dec, _ = decide(words, report(words), "source_segment")
    assert [i.asset for i in dec.inserts] == ["intro"]    # no beat insert
    third = next(k for k in dec.keeps if k.w_start == 120)
    assert 217 <= third.w_end <= 221                      # extended through the slot end (110 s = word 220)
    assert third.w_end < 240                              # never into the next keep
    beat = [m for m in dec.markers if m.category == "BEAT"]
    assert len(beat) == 1 and 178 <= beat[0].at_word <= 182 and beat[0].note == "meunyan_beat"


@pytest.mark.parametrize("drift", [4.0, -3.0])
def test_report_clock_drift_is_absorbed(drift):
    words = make_words()
    dec, _ = decide(words, report(words, drift=drift, beat=False))
    assert abs(abs(dec.drift.drift_sec) - abs(drift)) < 1.0
    assert [(k.w_start, k.w_end) for k in dec.keeps[:2]] == [(10, 39), (60, 99)]
    assert all(k.confidence in ("green", "yellow") for k in dec.keeps)


def test_elongations_and_spelling_variants_still_snap():
    base = make_words()
    words = make_words(variants={10: base[10].text + base[10].text[-1] * 5,        # "בררר...": ASR elongation
                                  11: base[11].text.replace("ל", "ל"),
                                  39: base[39].text + base[39].text[-1] * 4})
    text = report(base, beat=False)                                                # report written from the clean spelling
    dec, _ = decide(words, text)
    assert (dec.keeps[0].w_start, dec.keeps[0].w_end) == (10, 39)
    assert dec.keeps[0].confidence in ("green", "yellow")


def test_unmatched_quote_is_red_and_flagged():
    words = make_words()
    text = report(words, beat=False).replace(q(words, 60, 62), "״משפט שלא נאמר בכלל פה״")
    dec, warns = decide(words, text)
    assert "W_ANCHORS_NEED_REVIEW" in warns
    assert any(s.confidence == "red" for s in dec.snaps) or dec.unresolved_lines
