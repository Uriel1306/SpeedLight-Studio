"""Rough-cut report loading + lexing + rule-based structuring (blueprint §3.3.1).

The rule-based structurer is deliberately conservative: anything it cannot classify becomes a
`note` command that the Review screen shows (never silently dropped). The optional Claude
structuring pass (later milestone) produces the same `ReportCommand` type.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Action = Literal["keep", "cut", "insert_asset", "marker", "sponsor", "note", "audio_patch"]

_BIDI = re.compile(r"[‎‏‪-‮⁦-⁩﻿]")
_DQUOTES = str.maketrans({"״": '"', "“": '"', "”": '"', "„": '"', "«": '"', "»": '"'})
_DASHES = re.compile(r"[‐-―−]")
# 1:10:14 | 01:10:14 | 08:35 | 75:30 (minutes may exceed 59 in MM:SS)
TS_RE = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:])")
RANGE_SEP = re.compile(r"^\s*(?:-|עד|ל-?)\s*$")
QUOTE_RE = re.compile(r'"([^"]{1,200})"')
LAUGH_RE = re.compile(r"\+?\s*\(?\s*(צחוק|צוחקת|צוחק|צוחקים)\s*\)?")

KW_CUT = ("להוריד", "לחתוך", "למחוק", "לקצץ", "להעיף", "לא להשתמש", "טייק שגוי", "החוצה")
KW_KEEP = ("להשאיר", "לשמור", "להתחיל מ", "מתחילים מ", "לסיים ב", "מסיימים ב")
KW_INSERT = ("להכניס", "להוסיף", "לשים", "להזריק")
KW_SPONSOR = ("חסות", "ספונסר", "פרסומת")
KW_MARKER = ("פריים", "פריימים", "זום", "קלוז", "הערה", "לעורך", "שים לב", "סומכת עלייך", "סומך עליך")
KW_PATCH = ("להשתיק", "שיעול", "להנמיך", "להעלים את הקול")   # AUDIO_PATCH: mute + room tone, picture stays
KW_DONT_TOUCH = ("לא לגעת", "לא לחתוך", "בלי לחתוך")
KW_FIRST_TAKE = ("הטייק הראשון", "פעם ראשונה", "הראשון")
KW_START_ONLY = ("להתחיל מ", "מתחילים מ")
KW_END_ONLY = ("לסיים ב", "מסיימים ב")
KW_BEFORE = ("לפני",)
KW_AFTER = ("אחרי",)
# paired two-line format used by the real editor (Episode 81): "להיכנס T "Q"" … "לצאת T אחרי "Q""
KW_ENTER = ("להיכנס", "להכנס", "נכנסים", "כניסה")
KW_EXIT = ("לצאת", "יוצאים", "יציאה")
_ELLIPSIS = re.compile(r"\s*(?:…|\.\.\.)\s*")


def _head(q: str) -> str:
    """'A… B' quotes elide the middle: the in-anchor is the part before the ellipsis."""
    return _ELLIPSIS.split(q)[0].strip() or q


def _tail(q: str) -> str:
    return _ELLIPSIS.split(q)[-1].strip() or q


def clean_text(text: str) -> str:
    s = unicodedata.normalize("NFC", text)
    s = _BIDI.sub("", s)
    s = s.translate(_DQUOTES)
    s = _DASHES.sub("-", s)
    return s


def load_report(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        import docx  # python-docx

        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return clean_text("\n".join(parts))
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return clean_text(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    from charset_normalizer import from_bytes

    best = from_bytes(raw).best()
    if best is None:
        raise ValueError(f"cannot detect encoding of {path}")
    return clean_text(str(best))


def parse_ts(m: re.Match) -> float:
    a, b, c = m.group(1), m.group(2), m.group(3)
    if c is not None:
        return int(a) * 3600 + int(b) * 60 + int(c)
    return int(a) * 60 + int(b)


@dataclass
class ReportCommand:
    line_no: int
    verbatim: str
    action: Action
    t_in: float | None = None
    t_out: float | None = None
    quote_in: str | None = None
    quote_out: str | None = None
    asset_key: str | None = None
    position: Literal["before", "after", "at_start", "at_end", "between"] | None = None
    note: str | None = None
    tags: list[str] = field(default_factory=list)
    prefer: Literal["first", "last"] | None = None  # which take when the quote repeats nearby
    line_no_end: int | None = None    # second line of a paired enter/exit keep
    asset_slot: tuple[float, float] | None = None  # "לצאת לביט 01:44:00 עד 01:44:24": source range the asset replaces


def _has(s: str, kws: tuple[str, ...]) -> bool:
    return any(k in s for k in kws)


def _match_asset(line: str, aliases: dict[str, list[str]]) -> str | None:
    for key, names in aliases.items():
        for n in sorted(names, key=len, reverse=True):
            if n in line:
                return key
    return None


def structure(text: str, asset_aliases: dict[str, list[str]] | None = None,
              default_range_action: Action = "keep",
              sponsor_terms: tuple[str, ...] = ()) -> list[ReportCommand]:
    """Rule-based structuring. Keywords are matched OUTSIDE quotes only (a quote may itself contain
    "לצאת" or "חסות"). Two report styles are supported and may be mixed:
      * one instruction per line ("00:58 להוריד מ"X" עד "Y"", "לסיים ב"Z"")
      * paired enter/exit lines ("להיכנס 08:35 "X"" … "לצאת 09:30 אחרי "Y"") → one keep command.
    Lines with neither time nor quote (an asset name, a director note) sit "between" the keeps around them.
    """
    from .hebrew_norm import collapse

    asset_aliases = asset_aliases or {}
    sponsor_norm = [collapse(t) for t in sponsor_terms]
    cmds: list[ReportCommand] = []
    pending: ReportCommand | None = None  # open "להיכנס" waiting for its "לצאת"

    for line_no, line in enumerate(text.splitlines(), start=1):
        s = line.strip()
        if not s:
            continue
        stamps = list(TS_RE.finditer(s))
        quotes = [q.strip() for q in QUOTE_RE.findall(s)]
        bare = QUOTE_RE.sub(" ", s)  # instruction text outside the quotes
        tags = ["laughter"] if LAUGH_RE.search(bare) else []
        if "שני הפריימים" in bare or "בשני פריימים" in bare:
            tags.append("both_frames")
        if sponsor_norm and any(t in collapse(" ".join(quotes)) for t in sponsor_norm):
            tags.append("sponsor")
        times = [parse_ts(m) for m in stamps]
        t_in = times[0] if times else None
        t_out = times[1] if len(times) > 1 else None
        asset = _match_asset(bare, asset_aliases)
        note = QUOTE_RE.sub("", TS_RE.sub("", s)).strip(" -–:|")
        enter, leave = _has(bare, KW_ENTER), _has(bare, KW_EXIT)

        # ---- paired format ----
        if leave and not enter:
            q_out = _tail(quotes[-1]) if quotes else None
            if pending is not None:
                pending.t_out, pending.quote_out, pending.line_no_end = t_in, q_out, line_no
                pending.verbatim += "\n" + s
                pending.tags += [t for t in tags if t not in pending.tags]
                cmds.append(pending)
                pending = None
            else:  # exit with no enter: end of programme
                cmds.append(ReportCommand(line_no, s, "keep", None, t_in, None, q_out, position="at_end",
                                          note=note, tags=tags, prefer="last"))
            if asset:
                slot = (times[0], times[1]) if len(times) > 1 else None
                cmds.append(ReportCommand(line_no, s, "insert_asset", asset_key=asset, position="between",
                                          note=note, asset_slot=slot))
            continue
        if enter and not leave:
            if pending is not None:  # enter without exit → keep it, flagged for review
                pending.tags.append("unpaired")
                cmds.append(pending)
            pending = ReportCommand(line_no, s, "keep", t_in, None, _head(quotes[0]) if quotes else None,
                                    note=note, tags=tags, prefer="last")
            continue

        # ---- one instruction per line ----
        if asset and (_has(bare, KW_INSERT) or not quotes and not times or _has(bare, KW_BEFORE + KW_AFTER)):
            if _has(bare, KW_BEFORE):
                pos = "before"
            elif _has(bare, KW_AFTER):
                pos = "after"
            elif "בהתחלה" in bare:
                pos = "at_start"
            elif "בסוף" in bare:
                pos = "at_end"
            else:
                pos = "between" if not quotes else "at_start"
            cmds.append(ReportCommand(line_no, s, "insert_asset", t_in, None, quotes[0] if quotes else None,
                                      None, asset, pos, note, tags))
            continue
        is_marker = _has(bare, KW_MARKER) or "both_frames" in tags
        if not times and not quotes:
            if is_marker:  # director / framing note between two keeps
                cmds.append(ReportCommand(line_no, s, "marker", position="between", note=note, tags=tags))
            else:
                cmds.append(ReportCommand(line_no, s, "note", note=note, tags=tags))
            continue

        if _has(bare, KW_PATCH) and quotes:
            action: Action = "audio_patch"
        elif _has(bare, KW_SPONSOR):
            action = "sponsor"
        elif _has(bare, KW_CUT):
            action = "cut"
        elif _has(bare, KW_KEEP):
            action = "keep"
        elif is_marker:
            # a director note with a quote only positions the marker; it is not an edit instruction
            cmds.append(ReportCommand(line_no, s, "marker", t_in, None, quotes[0] if quotes else None,
                                      note=note, tags=tags))
            continue
        else:
            action = default_range_action

        q_in = quotes[0] if quotes else None
        q_out = quotes[1] if len(quotes) > 1 else None
        if action == "keep" and _has(bare, KW_END_ONLY) and not _has(bare, KW_START_ONLY):
            q_in, q_out, t_out = None, q_in, t_in
            cmd = ReportCommand(line_no, s, "keep", None, t_out, q_in, q_out, note=note, tags=tags)
            cmd.position = "at_end"
        else:
            cmd = ReportCommand(line_no, s, action, t_in, t_out, q_in, q_out, note=note, tags=tags)
            if action == "keep" and _has(bare, KW_START_ONLY):
                cmd.position = "at_start"
        if action == "cut" and _has(bare, KW_FIRST_TAKE):
            cmd.prefer = "first"
        elif action == "keep":
            cmd.prefer = "last"
        cmds.append(cmd)

        if is_marker:
            cmds.append(ReportCommand(line_no, s, "marker", t_in, None, q_in, None, note=note, tags=tags))

    if pending is not None:
        pending.tags.append("unpaired")
        cmds.append(pending)
    return cmds
