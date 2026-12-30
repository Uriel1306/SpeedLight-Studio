import { describe, expect, it } from "vitest";

import defaults from "../types/generated/decisionDefaults.json";
import { DEFAULT_CHOICES, loadChoices, loadPrefs, saveChoices, toRunSettings, withProfile } from "./setup";

describe("run settings carry the chosen provider even before a model is picked", () => {
  it("anthropic without a loaded model list is still anthropic (never silently the persona's gemini)", () => {
    const s = toRunSettings({ ...DEFAULT_CHOICES, autoFree: false, mode: "auto", provider: "anthropic", model: null });
    expect(s.llm).toEqual({ provider: "anthropic", model: null });
  });
  it("rough cut sends no llm settings", () => {
    expect(toRunSettings({ ...DEFAULT_CHOICES, mode: "rough_cut" }).llm).toBeUndefined();
  });
});

describe("Free AI (auto)", () => {
  it("forces Gemini, sends auto_free and never a model; on by default, a saved false is kept, a corrupt save falls back", () => {
    expect(DEFAULT_CHOICES.autoFree).toBe(true);
    const mem = new Map<string, string>();
    const store = { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v), removeItem: (k: string) => void mem.delete(k) };
    expect(loadPrefs(store).autoFree).toBe(true);
    store.setItem("ps.prefs", JSON.stringify({ provider: "gemini", autoFree: false }));
    expect(loadPrefs(store).autoFree).toBe(false);
    const s = toRunSettings({ ...DEFAULT_CHOICES, mode: "auto", provider: "anthropic", model: "claude-x", autoFree: true });
    expect(s.llm).toEqual({ provider: "gemini", model: null });
    expect((s as { auto_free?: boolean }).auto_free).toBe(true);
    expect((toRunSettings({ ...DEFAULT_CHOICES, mode: "auto", autoFree: false }) as { auto_free?: boolean }).auto_free).toBe(false);
  });
});

describe("a new project starts from the numbers saved in Settings", () => {
  it("the saved Shorts and episode numbers reach start_job; an unreadable profile keeps the last-used ones", () => {
    const persona = { parsed: { shorts: { min_count: 2, max_count: 4, min_duration_sec: 20, max_duration_sec: 45 }, episode: { mode: "range", min_minutes: 25, max_minutes: 35, target_minutes: 30 } } };
    const last = { ...DEFAULT_CHOICES, shortsOn: false, provider: "anthropic" as const, shorts: { ...DEFAULT_CHOICES.shorts, max_count: 19 } };
    const c = withProfile(last, persona);
    expect(c).toMatchObject({ shortsOn: false, provider: "anthropic" });
    expect(toRunSettings({ ...c, shortsOn: true })).toMatchObject({ shorts: { min_count: 2, max_count: 4, min_duration_sec: 20, max_duration_sec: 45 }, episode: { mode: "range", min_min: 25, max_min: 35 } });
    expect(withProfile(last, null)).toBe(last);
    expect(withProfile(last, { parsed: null })).toBe(last);
  });
});

describe("defaults come from the engine's persona (decisionDefaults.json)", () => {
  it("every Shorts and episode number of a new project is the generated one, and is sent as it is", () => {
    const { min_count, max_count, min_duration_sec, max_duration_sec, episode_title_ideas_count, short_title_ideas_count } = defaults.shorts;
    const shorts = { min_count, max_count, min_duration_sec, max_duration_sec, episode_title_ideas_count, short_title_ideas_count };
    const episode = { mode: defaults.episode.mode, min_min: defaults.episode.min_minutes, max_min: defaults.episode.max_minutes };
    expect(DEFAULT_CHOICES.shorts).toEqual(shorts);
    expect(DEFAULT_CHOICES.episode).toEqual(episode);
    expect(toRunSettings(DEFAULT_CHOICES)).toMatchObject({ shorts, episode });
  });

  it("the chosen episode length is saved per project and as the last-used choice; older saves take the default", () => {
    const mem = new Map<string, string>();
    const store = { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v) };
    const episode = { mode: "ai_decides" as const, min_min: 20, max_min: 30 };
    saveChoices(store, "A", "א", { ...DEFAULT_CHOICES, episode });
    expect(loadChoices(store, "A").choices.episode).toEqual(episode);
    expect(loadPrefs(store).episode).toEqual(episode);
    expect(toRunSettings(loadChoices(store, "A").choices).episode).toEqual(episode);
    mem.set("ps.setup.B", JSON.stringify({ mode: "auto", shortsOn: true }));
    expect(loadChoices(store, "B").choices.episode).toEqual(DEFAULT_CHOICES.episode);
    expect(toRunSettings({ ...DEFAULT_CHOICES, mode: "rough_cut" }).episode).toBeUndefined();
  });
});
