from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class Model(BaseModel):
    """Every contract: unknown keys are rejected (ARCHITECTURE §6)."""
    model_config = ConfigDict(extra="forbid")
