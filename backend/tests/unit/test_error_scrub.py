from __future__ import annotations

from podcast_engine.core.errors import EngineError
from podcast_engine.core.log import register_secret

SECRET = "AIzaSyTESTSECRET1234567890"


def test_to_payload_scrubs_nested_details():
    register_secret(SECRET)
    err = EngineError("E_INTERNAL", details={
        "message": f"boom {SECRET}",
        "nested": {"deep": [f"x {SECRET}", {"k": (f"t {SECRET}", 5)}]},
        "n": 3,
    })
    p = err.to_payload()
    assert SECRET not in repr(p)
    assert p["details"]["message"] == "boom ***" or SECRET not in p["details"]["message"]
    assert p["details"]["nested"]["deep"][1]["k"][1] == 5
    assert isinstance(p["details"]["nested"]["deep"][1]["k"], tuple)
    assert p["details"]["n"] == 3
    assert SECRET in err.details["message"]          # the original is untouched
