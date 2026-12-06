import pytest

from podcast_engine.core import hardware as hw
from podcast_engine.core.errors import EngineError


@pytest.mark.parametrize("free,tier", [(0.5, "low"), (2.4, "low"), (2.5, "standard"), (9.9, "standard"),
                                       (10.0, "high"), (64, "high")])
def test_tier_boundaries(free, tier):
    assert hw.memory_tier(free).value == tier


def test_tier_plan_values():
    low, std, high = hw.tier_plan(2.0, 8), hw.tier_plan(6.0, 8), hw.tier_plan(16.0, 8)
    assert (low.cpu_threads, low.asr_chunk_min, low.pcm_block_sec, low.shorts_workers) == (6, 10, 10, 1)
    assert low.warnings == ("W_LOW_RAM",) and low.eta_pessimism == 2
    assert (std.cpu_threads, std.asr_chunk_min, std.pcm_block_sec, std.shorts_workers) == (7, 10, 10, 1)
    assert (high.cpu_threads, high.asr_chunk_min, high.pcm_block_sec, high.shorts_workers) == (8, 25, 60, 3)
    assert high.warm_asr_worker and not std.warm_asr_worker
    assert hw.tier_plan(2.0, 1).cpu_threads == 1


def test_compute_type_preference():
    assert hw.select_compute_type("cpu", {"int8", "float32"}) == "int8"
    with pytest.raises(hw.ComputeTypeUnavailable):
        hw.select_compute_type("cpu", set())


def _src(tmp_path, n=1000):
    s = tmp_path / "in.mp4"
    s.write_bytes(b"x" * n)
    return s


def _pf(tmp_path, **kw):
    base = dict(project_dir=tmp_path, sources=[_src(tmp_path)], duration_sec=600, stable_sec=0, check_model=False,
                ram_free_gb=6.0, free_bytes_fn=lambda p: 10**12, fs_type_fn=lambda p: "NTFS")
    base.update(kw)
    return hw.preflight(**base)


def test_preflight_ok(tmp_path):
    r = _pf(tmp_path)
    assert r.plan.tier.value == "standard" and r.warnings == [] and r.scratch_dir is None


def test_preflight_low_ram_warning(tmp_path):
    assert [w["code"] for w in _pf(tmp_path, ram_free_gb=1.0).warnings] == ["W_LOW_RAM"]


@pytest.mark.parametrize("kw,code", [
    (dict(needs_llm=True, allow_cloud=False), "E_LOCAL_ONLY"),
    (dict(needs_llm=True, llm_key_present=False), "E_API_KEY_MISSING"),
    (dict(sources=["nope.mp4"]), "E_SOURCE_NOT_FOUND"),
    (dict(check_model=True, asr_model=None), "E_MODEL_MISSING"),
    (dict(free_bytes_fn=lambda p: 1000), "E_DISK_SPACE"),
])
def test_preflight_refusals(tmp_path, kw, code):
    with pytest.raises(EngineError) as e:
        _pf(tmp_path, **kw)
    assert e.value.code == code


def test_preflight_local_only_beats_everything(tmp_path):
    with pytest.raises(EngineError) as e:
        _pf(tmp_path, needs_llm=True, allow_cloud=False, sources=["nope.mp4"])
    assert e.value.code == "E_LOCAL_ONLY"


def test_preflight_fat32_large_output(tmp_path, monkeypatch):
    monkeypatch.setattr(hw, "required_bytes", lambda src, dur: (5 * hw.GiB, 0))
    with pytest.raises(EngineError) as e:
        _pf(tmp_path, fs_type_fn=lambda p: "FAT32")
    assert e.value.code == "E_FS_UNSUPPORTED"
    assert _pf(tmp_path, fs_type_fn=lambda p: "NTFS").warnings == []


def test_preflight_cache_redirected_to_scratch(tmp_path):
    need_out = int(1.2 * 1000)
    r = _pf(tmp_path, free_bytes_fn=lambda p: need_out + 10, scratch_finder=lambda need, ex: tmp_path / "scratch")
    assert r.scratch_dir == tmp_path / "scratch" and r.warnings[0]["code"] == "W_CACHE_REDIRECTED"


def test_preflight_not_settled(tmp_path):
    s = _src(tmp_path)
    with pytest.raises(EngineError) as e:
        hw.preflight(project_dir=tmp_path, sources=[s], stable_sec=1, check_model=False, ram_free_gb=6,
                     free_bytes_fn=lambda p: 10**12, fs_type_fn=lambda p: "NTFS",
                     sleep=lambda sec: s.write_bytes(b"y" * 5000))
    assert e.value.code == "E_INPUT_NOT_SETTLED"


# ------------------------------------------------------------------ M2: tier selection on big / small machines
@pytest.mark.parametrize("free,tier,chunk,block,workers,warm", [
    (1.0, "low", 10, 10, 1, False),        # the i5-8400 dev box (M0): Tier 1 fallback
    (2.49, "low", 10, 10, 1, False),
    (2.5, "standard", 10, 10, 1, False),
    (9.99, "standard", 10, 10, 1, False),
    (10.0, "high", 25, 60, 3, True),       # 32 GB machine with apps open
    (24.0, "high", 25, 60, 3, True),
])
def test_tier_plan_on_32gb_class_machines_vs_low_ram(free, tier, chunk, block, workers, warm):
    p = hw.tier_plan(free, 6)
    assert (p.tier.value, p.asr_chunk_min, p.pcm_block_sec, p.shorts_workers, p.warm_asr_worker) == (tier, chunk, block, workers, warm)
    assert (p.warnings == ("W_LOW_RAM",)) == (tier == "low")
    assert p.cpu_threads == {"low": 4, "standard": 5, "high": 6}[tier]


def test_fake_free_ram_env_drives_current_plan(monkeypatch):
    monkeypatch.setenv(hw.FAKE_RAM_ENV, "20")
    assert hw.free_ram_gb() == 20.0 and hw.current_plan().tier.value == "high"
    monkeypatch.setenv(hw.FAKE_RAM_ENV, "1.5")
    assert hw.current_plan().tier.value == "low"
    monkeypatch.setenv(hw.FAKE_RAM_ENV, "not-a-number")
    assert hw.free_ram_gb() > 0                      # garbage falls back to the real value
    assert hw.current_plan(12.0).tier.value == "high" and hw.current_plan(1.0).tier.value == "low"


def test_profile_reports_the_tier_of_the_machine(monkeypatch):
    monkeypatch.setenv(hw.FAKE_RAM_ENV, "28")
    assert hw.profile().memory_tier == "high"
