"""Shared model for the NLE writers (xmeml, fcpxml, otio, Resolve EDL): everything derives from `offset_map.json`.

* One `Event` per offset-map segment on the exact integer frame grid (no floats; times are `Fraction`s of seconds).
* Open handles: a clip references the WHOLE source file and only sets in/out, so the editor can extend either side.
* Picture comes from V1 (the CFR video the master was cut from), sound from A1 (the 48 kHz wav on the video clock);
  inserts use the conformed asset video + wav. J-cuts: the audio event starts `audio_lead_frames` earlier.
* The timeline starts at 00:00:00:00 in every format (markers and EDL agree).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
import re
from urllib.parse import quote

from ..core import offsets as off
from ..core import timebase as tb
from ..models.timeline import OffsetMap

# marker category -> (tag shown in the NLE, Resolve colour name)
MARKER_STYLE = {
    "CAM": ("CAM", "Blue"),
    "NOTE": ("NOTE", "Yellow"),
    "SPONSOR": ("SPONSOR", "Red"),
    "SPONSOR_END": ("SPONSOR", "Pink"),
    "BEAT": ("BEAT", "Green"),
    "CHAPTER": ("CHAPTER", "Cyan"),
    "JUMP_CUT_CHECK": ("JUMP_CUT_CHECK", "Purple"),
}


def file_uri(path: Path | str) -> str:
    """`file:///C:/Users/%D7%A2%D7%95%D7%96%D7%A8/...`: UTF-8 percent-encoding, drive colon kept, forward slashes."""
    p = Path(path)
    posix = p.resolve().as_posix() if not p.is_absolute() else p.as_posix()
    if posix.startswith("//"):                                   # UNC \server\share
        return "file:" + quote(posix, safe="/:@")
    return "file:///" + quote(posix.lstrip("/"), safe="/:@")


def seconds(frames: int, rate: tb.Rate) -> Fraction:
    return Fraction(frames * rate.den, rate.num)


def rational(frames: int, rate: tb.Rate) -> str:
    """FCPXML time: exact `num/den s` (no float), `0s` for zero."""
    f = seconds(frames, rate)
    return "0s" if f == 0 else (f"{f.numerator}s" if f.denominator == 1 else f"{f.numerator}/{f.denominator}s")


def timebase(rate: tb.Rate) -> tuple[int, bool]:
    """xmeml `<timebase>` / `<ntsc>`: 30000/1001 -> (30, True); 50/1 -> (50, False)."""
    return (round(rate.num / rate.den), rate.den == 1001)


@dataclass
class Media:
    """One source file as an NLE sees it."""
    key: str                         # stable id: V1, A1, asset:<key>:v, asset:<key>:a
    kind: str                        # video | audio
    path: Path
    frames: int                      # full length on the master grid (the open-handle limit)
    name: str = ""


@dataclass
class Event:
    index: int
    kind: str                        # source | asset
    master_in: int
    length: int
    name: str
    video: Media | None
    audio: Media | None
    v_in: int = 0                    # first source frame of the picture
    a_in: int = 0                    # first source frame of the sound (v_in - lead for source events)
    a_start: int = 0                 # master frame where the sound starts (master_in - lead)
    lead: int = 0
    a_track: int = 0                 # 0-based audio track (first fit: no overlap on one track)
    a_clip: int = 1                  # 1-based position of the sound clip inside that track

    @property
    def master_out(self) -> int:
        return self.master_in + self.length

    @property
    def a_len(self) -> int:
        return self.master_out - self.a_start


@dataclass
class Marker:
    category: str
    frame: int
    note: str

    @property
    def tag(self) -> str:
        return MARKER_STYLE.get(self.category, (self.category, "Blue"))[0]

    @property
    def color(self) -> str:
        return MARKER_STYLE.get(self.category, (self.category, "Blue"))[1]

    @property
    def title(self) -> str:
        return f"[{self.tag}] {self.note}".strip()


@dataclass
class Timeline:
    name: str
    rate: tb.Rate
    frames: int
    width: int
    height: int
    sample_rate: int
    audio_channels: int
    media: dict[str, Media] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    audio_tracks: int = 1


_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")      # chars XML 1.0 forbids


def build(omap: OffsetMap, project_dir: Path, name: str, src_frames: dict[str, int], size: tuple[int, int],
          audio_channels: int = 1) -> Timeline:
    """`src_frames[id]` = whole-file length in frames for V1/A1 (open handles). Asset lengths come from the segments."""
    rate = off.rate_of(omap)
    pd = Path(project_dir)
    t = Timeline(name=name, rate=rate, frames=omap.master_frames, width=size[0], height=size[1], sample_rate=omap.sample_rate,
                 audio_channels=audio_channels)
    srcs = {s.id: s for s in omap.sources}
    for sid, kind in (("V1", "video"), ("A1", "audio")):
        if sid in srcs:
            t.media[sid] = Media(sid, kind, pd / srcs[sid].path, src_frames.get(sid, omap.master_frames), Path(srcs[sid].path).name)
    for i, s in enumerate(omap.segments, 1):
        if s.length <= 0:                                        # a zero-length clip is invalid in every NLE
            continue
        if s.kind == "source":
            lead = s.audio_lead_frames if s.master_in > 0 else 0
            lead = min(lead, s.src_in)
            t.events.append(Event(i, "source", s.master_in, s.length, s.keep or f"S{i:03d}", t.media.get("V1"), t.media.get("A1"),
                                  v_in=s.src_in, a_in=s.src_in - lead, a_start=s.master_in - lead, lead=lead))
        else:
            key = s.asset or f"asset{i}"
            v = Media(f"asset:{key}:v", "video", pd / (s.asset_path or ""), s.length, Path(s.asset_path or "").name)
            a = (Media(f"asset:{key}:a", "audio", pd / s.asset_audio_path, s.length, Path(s.asset_audio_path).name)
                 if s.asset_audio_path else None)
            t.media.setdefault(v.key, v)
            if a:
                t.media.setdefault(a.key, a)
            t.events.append(Event(i, "asset", s.master_in, s.length, key, v, a, v_in=0, a_in=0, a_start=s.master_in))
    for m in sorted(omap.markers, key=lambda m: (m["master_frame"], m["category"], m.get("note", ""))):
        t.markers.append(Marker(m["category"], max(0, min(int(m["master_frame"]), max(0, t.frames - 1))),
                                _CTRL.sub("", str(m.get("note", "")))))
    _assign_audio_tracks(t)
    return t


def _assign_audio_tracks(t: Timeline) -> None:
    """First fit on a running cursor: J-cut overlaps (sound starting before the picture cut) never share a track."""
    ends: list[int] = []
    counts: list[int] = []
    for e in t.events:
        if e.audio is None:
            continue
        k = next((i for i, end in enumerate(ends) if end <= e.a_start), None)
        if k is None:
            ends.append(0)
            counts.append(0)
            k = len(ends) - 1
        ends[k] = e.master_out
        counts[k] += 1
        e.a_track, e.a_clip = k, counts[k]
    t.audio_tracks = max(1, len(ends))


def marker_event(t: Timeline, m: Marker) -> Event | None:
    """The event holding a marker's frame (markers at the very end clamp into the last event)."""
    for e in t.events:
        if e.master_in <= m.frame < e.master_out:
            return e
    return t.events[-1] if t.events and m.frame >= t.frames else None
