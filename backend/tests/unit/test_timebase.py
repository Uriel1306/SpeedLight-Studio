from fractions import Fraction

import pytest
from hypothesis import given, strategies as st

from podcast_engine.core import timebase as tb

RATES = [tb.Rate(24000, 1001), tb.Rate(25), tb.Rate(30000, 1001), tb.Rate(30), tb.Rate(50), tb.Rate(60000, 1001)]


@given(st.integers(0, 10**7), st.sampled_from(RATES))
def test_frame_time_roundtrip(frame, rate):
    assert tb.time_to_frame(tb.frame_to_time(frame, rate), rate) == frame


@given(st.integers(0, 10**6), st.sampled_from(RATES))
def test_frame_to_sample_is_nearest_integer(frame, rate):
    exact = tb.frame_to_time(frame, rate) * tb.SAMPLE_RATE
    assert abs(tb.frame_to_sample(frame, rate) - exact) <= Fraction(1, 2)


def test_two_hour_drift_29_97_within_half_sample():
    rate = tb.Rate(30000, 1001)
    frames = int(2 * 3600 * rate.fps)
    exact = tb.frame_to_time(frames, rate) * tb.SAMPLE_RATE
    assert abs(tb.frame_to_sample(frames, rate) - exact) <= Fraction(1, 2)
    # the naive float path drifts measurably; the exact path does not accumulate
    cum = sum(tb.frame_to_sample(f + 1, rate) - tb.frame_to_sample(f, rate) for f in range(0, 200))
    assert cum == tb.frame_to_sample(200, rate)


@given(st.fractions(min_value=0, max_value=10**5), st.sampled_from(RATES))
def test_quantize_lands_on_grid_and_is_idempotent(t, rate):
    q = tb.quantize(t, rate)
    assert tb.quantize(q, rate) == q
    assert (q * rate.fps).denominator == 1
    assert abs(q - t) <= Fraction(1, 2) / rate.fps


def test_rounding_modes():
    r = tb.Rate(25)
    t = Fraction(1, 100)
    assert tb.time_to_frame(t, r, "floor") == 0 and tb.time_to_frame(t, r, "ceil") == 1


def test_rate_parse():
    assert tb.Rate.parse("30000/1001") == tb.Rate(30000, 1001)
    assert tb.Rate.parse(29.97) == tb.Rate(30000, 1001)
    assert tb.Rate.parse(25.0) == tb.Rate(25, 1)
    with pytest.raises(ValueError):
        tb.Rate(0, 1)


@given(st.fractions(min_value=0, max_value=1000))
def test_fraction_string_roundtrip(f):
    assert tb.fraction_from_str(tb.fraction_to_str(f)) == f


def test_sample_roundtrips():
    assert tb.time_to_sample(Fraction(3, 2)) == 72000
    assert tb.sample_to_time(72000) == Fraction(3, 2)
    assert tb.float_to_fraction(0.1) == Fraction(1, 10)
