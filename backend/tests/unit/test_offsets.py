from fractions import Fraction

from hypothesis import given, strategies as st

from podcast_engine.core import offsets as off, timebase as tb
from podcast_engine.models.timeline import OffsetMap, Rate, Segment, TimelineSource


def build(ranges, rate=(25, 1), assets=()):
    segs, pos = [], 0
    for i, (a, b) in enumerate(ranges):
        segs.append(Segment(kind="source", keep=f"K{i}", video="V1", audio="A1", src_in=a, src_out=b, master_in=pos))
        pos += b - a
        for n, (idx, frames) in enumerate(assets):
            if idx == i:
                segs.append(Segment(kind="asset", asset=f"a{n}", frames=frames, master_in=pos))
                pos += frames
    return OffsetMap(fps=Rate(num=rate[0], den=rate[1]), sources=[TimelineSource(id="V1", kind="video", path="v.mp4")],
                     segments=segs, master_frames=pos)


@st.composite
def cut_lists(draw):
    cuts = sorted(draw(st.sets(st.integers(0, 5000), min_size=2, max_size=30)))
    return [(cuts[i], cuts[i + 1]) for i in range(0, len(cuts) - 1, 2) if cuts[i + 1] > cuts[i]] or [(0, 10)]


@given(cut_lists(), st.lists(st.tuples(st.integers(0, 14), st.integers(1, 200)), max_size=3))
def test_invariants_and_monotonic_mapping(ranges, assets):
    m = build(ranges, assets=assets)
    assert off.check_invariants(m) == []
    last = -1
    for f in range(0, ranges[-1][1] + 5):
        mf = off.src_frame_to_master(m, "V1", f)
        inside = any(a <= f < b for a, b in ranges)
        assert (mf is not None) == inside            # words never map inside a cut
        if mf is not None:
            assert mf > last                          # strictly monotonic
            last = mf
            seg, sf = off.master_to_src_frame(m, mf)
            assert seg.kind == "source" and sf == f   # round-trip
    assert m.master_frames == sum(s.length for s in m.segments)


def test_time_mapping_quantizes_and_cut_is_none():
    m = build([(100, 200), (300, 400)])
    assert off.src_time_to_master(m, "V1", Fraction(4)) == 0                    # frame 100 -> master 0
    assert off.src_time_to_master(m, "V1", Fraction(401, 100)) == 0             # inside frame 100 (floor)
    assert off.src_time_to_master(m, "V1", Fraction(6)) == Fraction(2)          # frame 150 -> master 50
    assert off.src_time_to_master(m, "V1", Fraction(10)) is None                # frame 250 cut
    assert off.src_time_to_master(m, "V1", Fraction(12)) == Fraction(100, 25)   # frame 300 -> master 100


def test_sample_offsets_do_not_drift_at_29_97():
    m = build([(0, 2 * 3600 * 30)], rate=(30000, 1001))
    f = m.master_frames
    exact = Fraction(f * 48000 * 1001, 30000)
    assert abs(off.master_frame_to_sample(m, f) - exact) <= Fraction(1, 2)


def test_invariant_checker_catches_problems():
    m = build([(0, 10), (20, 30)])
    m.segments[1].master_in = 99
    assert off.check_invariants(m)
    m2 = build([(0, 10), (5, 30)])
    assert any("overlap" in e for e in off.check_invariants(m2))
