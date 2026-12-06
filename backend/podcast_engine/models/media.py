from __future__ import annotations

from pydantic import Field

from .base import Model


class VideoStream(Model):
    index: int
    codec: str
    profile: str | None = None
    width: int
    height: int
    pix_fmt: str | None = None
    fps_num: int
    fps_den: int
    frames: int | None = None
    duration_sec: float | None = None
    is_cfr: bool | None = None       # None = not verified (no video, or check skipped)


class AudioStream(Model):
    index: int                       # absolute stream index in the container
    codec: str
    sample_rate: int
    channels: int
    duration_sec: float | None = None


class MediaInfo(Model):
    schema_version: int = 1
    path: str
    size: int
    duration_sec: float
    container: str | None = None
    video: VideoStream | None = None
    audio: list[AudioStream] = Field(default_factory=list)
    source_was_vfr: bool = False
    conformed_path: str | None = None        # project-relative CFR video produced by ingest (§5.2); None = use `path`
    audio_sync_method: str = "embedded"      # "xcorr" when an external recorder was aligned to the camera
    audio_sync_confidence: float | None = None
    audio_offset_sec: float = 0.0            # audio start minus video start in the original container
