import numpy as np
import pytest

from podcast_engine.core.errors import EngineError
from podcast_engine.pipeline import transcribe as T


def env_with(total_sec, loud=0.05, valleys=()):
    env = np.full(int(total_sec * 100), loud, np.float32)
    for t, level in valleys:
        env[int(t * 100) - 40: int(t * 100) + 40] = level
    return env


def test_boundary_snaps_to_quietest_valley():
    env = env_with(650, valleys=[(305.0, 0.0001), (290.0, 0.001)])
    p = T.plan_chunks(env, 650, 300)
    assert p.warnings == []
    assert abs(p.chunks[0].core_end - 305.0) < 0.5
    assert [c.core_start for c in p.chunks[1:]] == [c.core_end for c in p.chunks[:-1]]   # tiles with no gaps
    assert p.chunks[0].core_start == 0 and p.chunks[-1].core_end == 650


def test_no_silence_adds_overlap_and_warns_once():
    env = env_with(1300, loud=0.1)
    p = T.plan_chunks(env, 1300, 300)
    assert p.warnings == ["W_CHUNK_NO_SILENCE"]
    first, second = p.chunks[0], p.chunks[1]
    assert first.overlap and first.dec_end == pytest.approx(first.core_end + T.OVERLAP_SEC)
    assert second.dec_start == pytest.approx(second.core_start - T.OVERLAP_SEC)
    assert p.chunks[-1].dec_end == 1300


def test_last_chunk_bounded_and_short_input_single_chunk():
    p = T.plan_chunks(env_with(350), 350, 300)
    assert len(p.chunks) == 1 and p.chunks[0].core_end == 350
    p = T.plan_chunks(env_with(1000, valleys=[(300, 1e-4), (600, 1e-4)]), 1000, 300)
    assert all(c.core_end - c.core_start <= 300 * T.MAX_LAST_FACTOR + 16 for c in p.chunks)


def test_resume_replan_from_start_with_new_length():
    env = env_with(1000, valleys=[(t, 1e-4) for t in range(100, 1000, 100)])
    p = T.plan_chunks(env, 1000, 120, start_sec=300.0, first_idx=3)
    assert p.chunks[0].idx == 3 and p.chunks[0].core_start == 300.0 and p.chunks[-1].core_end == 1000


def test_bad_args_raise_chunk_plan_error():
    with pytest.raises(EngineError) as e:
        T.plan_chunks(env_with(100), 100, 5)
    assert e.value.code == "E_CHUNK_PLAN"


def test_merge_uses_midpoint_and_drops_overlap_duplicates():
    a = T.Chunk(0, 0, 10, 0, 11.5, True)
    b = T.Chunk(1, 10, 20, 8.5, 20, False)
    wa = [{"text": "x", "start": 9.0, "end": 9.5}, {"text": "dup", "start": 10.2, "end": 10.8}]
    wb = [{"text": "dup", "start": 10.2, "end": 10.8}, {"text": "y", "start": 15, "end": 15.5}]
    out = T.merge_words([(a, wa), (b, wb)])
    assert [w["text"] for w in out] == ["x", "dup", "y"]


def test_sentences_split_on_punctuation_and_gaps():
    from podcast_engine.models.transcript import Word
    ws = [Word(id=i + 1, text=t, start=s, end=s + 0.3) for i, (t, s) in
          enumerate([("שלום", 0), ("עולם.", 0.4), ("מה", 1.0), ("נשמע", 1.4), ("עכשיו", 5.0)])]
    sents = T.build_sentences(ws)
    assert [s.id for s in sents] == ["U0001", "U0002", "U0003"]
    assert sents[0].text == "שלום עולם." and (sents[0].w0, sents[0].w1) == (1, 2)
    assert sents[2].text == "עכשיו"


def test_resumed_plan_equals_the_uninterrupted_plan_including_join_overlap():
    """A resume keeps the done prefix and re-plans the rest; the result must be the plan an uninterrupted run would make."""
    import numpy as np

    from podcast_engine.pipeline.transcribe import plan_chunks

    rng = np.random.default_rng(3)
    env = (0.05 + 0.05 * rng.random(100 * 400)).astype("float32")           # loud everywhere: every join gets overlap
    full = plan_chunks(env, 400.0, 60.0)
    assert any(c.overlap for c in full.chunks[:-1])
    for k in range(1, len(full.chunks)):
        kept = full.chunks[:k]
        rest = plan_chunks(env, 400.0, 60.0, start_sec=kept[-1].core_end, first_idx=k, prev_overlap=kept[-1].overlap)
        assert [c.as_dict() for c in kept + rest.chunks] == [c.as_dict() for c in full.chunks], k
    for a, b in zip(full.chunks, full.chunks[1:]):
        assert a.core_end == b.core_start and a.dec_start <= a.core_start and a.dec_end >= a.core_end
