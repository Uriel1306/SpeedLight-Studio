"""M3 end to end on a VFR Hebrew clip: VFR -> CFR -> report -> cut -> master, with a cough patch, sponsor chapter and PRD outputs."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import av
import numpy as np
import pytest
import soundfile as sf

from podcast_engine.core import offsets as off, timebase as tb
from podcast_engine.models.timeline import OffsetMap
from podcast_engine.workspace import projects

from .. import helpers as H
from .cli_helpers import cli, events, stage_status


@pytest.fixture(scope="module")
def vfr_transcribed(tmp_path_factory, short_clip, tiny_model) -> tuple[Path, dict]:
    base = tmp_path_factory.mktemp("m3")
    vfr = base / "vfr.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(short_clip), "-vf", "select='lt(mod(n,5),4)'", "-vsync", "vfr",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy", str(vfr)], check=True)
    root = base / "סביבה"
    root.mkdir()
    pdir, _ = projects.create_project(root, "וי אף אר רף קאט")
    shutil.copy(vfr, pdir / "input" / "פרק.mp4")
    env = {"PODCASTSTUDIO_HOME": str(base / "home"), "PODCASTSTUDIO_ASR_MODEL": str(tiny_model), "PODCASTSTUDIO_FAKE_FREE_RAM_GB": "16", "PODCASTSTUDIO_NO_HOTWORDS": "1"}
    r = cli(pdir, "--until", "transcribe", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 0, r.stdout[-500:] + r.stderr[-500:]
    return pdir, env


def solid_spans(words: list[dict], targets: list[tuple[int, int]], n_quote: int = 3) -> list[tuple[int, int]]:
    """Move each span edge to the nearest words whose quote is real Hebrew (the tiny ASR model emits "-" junk tokens)."""
    import re
    ok = lambda i: all(len(re.findall(r"[א-ת]", H.clean(words[j]["text"]))) >= 3 for j in range(i, i + n_quote))  # noqa: E731
    out = []
    for a, b in targets:
        a2 = next(i for i in range(a, len(words)) if ok(i))
        b2 = next(i for i in range(b, 0, -1) if ok(i - n_quote + 1)) if b < len(words) else b
        out.append((a2, b2))
    return out


def check_nle(out: Path, omap: OffsetMap, master_frames: int) -> None:
    """The four NLE files of a real run agree with offset_map.json and with the rendered master, frame for frame."""
    import xml.etree.ElementTree as ET
    from fractions import Fraction

    assert master_frames == omap.master_frames
    x = ET.parse(out / "Edit_Timeline_Premiere.xml").getroot()
    assert int(x.findtext("sequence/duration")) == omap.master_frames
    vc = x.findall("sequence/media/video/track/clipitem")
    assert [(int(c.findtext("start")), int(c.findtext("end"))) for c in vc] == [(s.master_in, s.master_in + s.length) for s in omap.segments]
    src = [s for s in omap.segments if s.kind == "source"]
    assert [(int(c.findtext("in")), int(c.findtext("out"))) for c in vc] == [(s.src_in, s.src_out) for s in src]
    assert all(int(c.findtext("duration")) > int(c.findtext("out")) - int(c.findtext("in")) for c in vc)        # open handles
    assert all(p.isascii() and p.startswith("file:///") for p in (e.text for e in x.iter("pathurl")))
    f = ET.parse(out / "Edit_Timeline.fcpxml").getroot()
    fd = Fraction(omap.fps.den, omap.fps.num)
    spine = f.find("library/event/project/sequence/spine")
    assert [Fraction(c.get("offset").rstrip("s")) for c in spine.findall("asset-clip")] == [s.master_in * fd for s in omap.segments]
    j = json.loads((out / "Edit_Timeline.otio").read_text(encoding="utf-8"))
    assert j["metadata"]["podcaststudio"]["frames"] == omap.master_frames
    try:
        import opentimelineio as otio
        assert otio.adapters.read_from_file(str(out / "Edit_Timeline.otio")).duration().to_frames() == omap.master_frames
    except ImportError:
        pass
    edl = (out / "Markers_Resolve.edl").read_text(encoding="utf-8")
    assert edl.count("|D:1") == len(omap.markers) and edl.startswith("TITLE:")


def luma_at(path: Path, idx: int) -> float:
    with av.open(str(path)) as c:
        for i, f in enumerate(c.decode(video=0)):
            if i == idx:
                y = f.to_ndarray(format="gray")
                return y.astype(np.float32)
    raise IndexError(idx)


def test_vfr_goes_through_rough_cut_to_a_frame_exact_master(vfr_transcribed, tmp_path):
    pdir0, env = vfr_transcribed
    pdir = tmp_path / "copy"
    shutil.copytree(pdir0, pdir)
    words = H.load_words(pdir)
    n = len(words)
    spans = solid_spans(words, [(5, 30), (45, 80), (100, n - 3)])
    assert spans[0][1] < spans[1][0] and spans[1][1] < spans[2][0]
    p0 = next(i for i in range(spans[1][0] + 4, spans[1][1]) if solid_spans(words, [(i, i + 1)], 2)[0][0] == i)
    patch = f"{H.mmss(words[p0]['start'])} שיעול {H.quote(words, p0, p0 + 1)}"
    (pdir / "input" / "דוח עריכה.txt").write_text(H.make_report(words, spans, extra_after={1: patch}), encoding="utf-8")

    r = cli(pdir, "--until", "rough_cut", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    ev = events(r.stdout)
    mi = json.loads((pdir / ".studio" / "cache" / "media_info.json").read_text(encoding="utf-8"))
    assert mi["source_was_vfr"] is True and mi["conformed_path"] == ".studio/cache/video_cfr.mp4"      # ingest conformed it earlier
    dec = json.loads((pdir / ".studio" / "decisions.json").read_text(encoding="utf-8"))
    assert [(k["w_start"], k["w_end"]) for k in dec["keeps"]] == spans, [e["code"] for e in ev if e["type"] == "warning"]
    assert all(stage_status(ev)[s][-1] == "done" for s in ("decide", "review", "optimize", "export"))

    omap = OffsetMap.model_validate_json((pdir / ".studio" / "offset_map.json").read_text(encoding="utf-8"))
    assert off.check_invariants(omap) == []
    v1 = next(s for s in omap.sources if s.id == "V1")
    assert v1.path == ".studio/cache/video_cfr.mp4"                          # the master is cut from the conformed CFR video
    conf = pdir / v1.path
    master = pdir / "output" / "Full_Podcast_Clean.mp4"
    with av.open(str(master)) as c:
        s = c.streams.video[0]
        assert s.average_rate == s.guessed_rate and s.average_rate.denominator in (1, 1001)
        frames = sum(1 for _ in c.decode(video=0))
    assert frames == omap.master_frames                                       # no frame lost or added by the stream-copy join

    for seg in [x for x in omap.segments if x.kind == "source"]:             # picture identity at a mid-segment frame
        k = seg.length // 2
        a = luma_at(master, seg.master_in + k)
        b = luma_at(conf, seg.src_in + k)
        assert np.abs(a - b).mean() < 6, f"segment {seg.keep}: the master frame is not the conformed source frame"

    assert len(omap.audio_patches) == 1                                       # the cough patch reached the master
    p = omap.audio_patches[0]
    wav, sr = sf.read(str(pdir / ".studio" / "cache" / "render" / "audio_master.wav"), dtype="float32")
    rate = off.rate_of(omap)
    inner = wav[tb.frame_to_sample(p["master_in"], rate) + 600: tb.frame_to_sample(p["master_in"] + p["frames"], rate) - 600]
    tone, _ = sf.read(str(pdir / omap.roomtone_path), dtype="float32")
    assert len(inner) > 0 and np.abs(inner).max() <= np.abs(tone).max() * 1.05 + 1e-4

    out = pdir / "output"
    assert sorted(f.name for f in out.iterdir()) == sorted([
        "Full_Podcast_Clean.mp4", "Full_Podcast_Clean.srt", "Full_Podcast_Transcript.txt", "timecodes_report.txt",
        "Edit_Timeline_Premiere.xml", "Edit_Timeline.fcpxml", "Edit_Timeline.otio", "Markers_Resolve.edl"])
    check_nle(out, omap, frames)
    srt = (out / "Full_Podcast_Clean.srt").read_bytes()
    assert srt.startswith(b"\xef\xbb\xbf1\n")
    for block in srt[3:].decode("utf-8").strip().split("\n\n"):
        assert all(l.startswith("\u200f") for l in block.split("\n")[2:])
    tcs = (out / "timecodes_report.txt").read_text(encoding="utf-8")
    assert "# EDL (CMX3600 mapping)" in tcs and "# audio patches" in tcs

    r2 = cli(pdir, "--until", "rough_cut", "--chunk-sec", "30", env_extra=env)                       # re-run: all cached
    assert all(v == ["skipped_cached"] for v in stage_status(events(r2.stdout)).values())
    (pdir / "input" / "דוח עריכה.txt").write_text(H.make_report(words, spans[:2]), encoding="utf-8")  # report edit: patch disappears
    r3 = cli(pdir, "--until", "rough_cut", "--chunk-sec", "30", env_extra=env)
    st3 = stage_status(events(r3.stdout))
    assert st3["ingest"] == ["skipped_cached"] and st3["decide"] == ["started", "done"]
    om3 = OffsetMap.model_validate_json((pdir / ".studio" / "offset_map.json").read_text(encoding="utf-8"))
    assert om3.audio_patches == [] and sum(1 for _ in av.open(str(master)).decode(video=0)) == om3.master_frames


def test_sponsor_segment_flows_into_decisions_offset_map_and_timecodes(vfr_transcribed, tmp_path):
    """A keep whose quote holds a persona sponsor term becomes a Sponsor Shield block -> SPONSOR marker + chapters."""
    pdir0, env = vfr_transcribed
    pdir = tmp_path / "sp"
    shutil.copytree(pdir0, pdir)
    words = H.load_words(pdir)
    n = len(words)
    spans = solid_spans(words, [(5, 30), (45, 80), (100, n - 3)])
    texts = [H.clean(w["text"]) for w in words]
    pairs = [" ".join(texts[i:i + 2]) for i in range(len(texts) - 1)]
    a = next(i for i in range(spans[1][0], spans[1][1] - 1) if pairs[i].count(" ") == 1 and pairs.count(pairs[i]) == 1
             and all(len(t) >= 3 for t in texts[i:i + 2]))                              # a pair that occurs exactly once overall
    term = pairs[a]
    spans[1] = (a, spans[1][1])                                                          # keep 2 opens with the sponsor term
    example = (Path(__file__).resolve().parents[2] / "profiles" / "editorial_persona.example.yaml").read_text(encoding="utf-8")
    head, _, tail = example.partition("sponsors:")
    rest = tail.split("sponsor_block_gap_sec:", 1)[1]
    persona = f'{head}sponsors:\n  - {{ name: "בדיקה", terms: ["{term}"] }}\nsponsor_block_gap_sec:{rest}'
    (pdir / ".studio" / "editorial_persona.yaml").write_text(persona, encoding="utf-8")
    (pdir / "input" / "דוח עריכה.txt").write_text(H.make_report(words, spans), encoding="utf-8")

    r = cli(pdir, "--until", "rough_cut", "--chunk-sec", "30", env_extra=env)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    dec = json.loads((pdir / ".studio" / "decisions.json").read_text(encoding="utf-8"))
    assert len(dec["sponsor_blocks"]) == 1 and dec["sponsor_blocks"][0]["w_start"] == spans[1][0]
    assert any("sponsor" in k["tags"] for k in dec["keeps"])

    omap = OffsetMap.model_validate_json((pdir / ".studio" / "offset_map.json").read_text(encoding="utf-8"))
    sp = [m for m in omap.markers if m["category"] == "SPONSOR"]
    end = [m for m in omap.markers if m["category"] == "SPONSOR_END"]
    seg2 = [s for s in omap.segments if s.kind == "source"][1]
    assert len(sp) == 1 and 0 <= sp[0]["master_frame"] - seg2.master_in <= 10
    seg2_end = seg2.master_in + seg2.length
    assert len(end) == 1 and seg2_end - 15 <= end[0]["master_frame"] <= seg2_end             # right after the sponsor keep's last word

    tcs = (pdir / "output" / "timecodes_report.txt").read_text(encoding="utf-8")
    assert "SPONSOR" in tcs.split("# markers", 1)[1].split("# EDL", 1)[0]
    chap = tcs.split("# YouTube chapters\n", 1)[1].strip().splitlines()
    assert [c.split(" ", 1)[1] for c in chap] == ["פתיחה", "ספונסר", "המשך"] and chap[0].startswith("0:00 ")
    fps = omap.fps.num // omap.fps.den
    mm = lambda f: f"{f // fps // 60}:{f // fps % 60:02d}"  # noqa: E731
    assert chap[1].split(" ", 1)[0] == mm(sp[0]["master_frame"]) and chap[2].split(" ", 1)[0] == mm(end[0]["master_frame"])
