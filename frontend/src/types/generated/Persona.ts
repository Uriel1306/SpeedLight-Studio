/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type BeamSize = number;
export type Hotwords = string[];
export type Audience = string | null;
export type MaxTitleChars = number;
export type MinCount = number;
export type MinGapSec = number;
export type CrossfadeMs = number;
export type FillerPolicy = "keep" | "trim_isolated" | "trim_all";
export type FillerWords = string[];
export type JcutFrames = number;
export type MaxSilenceMs = number;
export type AfterMs = number;
export type BeforeMs = number;
export type RemoveRetakes = boolean;
export type RemoveTangents = boolean;
export type TargetPauseMs = number;
export type SameAngleThreshold = number;
export type ScdetThreshold = number;
export type SnapWindowSec = number;
export type Conventions = string[];
export type HookStyle = string;
export type HumorTolerance = "low" | "medium" | "high";
export type Pacing = string;
export type TangentStrictness = "strict" | "balanced" | "loose";
export type EditorPrompt = string;
export type MaxMinutes = number;
export type MinMinutes = number;
export type Mode = "range" | "ai_decides";
export type TargetMinutes = number;
export type DurationSec = number | null;
export type Excerpt = string;
export type Hook = string;
export type IsGood = boolean | null;
export type Kind = ("positive" | "negative") | null;
export type LibraryId = string | null;
export type Rating = number | null;
export type Title = string;
export type TranscriptExcerpt = string;
export type WhyItFailed = string;
export type WhyItWorked = string;
export type WhyNot = string;
export type FewShot = FewShot1[];
export type Effort = "low" | "medium" | "high";
export type Model = string;
export type Model1 = string;
export type Thinking = "off" | "low" | "medium" | "high";
export type Provider = "gemini" | "anthropic";
export type WindowMinutes = number;
export type Pacing1 = "fast" | "balanced" | "relaxed";
export type RedLines = string[];
export type SchemaVersion = number;
export type AllowFromDropped = boolean;
export type ApplyCleanup = boolean;
export type Aspect = "16:9";
export type H = number;
export type W = number;
export type X = number;
export type Y = number;
export type EpisodeTitleIdeasCount = number;
export type ExportNlePerShort = boolean;
export type FillPolicy = "strict" | "fill_flagged";
export type HookRules = string[];
export type MaxCount = number;
export type MaxDurationSec = number;
export type MinCount1 = number;
export type MinDurationSec = number;
export type OverlapDedupThreshold = number;
export type QualityFloor = number;
export type ShortTitleIdeasCount = number;
export type Channel = "left" | "right" | "mono" | "auto";
export type Id = string;
export type Label = string | null;
export type Name = string;
export type Hosts = Host[];
export type Language = string;
export type Name1 = string;
export type UnknownSpeakerLabel = string;
export type SponsorBlockGapSec = number;
export type Name2 = string;
export type Policy = "protect" | "protect_allow_internal_cleanup";
export type Terms = string[];
export type Sponsors = Sponsor[];
export type Bom = boolean;
export type MaxCharsPerLine = number;
export type MaxCps = number;
export type MaxCueMs = number;
export type MaxLines = number;
export type MinCueMs = number;
export type MinGapFrames = number;
export type RtlMode = "rlm" | "rle" | "rli" | "none";

export interface Persona {
  asr?: Asr;
  audience?: Audience;
  chapters?: Chapters;
  cleanup?: Cleanup;
  continuity?: Continuity;
  editor_profile?: EditorProfile;
  editor_prompt?: EditorPrompt;
  episode?: Episode;
  few_shot?: FewShot;
  llm?: LlmSettings;
  pacing?: Pacing1;
  red_lines?: RedLines;
  schema_version?: SchemaVersion;
  shorts?: Shorts;
  show: Show;
  sponsor_block_gap_sec?: SponsorBlockGapSec;
  sponsors?: Sponsors;
  subtitles?: Subtitles;
  transcript_txt?: TranscriptTxt;
}
export interface Asr {
  beam_size?: BeamSize;
  hotwords?: Hotwords;
}
export interface Chapters {
  max_title_chars?: MaxTitleChars;
  min_count?: MinCount;
  min_gap_sec?: MinGapSec;
}
export interface Cleanup {
  crossfade_ms?: CrossfadeMs;
  filler_policy?: FillerPolicy;
  filler_words?: FillerWords;
  jcut_frames?: JcutFrames;
  max_silence_ms?: MaxSilenceMs;
  pads?: Pads;
  remove_retakes?: RemoveRetakes;
  remove_tangents?: RemoveTangents;
  target_pause_ms?: TargetPauseMs;
}
export interface Pads {
  after_ms?: AfterMs;
  before_ms?: BeforeMs;
}
/**
 * Live-calibration knobs of the seam validator (the word padding `pad_ms` is `cleanup.pads`).
 */
export interface Continuity {
  same_angle_threshold?: SameAngleThreshold;
  scdet_threshold?: ScdetThreshold;
  snap_window_sec?: SnapWindowSec;
}
/**
 * Who the editor is: free Hebrew guidance injected into every editorial prompt.
 */
export interface EditorProfile {
  conventions?: Conventions;
  hook_style?: HookStyle;
  humor_tolerance?: HumorTolerance;
  pacing?: Pacing;
  tangent_strictness?: TangentStrictness;
}
/**
 * Final length of a long episode (auto mode). A recording already at or under `max_minutes` is never compressed.
 * `ai_decides` = no length target: only topics the model itself marks for removal go.
 */
export interface Episode {
  max_minutes?: MaxMinutes;
  min_minutes?: MinMinutes;
  mode?: Mode;
  target_minutes?: TargetMinutes;
}
/**
 * One short-form example the Shorts Hunter is shown. Either `is_good: true|false` or the older `kind: positive|negative`.
 */
export interface FewShot1 {
  duration_sec?: DurationSec;
  excerpt?: Excerpt;
  hook: Hook;
  is_good?: IsGood;
  kind?: Kind;
  library_id?: LibraryId;
  rating?: Rating;
  title?: Title;
  transcript_excerpt?: TranscriptExcerpt;
  why_it_failed?: WhyItFailed;
  why_it_worked?: WhyItWorked;
  why_not?: WhyNot;
}
/**
 * No `allow_cloud` here: that is per project, in `.studio/project.json` (ARCHITECTURE §6.2a).
 */
export interface LlmSettings {
  anthropic?: AnthropicCfg;
  gemini?: GeminiCfg;
  provider?: Provider;
  window_minutes?: WindowMinutes;
}
export interface AnthropicCfg {
  effort?: Effort;
  model?: Model;
}
export interface GeminiCfg {
  model?: Model1;
  thinking?: Thinking;
}
export interface Shorts {
  allow_from_dropped?: AllowFromDropped;
  apply_cleanup?: ApplyCleanup;
  aspect?: Aspect;
  crop_9x16?: Crop9X16;
  episode_title_ideas_count?: EpisodeTitleIdeasCount;
  export_nle_per_short?: ExportNlePerShort;
  fill_policy?: FillPolicy;
  hook_rules?: HookRules;
  max_count?: MaxCount;
  max_duration_sec?: MaxDurationSec;
  min_count?: MinCount1;
  min_duration_sec?: MinDurationSec;
  overlap_dedup_threshold?: OverlapDedupThreshold;
  quality_floor?: QualityFloor;
  short_title_ideas_count?: ShortTitleIdeasCount;
}
export interface Crop9X16 {
  [k: string]: CropBox;
}
export interface CropBox {
  h: H;
  w: W;
  x: X;
  y: Y;
}
export interface Show {
  hosts?: Hosts;
  language?: Language;
  name: Name1;
  unknown_speaker_label?: UnknownSpeakerLabel;
}
export interface Host {
  channel?: Channel;
  id: Id;
  label?: Label;
  name: Name;
}
export interface Sponsor {
  name: Name2;
  policy?: Policy;
  terms: Terms;
}
export interface Subtitles {
  bom?: Bom;
  max_chars_per_line?: MaxCharsPerLine;
  max_cps?: MaxCps;
  max_cue_ms?: MaxCueMs;
  max_lines?: MaxLines;
  min_cue_ms?: MinCueMs;
  min_gap_frames?: MinGapFrames;
  rtl_mode?: RtlMode;
}
export interface TranscriptTxt {
  [k: string]: unknown;
}
