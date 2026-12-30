/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type Command =
  | Init
  | SetApiKeys
  | WorkspaceConnect
  | WorkspaceLocate
  | ListProjects
  | CreateProject
  | ImportInputVideo
  | GenerateMoreShorts
  | RenderMoreShorts
  | GenerateTitles
  | UpdateProjectMeta
  | ScanProject
  | CleanProjectCache
  | DeleteProject
  | ExportDiagnostics
  | CleanPreviewCache
  | GetEpisodeMetrics
  | GetReview
  | DownloadModel
  | FullAutoSetup
  | ListModels
  | TestModel
  | SelectInputs
  | PreviewText
  | GetPersona
  | ValidatePersona
  | SavePersona
  | PatchPersona
  | GetIntelligenceStatus
  | SavePlaylistSources
  | GetVideoTranscript
  | SyncPlaylists
  | GetLearningCatalog
  | RateCatalogVideos
  | ResetAiRatings
  | ResetAiInsights
  | SaveCatalogRating
  | OpenIntelligenceFolder
  | GetBudget
  | SetBudget
  | ResetBudgetSpend
  | ReadIntelligenceFile
  | ListShortExamples
  | ImportShortExamples
  | UpdateShortExample
  | DeleteShortExample
  | GetAssetsMap
  | SaveAssetsMap
  | StartJob
  | SubmitReview
  | Cancel
  | PreviewRequest
  | Ping
  | Shutdown;
export type AnthropicApiKey = string | null;
export type Logs = string | null;
export type Root = string | null;
export type GeminiApiKey = string | null;
export type GeminiFreeApiKey = string | null;
export type CapIls = number | null;
export type Id = string;
export type Key = string;
export type Label = string;
export type Tier = "free" | "paid";
export type GeminiKeys = GeminiKeyEntry[];
export type GeminiPaidApiKey = string | null;
export type Id1 = string | null;
export type Job = string | null;
export type Locale = string;
export type LogLevel = string;
export type Ts = string | null;
export type Type = "init";
export type V = number;
export type AnthropicApiKey1 = string | null;
export type GeminiApiKey1 = string | null;
export type GeminiFreeApiKey1 = string | null;
export type GeminiKeys1 = GeminiKeyEntry[];
export type GeminiPaidApiKey1 = string | null;
export type Id2 = string | null;
export type Job1 = string | null;
export type Ts1 = string | null;
export type Type1 = "set_api_keys";
export type V1 = number;
export type CreateMarker = boolean;
export type ExpectedWorkspaceId = string | null;
export type Id3 = string | null;
export type Job2 = string | null;
export type Path = string;
export type Ts2 = string | null;
export type Type2 = "workspace_connect";
export type V2 = number;
export type Id4 = string | null;
export type Job3 = string | null;
export type SearchRoots = string[] | null;
export type Ts3 = string | null;
export type Type3 = "workspace_locate";
export type V3 = number;
export type WorkspaceId = string;
export type Id5 = string | null;
export type Job4 = string | null;
export type Root1 = string | null;
export type Ts4 = string | null;
export type Type4 = "list_projects";
export type V4 = number;
export type DisplayName = string;
export type Id6 = string | null;
export type Job5 = string | null;
export type Root2 = string | null;
export type Ts5 = string | null;
export type Type5 = "create_project";
export type V5 = number;
export type Id7 = string | null;
export type Job6 = string | null;
export type ProjectDir = string;
export type Source = string;
export type Ts6 = string | null;
export type Type6 = "import_input_video";
export type V6 = number;
export type Count = number | null;
export type Guidance = string | null;
export type Id8 = string | null;
export type Job7 = string | null;
export type MaxSec = number | null;
export type MinSec = number | null;
export type ProjectDir1 = string;
export type Render = boolean;
export type SelectedShortExampleIds = string[] | null;
export type Ts7 = string | null;
export type Type7 = "generate_more_shorts";
export type V7 = number;
export type Id9 = string | null;
export type Ids = string[] | null;
export type Job8 = string | null;
export type ProjectDir2 = string;
export type Ts8 = string | null;
export type Type8 = "render_more_shorts";
export type V8 = number;
export type Id10 = string | null;
export type Job9 = string | null;
export type ProjectDir3 = string;
export type Ts9 = string | null;
export type Type9 = "generate_titles";
export type V9 = number;
export type AllowCloud = boolean | null;
export type DisplayName1 = string | null;
export type Id11 = string | null;
export type Job10 = string | null;
export type ProjectDir4 = string;
export type SelectedShortExampleIds1 = string[] | null;
export type Ts10 = string | null;
export type Type10 = "update_project_meta";
export type V10 = number;
export type Id12 = string | null;
export type Job11 = string | null;
export type ProjectDir5 = string;
export type Ts11 = string | null;
export type Type11 = "scan_project";
export type V11 = number;
export type Id13 = string | null;
export type Job12 = string | null;
export type ProjectDir6 = string;
export type Ts12 = string | null;
export type Type12 = "clean_project_cache";
export type V12 = number;
export type Id14 = string | null;
export type Job13 = string | null;
export type ProjectDir7 = string;
export type Ts13 = string | null;
export type Type13 = "delete_project";
export type V13 = number;
export type Id15 = string | null;
export type Job14 = string | null;
export type Ts14 = string | null;
export type Type14 = "export_diagnostics";
export type V14 = number;
export type Id16 = string | null;
export type Job15 = string | null;
export type ProjectDir8 = string | null;
export type Ts15 = string | null;
export type Type15 = "clean_preview_cache";
export type V15 = number;
export type Id17 = string | null;
export type Job16 = string | null;
export type ProjectDir9 = string;
export type Ts16 = string | null;
export type Type16 = "get_episode_metrics";
export type V16 = number;
export type Id18 = string | null;
export type Job17 = string | null;
export type ProjectDir10 = string;
export type Ts17 = string | null;
export type Type17 = "get_review";
export type V17 = number;
export type Id19 = string | null;
export type Job18 = string | null;
export type Ts18 = string | null;
export type Type18 = "download_model";
export type V18 = number;
export type AutoFree = boolean;
export type Id20 = string | null;
export type Job19 = string | null;
export type Ts19 = string | null;
export type Type19 = "full_auto_setup";
export type V19 = number;
export type ApiKey = string | null;
export type ForceRefresh = boolean;
export type Id21 = string | null;
export type Job20 = string | null;
export type ProjectDir11 = string | null;
export type Provider = "gemini" | "anthropic";
export type Ts20 = string | null;
export type Type20 = "list_models";
export type V20 = number;
export type ApiKey1 = string | null;
export type Id22 = string | null;
export type Job21 = string | null;
export type ModelId = string;
export type ProjectDir12 = string | null;
export type Provider1 = "gemini" | "anthropic";
export type Ts21 = string | null;
export type Type21 = "test_model";
export type V21 = number;
export type Audio = string[];
export type AudioStream = number;
export type Id23 = string | null;
export type Job22 = string | null;
export type ProjectDir13 = string;
export type Report = string | null;
export type Ts22 = string | null;
export type Type22 = "select_inputs";
export type V22 = number;
export type Video = string[];
export type Id24 = string | null;
export type Job23 = string | null;
export type Path1 = string;
export type Ts23 = string | null;
export type Type23 = "preview_text";
export type V23 = number;
export type Id25 = string | null;
export type Job24 = string | null;
export type Scope = string;
export type Ts24 = string | null;
export type Type24 = "get_persona";
export type V24 = number;
export type Id26 = string | null;
export type Job25 = string | null;
export type Ts25 = string | null;
export type Type25 = "validate_persona";
export type V25 = number;
export type YamlText = string;
export type Id27 = string | null;
export type Job26 = string | null;
export type Scope1 = string;
export type Ts26 = string | null;
export type Type26 = "save_persona";
export type V26 = number;
export type YamlText1 = string;
export type Id28 = string | null;
export type Job27 = string | null;
export type Scope2 = string;
export type Ts27 = string | null;
export type Type27 = "patch_persona";
export type V27 = number;
export type Id29 = string | null;
export type Job28 = string | null;
export type Ts28 = string | null;
export type Type28 = "get_intelligence_status";
export type V28 = number;
export type Id30 = string | null;
export type Job29 = string | null;
export type SubtitleLang = ("he" | "en") | null;
export type Ts29 = string | null;
export type Type29 = "save_playlist_sources";
export type Urls = string[] | null;
export type V29 = number;
export type Id31 = string | null;
export type Job30 = string | null;
export type Platform = "youtube" | "tiktok" | "instagram";
export type Ts30 = string | null;
export type Type30 = "get_video_transcript";
export type V30 = number;
export type VideoId = string;
export type AutoFree1 = boolean;
export type ForceRefreshMetadata = boolean;
export type Id32 = string | null;
export type InsightsOnly = boolean;
export type Job31 = string | null;
export type Ts31 = string | null;
export type Type31 = "sync_playlists";
export type V31 = number;
export type Id33 = string | null;
export type Job32 = string | null;
export type Ts32 = string | null;
export type Type32 = "get_learning_catalog";
export type V32 = number;
export type AutoFree2 = boolean;
export type Id34 = string | null;
export type Job33 = string | null;
export type Ts33 = string | null;
export type Type33 = "rate_catalog_videos";
export type V33 = number;
export type Id35 = string | null;
export type IncludeEditorOverrides = boolean;
export type Job34 = string | null;
export type Ts34 = string | null;
export type Type34 = "reset_ai_ratings";
export type V34 = number;
export type Id36 = string | null;
export type Job35 = string | null;
export type Ts35 = string | null;
export type Type35 = "reset_ai_insights";
export type V35 = number;
export type EditorNote = string | null;
export type EditorRating = number | null;
export type Id37 = string | null;
export type Job36 = string | null;
export type Platform1 = "youtube" | "tiktok" | "instagram";
export type Ts36 = string | null;
export type Type36 = "save_catalog_rating";
export type V36 = number;
export type VideoId1 = string;
export type Id38 = string | null;
export type Job37 = string | null;
export type Ts37 = string | null;
export type Type37 = "open_intelligence_folder";
export type V37 = number;
export type Id39 = string | null;
export type Job38 = string | null;
export type Ts38 = string | null;
export type Type38 = "get_budget";
export type V38 = number;
export type CapIls1 = number | null;
export type Id40 = string | null;
export type Job39 = string | null;
export type Reset = boolean;
export type Ts39 = string | null;
export type Type39 = "set_budget";
export type UsdToIls = number | null;
export type V39 = number;
export type Id41 = string | null;
export type Job40 = string | null;
export type Key1 = string | null;
export type Ts40 = string | null;
export type Type40 = "reset_budget_spend";
export type V40 = number;
export type Id42 = string | null;
export type Job41 = string | null;
export type Name = string;
export type Ts41 = string | null;
export type Type41 = "read_intelligence_file";
export type V41 = number;
export type Id43 = string | null;
export type Job42 = string | null;
export type Ts42 = string | null;
export type Type42 = "list_short_examples";
export type V42 = number;
export type AnalyzeWithAi = boolean;
export type Id44 = string | null;
export type DisplayName2 = string | null;
export type IsGood = boolean | null;
export type Note = string | null;
export type Rating = number;
export type Reason = string | null;
export type Source1 = string;
export type Items = ShortSource[];
export type Job43 = string | null;
export type Ts43 = string | null;
export type Type43 = "import_short_examples";
export type V43 = number;
export type Id45 = string | null;
export type Job44 = string | null;
export type ShortId = string;
export type Ts44 = string | null;
export type Type44 = "update_short_example";
export type V44 = number;
export type Id46 = string | null;
export type Job45 = string | null;
export type ShortId1 = string;
export type Ts45 = string | null;
export type Type45 = "delete_short_example";
export type V45 = number;
export type Id47 = string | null;
export type Job46 = string | null;
export type Scope3 = string;
export type Ts46 = string | null;
export type Type46 = "get_assets_map";
export type V46 = number;
export type Id48 = string | null;
export type Job47 = string | null;
export type Scope4 = string;
export type Ts47 = string | null;
export type Type47 = "save_assets_map";
export type V47 = number;
export type YamlText2 = string;
export type AcceptOutdatedCut = boolean;
export type Force = boolean;
export type FreshAi = boolean;
export type FromStage = ("ingest" | "transcribe" | "decide" | "review" | "optimize" | "export") | null;
export type Id49 = string | null;
export type Job48 = string | null;
export type Mode = "auto" | "rough_cut";
export type ProjectDir14 = string;
export type AllowCloud1 = boolean;
export type AsrChunkSec = number | null;
export type AssetsMapPath = string | null;
export type AssetsMapSha256 = string | null;
export type AutoFree3 = boolean;
export type MaxMin = number | null;
export type MinMin = number | null;
export type Mode1 = "range" | "ai_decides";
export type Model = string | null;
export type Provider2 = "gemini" | "anthropic";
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
export type Ts48 = string | null;
export type Type48 = "start_job";
export type UntilStage = ("ingest" | "transcribe" | "decide" | "review" | "optimize" | "export") | null;
export type V48 = number;
export type Id50 = string | null;
export type Job49 = string | null;
export type Ts49 = string | null;
export type Type49 = "submit_review";
export type V49 = number;
export type Id51 = string | null;
export type Job50 = string | null;
export type Ts50 = string | null;
export type Type50 = "cancel";
export type V50 = number;
export type Id52 = string | null;
export type Job51 = string | null;
export type ProjectDir15 = string;
export type SrcIn = number;
export type SrcOut = number;
export type Ts51 = string | null;
export type Type51 = "preview_request";
export type V51 = number;
export type Id53 = string | null;
export type Job52 = string | null;
export type Ts52 = string | null;
export type Type52 = "ping";
export type V52 = number;
export type Id54 = string | null;
export type Job53 = string | null;
export type Ts53 = string | null;
export type Type53 = "shutdown";
export type V53 = number;

export interface Init {
  anthropic_api_key?: AnthropicApiKey;
  app_dirs?: AppDirsPayload | null;
  gemini_api_key?: GeminiApiKey;
  gemini_free_api_key?: GeminiFreeApiKey;
  gemini_keys?: GeminiKeys;
  gemini_paid_api_key?: GeminiPaidApiKey;
  id?: Id1;
  job?: Job;
  locale?: Locale;
  log_level?: LogLevel;
  ts?: Ts;
  type: Type;
  v?: V;
}
export interface AppDirsPayload {
  logs?: Logs;
  root?: Root;
}
export interface GeminiKeyEntry {
  cap_ils?: CapIls;
  id: Id;
  key: Key;
  label?: Label;
  tier: Tier;
}
export interface SetApiKeys {
  anthropic_api_key?: AnthropicApiKey1;
  gemini_api_key?: GeminiApiKey1;
  gemini_free_api_key?: GeminiFreeApiKey1;
  gemini_keys?: GeminiKeys1;
  gemini_paid_api_key?: GeminiPaidApiKey1;
  id?: Id2;
  job?: Job1;
  ts?: Ts1;
  type: Type1;
  v?: V1;
}
export interface WorkspaceConnect {
  create_marker?: CreateMarker;
  expected_workspace_id?: ExpectedWorkspaceId;
  id?: Id3;
  job?: Job2;
  path: Path;
  ts?: Ts2;
  type: Type2;
  v?: V2;
}
export interface WorkspaceLocate {
  id?: Id4;
  job?: Job3;
  search_roots?: SearchRoots;
  ts?: Ts3;
  type: Type3;
  v?: V3;
  workspace_id: WorkspaceId;
}
export interface ListProjects {
  id?: Id5;
  job?: Job4;
  root?: Root1;
  ts?: Ts4;
  type: Type4;
  v?: V4;
}
export interface CreateProject {
  display_name: DisplayName;
  id?: Id6;
  job?: Job5;
  root?: Root2;
  ts?: Ts5;
  type: Type5;
  v?: V5;
}
/**
 * Pick a raw video from anywhere on the PC: it is copied into <project>/input/ (progress events), then selected.
 */
export interface ImportInputVideo {
  id?: Id7;
  job?: Job6;
  project_dir: ProjectDir;
  source: Source;
  ts?: Ts6;
  type: Type6;
  v?: V6;
}
/**
 * Extra Shorts for a finished episode: reuses the cached transcript + decisions (no ingest / ASR / master render).
 */
export interface GenerateMoreShorts {
  count?: Count;
  guidance?: Guidance;
  id?: Id8;
  job?: Job7;
  max_sec?: MaxSec;
  min_sec?: MinSec;
  project_dir: ProjectDir1;
  render?: Render;
  selected_short_example_ids?: SelectedShortExampleIds;
  ts?: Ts7;
  type: Type7;
  v?: V7;
}
/**
 * Render the pending extra Shorts (`ids` = only those; the other pending ones are discarded).
 */
export interface RenderMoreShorts {
  id?: Id9;
  ids?: Ids;
  job?: Job8;
  project_dir: ProjectDir2;
  ts?: Ts8;
  type: Type8;
  v?: V8;
}
/**
 * Title ideas for a finished auto cut (episode + each Short), without re-running the cut; the Review screen refreshes on `titles_ready`.
 */
export interface GenerateTitles {
  id?: Id10;
  job?: Job9;
  project_dir: ProjectDir3;
  ts?: Ts9;
  type: Type9;
  v?: V9;
}
export interface UpdateProjectMeta {
  allow_cloud?: AllowCloud;
  display_name?: DisplayName1;
  id?: Id11;
  job?: Job10;
  project_dir: ProjectDir4;
  selected_short_example_ids?: SelectedShortExampleIds1;
  ts?: Ts10;
  type: Type10;
  v?: V10;
}
export interface ScanProject {
  id?: Id12;
  job?: Job11;
  project_dir: ProjectDir5;
  ts?: Ts11;
  type: Type11;
  v?: V11;
}
export interface CleanProjectCache {
  id?: Id13;
  job?: Job12;
  project_dir: ProjectDir6;
  ts?: Ts12;
  type: Type12;
  v?: V12;
}
/**
 * Permanently delete one project folder (input, .studio, output) from the workspace. Refused (`E_BUSY`) while a run uses that project.
 */
export interface DeleteProject {
  id?: Id14;
  job?: Job13;
  project_dir: ProjectDir7;
  ts?: Ts13;
  type: Type13;
  v?: V13;
}
/**
 * Settings -> Diagnostics: a copy of the recent engine log with every API key redacted.
 */
export interface ExportDiagnostics {
  id?: Id15;
  job?: Job14;
  ts?: Ts14;
  type: Type14;
  v?: V14;
}
/**
 * Delete `.studio/cache/preview` of one project, or of every project of the connected workspaces when `project_dir` is null.
 */
export interface CleanPreviewCache {
  id?: Id16;
  job?: Job15;
  project_dir?: ProjectDir8;
  ts?: Ts15;
  type: Type15;
  v?: V15;
}
export interface GetEpisodeMetrics {
  id?: Id17;
  job?: Job16;
  project_dir: ProjectDir9;
  ts?: Ts16;
  type: Type16;
  v?: V16;
}
export interface GetReview {
  id?: Id18;
  job?: Job17;
  project_dir: ProjectDir10;
  ts?: Ts17;
  type: Type17;
  v?: V17;
}
/**
 * Fetch the bundled-manifest ASR model into the app models dir (resumable; `cancel` stops it).
 */
export interface DownloadModel {
  id?: Id19;
  job?: Job18;
  ts?: Ts18;
  type: Type18;
  v?: V18;
}
/**
 * Settings one-click pipeline: cleanup stale state -> ensure ASR model -> sync playlists -> AI insights.
 */
export interface FullAutoSetup {
  auto_free?: AutoFree;
  id?: Id20;
  job?: Job19;
  ts?: Ts19;
  type: Type19;
  v?: V19;
}
export interface ListModels {
  api_key?: ApiKey;
  force_refresh?: ForceRefresh;
  id?: Id21;
  job?: Job20;
  project_dir?: ProjectDir11;
  provider: Provider;
  ts?: Ts20;
  type: Type20;
  v?: V20;
}
export interface TestModel {
  api_key?: ApiKey1;
  id?: Id22;
  job?: Job21;
  model_id: ModelId;
  project_dir?: ProjectDir12;
  provider: Provider1;
  ts?: Ts21;
  type: Type21;
  v?: V21;
}
export interface SelectInputs {
  audio?: Audio;
  audio_stream?: AudioStream;
  id?: Id23;
  job?: Job22;
  project_dir: ProjectDir13;
  report?: Report;
  ts?: Ts22;
  type: Type22;
  v?: V22;
  video?: Video;
}
export interface PreviewText {
  id?: Id24;
  job?: Job23;
  path: Path1;
  ts?: Ts23;
  type: Type23;
  v?: V23;
}
export interface GetPersona {
  id?: Id25;
  job?: Job24;
  scope?: Scope;
  ts?: Ts24;
  type: Type24;
  v?: V24;
}
export interface ValidatePersona {
  id?: Id26;
  job?: Job25;
  ts?: Ts25;
  type: Type25;
  v?: V25;
  yaml_text: YamlText;
}
export interface SavePersona {
  id?: Id27;
  job?: Job26;
  scope?: Scope1;
  ts?: Ts26;
  type: Type26;
  v?: V26;
  yaml_text: YamlText1;
}
/**
 * The 'customise the editor' form: only the editable persona fields (EDITABLE_PERSONA_FIELDS); the engine contract is not reachable from here.
 */
export interface PatchPersona {
  fields: Fields;
  id?: Id28;
  job?: Job27;
  scope?: Scope2;
  ts?: Ts27;
  type: Type27;
  v?: V27;
}
export interface Fields {
  [k: string]: unknown;
}
export interface GetIntelligenceStatus {
  id?: Id29;
  job?: Job28;
  ts?: Ts28;
  type: Type28;
  v?: V28;
}
export interface SavePlaylistSources {
  id?: Id30;
  job?: Job29;
  subtitle_lang?: SubtitleLang;
  ts?: Ts29;
  type: Type29;
  urls?: Urls;
  v?: V29;
}
export interface GetVideoTranscript {
  id?: Id31;
  job?: Job30;
  platform: Platform;
  ts?: Ts30;
  type: Type30;
  v?: V30;
  video_id: VideoId;
}
export interface SyncPlaylists {
  auto_free?: AutoFree1;
  force_refresh_metadata?: ForceRefreshMetadata;
  id?: Id32;
  insights_only?: InsightsOnly;
  job?: Job31;
  ts?: Ts31;
  type: Type31;
  v?: V31;
}
export interface GetLearningCatalog {
  id?: Id33;
  job?: Job32;
  ts?: Ts32;
  type: Type32;
  v?: V32;
}
export interface RateCatalogVideos {
  auto_free?: AutoFree2;
  id?: Id34;
  job?: Job33;
  ts?: Ts33;
  type: Type33;
  v?: V33;
}
export interface ResetAiRatings {
  id?: Id35;
  include_editor_overrides?: IncludeEditorOverrides;
  job?: Job34;
  ts?: Ts34;
  type: Type34;
  v?: V34;
}
export interface ResetAiInsights {
  id?: Id36;
  job?: Job35;
  ts?: Ts35;
  type: Type35;
  v?: V35;
}
export interface SaveCatalogRating {
  editor_note?: EditorNote;
  editor_rating?: EditorRating;
  id?: Id37;
  job?: Job36;
  platform: Platform1;
  ts?: Ts36;
  type: Type36;
  v?: V36;
  video_id: VideoId1;
}
export interface OpenIntelligenceFolder {
  id?: Id38;
  job?: Job37;
  ts?: Ts37;
  type: Type37;
  v?: V37;
}
export interface GetBudget {
  id?: Id39;
  job?: Job38;
  ts?: Ts38;
  type: Type38;
  v?: V38;
}
export interface SetBudget {
  cap_ils?: CapIls1;
  id?: Id40;
  job?: Job39;
  reset?: Reset;
  ts?: Ts39;
  type: Type39;
  usd_to_ils?: UsdToIls;
  v?: V39;
}
export interface ResetBudgetSpend {
  id?: Id41;
  job?: Job40;
  key?: Key1;
  ts?: Ts40;
  type: Type40;
  v?: V40;
}
export interface ReadIntelligenceFile {
  id?: Id42;
  job?: Job41;
  name: Name;
  ts?: Ts41;
  type: Type41;
  v?: V41;
}
export interface ListShortExamples {
  id?: Id43;
  job?: Job42;
  ts?: Ts42;
  type: Type42;
  v?: V42;
}
export interface ImportShortExamples {
  analyze_with_ai?: AnalyzeWithAi;
  id?: Id44;
  items: Items;
  job?: Job43;
  ts?: Ts43;
  type: Type43;
  v?: V43;
}
export interface ShortSource {
  display_name?: DisplayName2;
  is_good?: IsGood;
  note?: Note;
  rating?: Rating;
  reason?: Reason;
  source: Source1;
}
export interface UpdateShortExample {
  fields: Fields1;
  id?: Id45;
  job?: Job44;
  short_id: ShortId;
  ts?: Ts44;
  type: Type44;
  v?: V44;
}
export interface Fields1 {
  [k: string]: unknown;
}
export interface DeleteShortExample {
  id?: Id46;
  job?: Job45;
  short_id: ShortId1;
  ts?: Ts45;
  type: Type45;
  v?: V45;
}
export interface GetAssetsMap {
  id?: Id47;
  job?: Job46;
  scope?: Scope3;
  ts?: Ts46;
  type: Type46;
  v?: V46;
}
export interface SaveAssetsMap {
  id?: Id48;
  job?: Job47;
  scope?: Scope4;
  ts?: Ts47;
  type: Type47;
  v?: V47;
  yaml_text: YamlText2;
}
export interface StartJob {
  accept_outdated_cut?: AcceptOutdatedCut;
  force?: Force;
  fresh_ai?: FreshAi;
  from_stage?: FromStage;
  id?: Id49;
  job?: Job48;
  mode?: Mode;
  project_dir: ProjectDir14;
  settings?: RunSettings | null;
  ts?: Ts48;
  type: Type48;
  until_stage?: UntilStage;
  v?: V48;
}
export interface RunSettings {
  allow_cloud?: AllowCloud1;
  asr_chunk_sec?: AsrChunkSec;
  assets_map_path?: AssetsMapPath;
  assets_map_sha256?: AssetsMapSha256;
  auto_free?: AutoFree3;
  episode?: EpisodeTarget | null;
  llm?: LlmRef | null;
  outputs?: Outputs;
  persona_path?: PersonaPath;
  persona_sha256?: PersonaSha256;
  preflight_settle_sec?: PreflightSettleSec;
  shorts?: ShortsRange | null;
}
/**
 * Per-project final length of the episode, in minutes. None = the persona's `episode` value.
 */
export interface EpisodeTarget {
  max_min?: MaxMin;
  min_min?: MinMin;
  mode?: Mode1;
}
export interface LlmRef {
  model?: Model;
  provider: Provider2;
}
/**
 * Per-run override of `Persona.shorts`. None = the persona's value: the defaults live in `models/persona.py` and nowhere else.
 */
export interface ShortsRange {
  episode_title_ideas_count?: EpisodeTitleIdeasCount;
  max_count?: MaxCount;
  max_duration_sec?: MaxDurationSec;
  min_count?: MinCount;
  min_duration_sec?: MinDurationSec;
  short_title_ideas_count?: ShortTitleIdeasCount;
}
export interface SubmitReview {
  id?: Id50;
  job?: Job49;
  review?: Review;
  ts?: Ts49;
  type: Type49;
  v?: V49;
}
export interface Review {
  [k: string]: unknown;
}
export interface Cancel {
  id?: Id51;
  job?: Job50;
  ts?: Ts50;
  type: Type50;
  v?: V50;
}
export interface PreviewRequest {
  id?: Id52;
  job?: Job51;
  project_dir: ProjectDir15;
  src_in: SrcIn;
  src_out: SrcOut;
  ts?: Ts51;
  type: Type51;
  v?: V51;
}
export interface Ping {
  id?: Id53;
  job?: Job52;
  ts?: Ts52;
  type: Type52;
  v?: V52;
}
export interface Shutdown {
  id?: Id54;
  job?: Job53;
  ts?: Ts53;
  type: Type53;
  v?: V53;
}
