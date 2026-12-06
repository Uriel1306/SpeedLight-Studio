"""`Markers_Resolve.edl`: one 1-frame event per marker with a native DaVinci Resolve coloured marker comment
(`|C:ResolveColorRed |M:name |D:1`). Import with Timeline > Markers > Import from EDL on a timeline that starts at 00:00:00:00
(every timeline this app writes does)."""
from __future__ import annotations

from ..core import timebase as tb
from . import nle_common as nc

VERSION = "1"


def tc(frame: int, rate: tb.Rate) -> str:
    fps = max(1, round(rate.num / rate.den))
    return f"{frame // (fps * 3600):02d}:{frame // (fps * 60) % 60:02d}:{frame // fps % 60:02d}:{frame % fps:02d}"


def clean(text: str) -> str:
    """Resolve splits the comment on `|`; line breaks would end it."""
    return " ".join(text.replace("|", "/").split())


def write(tl: nc.Timeline) -> bytes:
    L = [f"TITLE: {clean(tl.name)}", "FCM: NON-DROP FRAME", ""]
    for i, m in enumerate(tl.markers, 1):
        f = min(m.frame, max(0, tl.frames - 1))
        a, b = tc(f, tl.rate), tc(f + 1, tl.rate)
        L.append(f"{i:03d}  001      V     C        {a} {b} {a} {b}  ")
        L.append(f" |C:ResolveColor{m.color} |M:{clean(m.title)} |D:1")
        L.append("")
    return ("\n".join(L)).encode("utf-8")
