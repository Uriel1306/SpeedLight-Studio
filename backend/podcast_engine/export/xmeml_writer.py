"""`Edit_Timeline_Premiere.xml`: Final Cut Pro 7 XML (xmeml v4) for Adobe Premiere Pro. Byte-stable (no ids from clocks, no
dates). Picture on V1, sound on A1/A2 (alternating, so J-cut overlaps never share a track), markers on the sequence."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from . import nle_common as nc

VERSION = "1"


def _t(parent: ET.Element, tag: str, text: object | None = None, **attrs: str) -> ET.Element:
    e = ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})
    if text is not None:
        e.text = str(text)
    return e


def _rate(parent: ET.Element, tl: nc.Timeline) -> None:
    r = _t(parent, "rate")
    base, ntsc = nc.timebase(tl.rate)
    _t(r, "timebase", base)
    _t(r, "ntsc", "TRUE" if ntsc else "FALSE")


def _timecode(parent: ET.Element, tl: nc.Timeline) -> None:
    tc = _t(parent, "timecode")
    _rate(tc, tl)
    _t(tc, "string", "00:00:00:00")
    _t(tc, "frame", 0)
    _t(tc, "displayformat", "NDF")


def _file(parent: ET.Element, tl: nc.Timeline, m: nc.Media, ids: dict[str, str]) -> None:
    if m.key in ids:                                           # later uses reference the first full definition
        _t(parent, "file", id=ids[m.key])
        return
    ids[m.key] = f"file-{len(ids) + 1}"
    f = _t(parent, "file", id=ids[m.key])
    _t(f, "name", m.path.name)
    _t(f, "pathurl", nc.file_uri(m.path))
    _rate(f, tl)
    _t(f, "duration", m.frames)                                # the WHOLE file: open handles on both sides of every clip
    _timecode(f, tl)
    media = _t(f, "media")
    if m.kind == "video":
        v = _t(_t(media, "video"), "samplecharacteristics")
        _rate(v, tl)
        _t(v, "width", tl.width)
        _t(v, "height", tl.height)
    else:
        a = _t(media, "audio")
        s = _t(a, "samplecharacteristics")
        _t(s, "depth", 16)
        _t(s, "samplerate", tl.sample_rate)
        _t(a, "channelcount", tl.audio_channels)


def _clip(track: ET.Element, tl: nc.Timeline, ids: dict[str, str], cid: str, name: str, m: nc.Media, start: int, end: int,
          src_in: int, src_out: int, kind: str, links: list[tuple[str, str, int, int]]) -> None:
    c = _t(track, "clipitem", id=cid)
    _t(c, "name", name)
    _t(c, "enabled", "TRUE")
    _t(c, "duration", m.frames)
    _rate(c, tl)
    _t(c, "start", start)
    _t(c, "end", end)
    _t(c, "in", src_in)
    _t(c, "out", src_out)
    _file(c, tl, m, ids)
    if kind == "audio":
        st = _t(c, "sourcetrack")
        _t(st, "mediatype", "audio")
        _t(st, "trackindex", 1)
    for ref, mt, ti, ci in links:
        lk = _t(c, "link")
        _t(lk, "linkclipref", ref)
        _t(lk, "mediatype", mt)
        _t(lk, "trackindex", ti)
        _t(lk, "clipindex", ci)


def build(tl: nc.Timeline) -> ET.Element:
    root = ET.Element("xmeml", version="4")
    seq = _t(root, "sequence", id="sequence-1")
    _t(seq, "name", tl.name)
    _t(seq, "duration", tl.frames)
    _rate(seq, tl)
    _timecode(seq, tl)
    media = _t(seq, "media")
    video = _t(media, "video")
    f = _t(video, "format")
    s = _t(f, "samplecharacteristics")
    _rate(s, tl)
    _t(s, "width", tl.width)
    _t(s, "height", tl.height)
    _t(s, "pixelaspectratio", "square")
    _t(s, "fielddominance", "none")
    vtrack = _t(video, "track")
    audio = _t(media, "audio")
    _t(audio, "numOutputChannels", 2)
    af = _t(_t(audio, "format"), "samplecharacteristics")
    _t(af, "depth", 16)
    _t(af, "samplerate", tl.sample_rate)
    atracks = [_t(audio, "track") for _ in range(tl.audio_tracks)]
    ids: dict[str, str] = {}
    for vpos, e in enumerate(tl.events, 1):
        vid, aid = f"clipitem-v{e.index}", f"clipitem-a{e.index}"
        has_a = e.audio is not None
        _clip(vtrack, tl, ids, vid, e.name, e.video, e.master_in, e.master_out, e.v_in, e.v_in + e.length, "video",
              [(vid, "video", 1, vpos)] + ([(aid, "audio", 1 + e.a_track, e.a_clip)] if has_a else []))
        if has_a:
            _clip(atracks[e.a_track], tl, ids, aid, e.name, e.audio, e.a_start, e.master_out, e.a_in, e.a_in + e.a_len, "audio",
                  [(vid, "video", 1, vpos), (aid, "audio", 1 + e.a_track, e.a_clip)])
    for m in tl.markers:
        mk = _t(seq, "marker")
        _t(mk, "name", m.title)
        _t(mk, "comment", m.note)
        _t(mk, "in", m.frame)
        _t(mk, "out", -1)
    return root


def write(tl: nc.Timeline) -> bytes:
    root = build(tl)
    ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="unicode")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + body + "\n").encode("utf-8")
