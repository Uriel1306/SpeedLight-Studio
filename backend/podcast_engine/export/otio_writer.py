"""`Edit_Timeline.otio`: OpenTimelineIO JSON written by hand (stable key order, no dates), validated against the real
`opentimelineio` library in the tests. V1 = picture, A1/A2 = sound (alternating so J-cut overlaps never collide), whole-file
`available_range` on every reference (open handles), markers on the clip that holds them plus a flat copy in metadata."""
from __future__ import annotations

import json

from . import nle_common as nc

VERSION = "1"
OTIO_COLOR = {"Blue": "BLUE", "Yellow": "YELLOW", "Red": "RED", "Pink": "PINK", "Green": "GREEN"}


def _rt(value: int, rate: float) -> dict:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": rate, "value": value}


def _tr(start: int, dur: int, rate: float) -> dict:
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": _rt(start, rate), "duration": _rt(dur, rate)}


def _clip(name: str, m: nc.Media, start: int, dur: int, rate: float, markers: list[dict], meta: dict) -> dict:
    return {"OTIO_SCHEMA": "Clip.2", "name": name, "source_range": _tr(start, dur, rate), "enabled": True,
            "effects": [], "markers": markers, "metadata": meta,
            "media_references": {"DEFAULT_MEDIA": {"OTIO_SCHEMA": "ExternalReference.1", "name": m.path.name,
                                                   "target_url": nc.file_uri(m.path), "available_range": _tr(0, m.frames, rate),
                                                   "available_image_bounds": None, "metadata": {}}},
            "active_media_reference_key": "DEFAULT_MEDIA"}


def _gap(dur: int, rate: float) -> dict:
    return {"OTIO_SCHEMA": "Gap.1", "name": "", "source_range": _tr(0, dur, rate), "effects": [], "markers": [],
            "enabled": True, "metadata": {}}


def build(tl: nc.Timeline) -> dict:
    rate = float(tl.rate.num) / tl.rate.den
    vclips, tracks_a = [], [[] for _ in range(tl.audio_tracks)]
    cursors = [0] * tl.audio_tracks
    for e in tl.events:
        mk = []
        for m in tl.markers:
            if e.master_in <= m.frame < e.master_out:
                mk.append({"OTIO_SCHEMA": "Marker.2", "name": m.title, "color": OTIO_COLOR.get(m.color, "BLUE"),
                           "marked_range": _tr(e.v_in + (m.frame - e.master_in), 1, rate), "comment": m.note,
                           "metadata": {"podcaststudio": {"category": m.category, "resolve_color": m.color}}})
        meta = {"podcaststudio": {"kind": e.kind, "segment": e.index, "master_in": e.master_in, "audio_lead_frames": e.lead}}
        vclips.append(_clip(e.name, e.video, e.v_in, e.length, rate, mk, meta))
        if e.audio is not None:
            k = e.a_track
            if e.a_start > cursors[k]:
                tracks_a[k].append(_gap(e.a_start - cursors[k], rate))
            tracks_a[k].append(_clip(e.name + " (A)", e.audio, e.a_in, e.a_len, rate, [], meta))
            cursors[k] = e.master_out

    def track(name: str, kind: str, children: list[dict]) -> dict:
        return {"OTIO_SCHEMA": "Track.1", "name": name, "kind": kind, "children": children, "source_range": None,
                "effects": [], "markers": [], "enabled": True, "metadata": {}}

    kids = [track("V1", "Video", vclips)]
    for i, ch in enumerate(tracks_a, 1):
        if ch:
            kids.append(track(f"A{i}", "Audio", ch))
    return {"OTIO_SCHEMA": "Timeline.1", "name": tl.name, "global_start_time": _rt(0, rate),
            "tracks": {"OTIO_SCHEMA": "Stack.1", "name": "tracks", "children": kids, "source_range": None, "effects": [],
                       "markers": [], "enabled": True, "metadata": {}},
            "metadata": {"podcaststudio": {"fps": f"{tl.rate.num}/{tl.rate.den}", "frames": tl.frames, "width": tl.width,
                                            "height": tl.height, "sample_rate": tl.sample_rate,
                                            "markers": [{"frame": m.frame, "category": m.category, "note": m.note,
                                                         "resolve_color": m.color} for m in tl.markers]}}}


def write(tl: nc.Timeline) -> bytes:
    return (json.dumps(build(tl), ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
