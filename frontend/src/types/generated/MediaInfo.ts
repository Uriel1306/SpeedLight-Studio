/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type Channels = number;
export type Codec = string;
export type DurationSec = number | null;
export type Index = number;
export type SampleRate = number;
export type Audio = AudioStream[];
export type AudioOffsetSec = number;
export type AudioSyncConfidence = number | null;
export type AudioSyncMethod = string;
export type ConformedPath = string | null;
export type Container = string | null;
export type DurationSec1 = number;
export type Path = string;
export type SchemaVersion = number;
export type Size = number;
export type SourceWasVfr = boolean;
export type Codec1 = string;
export type DurationSec2 = number | null;
export type FpsDen = number;
export type FpsNum = number;
export type Frames = number | null;
export type Height = number;
export type Index1 = number;
export type IsCfr = boolean | null;
export type PixFmt = string | null;
export type Profile = string | null;
export type Width = number;

export interface MediaInfo {
  audio: Audio;
  audio_offset_sec: AudioOffsetSec;
  audio_sync_confidence: AudioSyncConfidence;
  audio_sync_method: AudioSyncMethod;
  conformed_path: ConformedPath;
  container: Container;
  duration_sec: DurationSec1;
  path: Path;
  schema_version: SchemaVersion;
  size: Size;
  source_was_vfr: SourceWasVfr;
  video: VideoStream | null;
}
export interface AudioStream {
  channels: Channels;
  codec: Codec;
  duration_sec: DurationSec;
  index: Index;
  sample_rate: SampleRate;
}
export interface VideoStream {
  codec: Codec1;
  duration_sec: DurationSec2;
  fps_den: FpsDen;
  fps_num: FpsNum;
  frames: Frames;
  height: Height;
  index: Index1;
  is_cfr: IsCfr;
  pix_fmt: PixFmt;
  profile: Profile;
  width: Width;
}
