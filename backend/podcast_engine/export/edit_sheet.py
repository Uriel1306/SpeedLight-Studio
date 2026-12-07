"""`Edit_Sheet_HE.txt`: the Hebrew "עריכה מהראף" sheet an editor reads on WhatsApp / Docs. Deterministic (no LLM): every kept segment as an
enter / exit pair in SOURCE time with the first and last words of the segment, from decisions + word timestamps."""
from __future__ import annotations

from ..models.transcript import Transcript

WORDS = 4                                    # 3-6 words are enough to find the spot on the raw recording


def clock(sec: float) -> str:
    s = max(0, int(sec))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _quote(words: list[str]) -> str:
    return f"״{' '.join(words)}״"


def render(title: str, keeps, tr: Transcript, drop: set[str] | frozenset[str] = frozenset()) -> str:
    n = len(tr.words)
    lines = [title.strip(), "עריכה מהראף", ""]
    for k in keeps:
        if k.id in drop or not n:
            continue
        a, b = min(max(k.w_start, 0), n - 1), min(max(k.w_end, 0), n - 1)
        if "sponsor" in k.tags:
            lines.append("חסות")
        first = [w.text for w in tr.words[a:min(a + WORDS, b + 1)]]
        last = [w.text for w in tr.words[max(b - WORDS + 1, a):b + 1]]
        lines += [f"להיכנס {clock(tr.words[a].start)} {_quote(first)}", f"לצאת {clock(tr.words[b].end)} אחרי {_quote(last)}", ""]
    lines.append("סגיר 💌")
    return "\n".join(lines) + "\n"
