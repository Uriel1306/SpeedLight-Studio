"""Master render: frame-exact picture (barcode method from M0), click-free sound, tier-independent bytes, fallback."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import av
import numpy as np
import pytest
import soundfile as sf

from podcast_engine.core import offsets as off, timebase as tb
from podcast_engine.core.procs import CancelToken
from podcast_engine.export import master_render as mr
from podcast_engine.models.timeline import OffsetMap, Rate, Segment, TimelineSource

BITS, STRIP, FPS, SECONDS = 16, 24, 25, 24
RANGES = [(13, 57), (80, 121), (133, 170), (201, 260), (263, 299), (310, 333), (351, 402), (415, 460), (470, 520), (531, 580)]


def read_codes(path: Path) -> list[int]:
    codes = []
    with av.open(str(path)) as c:
        for f in c.decode(video=0):
            y = f.to_ndarray(format="gray")
            cell = y.shape[1] // BITS
            bits = [y[4:STRIP - 4, i * cell + 3:(i + 1) * cell - 3].mean() > 128 for i in range(BITS)]
            codes.append(sum(1 << i for i, b in enumerate(bits) if b))
    return codes


@pytest.fixture(scope="module")
def stamped(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("render")
    lum = f"if(lt(Y,{STRIP}),if(lt(X,{20 * BITS}),255*mod(floor(N/pow(2,floor(X/20))),2),0),lum(X,Y))"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate={FPS}:duration={SECONDS}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={SECONDS}",
                    "-vf", f"geq=lum='{lum}':cb='cb(X,Y)':cr='cr(X,Y)'", "-c:v", "libx264", "-profile:v", "baseline", "-preset", "veryfast",
                    "-crf", "16", "-g", str(FPS), "-keyint_min", str(FPS), "-sc_threshold", "0", "-c:a", "aac", "-shortest",
                    str(d / "clip.mp4")], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(d / "clip.mp4"), "-vn", "-ac", "1", "-ar", "48000",
                    "-c:a", "pcm_s16le", str(d / "audio.wav")], check=True)
    assert read_codes(d / "clip.mp4")[:50] == list(range(50)), "barcode stamping is not reliable"
    return d


def make_map(ranges, lead=2, xf=25) -> OffsetMap:
    segs, pos = [], 0
    for i, (a, b) in enumerate(ranges):
        segs.append(Segment(kind="source", keep=f"K{i}", video="V1", audio="A1", src_in=a, src_out=b, master_in=pos,
                            audio_lead_frames=lead if i else 0, crossfade_ms=xf))
        pos += b - a
    return OffsetMap(fps=Rate(num=FPS), sources=[TimelineSource(id="V1", kind="video", path="clip.mp4"),
                                                 TimelineSource(id="A1", kind="audio", path="audio.wav")], segments=segs, master_frames=pos)


def render(stamped, tmp_path, omap, block=10, name="m.mp4"):
    out = tmp_path / name
    warns = []
    mr.render_master(omap, stamped, stamped / "audio.wav", out, tmp_path / ("w_" + name), CancelToken(),
                     lambda code, **kw: warns.append(code), block_sec=block)
    return out, warns


def test_master_is_frame_exact_at_ten_non_keyframe_cuts(stamped, tmp_path):
    omap = make_map(RANGES)
    assert any(a % FPS for a, _ in RANGES) and off.check_invariants(omap) == []
    out, warns = render(stamped, tmp_path, omap)
    assert warns == []
    got = read_codes(out)
    want = [f for a, b in RANGES for f in range(a, b)]
    assert got == want
    info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                          capture_output=True, text=True).stdout
    assert abs(float(info) - omap.master_frames / FPS) < 0.05


def test_source_media_is_never_modified(stamped, tmp_path):
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in stamped.iterdir() if p.is_file()}
    render(stamped, tmp_path, make_map(RANGES[:3]), name="x.mp4")
    assert before == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in stamped.iterdir() if p.is_file()}


def test_audio_has_exact_length_and_no_clicks_at_joins(stamped, tmp_path):
    omap = make_map(RANGES)
    wav = tmp_path / "a.wav"
    n = mr.render_audio(omap, stamped, stamped / "audio.wav", wav, CancelToken())
    x, sr = sf.read(str(wav), dtype="float64")
    assert sr == 48000 and len(x) == n == tb.frame_to_sample(omap.master_frames, off.rate_of(omap))
    x = x.reshape(-1)
    assert np.abs(x).max() < 0.75                      # equal-power crossfade of a same-frequency sine never exceeds ~sqrt(2)*0.5
    d = np.abs(np.diff(x))
    # a 440 Hz sine of amplitude 0.5 has a max step of 0.029; a hard cut would jump by up to ~1.0
    assert d.max() < 0.06, f"click: max step {d.max():.3f} at {int(d.argmax())}"


def test_audio_is_identical_for_every_memory_tier_block_size(stamped, tmp_path):
    omap = make_map(RANGES[:6])
    a, b = tmp_path / "a10.wav", tmp_path / "a60.wav"
    mr.render_audio(omap, stamped, stamped / "audio.wav", a, CancelToken(), block_sec=10)
    mr.render_audio(omap, stamped, stamped / "audio.wav", b, CancelToken(), block_sec=60)
    assert hashlib.sha256(a.read_bytes()).hexdigest() == hashlib.sha256(b.read_bytes()).hexdigest()


def test_render_is_deterministic(stamped, tmp_path):
    omap = make_map(RANGES[:4])
    o1, _ = render(stamped, tmp_path, omap, name="r1.mp4")
    o2, _ = render(stamped, tmp_path, omap, name="r2.mp4")
    assert read_codes(o1) == read_codes(o2)
    w1, w2 = tmp_path / "w_r1.mp4" / "audio_master.wav", tmp_path / "w_r2.mp4" / "audio_master.wav"
    assert w1.read_bytes() == w2.read_bytes()


def test_smartcut_failure_falls_back_to_reencode_and_stays_frame_exact(stamped, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("simulated smartcut failure")

    monkeypatch.setattr(mr, "smartcut_frames", boom)
    out, warns = render(stamped, tmp_path, make_map(RANGES[:3]), name="fb.mp4")
    assert warns == ["E_SMARTCUT_FALLBACK"]
    assert read_codes(out) == [f for a, b in RANGES[:3] for f in range(a, b)]


def test_cancel_is_honoured(stamped, tmp_path):
    tok = CancelToken()
    tok.cancel()
    from podcast_engine.core.errors import Cancelled
    with pytest.raises(Cancelled):
        mr.render_audio(make_map(RANGES), stamped, stamped / "audio.wav", tmp_path / "c.wav", tok)


def test_asset_insert_is_conformed_and_lengths_add_up(stamped, tmp_path):
    asset = tmp_path / "beat.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=44100:duration=2", "-c:v", "libx264", "-c:a", "aac", "-shortest",
                    str(asset)], check=True)
    from podcast_engine.export import assets_conform as ac
    tgt = ac.Target(rate=tb.Rate(FPS, 1), width=320, height=240, channels=1, profile="baseline", programme_rms_db=-20.0)
    cf = ac.conform_asset(asset, stamped / "conform_t", tgt, CancelToken(), None)
    assert cf.frames == 2 * FPS and cf.audio is not None
    omap = make_map(RANGES[:2])
    a = omap.segments[0]
    omap.segments.insert(1, Segment(kind="asset", asset="beat", asset_path=str(cf.video.relative_to(stamped)),
                                    asset_audio_path=str(cf.audio.relative_to(stamped)), frames=cf.frames, master_in=a.length))
    omap.segments[2].master_in += 2 * FPS
    omap.master_frames += 2 * FPS
    assert off.check_invariants(omap) == []
    out, _ = render(stamped, tmp_path, omap, name="as.mp4")
    got = read_codes_len(out)
    assert got == omap.master_frames
    x, _sr = sf.read(str(tmp_path / "w_as.mp4" / "audio_master.wav"))
    assert len(x) == tb.frame_to_sample(omap.master_frames, off.rate_of(omap))
    mid = x[tb.frame_to_sample(a.length + 5, off.rate_of(omap)):tb.frame_to_sample(a.length + 40, off.rate_of(omap))]
    assert np.abs(mid).max() > 0.2                     # the asset's own sound is in the programme


def read_codes_len(p: Path) -> int:
    with av.open(str(p)) as c:
        return sum(1 for _ in c.decode(video=0))


def test_two_hour_timeline_has_no_audio_drift():
    rate = tb.Rate(30000, 1001)
    n = 400
    seg_len = int(2 * 3600 * rate.fps / n)
    segs, pos = [], 0
    for i in range(n):
        segs.append(Segment(kind="source", keep=f"K{i}", video="V1", audio="A1", src_in=i * (seg_len + 7), src_out=i * (seg_len + 7) + seg_len,
                            master_in=pos, audio_lead_frames=2 if i else 0))
        pos += seg_len
    omap = OffsetMap(fps=Rate(num=30000, den=1001), sources=[], segments=segs, master_frames=pos)
    plan = mr.plan_audio(omap)
    from fractions import Fraction
    for p in plan[::37] + [plan[-1]]:
        s = p["seg"]
        exact = Fraction((s.master_in - (s.audio_lead_frames if s is not segs[0] else 0)) * 48000 * 1001, 30000)
        assert abs(p["c"] - exact) <= Fraction(1, 2)          # absolute indices: never accumulated, <= 0.5 sample
    total = tb.frame_to_sample(pos, rate)
    assert abs(total - Fraction(pos * 48000 * 1001, 30000)) <= Fraction(1, 2)
