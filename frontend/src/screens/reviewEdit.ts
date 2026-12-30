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

type Span = { w_start: number; w_end: number };
export type CoverageShort = { id: string; w_start: number; w_end: number; keeps?: number[][]; segments?: { keeps: number[][] }[] };
export interface Coverage { state: "ok" | "partial" | "full"; missing: number }

/** Up to this many missing words in a row are a trimmed edge, not a hole worth a warning. */
export const COVERAGE_SLACK_WORDS = 5;

/** The word ranges a Short plays with its local edges applied (the engine's `_trim_short` does the same on submit). */
export function playedRanges(s: CoverageShort, edges: { start?: number; end?: number } = {}): number[][] {
  if (s.segments?.length) return s.segments.flatMap((g) => g.keeps);
  const a = edges.start ?? s.w_start;
  const b = edges.end ?? s.w_end;
  const kp = (s.keeps ?? []).filter(([x, y]) => y! >= a && x! <= b).map(([x, y]) => [Math.max(x!, a), Math.min(y!, b)]);
  if (!kp.length) return [[a, b]];
  kp[0]![0] = a;
  kp[kp.length - 1]![1] = b;
  return kp;
}

/** Is what a Short plays still in the episode, with the edits on screen right now? Pure and local: nothing is asked from the engine. */
export function shortCoverage(s: CoverageShort, keeps: ReviewKeepT[], dropKeeps: Set<string>, edits: Edits, gaps: (Span & { id: string })[], restoreGaps: Set<string>, shortEdits: Edits): Coverage {
  const live: [number, number][] = [
    ...keeps.filter((k) => !dropKeeps.has(k.id)).map((k): [number, number] => [wordOf(k, "start", edits), wordOf(k, "end", edits)]),
    ...gaps.filter((g) => restoreGaps.has(g.id)).map((g): [number, number] => [g.w_start, g.w_end]),
  ];
  let there = 0;
  let missing = 0;
  let longest = 0;
  for (const [a, b] of playedRanges(s, shortEdits[s.id])) {
    let run = 0;
    for (let w = a!; w <= b!; w++) {
      if (live.some(([x, y]) => x <= w && w <= y)) {
        there++;
        run = 0;
      } else {
        missing++;
        longest = Math.max(longest, ++run);
      }
    }
  }
  return { state: there === 0 && missing > 0 ? "full" : longest > COVERAGE_SLACK_WORDS ? "partial" : "ok", missing };
}

/** The submission: every keep's effective words (the engine drops the ones equal to its own choice). */
export function editsPayload(keeps: ReviewKeepT[], edits: Edits): Edits {
  return Object.fromEntries(keeps.map((k) => [k.id, { start: wordOf(k, "start", edits), end: wordOf(k, "end", edits) }]));
}
