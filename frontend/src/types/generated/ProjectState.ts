/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type EngineVersion = string;
export type AsrChunkMin = number | null;
export type AsrDevice = string | null;
export type ComputeType = string | null;
export type CpuThreads = number | null;
export type MeasuredRtf = number | null;
export type MemoryTier = string | null;
export type HeadTailSha256 = string;
export type MtimeNs = number;
export type Size = number;
export type Path = string;
export type Role = "main" | "extra";
export type Audio = SourceFile[];
export type AudioStream = number;
export type Path1 = string;
export type Sha256 = string | null;
export type Video = SourceFile[];
export type At = string;
export type Code = string;
export type Stage = string | null;
export type Mode = "auto" | "rough_cut";
export type ProjectId = string;
export type SchemaVersion = number;
export type AllowCloud = boolean;
export type AsrChunkSec = number | null;
export type AssetsMapPath = string | null;
export type AssetsMapSha256 = string | null;
export type AutoFree = boolean;
export type MaxMin = number | null;
export type MinMin = number | null;
export type Mode1 = "range" | "ai_decides";
export type Model = string | null;
export type Provider = "gemini" | "anthropic";
export type Outputs = string[];
export type PersonaPath = string | null;
export type PersonaSha256 = string | null;
export type PreflightSettleSec = number;
export type EpisodeTitleIdeasCount = number | null;
export type MaxCount = number | null;
export type MaxDurationSec = number | null;
export type MinCount = number | null;
export type MinDurationSec = number | null;
export type ShortTitleIdeasCount = number | null;
export type CacheKey = string | null;
export type FinishedAt = string | null;
export type Items = {
  [k: string]: string;
} | null;
export type Progress = {
  [k: string]: number;
} | null;
export type StartedAt = string | null;
export type Status = "pending" | "running" | "done" | "failed" | "stale" | "approved";
export type Warnings = string[];
export type ScratchDir = string | null;
export type WorkspaceId = string | null;

export interface ProjectState {
  engine_version: EngineVersion;
  hardware: HardwareState;
  inputs: Inputs;
  last_error: LastError | null;
  mode: Mode;
  project_id: ProjectId;
  schema_version: SchemaVersion;
  settings: RunSettings;
  stages: Stages;
  workspace: WorkspaceRef;
}
export interface HardwareState {
  asr_chunk_min: AsrChunkMin;
  asr_device: AsrDevice;
  compute_type: ComputeType;
  cpu_threads: CpuThreads;
  measured_rtf: MeasuredRtf;
  memory_tier: MemoryTier;
}
export interface Inputs {
  audio: Audio;
  audio_stream: AudioStream;
  report: ReportRef | null;
  video: Video;
}
export interface SourceFile {
  fingerprint: FileFingerprint | null;
  path: Path;
  role: Role;
}
export interface FileFingerprint {
  head_tail_sha256: HeadTailSha256;
  mtime_ns: MtimeNs;
  size: Size;
}
export interface ReportRef {
  path: Path1;
  sha256: Sha256;
}
export interface LastError {
  at: At;
  code: Code;
  details: Details;
  stage: Stage;
}
export interface Details {
  [k: string]: unknown;
}
export interface RunSettings {
  allow_cloud: AllowCloud;
  asr_chunk_sec: AsrChunkSec;
  assets_map_path: AssetsMapPath;
  assets_map_sha256: AssetsMapSha256;
  auto_free: AutoFree;
  episode: EpisodeTarget | null;
  llm: LlmRef | null;
  outputs: Outputs;
  persona_path: PersonaPath;
  persona_sha256: PersonaSha256;
  preflight_settle_sec: PreflightSettleSec;
  shorts: ShortsRange | null;
}
/**
 * Per-project final length of the episode, in minutes. None = the persona's `episode` value.
 */
export interface EpisodeTarget {
  max_min: MaxMin;
  min_min: MinMin;
  mode: Mode1;
}
export interface LlmRef {
  model: Model;
  provider: Provider;
}
/**
 * Per-run override of `Persona.shorts`. None = the persona's value: the defaults live in `models/persona.py` and nowhere else.
 */
export interface ShortsRange {
  episode_title_ideas_count: EpisodeTitleIdeasCount;
  max_count: MaxCount;
  max_duration_sec: MaxDurationSec;
  min_count: MinCount;
  min_duration_sec: MinDurationSec;
  short_title_ideas_count: ShortTitleIdeasCount;
}
export interface Stages {
  [k: string]: StageState;
}
export interface StageState {
  artifacts: Artifacts;
  cache_key: CacheKey;
  finished_at: FinishedAt;
  items: Items;
  progress: Progress;
  started_at: StartedAt;
  status: Status;
  warnings: Warnings;
}
export interface Artifacts {
  [k: string]: string;
}
export interface WorkspaceRef {
  scratch_dir: ScratchDir;
  workspace_id: WorkspaceId;
}
