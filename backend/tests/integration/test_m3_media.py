"""M3 media: asset conform (format, loudness, room tone, cache), stream-copy joins, room-tone gap fill and audio patches."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from podcast_engine.core import offsets as off, timebase as tb
from podcast_engine.core.procs import CancelToken
from podcast_engine.export import assets_conform as ac
from podcast_engine.export import master_render as mr
from podcast_engine.models.timeline import OffsetMap, Segment

from .test_render import FPS, RANGES, make_map, read_codes, stamped  # noqa: F401  (fixture re-export)

TARGET = ac.Target(rate=tb.Rate(FPS, 1), width=320, height=240, channels=1, profile="baseline", programme_rms_db=-20.0)


def ff(*a):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *a], check=True)


@pytest.fixture(scope="module")
def odd_asset(tmp_path_factory) -> Path:
    """30 fps, 640x360, 44.1 kHz stereo, quiet sine (≈ -31 dB): everything differs from the programme."""
    d = tmp_path_factory.mktemp("asset")
    ff("-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=2", "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=44100:duration=2",
       "-af", "volume=0.3,aformat=channel_layouts=stereo", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(d / "odd.mp4"))
    return d / "odd.mp4"


@pytest.fixture(scope="module")
def silent_asset(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("silent")
    ff("-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2", "-c:v", "libx264", str(d / "mute.mp4"))
    return d / "mute.mp4"


def make_tone(path: Path, sec=1.0, amp=0.01):
    t = np.arange(int(48000 * sec)) / 48000
    sf.write(str(path), (amp * np.sin(2 * np.pi * 120 * t)).astype("float32"), 48000, subtype="FLOAT")


def test_conform_matches_programme_and_is_cached(odd_asset, tmp_path):
    c = ac.conform_asset(odd_asset, tmp_path / "c", TARGET, CancelToken(), None)
    assert c.frames == 2 * FPS
    import json
    st = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-count_frames", "-show_entries",
                                    "stream=width,height,r_frame_rate,nb_read_frames,pix_fmt,sample_aspect_ratio", "-of", "json", str(c.video)],
                                   capture_output=True, text=True).stdout)["streams"][0]
    assert (st["width"], st["height"], st["r_frame_rate"], st["pix_fmt"]) == (320, 240, "25/1", "yuv420p")
    assert int(st["nb_read_frames"]) == 2 * FPS and st["sample_aspect_ratio"] == "1:1"
    x, sr = sf.read(str(c.audio), dtype="float32", always_2d=True)
    assert sr == 48000 and x.shape[1] == 1 and abs(len(x) - 2 * 48000) <= 1
    assert 8 < c.gain_db <= 12                                   # the quiet asset is lifted toward -20 dB (clamped at +12)
    assert -25 < ac.rms_db(x) < -15
    stamp = (c.video.stat().st_mtime_ns, c.audio.stat().st_mtime_ns)
    c2 = ac.conform_asset(odd_asset, tmp_path / "c", TARGET, CancelToken(), None)
    assert c2.key == c.key and (c2.video.stat().st_mtime_ns, c2.audio.stat().st_mtime_ns) == stamp           # cache hit
    other = ac.Target(rate=tb.Rate(FPS, 1), width=320, height=240, channels=1, profile="baseline", programme_rms_db=-30.0)
    assert ac.conform_key(ac.file_sha256(odd_asset), other) != c.key                                            # level change = new key


def test_asset_without_sound_has_no_wav_and_the_render_fills_room_tone(silent_asset, tmp_path):
    tone = tmp_path / "tone.wav"
    make_tone(tone)
    c = ac.conform_asset(silent_asset, tmp_path / "c", TARGET, CancelToken(), tone)
    assert c.audio is None and c.frames == 2 * FPS and c.gain_db == 0.0        # nothing to pad: the master render tiles room tone


def test_loudness_gain_is_clamped_and_silence_safe():
    assert ac.loudness_gain(None, -20.0) == 0.0
    assert ac.loudness_gain(-60.0, -20.0) == 12.0 and ac.loudness_gain(0.0, -20.0) == -12.0
    assert abs(ac.loudness_gain(-23.0, -20.0) - 3.0) < 1e-9


def with_asset(stamped, omap, cf, at=1):
    a = omap.segments[at - 1]
    omap.segments.insert(at, Segment(kind="asset", asset="x", asset_path=str(cf.video.relative_to(stamped)),
                                     asset_audio_path=str(cf.audio.relative_to(stamped)) if cf.audio else None,
                                     frames=cf.frames, master_in=a.master_in + a.length))
    for s in omap.segments[at + 1:]:
        s.master_in += cf.frames
    omap.master_frames += cf.frames


def test_stream_copy_join_keeps_source_frames_exact_around_an_asset(stamped, odd_asset, tmp_path):
    cf = ac.conform_asset(odd_asset, stamped / "conf_join", TARGET, CancelToken(), None)
    m = make_map(RANGES[:3])
    with_asset(stamped, m, cf, at=2)                              # source | source | ASSET | source
    assert off.check_invariants(m) == []
    out = tmp_path / "j.mp4"
    warns = []
    mr.render_master(m, stamped, stamped / "audio.wav", out, tmp_path / "w", CancelToken(), lambda c, **k: warns.append(c))
    assert "W_JOIN_REENCODED" not in warns
    got = read_codes(out)
    assert len(got) == m.master_frames
    pos = 0
    for s in m.segments:
        if s.kind == "source":
            assert got[pos:pos + s.length] == list(range(s.src_in, s.src_out)), f"segment {s.keep} is not frame-exact"
        pos += s.length


def test_room_tone_fills_an_asset_without_sound_and_audio_is_drift_free(stamped, silent_asset, tmp_path):
    tone = stamped / "tone.wav"
    make_tone(tone, 1.0, 0.02)
    cf = ac.conform_asset(silent_asset, stamped / "conf_rt", TARGET, CancelToken(), tone)
    m = make_map(RANGES[:2])
    with_asset(stamped, m, cf, at=1)
    m.roomtone_path = "tone.wav"
    out = tmp_path / "rt.mp4"
    mr.render_master(m, stamped, stamped / "audio.wav", out, tmp_path / "w", CancelToken(), lambda c, **k: None,
                     block_sec=3)
    x, sr = sf.read(str(tmp_path / "w" / "audio_master.wav"), dtype="float32")
    rate = off.rate_of(m)
    assert len(x) == tb.frame_to_sample(m.master_frames, rate)                               # 48 kHz, exactly the picture length
    a = m.segments[1]
    mid = x[tb.frame_to_sample(a.master_in + 5, rate): tb.frame_to_sample(a.master_in + a.length - 5, rate)]
    assert 0.005 < np.abs(mid).max() < 0.03                                                 # room tone, not digital silence, not speech


def test_audio_patch_replaces_speech_with_room_tone_and_is_block_independent(stamped, tmp_path):
    tone = stamped / "tone2.wav"
    make_tone(tone, 1.0, 0.01)
    m = make_map(RANGES[:2])
    m.roomtone_path = "tone2.wav"
    m.audio_patches = [{"master_in": 10, "frames": 12}]
    outs = []
    for block, name in ((10, "a"), (1, "b")):
        o = tmp_path / f"{name}.mp4"
        mr.render_master(m, stamped, stamped / "audio.wav", o, tmp_path / f"w{name}", CancelToken(), lambda c, **k: None, block_sec=block)
        outs.append(sf.read(str(tmp_path / f"w{name}" / "audio_master.wav"), dtype="float32")[0])
    assert np.array_equal(outs[0], outs[1])                                                   # deterministic across block sizes
    rate = off.rate_of(m)
    x = outs[0]
    s0, s1 = tb.frame_to_sample(10, rate), tb.frame_to_sample(22, rate)
    fade = int(0.010 * 48000)
    inner = x[s0 + fade: s1 - fade]
    assert np.abs(inner).max() < 0.02                                                         # the 440 Hz programme is gone
    before = x[tb.frame_to_sample(2, rate): tb.frame_to_sample(8, rate)]
    assert np.abs(before).max() > 0.1                                                         # and untouched outside the patch
