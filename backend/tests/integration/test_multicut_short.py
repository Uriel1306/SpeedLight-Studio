"""One multi-cut Short through the real renderer: playback order, length, A/V sync, captions, and its three timeline files."""
from __future__ import annotations

import json
import re
import subprocess
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from podcast_engine.core import timebase as tb
from podcast_engine.core.procs import CancelToken, find_tool
from podcast_engine.export import edl_cuts, fcpxml_writer, nle_common, xmeml_writer
from podcast_engine.export.shorts_render import render_shorts
from podcast_engine.pipeline import cues
from tests.unit.test_auto_edit import persona, transcript

SECS = 60
LEVELS = [40, 80, 120, 160, 200, 240]                       # every 10 s of the source has its own brightness and its own tone


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("multicut")
    ins, tones = [], []
    for i, v in enumerate(LEVELS):
        ins += ["-f", "lavfi", "-i", f"color=c=0x{v:02x}{v:02x}{v:02x}:s=320x180:r=25:d=10"]
        tones += ["-f", "lavfi", "-i", f"sine=f={300 + 200 * i}:r=48000:d=10"]
    n = len(LEVELS)
    ff = str(find_tool("ffmpeg"))
    subprocess.run([ff, "-v", "error", "-y", *ins, "-filter_complex", "".join(f"[{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(d / "v.mp4")], check=True)
    subprocess.run([ff, "-v", "error", "-y", *tones, "-filter_complex", "".join(f"[{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1", "-ac", "1", "-c:a", "pcm_s16le", str(d / "a.wav")], check=True)
    return d


def test_an_out_of_order_short_renders_in_playback_order_and_in_sync(media, tmp_path):
    # words every 0.5 s: the hook is at 42-47 s (level 200), then 2-7 s (40), 12-17 s (80), 32-37 s (160)
    order = [(84, 93), (4, 13), (24, 33), (64, 73)]
    roles = ["hook", "setup", "escalation", "punchline"]
    t = transcript()
    short = {"id": "Short_01", "w_start": 4, "w_end": 93, "segments": [{"role": r, "w_start": a, "w_end": b, "start": t.words[a].start, "end": t.words[b].end, "keeps": [[a, b]]}
                                                                        for r, (a, b) in zip(roles, order)],
             "markers": [{"segment": 1, "category": "JUMP_CUT_CHECK", "note": "בדיקה"}]}
    rate, maps = tb.Rate(25, 1), []
    out = tmp_path / "Shorts"
    out.mkdir()
    made = render_shorts([short], t, persona(), rate, 25 * SECS, "v.mp4", "a.wav", media, media / "a.wav", out, tmp_path / "work", CancelToken(), lambda *a, **k: None,
                         sidecars=lambda s, om: maps.append(om) or {})
    om = maps[0]
    assert [s.src_in < 25 * 20 for s in om.segments] == [False, True, True, False] and all(15 <= s.crossfade_ms <= 30 for s in om.segments)
    mp4 = made["Short_01.mp4"]
    info = json.loads(subprocess.run([str(find_tool("ffprobe")), "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(mp4)], capture_output=True, check=True).stdout)
    dur = {s["codec_type"]: float(s["duration"]) for s in info["streams"]}
    assert abs(dur["video"] - om.master_frames / 25) <= 0.04 and abs(dur["audio"] - dur["video"]) <= 0.06
    pcm = np.frombuffer(subprocess.run([str(find_tool("ffmpeg")), "-v", "error", "-i", str(mp4), "-ac", "1", "-ar", "48000", "-f", "s16le", "-"], capture_output=True, check=True).stdout, np.int16)
    for s, src in zip(om.segments, (4, 0, 1, 3)):             # the middle of every piece: the right picture AND the right tone
        mid = (s.master_in + s.length / 2) / 25
        assert abs(float(cues.grab_frame(mp4, mid).mean()) - float(cues.grab_frame(media / "v.mp4", src * 10 + 5).mean())) < 6
        x = pcm[int(mid * 48000):int(mid * 48000) + 24000].astype(float)
        assert abs(np.abs(np.fft.rfft(x * np.hanning(len(x)))).argmax() * 2 - (300 + 200 * src)) <= 4
    srt = made["Short_01.srt"].read_text(encoding="utf-8-sig")
    assert srt.index("מילה84") < srt.index("מילה4\n" if "מילה4\n" in srt else "מילה4 ") < srt.index("מילה64")

    tl = nle_common.build(om, media, "Short_01", {"V1": 25 * SECS, "A1": 25 * SECS}, (320, 180))
    edl = edl_cuts.write(tl).decode("utf-8")
    rows = re.findall(r"^\d{3}  AX       B     C        (\S+) (\S+) (\S+) (\S+)$", edl, re.M)
    assert len(rows) == 4 and rows[0][2] == "00:00:00:00" and all(a[3] == b[2] for a, b in zip(rows, rows[1:])) and "JUMP_CUT_CHECK" in edl
    x = ET.fromstring(xmeml_writer.write(tl))
    starts = [int(c.findtext("in")) for c in x.find(".//video/track").findall("clipitem")]
    assert starts == [s.src_in for s in om.segments]                                       # playback order, not source order
    assert int(x.find(".//video/track/clipitem/file/duration").text) == 25 * SECS         # open handles: the clip points at the whole file
    assert len(ET.fromstring(fcpxml_writer.write(tl)).findall(".//spine/*")) == 4
