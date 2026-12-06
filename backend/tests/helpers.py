"""Shared test helpers: build editing reports from a real transcript (so quotes always exist in it)."""
from __future__ import annotations

import json
import re
from pathlib import Path

_BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def clean(t: str) -> str:
    return _BIDI.sub("", t).strip()


def mmss(t: float) -> str:
    s = int(t)
    return f"{s // 60:02d}:{s % 60:02d}"


def load_words(project: Path) -> list[dict]:
    return json.loads((project / ".studio" / "transcript.json").read_text(encoding="utf-8"))["words"]


def quote(words: list[dict], a: int, b: int) -> str:
    return "״" + " ".join(clean(w["text"]) for w in words[a:b + 1]) + "״"


def make_report(words: list[dict], spans: list[tuple[int, int]], n_quote: int = 3, extra_after: dict[int, str] | None = None,
                drift: float = 0.0) -> str:
    """Paired enter/exit report: one keep per (first_word, last_word) span. `extra_after[i]` adds a line after keep i
    (an asset name or a director's note). `drift` shifts the report clock like a rough-cut exported with a lead-in."""
    lines = ["עריכה מהראף", ""]
    for i, (a, b) in enumerate(spans):
        lines.append(f"להיכנס {mmss(words[a]['start'] + drift)} {quote(words, a, min(b, a + n_quote - 1))}")
        lines.append(f"לצאת {mmss(words[b]['end'] + drift)} אחרי {quote(words, max(a, b - n_quote + 1), b)}")
        if extra_after and i in extra_after:
            lines.append(extra_after[i])
    return "\n".join(lines) + "\n"
