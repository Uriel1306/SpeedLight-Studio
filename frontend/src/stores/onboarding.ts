// First-run onboarding: what is still missing (one answer for the pop-up and the top-bar warning) and the "already asked" flag.
// The flag is a UI preference: it lives in localStorage only and never reaches the engine, so skipping cannot outdate a reviewed cut.
import type { AppData } from "./reduce";
import type { StorageLike } from "./setup";

export type GapId = "ai_key" | "show" | "prompt" | "playlists";
export interface Gap { id: GapId; required: boolean }

export const GAP_HE: Record<GapId, string> = { ai_key: "מפתח AI", show: "שם הפודקאסט", prompt: "פרומפט העורכת", playlists: "פלייליסטים" };

/** What a step's own component gives the pop-up's footer. `empty` = nothing was entered and nothing was sent. `canContinue` = saved, but part of it failed:
 *  the message is already on the step and the next click moves on. */
export type StepResult = { ok: true; empty?: boolean } | { ok: false; error: string | null; canContinue?: boolean };
export interface StepHandle { save(): Promise<StepResult>; /** something was typed and not saved yet */ dirty: boolean }
export type StepRef = { current: StepHandle | null };

/** The missing setup items in the order they are asked. null = the profile, the keys or the playlists were not read yet: say nothing. */
export function getOnboardingGaps(s: Pick<AppData, "persona" | "keys" | "keysLoaded" | "intel">): Gap[] | null {
  if (!s.persona || !s.keysLoaded || !s.intel.status) return null;
  const p = s.persona.parsed as { show?: { name?: string }; editor_prompt?: string | null } | null | undefined;
  const gaps: Gap[] = [];
  if (!s.keys.gemini && !s.keys.anthropic) gaps.push({ id: "ai_key", required: true });
  if (p && !String(p.show?.name ?? "").trim()) gaps.push({ id: "show", required: true });                                  // an unreadable profile is an error of its own, not a missing name
  if (p && (s.persona.source === "neutral" || !String(p.editor_prompt ?? "").trim())) gaps.push({ id: "prompt", required: false });      // the neutral profile already carries a working prompt
  if (!s.intel.status.sources.length && !s.intel.sourcesUnreadable) gaps.push({ id: "playlists", required: true });
  return gaps;
}

const KEY = "ps.onboarding";
export interface OnboardingFlag { done: boolean; skipped: GapId[] }

export function readFlag(store: StorageLike): OnboardingFlag {
  try {
    const v = JSON.parse(store.getItem(KEY) ?? "null") as Partial<OnboardingFlag> | null;
    return { done: v?.done === true, skipped: Array.isArray(v?.skipped) ? v.skipped.filter((x) => x in GAP_HE) : [] };
  } catch {
    return { done: false, skipped: [] };
  }
}

export function writeFlag(store: StorageLike, f: OnboardingFlag): void {
  try {
    store.setItem(KEY, JSON.stringify(f));
  } catch {
    /* storage disabled: the pop-up still stays closed until the next start */
  }
}

/** The steps the pop-up should open with; empty = do not open. */
export function stepsToAsk(s: Parameters<typeof getOnboardingGaps>[0], flag: OnboardingFlag): GapId[] {
  if (s.persona?.source !== "neutral" || flag.done) return [];
  return (getOnboardingGaps(s) ?? []).map((g) => g.id).filter((id) => !flag.skipped.includes(id));
}
