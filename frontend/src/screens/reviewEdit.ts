// Pure helpers for the Review screen's boundary editing (kept out of the component so they can be unit-tested).
import type { EventOf } from "../types/protocol";

export type ReviewKeepT = EventOf<"review_data">["keeps"][number];
export type Edge = "start" | "end";
export type Edits = Record<string, { start?: number; end?: number }>;

export const wordOf = (k: ReviewKeepT, e: Edge, edits: Edits): number => edits[k.id]?.[e] ?? (e === "start" ? k.w_start : k.w_end);

export function timeOf(k: ReviewKeepT, e: Edge, w: number): number | null {
  const pool = [...(e === "start" ? k.start_opts : k.end_opts), ...k.alternatives.filter((a) => a.edge === e)];
  return pool.find((o) => o.w === w)?.t ?? null;
}

/** Can this edge move to word `w` without leaving the offered words or touching its neighbours? */
export function canMove(keeps: ReviewKeepT[], i: number, e: Edge, w: number, edits: Edits): boolean {
  const k = keeps[i]!;
  if (timeOf(k, e, w) === null) return false;
  const a = e === "start" ? w : wordOf(k, "start", edits);
  const b = e === "end" ? w : wordOf(k, "end", edits);
  if (a > b) return false;
  const prev = keeps[i - 1];
  const next = keeps[i + 1];
  if (prev && a <= wordOf(prev, "end", edits)) return false;
  if (next && b >= wordOf(next, "start", edits)) return false;
  return true;
}

/** Live duration of a keep in seconds with the edits applied (null when a time is unknown). */
export function durationOf(k: ReviewKeepT, edits: Edits): number | null {
  const a = timeOf(k, "start", wordOf(k, "start", edits));
  const b = timeOf(k, "end", wordOf(k, "end", edits));
  return a === null || b === null ? null : Math.max(0, b - a);
}

/** The submission: every keep's effective words (the engine drops the ones equal to its own choice). */
export function editsPayload(keeps: ReviewKeepT[], edits: Edits): Edits {
  return Object.fromEntries(keeps.map((k) => [k.id, { start: wordOf(k, "start", edits), end: wordOf(k, "end", edits) }]));
}
