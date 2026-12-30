/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type AllowCloud = boolean;
export type CacheBytes = number;
export type CreatedAt = string | null;
export type Dir = string;
export type DisplayName = string;
export type DurationSec = number | null;
export type Kind = "video" | "audio" | "report" | "insert" | "other";
export type Mtime = number;
export type Name = string;
export type Path = string;
export type Settled = boolean;
export type Size = number;
export type Inputs = InputFileInfo[];
export type LastErrorCode = string | null;
export type LockedBy = {
  [k: string]: unknown;
} | null;
export type MissingAssets = string[];
export type Kind1 = string;
export type Mtime1 = number;
export type Name1 = string;
export type Path1 = string;
export type Size1 = number;
export type Outputs = OutputFileInfo[];
export type ProjectId = string | null;
export type SelectedShortExampleIds = string[] | null;
export type ShortsCount = number;
export type Stage =
  | "awaiting_input"
  | "ready"
  | "ingest"
  | "transcribe"
  | "transcribed"
  | "decide"
  | "awaiting_review"
  | "optimize"
  | "export"
  | "done"
  | "failed"
  | "adoptable";
export type StagePercent = number | null;
export type ThumbnailPath = string | null;
export type TotalBytes = number;

export interface ProjectSummary {
  allow_cloud: AllowCloud;
  cache_bytes: CacheBytes;
  created_at: CreatedAt;
  dir: Dir;
  display_name: DisplayName;
  inputs: Inputs;
  last_error_code: LastErrorCode;
  locked_by: LockedBy;
  missing_assets: MissingAssets;
  outputs: Outputs;
  project_id: ProjectId;
  selected_short_example_ids: SelectedShortExampleIds;
  shorts_count: ShortsCount;
  stage: Stage;
  stage_percent: StagePercent;
  thumbnail_path: ThumbnailPath;
  total_bytes: TotalBytes;
}
export interface InputFileInfo {
  duration_sec: DurationSec;
  kind: Kind;
  mtime: Mtime;
  name: Name;
  path: Path;
  settled: Settled;
  size: Size;
}
export interface OutputFileInfo {
  kind: Kind1;
  mtime: Mtime1;
  name: Name1;
  path: Path1;
  size: Size1;
}
