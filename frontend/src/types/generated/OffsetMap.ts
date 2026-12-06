/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type AudioPatches = {
  [k: string]: unknown;
}[];
export type Den = number;
export type Num = number;
export type Markers = {
  [k: string]: unknown;
}[];
export type MasterFrames = number;
export type RoomtonePath = string | null;
export type SampleRate = number;
export type SchemaVersion = number;
export type Asset = string | null;
export type AssetAudioPath = string | null;
export type AssetPath = string | null;
export type Audio = string | null;
export type AudioLeadFrames = number;
export type CrossfadeMs = number;
export type Frames = number | null;
export type GainDb = number;
export type Keep = string | null;
export type Kind = "source" | "asset";
export type MasterIn = number;
export type SrcIn = number | null;
export type SrcOut = number | null;
export type Video = string | null;
export type Segments = Segment[];
export type Id = string;
export type Kind1 = "video" | "audio";
export type OffsetSamples = number;
export type Path = string;
export type Stream = number;
export type Sources = TimelineSource[];

export interface OffsetMap {
  audio_patches: AudioPatches;
  fps: Rate;
  markers: Markers;
  master_frames: MasterFrames;
  roomtone_path: RoomtonePath;
  sample_rate: SampleRate;
  schema_version: SchemaVersion;
  segments: Segments;
  sources: Sources;
}
export interface Rate {
  den: Den;
  num: Num;
}
export interface Segment {
  asset: Asset;
  asset_audio_path: AssetAudioPath;
  asset_path: AssetPath;
  audio: Audio;
  audio_lead_frames: AudioLeadFrames;
  crossfade_ms: CrossfadeMs;
  frames: Frames;
  gain_db: GainDb;
  keep: Keep;
  kind: Kind;
  master_in: MasterIn;
  src_in: SrcIn;
  src_out: SrcOut;
  video: Video;
}
export interface TimelineSource {
  id: Id;
  kind: Kind1;
  offset_samples: OffsetSamples;
  path: Path;
  stream: Stream;
  sync: Sync;
}
export interface Sync {
  [k: string]: unknown;
}
