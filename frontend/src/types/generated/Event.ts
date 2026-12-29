/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type Event =
  | Hello
  | Hardware
  | Ack
  | Pong
  | WorkspaceInfo
  | WorkspaceFound
  | WorkspaceNotFound
  | Projects
  | ProjectCreated
  | ProjectMetaEv
  | ProjectScan
  | CacheCleaned
  | ProjectDeleted
  | DiagnosticsExported
  | PreviewCacheCleaned
  | EpisodeMetricsEv
  | ReviewDataEv
  | PreviewReady
  | ModelDownloadEv
  | ModelsEv
  | ModelTestEv
  | InputsSelected
  | Text1
  | PersonaEv
  | PersonaValidation
  | PersonaSaved
  | InputCopyProgress
  | InputCopied
  | MoreShortsProgress
  | MoreShortsReady
  | TitlesReady
  | ShortExamplesEv
  | ShortImportProgress
  | ShortImportDone
  | IntelligenceStatusEv
  | LearningCatalogEv
  | BudgetStatusEv
  | IntelligenceProgress
  | IntelligenceDone
  | IntelligenceFileEv
  | AutoSetupProgress
  | AutoSetupDone
  | AssetsMapEv
  | AssetsMapSaved
  | JobAccepted
  | StageEv
  | Progress
  | LiveThought
  | Log
  | Warning_
  | Artifact
  | JobDone
  | JobCancelled
  | ErrorEv
  | Heartbeat;
export type EngineVersion = string;
export type Id = string | null;
export type Job = string | null;
export type Pid = number;
export type Protocol = number;
export type Re = string | null;
export type Ts = string | null;
export type Type = "hello";
export type V = number;
export type AsrDevice = string;
export type ComputeType = string;
export type Cpu = string | null;
export type EstRtf = number | null;
export type Gpu = string | null;
export type Id1 = string | null;
export type Job1 = string | null;
export type MemoryTier = string;
export type RamFreeGb = number;
export type RamTotalGb = number;
export type Re1 = string | null;
export type Ts1 = string | null;
export type Type1 = "hardware";
export type V1 = number;
export type Warnings = {
  [k: string]: unknown;
}[];
export type Id2 = string | null;
export type Job2 = string | null;
export type Re2 = string | null;
export type Ts2 = string | null;
export type Type2 = "ack";
export type V2 = number;
export type Id3 = string | null;
export type Job3 = string | null;
export type Re3 = string | null;
export type Ts3 = string | null;
export type Type3 = "pong";
export type V3 = number;
export type CloudSync = string | null;
export type CreatedMarker = boolean;
export type Id4 = string | null;
export type Job4 = string | null;
export type MarkerPresent = boolean;
export type Path = string;
export type Re4 = string | null;
export type Ts4 = string | null;
export type Type4 = "workspace_info";
export type V4 = number;
export type WorkspaceId = string | null;
export type Id5 = string | null;
export type Job5 = string | null;
export type Path1 = string;
export type Re5 = string | null;
export type Ts5 = string | null;
export type Type5 = "workspace_found";
export type V5 = number;
export type WorkspaceId1 = string;
export type Id6 = string | null;
export type Job6 = string | null;
export type Re6 = string | null;
export type Ts6 = string | null;
export type Type6 = "workspace_not_found";
export type V6 = number;
export type WorkspaceId2 = string;
export type Id7 = string | null;
export type AllowCloud = boolean;
export type CacheBytes = number;
export type CreatedAt = string | null;
export type Dir = string;
export type DisplayName = string;
export type Kind = "video" | "audio" | "report" | "insert" | "other";
export type Mtime = number;
export type Name = string;
export type Path2 = string;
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
export type Path3 = string;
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
export type Items = ProjectSummary[];
export type Job7 = string | null;
export type Re7 = string | null;
export type Root = string;
export type Ts7 = string | null;
export type Type7 = "projects";
export type V7 = number;
export type Dir1 = string;
export type Id8 = string | null;
export type Job8 = string | null;
export type AllowCloud1 = boolean;
export type CreatedAt1 = string;
export type DisplayName1 = string;
export type ProjectId1 = string;
export type SchemaVersion = number;
export type SelectedShortExampleIds1 = string[] | null;
export type WorkspaceId3 = string | null;
export type ProjectId2 = string;
export type Re8 = string | null;
export type Ts8 = string | null;
export type Type8 = "project_created";
export type V8 = number;
export type Id9 = string | null;
export type Job9 = string | null;
export type Re9 = string | null;
export type Ts9 = string | null;
export type Type9 = "project_meta";
export type V9 = number;
export type Id10 = string | null;
export type Job10 = string | null;
export type Re10 = string | null;
export type Ts10 = string | null;
export type Type10 = "project_scan";
export type V10 = number;
export type FreedBytes = number;
export type Id11 = string | null;
export type Job11 = string | null;
export type Re11 = string | null;
export type Ts11 = string | null;
export type Type11 = "cache_cleaned";
export type V11 = number;
export type FreedBytes1 = number;
export type Id12 = string | null;
export type Job12 = string | null;
export type ProjectDir = string;
export type Re12 = string | null;
export type Ts12 = string | null;
export type Type12 = "project_deleted";
export type V12 = number;
export type Bytes = number;
export type Id13 = string | null;
export type InWorkspace = boolean;
export type Job13 = string | null;
export type Path4 = string;
export type Re13 = string | null;
export type Ts13 = string | null;
export type Type13 = "diagnostics_exported";
export type V13 = number;
export type FreedBytes2 = number;
export type Id14 = string | null;
export type Job14 = string | null;
export type Projects1 = number;
export type Re14 = string | null;
export type Ts14 = string | null;
export type Type14 = "preview_cache_cleaned";
export type V14 = number;
export type Id15 = string | null;
export type Job15 = string | null;
export type Metrics = {
  [k: string]: unknown;
} | null;
export type ProjectDir1 = string;
export type Re15 = string | null;
export type Ts15 = string | null;
export type Type15 = "episode_metrics";
export type V15 = number;
export type AtSec = number;
export type TitleHe = string;
export type Chapters = ReviewChapter[];
export type End = number;
export type Start = number;
export type Text = string;
export type Cues = ReviewCue[];
export type CutReady = boolean;
export type DriftSec = number;
export type DropKeeps = string[];
export type DropShorts = string[];
export type EditSheet = string;
export type EpisodeTitleIdeas = string[];
export type Exported = {
  [k: string]: unknown;
} | null;
export type Gaps = {
  [k: string]: unknown;
}[];
export type Id16 = string | null;
export type IdeasStale = boolean;
export type Job16 = string | null;
export type Current = boolean;
export type Edge = "start" | "end";
export type Score = number;
export type T = number;
export type W = number;
export type Alternatives = ReviewAlt[];
export type BlockReason = string;
export type Category = string;
export type Confidence = "green" | "yellow" | "red";
export type T1 = number;
export type W1 = number;
export type EndOpts = WordOpt[];
export type EndSec = number;
export type Id17 = string;
export type NeedsReview = boolean;
export type ReviewLabel = string;
export type Score1 = number;
export type StartOpts = WordOpt[];
export type StartSec = number;
export type Tags = string[];
export type WEnd = number;
export type WStart = number;
export type Keeps = ReviewKeep[];
export type AtSec1 = number;
export type Category1 = string;
export type Note = string;
export type Markers = ReviewMarker[];
export type OrderIds = string[];
export type ProjectDir2 = string;
export type Re16 = string | null;
export type ReorderedBlocks = {
  [k: string]: unknown;
}[];
export type RestoreGaps = string[];
export type SeamNotes = {
  [k: string]: unknown;
}[];
export type Archetype = string;
export type EndOpts1 = {
  [k: string]: unknown;
}[];
export type EndSec1 = number;
export type Fit = string;
export type HookQuoteHe = string;
export type Id18 = string;
export type PlaySec = number;
export type RationaleLine = string;
export type AngleTag = string;
export type End1 = number;
export type Keeps1 = number[][];
export type Role = "hook" | "setup" | "escalation" | "punchline";
export type SnapIn = string | null;
export type SnapOut = string | null;
export type Start1 = number;
export type WEnd1 = number;
export type WStart1 = number;
export type Segments = ShortSegment[];
export type StartOpts1 = {
  [k: string]: unknown;
}[];
export type StartSec1 = number;
export type ThumbnailPath1 = string | null;
export type TitleHe1 = string;
export type TitleIdeas = string[];
export type Virality = number;
export type WEnd2 = number;
export type WStart2 = number;
export type Shorts = ReviewShort[];
export type SourceDurationSec = number;
export type EndSec2 = number;
export type StartSec2 = number;
export type SponsorBlocks = ReviewSpan[];
export type SuggestedOrder = string[];
export type TeaserOptions = {
  [k: string]: unknown;
}[];
export type CutPriority = number;
export type DropReason = string;
export type Dropped = boolean;
export type End2 = number;
export type GapIds = string[];
export type Id19 = string;
export type IsSponsor = boolean;
export type KeepIds = string[];
export type Start2 = number;
export type Topic = string;
export type ValueScore = number;
export type WEnd3 = number;
export type WStart3 = number;
export type TopicMap = ReviewTopic[];
export type Ts16 = string | null;
export type Type16 = "review_data";
export type UnresolvedLines = number;
export type V16 = number;
export type Warnings1 = string[];
export type YoutubeDescription = string;
export type Id20 = string | null;
export type Job17 = string | null;
export type Path5 = string;
export type ProjectDir3 = string;
export type Re17 = string | null;
export type SrcIn = number;
export type SrcOut = number;
export type Ts17 = string | null;
export type Type17 = "preview_ready";
export type V17 = number;
export type DoneBytes = number;
export type File = string;
export type Finished = boolean;
export type Id21 = string | null;
export type Job18 = string | null;
export type Re18 = string | null;
export type Status = string;
export type TotalBytes1 = number;
export type Ts18 = string | null;
export type Type18 = "model_download";
export type V18 = number;
export type Id22 = string | null;
export type DisplayName2 = string;
export type FreeTier = boolean | null;
export type Generation = number | null;
export type Id23 = string;
export type InputIls = number | null;
export type InputTokenLimit = number | null;
export type InputUsd = number | null;
export type OutputIls = number | null;
export type OutputTokenLimit = number | null;
export type OutputUsd = number | null;
export type Items1 = ModelItem[];
export type Job19 = string | null;
export type Provider = string;
export type Re19 = string | null;
export type Ts19 = string | null;
export type Type19 = "models";
export type V19 = number;
export type ErrorCode = string | null;
export type Id24 = string | null;
export type Job20 = string | null;
export type LatencyMs = number | null;
export type MessageHe = string;
export type ModelId = string;
export type Ok = boolean;
export type Provider1 = string;
export type Re20 = string | null;
export type Ts20 = string | null;
export type Type20 = "model_test";
export type V20 = number;
export type Id25 = string | null;
export type Job21 = string | null;
export type Re21 = string | null;
export type Audio = string[];
export type AudioStream = number;
export type Report = string | null;
export type SchemaVersion1 = number;
export type Video = string[];
export type Ts21 = string | null;
export type Type21 = "inputs_selected";
export type V21 = number;
export type Content = string;
export type Id26 = string | null;
export type Job22 = string | null;
export type Path6 = string;
export type Re22 = string | null;
export type Ts22 = string | null;
export type Type22 = "text";
export type V22 = number;
export type Errors = {
  [k: string]: unknown;
}[];
export type Id27 = string | null;
export type IsDefault = boolean;
export type Job23 = string | null;
export type Parsed = {
  [k: string]: unknown;
} | null;
export type Re23 = string | null;
export type Scope = string;
export type Ts23 = string | null;
export type Type23 = "persona";
export type V23 = number;
export type YamlText = string;
export type Errors1 = {
  [k: string]: unknown;
}[];
export type Id28 = string | null;
export type Job24 = string | null;
export type Ok1 = boolean;
export type Re24 = string | null;
export type Ts24 = string | null;
export type Type24 = "persona_validation";
export type V24 = number;
export type Id29 = string | null;
export type Job25 = string | null;
export type Path7 = string;
export type Re25 = string | null;
export type Sha256 = string;
export type Ts25 = string | null;
export type Type25 = "persona_saved";
export type V25 = number;
export type CopiedBytes = number;
export type Id30 = string | null;
export type Job26 = string | null;
export type Name2 = string;
export type Phase = "copy" | "download";
export type ProjectDir4 = string;
export type Re26 = string | null;
export type TotalBytes2 = number;
export type Ts26 = string | null;
export type Type26 = "input_copy_progress";
export type V26 = number;
export type AlreadyInside = boolean;
export type Id31 = string | null;
export type Job27 = string | null;
export type Path8 = string;
export type ProjectDir5 = string;
export type Re27 = string | null;
export type Ts27 = string | null;
export type Type27 = "input_copied";
export type V27 = number;
export type Id32 = string | null;
export type Job28 = string | null;
export type Percent = number;
export type Re28 = string | null;
export type TextHe = string;
export type Ts28 = string | null;
export type Type28 = "more_shorts_progress";
export type V28 = number;
export type Id33 = string | null;
export type Job29 = string | null;
export type ProjectDir6 = string;
export type Re29 = string | null;
export type Rendered = boolean;
export type Shorts1 = {
  [k: string]: unknown;
}[];
export type Ts29 = string | null;
export type Type29 = "more_shorts_ready";
export type V29 = number;
export type Id34 = string | null;
export type Job30 = string | null;
export type ProjectDir7 = string;
export type Re30 = string | null;
export type Rendered1 = boolean;
export type Shorts2 = {
  [k: string]: unknown;
}[];
export type Ts30 = string | null;
export type Type30 = "titles_ready";
export type V30 = number;
export type Id35 = string | null;
export type Items2 = {
  [k: string]: unknown;
}[];
export type Job31 = string | null;
export type LibraryDir = string;
export type Re31 = string | null;
export type Ts31 = string | null;
export type Type31 = "short_examples";
export type V31 = number;
export type Id36 = string | null;
export type Index = number;
export type Job32 = string | null;
export type Re32 = string | null;
export type TextHe1 = string;
export type Total = number;
export type Ts32 = string | null;
export type Type32 = "short_import_progress";
export type V32 = number;
export type Failed = {
  [k: string]: unknown;
}[];
export type Id37 = string | null;
export type Imported = string[];
export type Job33 = string | null;
export type Re33 = string | null;
export type SuggestedRules = string[];
export type Ts33 = string | null;
export type Type33 = "short_import_done";
export type V33 = number;
export type Busy = boolean;
export type Dir2 = string;
export type Files = {
  [k: string]: unknown;
}[];
export type Id38 = string | null;
export type Job34 = string | null;
export type Re34 = string | null;
export type Sources = {
  [k: string]: unknown;
}[];
export type SyncedAt = string | null;
export type TiktokItems = number;
export type Ts34 = string | null;
export type Type34 = "intelligence_status";
export type V34 = number;
export type YoutubeItems = number;
export type Id39 = string | null;
export type Items3 = {
  [k: string]: unknown;
}[];
export type Job35 = string | null;
export type Rated = number;
export type Re35 = string | null;
export type Tiktok = number;
export type Total1 = number;
export type Ts35 = string | null;
export type Type35 = "learning_catalog";
export type V35 = number;
export type Youtube = number;
export type ActiveKeyLabel = string | null;
export type ActiveKeyTier = ("free" | "paid") | null;
export type ActiveModel = string | null;
export type Calls = number;
export type CapIls = number | null;
export type Id40 = string | null;
export type Job36 = string | null;
export type Re36 = string | null;
export type SpentIls = number;
export type Ts36 = string | null;
export type Type36 = "budget_status";
export type UsdToIls = number;
export type V36 = number;
export type ActiveKeyLabel1 = string | null;
export type ActiveKeyTier1 = ("free" | "paid") | null;
export type ActiveModel1 = string | null;
export type CurrentTitle = string | null;
export type Id41 = string | null;
export type Index1 = number;
export type ItemPercent = number | null;
export type ItemStage = string | null;
export type Job37 = string | null;
export type Model = string | null;
export type Re37 = string | null;
export type TextHe2 = string;
export type Total2 = number;
export type Ts37 = string | null;
export type Type37 = "intelligence_progress";
export type V37 = number;
export type Errors2 = string[];
export type Failed1 = number;
export type HeMessage = string;
export type Id42 = string | null;
export type Job38 = string | null;
export type New = number;
export type Re38 = string | null;
export type Ts38 = string | null;
export type Type38 = "intelligence_done";
export type UpToDate = boolean;
export type V38 = number;
export type Warnings2 = string[];
export type Written = string[];
export type Id43 = string | null;
export type Items4 = {
  [k: string]: unknown;
}[];
export type Job39 = string | null;
export type Mtime2 = number | null;
export type Name3 = string;
export type Re39 = string | null;
export type Text2 = string;
export type Ts39 = string | null;
export type Type39 = "intelligence_file";
export type V39 = number;
export type ActiveKeyLabel2 = string | null;
export type ActiveKeyTier2 = ("free" | "paid") | null;
export type ActiveModel2 = string | null;
export type CurrentTitle1 = string | null;
export type DoneBytes1 = number | null;
export type DoneItems = number | null;
export type Id44 = string | null;
export type ItemPercent1 = number | null;
export type ItemStage1 = string | null;
export type Job40 = string | null;
export type Model1 = string | null;
export type Percent1 = number | null;
export type Re40 = string | null;
export type Step = "cleanup" | "model" | "sync" | "insights";
export type StepIndex = number;
export type DetailHe = string;
export type Id45 = "cleanup" | "model" | "sync" | "insights";
export type LabelHe = string;
export type Status1 = "pending" | "running" | "done" | "skipped" | "error";
export type Steps = AutoSetupStepView[];
export type TextHe3 = string;
export type TotalBytes3 = number | null;
export type TotalItems = number | null;
export type TotalSteps = number;
export type Ts40 = string | null;
export type Type40 = "auto_setup_progress";
export type V40 = number;
export type AiSkippedNoKey = boolean;
export type CleanedParts = number;
export type Errors3 = string[];
export type GuidesWritten = string[];
export type HeMessage1 = string;
export type Id46 = string | null;
export type Job41 = string | null;
export type ModelDownloaded = boolean;
export type Ok2 = boolean;
export type RatedCount = number;
export type Re41 = string | null;
export type ResetFailures = number;
export type Steps1 = AutoSetupStepView[];
export type SyncedFailed = number;
export type SyncedNew = number;
export type SyncedTiktok = number;
export type SyncedYoutube = number;
export type Ts41 = string | null;
export type Type41 = "auto_setup_done";
export type V41 = number;
export type Warnings3 = string[];
export type Errors4 = {
  [k: string]: unknown;
}[];
export type Id47 = string | null;
export type IsDefault1 = boolean;
export type Job42 = string | null;
export type Parsed1 = {
  [k: string]: unknown;
} | null;
export type Re42 = string | null;
export type Scope1 = string;
export type Ts42 = string | null;
export type Type42 = "assets_map";
export type V42 = number;
export type YamlText1 = string;
export type Id48 = string | null;
export type Job43 = string | null;
export type Path9 = string;
export type Re43 = string | null;
export type Sha2561 = string;
export type Ts43 = string | null;
export type Type43 = "assets_map_saved";
export type V43 = number;
export type Id49 = string | null;
export type Job44 = string | null;
export type MemoryTier1 = string;
export type Re44 = string | null;
export type Stages = string[];
export type Ts44 = string | null;
export type Type44 = "job_accepted";
export type V44 = number;
export type Warnings4 = {
  [k: string]: unknown;
}[];
export type Id50 = string | null;
export type Job45 = string | null;
export type Re45 = string | null;
export type Stage1 = string;
export type Status2 = "started" | "done" | "skipped_cached" | "failed";
export type Ts45 = string | null;
export type Type45 = "stage";
export type V45 = number;
export type DetailCode = string | null;
export type EtaSec = number | null;
export type Id51 = string | null;
export type Job46 = string | null;
export type Model2 = string | null;
export type Percent2 = number;
export type Re46 = string | null;
export type RssMb = number | null;
export type Stage2 = string;
export type Ts46 = string | null;
export type Type46 = "progress";
export type V46 = number;
export type Id52 = string | null;
export type Job47 = string | null;
export type Re47 = string | null;
export type Stage3 = string;
export type TextHe4 = string;
export type Ts47 = string | null;
export type Type47 = "live_thought";
export type V47 = number;
export type Code = string;
export type Id53 = string | null;
export type Job48 = string | null;
export type Level = "info" | "warn";
export type Re48 = string | null;
export type Ts48 = string | null;
export type Type48 = "log";
export type V48 = number;
export type Code1 = string;
export type Id54 = string | null;
export type Job49 = string | null;
export type Re49 = string | null;
export type Severity = "low" | "high";
export type Ts49 = string | null;
export type Type49 = "warning";
export type V49 = number;
export type Id55 = string | null;
export type Job50 = string | null;
export type Kind2 = string;
export type Path10 = string;
export type Re50 = string | null;
export type Ts50 = string | null;
export type Type50 = "artifact";
export type V50 = number;
export type DurationSec = number;
export type Id56 = string | null;
export type Job51 = string | null;
export type LlmCostUsd = number | null;
export type Outputs1 = {
  [k: string]: unknown;
}[];
export type Re51 = string | null;
export type Ts51 = string | null;
export type Type51 = "job_done";
export type V51 = number;
export type Id57 = string | null;
export type Job52 = string | null;
export type Re52 = string | null;
export type Stage4 = string | null;
export type Ts52 = string | null;
export type Type52 = "job_cancelled";
export type V52 = number;
export type Code2 = string;
export type ErrorCode1 = string | null;
export type HeMessage2 = string;
export type Id58 = string | null;
export type Job53 = string | null;
export type MessageHe1 = string | null;
export type Re53 = string | null;
export type Retryable = boolean;
export type Stage5 = string | null;
export type TechnicalDetail = string | null;
export type Ts53 = string | null;
export type Type53 = "error";
export type V53 = number;
export type CpuThreads = number | null;
export type Encoder = string | null;
export type AsrDevice1 = "cuda" | "cpu";
export type AsrLabel = string;
export type CpuThreads1 = number;
export type Driver = string;
export type FallbackEncoder = string;
export type GpuDetected = boolean;
export type GpuName = string;
export type HwAccel = boolean;
export type MemoryLabel = string;
export type QsvLookAhead = boolean;
export type QualityTier = "high";
export type Vendor = "nvidia" | "intel" | "amd" | "cpu";
export type VideoEncoder = string;
export type Id59 = string | null;
export type Job54 = string | null;
export type RamFreeGb1 = number | null;
export type Re54 = string | null;
export type RssMb1 = number;
export type Ts54 = string | null;
export type Type54 = "heartbeat";
export type V54 = number;

export interface Hello {
  capabilities: Capabilities;
  engine_version: EngineVersion;
  id: Id;
  job: Job;
  pid: Pid;
  protocol: Protocol;
  re: Re;
  ts: Ts;
  type: Type;
  v: V;
}
export interface Capabilities {
  [k: string]: unknown;
}
export interface Hardware {
  asr_device: AsrDevice;
  compute_type: ComputeType;
  cpu: Cpu;
  est_rtf: EstRtf;
  gpu: Gpu;
  id: Id1;
  job: Job1;
  memory_tier: MemoryTier;
  ram_free_gb: RamFreeGb;
  ram_total_gb: RamTotalGb;
  re: Re1;
  ts: Ts1;
  type: Type1;
  v: V1;
  warnings: Warnings;
}
export interface Ack {
  id: Id2;
  job: Job2;
  re: Re2;
  ts: Ts2;
  type: Type2;
  v: V2;
}
export interface Pong {
  id: Id3;
  job: Job3;
  re: Re3;
  ts: Ts3;
  type: Type3;
  v: V3;
}
export interface WorkspaceInfo {
  cloud_sync: CloudSync;
  created_marker: CreatedMarker;
  id: Id4;
  job: Job4;
  marker_present: MarkerPresent;
  path: Path;
  re: Re4;
  ts: Ts4;
  type: Type4;
  v: V4;
  workspace_id: WorkspaceId;
}
export interface WorkspaceFound {
  id: Id5;
  job: Job5;
  path: Path1;
  re: Re5;
  ts: Ts5;
  type: Type5;
  v: V5;
  workspace_id: WorkspaceId1;
}
export interface WorkspaceNotFound {
  id: Id6;
  job: Job6;
  re: Re6;
  ts: Ts6;
  type: Type6;
  v: V6;
  workspace_id: WorkspaceId2;
}
export interface Projects {
  id: Id7;
  items: Items;
  job: Job7;
  re: Re7;
  root: Root;
  ts: Ts7;
  type: Type7;
  v: V7;
}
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
  kind: Kind;
  mtime: Mtime;
  name: Name;
  path: Path2;
  settled: Settled;
  size: Size;
}
export interface OutputFileInfo {
  kind: Kind1;
  mtime: Mtime1;
  name: Name1;
  path: Path3;
  size: Size1;
}
export interface ProjectCreated {
  dir: Dir1;
  id: Id8;
  job: Job8;
  meta: ProjectMeta;
  project_id: ProjectId2;
  re: Re8;
  ts: Ts8;
  type: Type8;
  v: V8;
}
/**
 * Immutable identity + the one persistent privacy flag. `allow_cloud` lives ONLY here.
 */
export interface ProjectMeta {
  allow_cloud: AllowCloud1;
  created_at: CreatedAt1;
  display_name: DisplayName1;
  project_id: ProjectId1;
  schema_version: SchemaVersion;
  selected_short_example_ids: SelectedShortExampleIds1;
  workspace_id: WorkspaceId3;
}
export interface ProjectMetaEv {
  id: Id9;
  job: Job9;
  meta: ProjectMeta;
  re: Re9;
  ts: Ts9;
  type: Type9;
  v: V9;
}
export interface ProjectScan {
  id: Id10;
  job: Job10;
  re: Re10;
  summary: ProjectSummary;
  ts: Ts10;
  type: Type10;
  v: V10;
}
export interface CacheCleaned {
  freed_bytes: FreedBytes;
  id: Id11;
  job: Job11;
  re: Re11;
  summary: ProjectSummary;
  ts: Ts11;
  type: Type11;
  v: V11;
}
export interface ProjectDeleted {
  freed_bytes: FreedBytes1;
  id: Id12;
  job: Job12;
  project_dir: ProjectDir;
  re: Re12;
  ts: Ts12;
  type: Type12;
  v: V12;
}
export interface DiagnosticsExported {
  bytes: Bytes;
  id: Id13;
  in_workspace: InWorkspace;
  job: Job13;
  path: Path4;
  re: Re13;
  ts: Ts13;
  type: Type13;
  v: V13;
}
export interface PreviewCacheCleaned {
  freed_bytes: FreedBytes2;
  id: Id14;
  job: Job14;
  projects: Projects1;
  re: Re14;
  ts: Ts14;
  type: Type14;
  v: V14;
}
export interface EpisodeMetricsEv {
  id: Id15;
  job: Job15;
  metrics: Metrics;
  project_dir: ProjectDir1;
  re: Re15;
  ts: Ts15;
  type: Type15;
  v: V15;
}
export interface ReviewDataEv {
  chapters: Chapters;
  cues: Cues;
  cut_ready: CutReady;
  drift_sec: DriftSec;
  drop_keeps: DropKeeps;
  drop_shorts: DropShorts;
  edit_sheet: EditSheet;
  episode_title_ideas: EpisodeTitleIdeas;
  exported: Exported;
  gaps: Gaps;
  id: Id16;
  ideas_stale: IdeasStale;
  job: Job16;
  keeps: Keeps;
  markers: Markers;
  order_ids: OrderIds;
  project_dir: ProjectDir2;
  re: Re16;
  reordered_blocks: ReorderedBlocks;
  restore_gaps: RestoreGaps;
  seam_notes: SeamNotes;
  short_edges: ShortEdges;
  shorts: Shorts;
  source_duration_sec: SourceDurationSec;
  sponsor_blocks: SponsorBlocks;
  suggested_order: SuggestedOrder;
  teaser_options: TeaserOptions;
  topic_map: TopicMap;
  ts: Ts16;
  type: Type16;
  unresolved_lines: UnresolvedLines;
  v: V16;
  warnings: Warnings1;
  youtube_description: YoutubeDescription;
}
export interface ReviewChapter {
  at_sec: AtSec;
  title_he: TitleHe;
}
export interface ReviewCue {
  end: End;
  start: Start;
  text: Text;
}
export interface ReviewKeep {
  alternatives: Alternatives;
  block_reason: BlockReason;
  category: Category;
  confidence: Confidence;
  end_opts: EndOpts;
  end_sec: EndSec;
  id: Id17;
  needs_review: NeedsReview;
  review_label: ReviewLabel;
  score: Score1;
  start_opts: StartOpts;
  start_sec: StartSec;
  tags: Tags;
  w_end: WEnd;
  w_start: WStart;
}
export interface ReviewAlt {
  current: Current;
  edge: Edge;
  score: Score;
  t: T;
  w: W;
}
export interface WordOpt {
  t: T1;
  w: W1;
}
export interface ReviewMarker {
  at_sec: AtSec1;
  category: Category1;
  note: Note;
}
export interface ShortEdges {
  [k: string]: unknown;
}
export interface ReviewShort {
  archetype: Archetype;
  end_opts: EndOpts1;
  end_sec: EndSec1;
  fit: Fit;
  hook_quote_he: HookQuoteHe;
  id: Id18;
  play_sec: PlaySec;
  rationale_line: RationaleLine;
  segments: Segments;
  start_opts: StartOpts1;
  start_sec: StartSec1;
  thumbnail_path: ThumbnailPath1;
  title_he: TitleHe1;
  title_ideas: TitleIdeas;
  virality: Virality;
  w_end: WEnd2;
  w_start: WStart2;
}
/**
 * One piece of a multi-cut Short. The list is in PLAYBACK order; the words are what is rendered, the seconds describe them.
 */
export interface ShortSegment {
  angle_tag: AngleTag;
  end: End1;
  keeps: Keeps1;
  role: Role;
  snap_in: SnapIn;
  snap_out: SnapOut;
  start: Start1;
  w_end: WEnd1;
  w_start: WStart1;
}
export interface ReviewSpan {
  end_sec: EndSec2;
  start_sec: StartSec2;
}
export interface ReviewTopic {
  cut_priority: CutPriority;
  drop_reason: DropReason;
  dropped: Dropped;
  end: End2;
  gap_ids: GapIds;
  id: Id19;
  is_sponsor: IsSponsor;
  keep_ids: KeepIds;
  start: Start2;
  topic: Topic;
  value_score: ValueScore;
  w_end: WEnd3;
  w_start: WStart3;
}
export interface PreviewReady {
  id: Id20;
  job: Job17;
  path: Path5;
  project_dir: ProjectDir3;
  re: Re17;
  src_in: SrcIn;
  src_out: SrcOut;
  ts: Ts17;
  type: Type17;
  v: V17;
}
export interface ModelDownloadEv {
  done_bytes: DoneBytes;
  file: File;
  finished: Finished;
  id: Id21;
  job: Job18;
  re: Re18;
  status: Status;
  total_bytes: TotalBytes1;
  ts: Ts18;
  type: Type18;
  v: V18;
}
export interface ModelsEv {
  id: Id22;
  items: Items1;
  job: Job19;
  provider: Provider;
  re: Re19;
  ts: Ts19;
  type: Type19;
  v: V19;
}
export interface ModelItem {
  display_name: DisplayName2;
  free_tier: FreeTier;
  generation: Generation;
  id: Id23;
  input_ils: InputIls;
  input_token_limit: InputTokenLimit;
  input_usd: InputUsd;
  output_ils: OutputIls;
  output_token_limit: OutputTokenLimit;
  output_usd: OutputUsd;
}
export interface ModelTestEv {
  error_code: ErrorCode;
  id: Id24;
  job: Job20;
  latency_ms: LatencyMs;
  message_he: MessageHe;
  model_id: ModelId;
  ok: Ok;
  provider: Provider1;
  re: Re20;
  ts: Ts20;
  type: Type20;
  v: V20;
}
export interface InputsSelected {
  id: Id25;
  job: Job21;
  re: Re21;
  selection: Selection;
  ts: Ts21;
  type: Type21;
  v: V21;
}
/**
 * `.studio/selection.json`: which input/ files the user chose in Setup.
 */
export interface Selection {
  audio: Audio;
  audio_stream: AudioStream;
  report: Report;
  schema_version: SchemaVersion1;
  video: Video;
}
export interface Text1 {
  content: Content;
  id: Id26;
  job: Job22;
  path: Path6;
  re: Re22;
  ts: Ts22;
  type: Type22;
  v: V22;
}
export interface PersonaEv {
  errors: Errors;
  id: Id27;
  is_default: IsDefault;
  job: Job23;
  parsed: Parsed;
  re: Re23;
  scope: Scope;
  ts: Ts23;
  type: Type23;
  v: V23;
  yaml_text: YamlText;
}
export interface PersonaValidation {
  errors: Errors1;
  id: Id28;
  job: Job24;
  ok: Ok1;
  re: Re24;
  ts: Ts24;
  type: Type24;
  v: V24;
}
export interface PersonaSaved {
  id: Id29;
  job: Job25;
  path: Path7;
  re: Re25;
  sha256: Sha256;
  ts: Ts25;
  type: Type25;
  v: V25;
}
export interface InputCopyProgress {
  copied_bytes: CopiedBytes;
  id: Id30;
  job: Job26;
  name: Name2;
  phase: Phase;
  project_dir: ProjectDir4;
  re: Re26;
  total_bytes: TotalBytes2;
  ts: Ts26;
  type: Type26;
  v: V26;
}
export interface InputCopied {
  already_inside: AlreadyInside;
  id: Id31;
  job: Job27;
  path: Path8;
  project_dir: ProjectDir5;
  re: Re27;
  summary: ProjectSummary;
  ts: Ts27;
  type: Type27;
  v: V27;
}
export interface MoreShortsProgress {
  id: Id32;
  job: Job28;
  percent: Percent;
  re: Re28;
  text_he: TextHe;
  ts: Ts28;
  type: Type28;
  v: V28;
}
export interface MoreShortsReady {
  id: Id33;
  job: Job29;
  project_dir: ProjectDir6;
  re: Re29;
  rendered: Rendered;
  shorts: Shorts1;
  summary: ProjectSummary;
  ts: Ts29;
  type: Type29;
  v: V29;
}
export interface TitlesReady {
  id: Id34;
  job: Job30;
  project_dir: ProjectDir7;
  re: Re30;
  rendered: Rendered1;
  shorts: Shorts2;
  summary: ProjectSummary;
  ts: Ts30;
  type: Type30;
  v: V30;
}
/**
 * The whole global library (newest last). `library_dir` lets the player build a /media or asset URL.
 */
export interface ShortExamplesEv {
  id: Id35;
  items: Items2;
  job: Job31;
  library_dir: LibraryDir;
  re: Re31;
  ts: Ts31;
  type: Type31;
  v: V31;
}
export interface ShortImportProgress {
  id: Id36;
  index: Index;
  job: Job32;
  re: Re32;
  text_he: TextHe1;
  total: Total;
  ts: Ts32;
  type: Type32;
  v: V32;
}
export interface ShortImportDone {
  failed: Failed;
  id: Id37;
  imported: Imported;
  job: Job33;
  re: Re33;
  suggested_rules: SuggestedRules;
  ts: Ts33;
  type: Type33;
  v: V33;
}
export interface IntelligenceStatusEv {
  busy: Busy;
  dir: Dir2;
  files: Files;
  id: Id38;
  job: Job34;
  re: Re34;
  sources: Sources;
  synced_at: SyncedAt;
  tiktok_items: TiktokItems;
  ts: Ts34;
  type: Type34;
  v: V34;
  youtube_items: YoutubeItems;
}
export interface LearningCatalogEv {
  id: Id39;
  items: Items3;
  job: Job35;
  rated: Rated;
  re: Re35;
  tiktok: Tiktok;
  total: Total1;
  ts: Ts35;
  type: Type35;
  v: V35;
  youtube: Youtube;
}
export interface BudgetStatusEv {
  active_key_label: ActiveKeyLabel;
  active_key_tier: ActiveKeyTier;
  active_model: ActiveModel;
  calls: Calls;
  cap_ils: CapIls;
  id: Id40;
  job: Job36;
  key_spend: KeySpend;
  re: Re36;
  spent_ils: SpentIls;
  ts: Ts36;
  type: Type36;
  usd_to_ils: UsdToIls;
  v: V36;
}
export interface KeySpend {
  [k: string]: number;
}
export interface IntelligenceProgress {
  active_key_label: ActiveKeyLabel1;
  active_key_tier: ActiveKeyTier1;
  active_model: ActiveModel1;
  current_title: CurrentTitle;
  id: Id41;
  index: Index1;
  item_percent: ItemPercent;
  item_stage: ItemStage;
  job: Job37;
  model: Model;
  re: Re37;
  text_he: TextHe2;
  total: Total2;
  ts: Ts37;
  type: Type37;
  v: V37;
}
export interface IntelligenceDone {
  errors: Errors2;
  failed: Failed1;
  he_message: HeMessage;
  id: Id42;
  job: Job38;
  new: New;
  re: Re38;
  ts: Ts38;
  type: Type38;
  up_to_date: UpToDate;
  v: V38;
  warnings: Warnings2;
  written: Written;
}
export interface IntelligenceFileEv {
  id: Id43;
  items: Items4;
  job: Job39;
  mtime: Mtime2;
  name: Name3;
  re: Re39;
  text: Text2;
  ts: Ts39;
  type: Type39;
  v: V39;
}
export interface AutoSetupProgress {
  active_key_label: ActiveKeyLabel2;
  active_key_tier: ActiveKeyTier2;
  active_model: ActiveModel2;
  current_title: CurrentTitle1;
  done_bytes: DoneBytes1;
  done_items: DoneItems;
  id: Id44;
  item_percent: ItemPercent1;
  item_stage: ItemStage1;
  job: Job40;
  model: Model1;
  percent: Percent1;
  re: Re40;
  step: Step;
  step_index: StepIndex;
  steps: Steps;
  text_he: TextHe3;
  total_bytes: TotalBytes3;
  total_items: TotalItems;
  total_steps: TotalSteps;
  ts: Ts40;
  type: Type40;
  v: V40;
}
export interface AutoSetupStepView {
  detail_he: DetailHe;
  id: Id45;
  label_he: LabelHe;
  status: Status1;
}
export interface AutoSetupDone {
  ai_skipped_no_key: AiSkippedNoKey;
  cleaned_parts: CleanedParts;
  errors: Errors3;
  guides_written: GuidesWritten;
  he_message: HeMessage1;
  id: Id46;
  job: Job41;
  model_downloaded: ModelDownloaded;
  ok: Ok2;
  rated_count: RatedCount;
  re: Re41;
  reset_failures: ResetFailures;
  steps: Steps1;
  synced_failed: SyncedFailed;
  synced_new: SyncedNew;
  synced_tiktok: SyncedTiktok;
  synced_youtube: SyncedYoutube;
  ts: Ts41;
  type: Type41;
  v: V41;
  warnings: Warnings3;
}
export interface AssetsMapEv {
  availability: Availability;
  errors: Errors4;
  id: Id47;
  is_default: IsDefault1;
  job: Job42;
  parsed: Parsed1;
  re: Re42;
  scope: Scope1;
  ts: Ts42;
  type: Type42;
  v: V42;
  yaml_text: YamlText1;
}
export interface Availability {
  [k: string]: boolean;
}
export interface AssetsMapSaved {
  id: Id48;
  job: Job43;
  path: Path9;
  re: Re43;
  sha256: Sha2561;
  ts: Ts43;
  type: Type43;
  v: V43;
}
export interface JobAccepted {
  id: Id49;
  job: Job44;
  memory_tier: MemoryTier1;
  re: Re44;
  stages: Stages;
  ts: Ts44;
  type: Type44;
  v: V44;
  warnings: Warnings4;
}
export interface StageEv {
  id: Id50;
  job: Job45;
  re: Re45;
  stage: Stage1;
  status: Status2;
  ts: Ts45;
  type: Type45;
  v: V45;
}
export interface Progress {
  detail_args: DetailArgs;
  detail_code: DetailCode;
  eta_sec: EtaSec;
  id: Id51;
  job: Job46;
  model: Model2;
  percent: Percent2;
  re: Re46;
  rss_mb: RssMb;
  stage: Stage2;
  ts: Ts46;
  type: Type46;
  v: V46;
}
export interface DetailArgs {
  [k: string]: unknown;
}
/**
 * A throttled, human-readable Hebrew sentence about what the engine is doing right now (grey status line).
 */
export interface LiveThought {
  id: Id52;
  job: Job47;
  re: Re47;
  stage: Stage3;
  text_he: TextHe4;
  ts: Ts47;
  type: Type47;
  v: V47;
}
export interface Log {
  args: Args;
  code: Code;
  id: Id53;
  job: Job48;
  level: Level;
  re: Re48;
  ts: Ts48;
  type: Type48;
  v: V48;
}
export interface Args {
  [k: string]: unknown;
}
export interface Warning_ {
  args: Args1;
  code: Code1;
  id: Id54;
  job: Job49;
  re: Re49;
  severity: Severity;
  ts: Ts49;
  type: Type49;
  v: V49;
}
export interface Args1 {
  [k: string]: unknown;
}
export interface Artifact {
  id: Id55;
  job: Job50;
  kind: Kind2;
  path: Path10;
  re: Re50;
  ts: Ts50;
  type: Type50;
  v: V50;
}
export interface JobDone {
  duration_sec: DurationSec;
  id: Id56;
  job: Job51;
  llm_cost_usd: LlmCostUsd;
  outputs: Outputs1;
  re: Re51;
  ts: Ts51;
  type: Type51;
  v: V51;
}
export interface JobCancelled {
  id: Id57;
  job: Job52;
  re: Re52;
  stage: Stage4;
  ts: Ts52;
  type: Type52;
  v: V52;
}
export interface ErrorEv {
  code: Code2;
  details: Details;
  error_code: ErrorCode1;
  he_message: HeMessage2;
  id: Id58;
  job: Job53;
  message_he: MessageHe1;
  re: Re53;
  retryable: Retryable;
  stage: Stage5;
  technical_detail: TechnicalDetail;
  ts: Ts53;
  type: Type53;
  v: V53;
}
export interface Details {
  [k: string]: unknown;
}
export interface Heartbeat {
  cpu_threads: CpuThreads;
  encoder: Encoder;
  gpu: HardwareProfile | null;
  id: Id59;
  job: Job54;
  ram_free_gb: RamFreeGb1;
  re: Re54;
  rss_mb: RssMb1;
  ts: Ts54;
  type: Type54;
  v: V54;
}
export interface HardwareProfile {
  asr_device: AsrDevice1;
  asr_label: AsrLabel;
  cpu_threads: CpuThreads1;
  driver: Driver;
  fallback_encoder: FallbackEncoder;
  gpu_detected: GpuDetected;
  gpu_name: GpuName;
  hw_accel: HwAccel;
  memory_label: MemoryLabel;
  qsv_look_ahead: QsvLookAhead;
  quality_tier: QualityTier;
  vendor: Vendor;
  video_encoder: VideoEncoder;
}
