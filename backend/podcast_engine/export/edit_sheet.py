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


def render(title: str, keeps, tr: Transcript, drop: set[str] | frozenset[str] = frozenset(), *, teaser: dict | None = None) -> str:
    n = len(tr.words)
    lines = [title.strip(), "עריכה מהראף", ""]
    if n and teaser and "w_start" in teaser and "w_end" in teaser:
        ta = min(max(int(teaser["w_start"]), 0), n - 1)
        tb = max(ta, min(int(teaser["w_end"]), n - 1))
        tfirst = [w.text for w in tr.words[ta:min(ta + WORDS, tb + 1)]]
        tlast = [w.text for w in tr.words[max(tb - WORDS + 1, ta):tb + 1]]
        lines += ["פתיח (טיזר)", f"להיכנס {clock(tr.words[ta].start)} {_quote(tfirst)}", f"לצאת {clock(tr.words[tb].end)} אחרי {_quote(tlast)}", ""]
    spans: list[tuple[int, int, bool]] = []
    for k in keeps:
        if k.id in drop or not n:
            continue
        a = min(max(k.w_start, 0), n - 1)
        b = max(a, min(k.w_end, n - 1))
        sponsor = "sponsor" in k.tags
        if spans and a == spans[-1][1] + 1 and sponsor == spans[-1][2]:
            spans[-1] = (spans[-1][0], b, sponsor)
        else:
            spans.append((a, b, sponsor))
    for a, b, sponsor in spans:
        if sponsor:
            lines.append("חסות")
        first = [w.text for w in tr.words[a:min(a + WORDS, b + 1)]]
        last = [w.text for w in tr.words[max(b - WORDS + 1, a):b + 1]]
        lines += [f"להיכנס {clock(tr.words[a].start)} {_quote(first)}", f"לצאת {clock(tr.words[b].end)} אחרי {_quote(last)}", ""]
    lines.append("סגיר 💌")
    return "\n".join(lines) + "\n"
