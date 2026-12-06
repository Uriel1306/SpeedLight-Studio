"""M3 report executor polish: clock formats, keep/cut mixes, audio patches, sponsor chapters, EDL + YouTube chapters, SRT marks."""
from __future__ import annotations

import json

from podcast_engine.core import offsets as off, timebase as tb
from podcast_engine.export import captions_writer as cw
from podcast_engine.models.timeline import Decisions, Keep, SponsorBlock
from podcast_engine.pipeline.decide import build_decisions
from podcast_engine.pipeline.optimize import build_offset_map
from podcast_engine.pipeline.rough_cut.executor import execute
from podcast_engine.pipeline.rough_cut.lexer import clean_text, structure
from podcast_engine.pipeline.rough_cut.snapper import Word

from test_decide import STEP, make_words, mmss, q
from test_optimize import PERSONA, RATE, transcript

SPONSORS = ("סופר פארם",)


def run(words, text, sponsor_terms=()):
    return execute(structure(clean_text(text), None, sponsor_terms=sponsor_terms), words)


def test_mmss_and_hhmmss_are_both_read():
    words = make_words(900)
    t = lambda i: words[i].start  # noqa: E731
    text = (f"להיכנס {mmss(t(10))} {q(words, 10, 12)}\nלצאת {mmss(words[30].end)} אחרי {q(words, 28, 30)}\n"
            f"להיכנס 00:{mmss(t(300))} {q(words, 300, 302)}\nלצאת 00:{mmss(words[330].end)} אחרי {q(words, 328, 330)}\n")
    cmds = structure(clean_text(text))
    assert [c.t_in for c in cmds if c.action == "keep"] == [int(t(10)), int(t(300))]
    res = execute(cmds, words)
    assert [(k.w_start, k.w_end) for k in res.keeps] == [(10, 30), (300, 330)]


def test_mixed_cut_and_keep_directives_resolve_to_keep_intervals():
    words = make_words(420)
    text = (f"להיכנס {mmss(words[10].start)} {q(words, 10, 12)}\nלצאת {mmss(words[150].end)} אחרי {q(words, 148, 150)}\n"
            f"להוריד {mmss(words[60].start)} {q(words, 60, 62)} עד {q(words, 80, 82)}\n")
    res = run(words, text)
    spans = [(k.w_start, k.w_end) for k in res.keeps]
    assert len(spans) >= 1 and all(a < b for a, b in spans)
    assert not any(a <= 70 <= b for a, b in spans), "the cut region must not survive"


def test_laugh_and_sponsor_tags_and_framing_note():
    words = make_words(420)
    words[100] = Word(100, "סופר", 100 * STEP, 100 * STEP + 0.4)
    words[101] = Word(101, "פארם", 101 * STEP, 101 * STEP + 0.4)
    q2 = "״סופר פארם״"
    text = (f"להיכנס {mmss(words[90].start)} ״{words[90].text} {words[91].text}״\nלצאת {mmss(words[130].end)} אחרי ״{words[129].text} {words[130].text}״\n"
            f"להיכנס {mmss(words[100].start)} {q2} + צחוק\nלצאת {mmss(words[110].end)} אחרי ״{words[109].text} {words[110].text}״\n"
            "עינת בשני הפריימים\n")
    cmds = structure(clean_text(text), None, sponsor_terms=SPONSORS)
    keeps = [c for c in cmds if c.action == "keep"]
    assert any("laughter" in c.tags for c in keeps)
    assert any("sponsor" in c.tags for c in keeps)
    assert any(c.action == "marker" and "both_frames" in c.tags for c in cmds)


def test_audio_patch_lexes_executes_and_lands_in_decisions():
    words = make_words(420)
    text = (f"להיכנס {mmss(words[10].start)} {q(words, 10, 12)}\nלצאת {mmss(words[150].end)} אחרי {q(words, 148, 150)}\n"
            f"{mmss(words[60].start)} שיעול {q(words, 60, 61)}\n")
    cmds = structure(clean_text(text))
    assert [c.action for c in cmds].count("audio_patch") == 1
    res = execute(cmds, words)
    assert len(res.audio_patches) == 1 and res.audio_patches[0][0] <= 60 <= res.audio_patches[0][1]
    dec, _ = build_decisions(res, words, None)
    assert dec.audio_patches and dec.audio_patches[0]["w_start"] <= 60
    assert (dec.keeps[0].w_start, dec.keeps[0].w_end) == (10, 150)          # a patch never removes picture


def omap(keeps, **dkw):
    dec = Decisions(keeps=[Keep(id=f"K{i + 1:02d}", w_start=a, w_end=b, confidence="green") for i, (a, b) in enumerate(keeps)], **dkw)
    return build_offset_map(dec, transcript(), RATE, 50 * 300, "v.mp4", "a.wav", PERSONA, {}, roomtone_rel=".studio/roomtone.wav")


def test_audio_patch_becomes_a_master_range_inside_the_kept_picture():
    m = omap([(10, 60), (100, 140)], audio_patches=[{"w_start": 20, "w_end": 21, "line": 3}, {"w_start": 70, "w_end": 71, "line": 4}])
    assert m.roomtone_path == ".studio/roomtone.wav"
    assert len(m.audio_patches) == 1                                         # the second patch sits in cut material: nothing to patch
    p = m.audio_patches[0]
    f0 = tb.time_to_frame(tb.float_to_fraction(20 * 0.5), RATE, "floor")
    assert off.src_frame_to_master(m, "V1", f0) <= p["master_in"] <= off.src_frame_to_master(m, "V1", f0) + 1
    assert 0 < p["frames"] <= 60 and p["master_in"] + p["frames"] <= m.master_frames


def test_sponsor_block_opens_a_chapter_marker():
    m = omap([(10, 60), (100, 140)], sponsor_blocks=[SponsorBlock(w_start=100, w_end=140)])
    sp = [x for x in m.markers if x["category"] == "SPONSOR"]
    assert len(sp) == 1 and 0 <= sp[0]["master_frame"] - m.segments[1].master_in <= 10      # the block's first word, just inside the padded segment


def test_edl_maps_every_segment_with_source_times():
    m = omap([(10, 60), (100, 140)])
    ev = cw.edl_events(m)
    assert len(ev) == 2 and ev[0].startswith("001  V1")
    a = m.segments[0]
    assert cw._edl_tc(a.src_in, RATE) in ev[0] and cw._edl_tc(a.src_out, RATE) in ev[0] and cw._edl_tc(a.master_in, RATE) in ev[0]
    txt = cw.write_timecodes(m).decode("utf-8")
    assert "# EDL (CMX3600 mapping)" in txt and "FCM: NON-DROP FRAME" in txt and txt.startswith("\ufeff")


def test_youtube_chapters_follow_the_platform_rules():
    base = [{"category": "BEAT", "master_frame": 60 * 50, "note": "ביט"}, {"category": "SPONSOR", "master_frame": 120 * 50, "note": "ספונסר"}]
    m = omap([(10, 150), (200, 390)])
    m.master_frames = 600 * 50
    m.markers = list(base)
    ch = cw.youtube_chapters(m)
    assert [f for f, _ in ch] == [0, 3000, 6000] and ch[0][1] == "פתיחה"
    txt = cw.write_timecodes(m).decode("utf-8")
    assert "# YouTube chapters\n0:00 פתיחה\n1:00 ביט\n2:00 ספונסר" in txt
    m.markers = base[:1]
    assert cw.youtube_chapters(m) == []                                         # < 3 chapters: omit
    m.markers = [{"category": "BEAT", "master_frame": 5 * 50, "note": "x"}, base[1], {"category": "BEAT", "master_frame": 180 * 50, "note": "y"}]
    assert [f for f, _ in cw.youtube_chapters(m)] == [0, 6000, 9000]        # 5 s chapter dropped (< 10 s)


def test_srt_has_bom_and_a_rlm_on_every_text_line():
    m = omap([(10, 60), (100, 140)])
    words = cw.kept_words(transcript(), m)
    cues = cw.build_cues(words, 42, 2, 17)
    raw = cw.write_srt(cues, True, True)
    assert raw[:3] == b"\xef\xbb\xbf"
    body = raw[3:].decode("utf-8")
    for block in body.strip().split("\n\n"):
        lines = block.split("\n")
        assert lines[0].isdigit() and "-->" in lines[1]
        assert lines[2:] and all(l.startswith("\u200f") for l in lines[2:])
    assert "\r" not in body
    no = cw.write_srt(cues, False, False)
    assert not no.startswith(b"\xef\xbb\xbf") and b"\xe2\x80\x8f" not in no


def test_decisions_roundtrip_with_patches():
    d = Decisions(keeps=[Keep(id="K01", w_start=1, w_end=2, confidence="green")], audio_patches=[{"w_start": 1, "w_end": 1, "line": 2}])
    assert Decisions.model_validate(json.loads(d.model_dump_json())).audio_patches[0]["line"] == 2


def test_sponsor_markers_at_programme_start_end_and_mid():
    first = omap([(10, 60), (100, 140)], sponsor_blocks=[SponsorBlock(w_start=10, w_end=60)])
    sp0 = [m for m in first.markers if m["category"] == "SPONSOR"][0]["master_frame"]
    assert 0 <= sp0 <= 10                                                          # inside the padded first segment

    first.master_frames = 600 * 50
    first.markers = [{"category": "SPONSOR", "master_frame": 0, "note": "ספונסר"},
                     {"category": "BEAT", "master_frame": 60 * 50, "note": "ביט"},
                     {"category": "SPONSOR_END", "master_frame": 120 * 50, "note": "המשך"}]
    assert cw.youtube_chapters(first)[0] == (0, "ספונסר")                           # a programme that opens with a sponsor

    last = omap([(10, 60), (100, 140)], sponsor_blocks=[SponsorBlock(w_start=100, w_end=140)])
    assert not [m for m in last.markers if m["category"] == "SPONSOR_END"]            # nothing follows: no 'continue' chapter

    mid = omap([(10, 60), (100, 140), (200, 260)], sponsor_blocks=[SponsorBlock(w_start=100, w_end=140)])
    end = [m for m in mid.markers if m["category"] == "SPONSOR_END"][0]["master_frame"]
    seg = mid.segments[1]
    assert end == seg.master_in + (3520 - seg.src_in) and end <= seg.master_in + seg.length        # right after word 140 (ends 70.4 s)


def test_sponsor_end_inside_a_merged_segment_is_the_block_end_not_the_segment_end():
    m = omap([(10, 60), (100, 140), (141, 190), (250, 300)], sponsor_blocks=[SponsorBlock(w_start=100, w_end=140)])
    seg = next(s for s in m.segments if s.src_in <= 2500 < s.src_out)                   # word 100 starts at 50.0 s = frame 2500
    assert seg.length > 1500                                                           # keeps 2 and 3 merged into one segment
    end = [x for x in m.markers if x["category"] == "SPONSOR_END"][0]["master_frame"]
    assert abs(end - (seg.master_in + (3520 - seg.src_in))) <= 1 and end < seg.master_in + seg.length - 20
