"""Hebrew normalization family for quote matching (blueprint §1.4, §3.3.1, §0.2 #6).

Every function is applied SYMMETRICALLY to the editor's quote and to the transcript, so lossy steps
(collapsing double letters, dropping matres lectionis) never create a mismatch by themselves.

  base_norm     NFC, strip bidi controls / nikud / cantillation, sofiyot → regular letters,
                maqaf & hyphens → space, drop gershayim/geresh/punctuation, lowercase Latin
  collapse      elongations: "כעעןןןן" → "כען", stutters: "סוסוסוסופר" → "סופר"
  skeleton      collapse + drop א/ה/ו/י/ע after the first letter of each word: "כען" → "כנ" == "כן"
  strip_prefix  remove up to two leading prefix letters (ו ה ב ל כ מ ש) when ≥ 3 letters remain
"""
from __future__ import annotations

import re
import unicodedata

_BIDI = re.compile(r"[‎‏‪-‮⁦-⁩﻿]")
_NIKUD = re.compile(r"[֑-ֽֿ-ׇ]")  # keeps U+05BE (maqaf) for the dash rule below
_DASHES = re.compile(r"[־‐-―\-_/]")
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")
_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_CHAR_RUN = re.compile(r"(.)\1+")
_NGRAM_RUN = re.compile(r"(\S{2,3}?)\1+")
_MATRES = set("אהויע")
PREFIX_LETTERS = frozenset("והבלכמש")

# Whisper often writes numbers as digits ("20 %") where editors write words ("עשרים אחוז") or vice versa.
# Map number words (after sofiyot folding) to digit tokens so both sides meet. Ambiguous words that are
# common non-numbers ("שני", "שתי") are deliberately left out.
_NUM_WORDS = {
    "אפס": "0", "אחד": "1", "אחת": "1", "שתיים": "2", "שניים": "2", "שלוש": "3", "שלושה": "3",
    "ארבע": "4", "ארבעה": "4", "חמש": "5", "חמישה": "5", "שש": "6", "שישה": "6", "שבע": "7", "שבעה": "7",
    "שמונה": "8", "תשע": "9", "תשעה": "9", "עשר": "10", "עשרה": "10", "עשרים": "20", "שלושים": "30",
    "ארבעים": "40", "חמישים": "50", "שישים": "60", "שבעים": "70", "שמונים": "80", "תשעים": "90",
    "מאה": "100", "מאתיים": "200", "אלף": "1000", "אלפיים": "2000",
}
_NUM = {k.translate(str.maketrans("ךםןףץ", "כמנפצ")): v for k, v in _NUM_WORDS.items()}


def _num_token(w: str) -> str:
    if w in _NUM:
        return _NUM[w]
    if len(w) > 2 and w[0] == "ו" and w[1:] in _NUM:  # "ועשרים" → "20"
        return _NUM[w[1:]]
    return w


def base_norm(text: str) -> str:
    s = unicodedata.normalize("NFC", text)
    s = _BIDI.sub("", s)
    s = _NIKUD.sub("", s)
    s = s.translate(_FINALS)
    s = _DASHES.sub(" ", s)
    s = s.replace("%", " אחוז ")
    s = s.replace("״", "").replace("׳", "").replace('"', "").replace("'", "")
    s = _NON_WORD.sub(" ", s)
    s = _SPACES.sub(" ", s).strip().lower()
    return " ".join(_num_token(w) for w in s.split())


def _collapse_word(w: str) -> str:
    w = _CHAR_RUN.sub(r"\1", w)
    prev = None
    while prev != w:  # repeat: "סוסוסו" → "סו" may expose a new run
        prev = w
        w = _NGRAM_RUN.sub(r"\1", w)
    return w


def collapse(text: str) -> str:
    return " ".join(_collapse_word(w) for w in base_norm(text).split())


def _skeleton_word(w: str) -> str:
    w = _collapse_word(w)
    if len(w) <= 1:
        return w
    rest = "".join(c for c in w[1:] if c not in _MATRES)
    return _CHAR_RUN.sub(r"\1", w[0] + rest)


def skeleton(text: str) -> str:
    return " ".join(_skeleton_word(w) for w in base_norm(text).split())


def strip_prefix_word(w: str, max_prefix: int = 2, min_rest: int = 3) -> str:
    k = 0
    while k < max_prefix and k < len(w) and w[k] in PREFIX_LETTERS and len(w) - (k + 1) >= min_rest:
        k += 1
    return w[k:]


def strip_prefixes(text: str) -> str:
    return " ".join(strip_prefix_word(w) for w in base_norm(text).split())


REPRESENTATIONS = {
    "base": base_norm,
    "collapse": collapse,
    "skeleton": skeleton,
    "noprefix": lambda t: " ".join(_skeleton_word(strip_prefix_word(w)) for w in base_norm(t).split()),
}
