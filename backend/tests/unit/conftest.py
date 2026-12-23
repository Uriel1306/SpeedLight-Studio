from __future__ import annotations

import pytest


def _reset_llm_state() -> None:
    from podcast_engine.intelligence import budget, llm_client

    llm_client._COOLED.clear()
    llm_client._MODEL_CACHE.clear()
    llm_client._MODEL_CACHE_TS.clear()
    budget._ACTIVE_MODEL = None
    budget.set_active_key(None)


@pytest.fixture(autouse=True)
def _reset_module_state():
    """Module-level caches (key cooldowns, live model lists, active model) must not leak between tests."""
    _reset_llm_state()
    yield
    _reset_llm_state()
