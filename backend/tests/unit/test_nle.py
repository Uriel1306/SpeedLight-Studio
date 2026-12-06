"""M4: the four NLE files are built from the same offset map: structure, exact frames, open handles, Hebrew URIs, markers."""
from __future__ import annotations

import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from urllib.parse import unquote

import pytest

from podcast_engine.core import timebase as tb
from podcast_engine.export import edl_markers, fcpxml_writer, nle_common as nc, otio_writer, xmeml_writer
from podcast_engine.models.timeline import Decisions, InsertDecision, Keep, MarkerDecision, SponsorBlock
from podcast_engine.pipeline.optimize import build_offset_map
from test_optimize import PERSONA, transcript

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "fixtures" / "nle"
PROJECT = Path("C:/Users/עוזר/Documents/שב יא/פרויקט בדיקה")
SRC_FRAMES = {"V1": 20000, "A1": 20000}


def make(rate=tb.Rate(50, 1)):
    dec = Decisions(
        keeps=[Keep(id=f"K{i + 1:02d}", w_start=a, w_end=b, confidence="green") for i, (a, b) in enumerate([(10, 60), (100, 140), (200, 260)])],
        inserts=[InsertDecision(asset="intro", after_keep="K01")],
        markers=[MarkerDecision(category="CAM", at_word=102, note="עינת בשני הפריימים"), MarkerDecision(category="BEAT", at_word=205, note="meunyan_beat"),
                 MarkerDecision(category="NOTE", at_word=12, note="לשים לב | לקול")],
        sponsor_blocks=[SponsorBlock(w_start=100, w_end=140)])
    assets = {"intro": (100, ".studio/cache/conform/k1.v.mp4", 0.0, ".studio/cache/conform/k1.a.wav")}
    om = build_offset_map(dec, transcript(), rate, 50 * 300, ".studio/cache/video_cfr.mp4", ".studio/cache/audio_48k.wav", PERSONA, assets,
                          roomtone_rel=".studio/roomtone.wav")
    return om, nc.build(om, PROJECT, "Full_Podcast_Clean", SRC_FRAMES, (1920, 1080), 1)


def frac(s: str) -> Fraction:
    return Fraction(s.rstrip("s"))


# ------------------------------------------------------------------------------------------------------------ common
def test_file_uri_is_percent_encoded_utf8_with_drive_colon():
    u = nc.file_uri(PROJECT / "קליפ א.mp4")
    assert u.startswith("file:///C:/Users/%D7%A2%D7%95%D7%96%D7%A8/") and "%20" in u and u.isascii() and " " not in u
    assert Path(unquote(u[len("file:///"):])) == PROJECT / "קליפ א.mp4"
    assert nc.file_uri(Path("C:/a/b%c#d.mp4")).endswith("/b%25c%23d.mp4")


def test_timeline_events_follow_the_offset_map_exactly():
    om, tl = make()
    assert [e.master_in for e in tl.events] == [s.master_in for s in om.segments]
    assert [e.length for e in tl.events] == [s.length for s in om.segments]
    assert sum(e.length for e in tl.events) == om.master_frames == tl.frames
    assert [e.kind for e in tl.events] == ["source", "asset", "source", "source"]
    s2 = tl.events[2]
    assert s2.lead == 2 and s2.a_start == s2.master_in - 2 and s2.a_in == s2.v_in - 2
    assert [m.category for m in tl.markers].count("SPONSOR") == 1 and {m.category for m in tl.markers} >= {"CAM", "BEAT", "NOTE", "SPONSOR"}


# --------------------------------------------------------------------------------------------------------------- xmeml
def test_xmeml_frames_handles_links_and_markers():
    om, tl = make()
    root = ET.fromstring(xmeml_writer.write(tl))
    assert root.tag == "xmeml" and root.get("version") == "4"
    seq = root.find("sequence")
    assert int(seq.findtext("duration")) == om.master_frames and seq.findtext("rate/timebase") == "50" and seq.findtext("rate/ntsc") == "FALSE"
    vclips = seq.findall("media/video/track/clipitem")
    assert len(vclips) == len(om.segments)
    pos = 0
    for c, s in zip(vclips, om.segments):
        assert (int(c.findtext("start")), int(c.findtext("end"))) == (s.master_in, s.master_in + s.length)
        assert int(c.findtext("end")) - int(c.findtext("start")) == int(c.findtext("out")) - int(c.findtext("in"))
        assert int(c.findtext("start")) == pos
        pos = int(c.findtext("end"))
        if s.kind == "source":
            assert (int(c.findtext("in")), int(c.findtext("out"))) == (s.src_in, s.src_out)
            assert int(c.findtext("duration")) == SRC_FRAMES["V1"] > int(c.findtext("out"))      # whole file: handles stay open
    assert pos == om.master_frames
    a = [c for t in seq.findall("media/audio/track") for c in t.findall("clipitem") if c.get("id") == "clipitem-a3"][0]
    s3 = om.segments[2]
    assert (int(a.findtext("start")), int(a.findtext("in"))) == (s3.master_in - 2, s3.src_in - 2) and int(a.findtext("end")) == s3.master_in + s3.length
    for t in seq.findall("media/audio/track"):                                                    # no overlaps inside one audio track
        spans = [(int(c.findtext("start")), int(c.findtext("end"))) for c in t.findall("clipitem")]
        assert all(x[1] <= y[0] for x, y in zip(spans, spans[1:]))
    urls = [f.findtext("pathurl") for f in root.iter("file") if f.findtext("pathurl")]
    assert all(u.startswith("file:///C:/Users/%D7%A2") and u.isascii() for u in urls) and len(urls) == len(set(urls))
    assert [f for f in root.iter("file") if f.get("id") and not f.findtext("pathurl")]            # later uses only reference the file
    names = [m.findtext("name") for m in seq.findall("marker")]
    assert "[CAM] עינת בשני הפריימים" in names and any(n.startswith("[SPONSOR]") for n in names)
    assert any(n.startswith("[BEAT]") for n in names) and any(n.startswith("[NOTE]") for n in names)


def test_xmeml_ntsc_rate_flag():
    _, tl = make(tb.Rate(30000, 1001))
    root = ET.fromstring(xmeml_writer.write(tl))
    assert root.findtext("sequence/rate/timebase") == "30" and root.findtext("sequence/rate/ntsc") == "TRUE"


# ------------------------------------------------------------------------------------------------------------- fcpxml
@pytest.mark.parametrize("rate", [tb.Rate(50, 1), tb.Rate(30000, 1001)])
def test_fcpxml_times_are_exact_rationals_on_the_frame_grid(rate):
    om, tl = make(rate)
    root = ET.fromstring(fcpxml_writer.write(tl))
    fd = frac(root.find("resources/format").get("frameDuration"))
    assert fd == Fraction(rate.den, rate.num)
    spine = root.find("library/event/project/sequence/spine")
    clips = spine.findall("asset-clip")
    assert len(clips) == len(om.segments)
    for c, s in zip(clips, om.segments):
        for attr in ("offset", "start", "duration"):
            assert frac(c.get(attr)) % fd == 0, f"{attr} is not a whole number of frames"
        assert frac(c.get("offset")) == s.master_in * fd and frac(c.get("duration")) == s.length * fd
        if s.kind == "source":
            assert frac(c.get("start")) == s.src_in * fd
    seq = root.find("library/event/project/sequence")
    assert frac(seq.get("duration")) == om.master_frames * fd
    for a, b in zip(clips, clips[1:]):
        assert frac(a.get("offset")) + frac(a.get("duration")) == frac(b.get("offset"))
    j = clips[2].find("asset-clip")                                                              # connected J-cut sound
    s3 = om.segments[2]
    lead = s3.audio_lead_frames
    assert lead >= 1
    assert j.get("lane") == "-1" and frac(j.get("start")) == (s3.src_in - lead) * fd and frac(j.get("duration")) == (s3.length + lead) * fd
    assert frac(j.get("offset")) == (s3.src_in - lead) * fd
    values = [m.get("value") for c in clips for m in c.findall("marker")]
    assert "[CAM] עינת בשני הפריימים" in values and any(v.startswith("[SPONSOR]") for v in values)
    assets = {a.get("id"): a for a in root.findall("resources/asset")}
    assert all(a.find("media-rep").get("src").startswith("file:///C:/Users/%D7%A2") for a in assets.values())
    assert all(c.get("ref") in assets for c in spine.iter("asset-clip"))
    for c in clips:                                                                              # markers sit inside their clip
        for m in c.findall("marker"):
            assert frac(c.get("start")) <= frac(m.get("start")) < frac(c.get("start")) + frac(c.get("duration"))


# ----------------------------------------------------------------------------------------------------------------- otio
def test_otio_is_valid_and_frame_exact():
    otio = pytest.importorskip("opentimelineio")
    om, tl = make()
    text = otio_writer.write(tl).decode("utf-8")
    t = otio.adapters.read_from_string(text, "otio_json")
    assert t.duration().to_frames() == om.master_frames and t.global_start_time.value == 0
    v = t.tracks[0]
    assert v.kind == "Video" and len(v) == len(om.segments)
    for clip, s in zip(v, om.segments):
        assert clip.source_range.duration.value == s.length
        if s.kind == "source":
            assert clip.source_range.start_time.value == s.src_in
            assert clip.media_reference.available_range.duration.value == SRC_FRAMES["V1"]       # open handles
        assert clip.media_reference.target_url.startswith("file:///C:/Users/%D7%A2")
    assert any(c.name == "intro" for c in v)                                                      # conformed insert
    audio = [tr for tr in t.tracks if tr.kind == "Audio"]
    assert audio and all(tr.duration().value <= om.master_frames for tr in audio)
    marks = [(m.name, str(m.color)) for c in v for m in c.markers]
    assert ("[CAM] עינת בשני הפריימים", "BLUE") in marks and any(n.startswith("[SPONSOR]") and c == "RED" for n, c in marks)
    assert json.loads(text)["metadata"]["podcaststudio"]["frames"] == om.master_frames


# ------------------------------------------------------------------------------------------------------------------ edl
def test_resolve_edl_markers_have_native_colors_and_master_timecodes():
    om, tl = make()
    txt = edl_markers.write(tl).decode("utf-8")
    assert txt.startswith("TITLE: Full_Podcast_Clean\nFCM: NON-DROP FRAME\n")
    events = re.findall(r"^(\d{3})  001      V     C        (\S+) (\S+) (\S+) (\S+)  \n \|C:ResolveColor(\w+) \|M:(.*) \|D:1$", txt, re.M)
    assert len(events) == len(tl.markers) == txt.count("|D:1")
    for (n, si, so, ri, ro, color, note), m in zip(events, tl.markers):
        assert si == ri and so == ro and ri == edl_markers.tc(m.frame, tl.rate) and ro == edl_markers.tc(m.frame + 1, tl.rate)
        assert color == m.color and note == m.title.replace("|", "/")
    colors = {m.category: m.color for m in tl.markers}
    assert colors["CAM"] == "Blue" and colors["SPONSOR"] == "Red" and colors["BEAT"] == "Green" and colors["NOTE"] == "Yellow"
    assert "לשים לב / לקול" in txt and txt.count("|") == 3 * len(tl.markers)                       # a `|` inside a note cannot split it


# ----------------------------------------------------------------------------------------------------------- byte-stable
@pytest.mark.parametrize("name,fn", [("premiere.xml", xmeml_writer.write), ("timeline.fcpxml", fcpxml_writer.write),
                                     ("timeline.otio", otio_writer.write), ("markers.edl", edl_markers.write)])
def test_golden_files_are_byte_stable(name, fn):
    _, tl = make()
    got = fn(tl)
    assert got == fn(make()[1])
    g = GOLDEN / name
    if os.environ.get("UPDATE_GOLDEN"):
        g.write_bytes(got)
    assert g.exists(), f"missing golden {name}: run once with UPDATE_GOLDEN=1"
    assert hashlib.sha256(got).hexdigest() == hashlib.sha256(g.read_bytes()).hexdigest(), f"{name} changed; rerun with UPDATE_GOLDEN=1 if intended"


# ------------------------------------------------------------------------------------------------------ review fixes
def test_audio_tracks_are_first_fit_links_use_real_clip_indexes_and_markers_are_clamped():
    om, tl = make()
    tl.events[2].lead = 40                                     # a long J-cut overlapping the asset's sound: needs another track
    tl.events[2].a_start = tl.events[2].master_in - 40
    nc._assign_audio_tracks(tl)
    for k in range(tl.audio_tracks):
        spans = [(e.a_start, e.master_out) for e in tl.events if e.audio is not None and e.a_track == k]
        assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
    root = ET.fromstring(xmeml_writer.write(tl))
    for lk in root.iter("link"):
        ref = lk.findtext("linkclipref")
        track = [t for t in root.iter("track") if any(c.get("id") == ref for c in t.findall("clipitem"))][0]
        assert [c.get("id") for c in track.findall("clipitem")][int(lk.findtext("clipindex")) - 1] == ref
    om.markers.append({"category": "NOTE", "master_frame": om.master_frames + 500, "note": "late\x0bnote"})
    tl2 = nc.build(om, PROJECT, "x", SRC_FRAMES, (1920, 1080), 1)
    assert tl2.markers[-1].frame == om.master_frames - 1 and "\x0b" not in tl2.markers[-1].note
    ET.fromstring(xmeml_writer.write(tl2)), ET.fromstring(fcpxml_writer.write(tl2))     # still well-formed XML
    assert 'name="FFVideoFormat1080p2997"' in fcpxml_writer.write(make(tb.Rate(30000, 1001))[1]).decode()


def test_characters_xml_forbids_are_stripped_from_notes():
    om, _ = make()
    om.markers.append({"category": "NOTE", "master_frame": 5, "note": "a" + chr(0xFFFE) + "b" + chr(0xD800) + "c" + chr(0xFFFF) + "d"})
    tl = nc.build(om, PROJECT, "x", SRC_FRAMES, (1920, 1080), 1)
    assert [m.note for m in tl.markers if m.frame == 5 and m.category == "NOTE"][0] == "abcd"
    for fn in (xmeml_writer.write, fcpxml_writer.write, otio_writer.write, edl_markers.write):
        fn(tl).decode("utf-8")
