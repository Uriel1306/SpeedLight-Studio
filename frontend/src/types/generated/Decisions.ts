/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type AudioPatches = {
  [k: string]: unknown;
}[];
export type Blocks = {
  [k: string]: unknown;
}[];
export type Chapters = {
  [k: string]: unknown;
}[];
export type DriftSec = number;
export type Samples = number;
export type EpisodeTitleIdeas = string[];
export type IdeasKey = string;
export type AfterKeep = string | null;
export type Asset = string;
export type Line = number | null;
export type Mode = "insert_external" | "source_segment";
export type Position = string;
export type SlotReport = string[] | null;
export type Inserts = InsertDecision[];
export type Confidence = "green" | "yellow" | "red";
export type Glue = boolean;
export type Id = string;
export type NeedsReview = boolean;
export type Lines = number[];
export type Source = string;
export type Provenance = Provenance1[];
export type ReviewLabel = string;
export type SnapIn = string | null;
export type SnapOut = string | null;
export type Tags = string[];
export type WEnd = number;
export type WStart = number;
export type Keeps = Keep[];
export type AtWord = number | null;
export type Category = "CAM" | "NOTE" | "SPONSOR" | "BEAT" | "JUMP_CUT_CHECK";
export type Line1 = number | null;
export type Note = string;
export type Markers = MarkerDecision[];
export type Mode1 = "auto" | "rough_cut";
export type OrderedBlockIds = string[];
export type RejectedShorts = {
  [k: string]: unknown;
}[];
export type RemovedSpans = {
  [k: string]: unknown;
}[];
export type ReorderedBlocks = {
  [k: string]: unknown;
}[];
export type SchemaVersion = number;
export type SeamNotes = {
  [k: string]: unknown;
}[];
export type Semantics = string;
export type Shorts = {
  [k: string]: unknown;
}[];
export type Alternatives = {
  [k: string]: unknown;
}[];
export type Anchor = string;
export type Confidence1 = "green" | "yellow" | "red";
export type Dt = number | null;
export type Margin = number;
export type Notes = string[];
export type Quote = string;
export type Score = number;
export type Time = number | null;
export type Word = number | null;
export type Snaps = SnapRecord[];
export type Lines1 = number[];
export type WEnd1 = number;
export type WStart1 = number;
export type SponsorBlocks = SponsorBlock[];
export type SuggestedOrder = string[];
export type TeaserOptions = {
  [k: string]: unknown;
}[];
export type CutPriority = number;
export type DropReason = string;
export type Dropped = boolean;
export type End = number;
export type Id1 = string;
export type IsSponsor = boolean;
export type Start = number;
export type Topic = string;
export type ValueScore = number;
export type WEnd2 = number;
export type WStart2 = number;
export type TopicMap = TopicBlock[];
export type UnresolvedLines = number[];
export type YoutubeDescription = string;

export interface Decisions {
  audio_patches: AudioPatches;
  blocks: Blocks;
  chapters: Chapters;
  cut_reasons: CutReasons;
  drift: Drift;
  episode_title_ideas: EpisodeTitleIdeas;
  ideas_key: IdeasKey;
  inserts: Inserts;
  keeps: Keeps;
  markers: Markers;
  mode: Mode1;
  ordered_block_ids: OrderedBlockIds;
  rejected_shorts: RejectedShorts;
  removed_spans: RemovedSpans;
  reordered_blocks: ReorderedBlocks;
  schema_version: SchemaVersion;
  seam_notes: SeamNotes;
  semantics: Semantics;
  shorts: Shorts;
  snaps: Snaps;
  sponsor_blocks: SponsorBlocks;
  suggested_order: SuggestedOrder;
  teaser_options: TeaserOptions;
  topic_map: TopicMap;
  unresolved_lines: UnresolvedLines;
  youtube_description: YoutubeDescription;
}
export interface CutReasons {
  [k: string]: number;
}
export interface Drift {
  drift_sec: DriftSec;
  samples: Samples;
}
export interface InsertDecision {
  after_keep: AfterKeep;
  asset: Asset;
  line: Line;
  mode: Mode;
  position: Position;
  slot_report: SlotReport;
}
export interface Keep {
  confidence: Confidence;
  glue: Glue;
  id: Id;
  needs_review: NeedsReview;
  provenance: Provenance;
  review_label: ReviewLabel;
  snap_in: SnapIn;
  snap_out: SnapOut;
  tags: Tags;
  w_end: WEnd;
  w_start: WStart;
}
export interface Provenance1 {
  lines: Lines;
  source: Source;
}
export interface MarkerDecision {
  at_word: AtWord;
  category: Category;
  line: Line1;
  note: Note;
}
export interface SnapRecord {
  alternatives: Alternatives;
  anchor: Anchor;
  confidence: Confidence1;
  dt: Dt;
  margin: Margin;
  notes: Notes;
  quote: Quote;
  score: Score;
  time: Time;
  word: Word;
}
export interface SponsorBlock {
  lines: Lines1;
  w_end: WEnd1;
  w_start: WStart1;
}
export interface TopicBlock {
  cut_priority: CutPriority;
  drop_reason: DropReason;
  dropped: Dropped;
  end: End;
  id: Id1;
  is_sponsor: IsSponsor;
  start: Start;
  topic: Topic;
  value_score: ValueScore;
  w_end: WEnd2;
  w_start: WStart2;
}
