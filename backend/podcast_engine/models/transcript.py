"""`.studio/transcript.json` (ARCHITECTURE §6.3). Sentence ids are `U0001`-style; the LLM sees them."""
from __future__ import annotations

from pydantic import Field

from .base import Model


class Word(Model):
    id: int = Field(ge=1)
    text: str
    start: float
    end: float
    prob: float | None = None
    speaker: str | None = None


class Sentence(Model):
    id: str = Field(pattern=r"^U\d{4,}$")
    speaker: str | None = None
    w0: int
    w1: int
    start: float
    end: float
    text: str


class Transcript(Model):
    schema_version: int = 1
    language: str = "he"
    model: str
    compute_type: str
    audio_sec: float | None = None
    words: list[Word]
    sentences: list[Sentence]
