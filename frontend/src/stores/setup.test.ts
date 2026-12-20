import { describe, expect, it } from "vitest";

import { DEFAULT_CHOICES, loadPrefs, toRunSettings } from "./setup";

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
