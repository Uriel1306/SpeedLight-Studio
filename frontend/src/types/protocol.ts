// Hand-written glue over the GENERATED types (types/generated/*, never edited by hand).
import type { Command } from "./generated/Command";
import type { Event } from "./generated/Event";

export type { Command, Event };
export type { Decisions, Keep, SnapRecord, SponsorBlock, MarkerDecision } from "./generated/Decisions";
export type { Persona } from "./generated/Persona";
export type { ProjectSummary, InputFileInfo, OutputFileInfo } from "./generated/ProjectSummary";
export type { ProjectMeta } from "./generated/ProjectMeta";
export type { RunSettings } from "./generated/Command";

export type EventType = Event["type"];
export type EventOf<T extends EventType> = Extract<Event, { type: T }>;
export type CommandType = Command["type"];
type Envelope = "id" | "v" | "job" | "ts";
/** A command as the UI writes it: envelope fields are filled in by `engine.send`. */
export type CommandInput = Command extends infer C ? (C extends Command ? Omit<C, Envelope> & { id?: string } : never) : never;

export const STAGES = ["ingest", "transcribe", "decide", "review", "optimize", "export"] as const;
export type StageName = (typeof STAGES)[number];

/** `.studio/Episode_Metrics.json` (backend/podcast_engine/intelligence/metrics.py). */
export interface EpisodeMetrics {
  schema_version: number;
  raw_duration_sec: number;
  clean_duration_sec: number;
  teaser_sec?: number;
  added_sec?: number;
  saved_sec: number;
  saved_percent: number;
  cut_count: number;
  cuts_by_reason: Record<string, number>;
  inserts: number;
  shorts_count: number;
  chapters_count: number;
  confidence: { green: number; yellow: number; red: number };
  mode: "auto" | "rough_cut";
  run_sec: number;
  stages: Record<string, { seconds: number | null; cached: boolean }>;
}
