"""`Short_NN.edl`: a CMX3600 cut list of one multi-cut Short (whole-file source timecodes from 00:00:00:00), for editors that relink an EDL.
Sound and picture are cut together here; the J-cuts are in the .xml/.fcpxml files of the same Short."""
from __future__ import annotations

from . import nle_common as nc
from .edl_markers import clean, tc


def write(tl: nc.Timeline) -> bytes:
    L = [f"TITLE: {clean(tl.name)}", "FCM: NON-DROP FRAME", ""]
    for n, e in enumerate(tl.events, 1):
        L.append(f"{n:03d}  AX       B     C        {tc(e.v_in, tl.rate)} {tc(e.v_in + e.length, tl.rate)} {tc(e.master_in, tl.rate)} {tc(e.master_out, tl.rate)}")
        if e.video is not None:
            L.append(f"* FROM CLIP NAME: {clean(e.video.name)}")
        L += [f"* LOC: {tc(m.frame, tl.rate)} {m.color.upper():<7} {clean(m.title)}" for m in tl.markers if e.master_in <= m.frame < e.master_out]
        L.append("")
    return "\n".join(L).encode("utf-8")
