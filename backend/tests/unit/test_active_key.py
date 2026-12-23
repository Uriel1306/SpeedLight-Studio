from podcast_engine.intelligence import budget
from podcast_engine.intelligence.llm_client import make_client


def test_client_publishes_active_key_tier_and_label_never_the_key():
    keys = {"gemini_keys": [{"id": "f", "key": "FREE-KEY-1111", "tier": "free", "label": "חינמי א"}, {"id": "p", "key": "PAID-KEY-2222", "tier": "paid", "label": "ראשי"}]}
    c = make_client("gemini", "gemini-x", allow_cloud=True, keys=keys, cache_dir=None)
    assert budget.active_key_fields() == {"active_key_tier": "paid", "active_key_label": "ראשי"}
    c.use_key(False)
    assert budget.active_key_fields() == {"active_key_tier": "free", "active_key_label": "חינמי א"}
    assert "KEY" not in str(budget.active_key_fields())
