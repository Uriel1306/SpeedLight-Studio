"""`Edit_Timeline.fcpxml` (FCPXML 1.9) for DaVinci Resolve / Final Cut Pro. Every time is an exact rational of the frame
duration (`Fraction` seconds, no floats), clips reference whole assets (open handles), J-cut sound is a connected clip."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from . import nle_common as nc

VERSION = "1"
_NAME = {(24000, 1001): 2398, (30000, 1001): 2997, (60000, 1001): 5994, (120000, 1001): 11988}


def _t(parent: ET.Element, tag: str, **attrs: object) -> ET.Element:
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})


def build(tl: nc.Timeline) -> ET.Element:
    r = tl.rate
    T = lambda frames: nc.rational(frames, r)  # noqa: E731
    root = ET.Element("fcpxml", version="1.9")
    res = _t(root, "resources")
    _t(res, "format", id="r1", name=f"FFVideoFormat{tl.height}p{_NAME.get((r.num, r.den)) or round(r.num / r.den)}", frameDuration=nc.rational(1, r),
       width=tl.width, height=tl.height)
    ids: dict[str, str] = {}
    for key in sorted(tl.media, key=lambda k: (tl.media[k].kind != "video", k)):
        m = tl.media[key]
        ids[key] = f"r{len(ids) + 2}"
        a = _t(res, "asset", id=ids[key], name=m.path.name, start="0s", duration=T(m.frames),
               hasVideo="1" if m.kind == "video" else "0", hasAudio="1" if m.kind == "audio" else "0")
        if m.kind == "video":
            a.set("format", "r1")
        else:
            a.set("audioSources", "1")
            a.set("audioChannels", str(tl.audio_channels))
            a.set("audioRate", str(tl.sample_rate))
        _t(a, "media-rep", kind="original-source", src=nc.file_uri(m.path))
    lib = _t(root, "library")
    ev = _t(lib, "event", name=tl.name)
    proj = _t(ev, "project", name=tl.name)
    seq = _t(proj, "sequence", format="r1", duration=T(tl.frames), tcStart="0s", tcFormat="NDF", audioLayout="stereo",
             audioRate="48k")
    spine = _t(seq, "spine")
    clips: dict[int, ET.Element] = {}
    for e in tl.events:
        c = _t(spine, "asset-clip", ref=ids[e.video.key], offset=T(e.master_in), name=e.name, start=T(e.v_in),
               duration=T(e.length), format="r1", tcFormat="NDF")
        clips[e.index] = c
        if e.audio is not None:                                 # J-cut: connected sound that may start before the picture
            _t(c, "asset-clip", ref=ids[e.audio.key], lane="-1", offset=T(e.v_in - e.lead), name=e.name + " (A)",
               start=T(e.a_in), duration=T(e.a_len))
    for m in tl.markers:
        e = nc.marker_event(tl, m)
        if e is None:
            continue
        f = min(m.frame, e.master_out - 1)
        _t(clips[e.index], "marker", start=T(e.v_in + (f - e.master_in)), duration=nc.rational(1, r), value=m.title)
    return root


def write(tl: nc.Timeline) -> bytes:
    root = build(tl)
    ET.indent(root, space="  ")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="unicode") + "\n").encode("utf-8")
