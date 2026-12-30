import { beforeEach, describe, expect, it } from "vitest";

import { getOnboardingGaps, readFlag, stepsToAsk, writeFlag } from "./onboarding";
import { initialData, type AppData } from "./reduce";

const state = (over: Partial<AppData> = {}, parsed: Record<string, unknown> | null = { show: { name: "" }, editor_prompt: "מוכן" }, source = "neutral", sources: unknown[] = []): AppData => {
  const d = initialData();
  return { ...d, keysLoaded: true, persona: { type: "persona", source, parsed } as never, intel: { ...d.intel, status: { sources } as never }, ...over };
};
const ids = (s: AppData) => getOnboardingGaps(s)?.map((g) => g.id);

describe("getOnboardingGaps", () => {
  it("says nothing until the profile, the keys and the playlists were all read", () => {
    expect(getOnboardingGaps(initialData())).toBeNull();
    expect(getOnboardingGaps(state({ keysLoaded: false }))).toBeNull();
    expect(getOnboardingGaps(state({ persona: null }))).toBeNull();
    expect(getOnboardingGaps(state({ intel: initialData().intel }))).toBeNull();
  });

  it("lists each missing item on its own, in order; only the prompt is optional", () => {
    expect(getOnboardingGaps(state())).toEqual([{ id: "ai_key", required: true }, { id: "show", required: true }, { id: "prompt", required: false }, { id: "playlists", required: true }]);
    const full = { show: { name: "שם" }, editor_prompt: "שלי" };
    const keys = { gemini: true, anthropic: false };
    expect(ids(state({ keys }, full, "saved", [{}]))).toEqual([]);
    expect(ids(state({ keys: { gemini: false, anthropic: true } }, full, "saved", [{}]))).toEqual([]);         // either provider is a key
    expect(ids(state({}, full, "saved", [{}]))).toEqual(["ai_key"]);
    expect(ids(state({ keys }, { ...full, show: { name: "  " } }, "saved", [{}]))).toEqual(["show"]);
    expect(ids(state({ keys }, { ...full, editor_prompt: "" }, "saved", [{}]))).toEqual(["prompt"]);
    expect(ids(state({ keys }, full, "saved", []))).toEqual(["playlists"]);
  });

  it("an unreadable profile or playlist list is not reported as missing", () => {
    const s = state({ keys: { gemini: true, anthropic: false } }, null, "saved");
    expect(ids({ ...s, intel: { ...s.intel, sourcesUnreadable: true } })).toEqual([]);
  });
});

describe("the already-asked flag", () => {
  beforeEach(() => localStorage.clear());

  it("asks only a neutral profile, never again when done, and leaves out skipped steps", () => {
    expect(stepsToAsk(state(), { done: false, skipped: [] })).toEqual(["ai_key", "show", "prompt", "playlists"]);
    expect(stepsToAsk(state(), { done: false, skipped: ["ai_key", "prompt"] })).toEqual(["show", "playlists"]);
    expect(stepsToAsk(state(), { done: true, skipped: [] })).toEqual([]);
    for (const source of ["saved", "local_default"]) expect(stepsToAsk(state({}, undefined, source), { done: false, skipped: [] })).toEqual([]);
  });

  it("survives a round trip, damaged content and a full storage", () => {
    writeFlag(localStorage, { done: true, skipped: ["show"] });
    expect(readFlag(localStorage)).toEqual({ done: true, skipped: ["show"] });
    for (const bad of ["{", "null", "7", '{"done":"yes","skipped":["x",3]}']) {
      localStorage.setItem("ps.onboarding", bad);
      expect(readFlag(localStorage)).toEqual({ done: false, skipped: [] });
    }
    expect(() => writeFlag({ getItem: () => null, setItem: () => { throw new Error("full"); } }, { done: true, skipped: [] })).not.toThrow();
  });
});
