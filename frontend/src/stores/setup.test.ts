import { describe, expect, it } from "vitest";

import { DEFAULT_CHOICES, toRunSettings } from "./setup";

describe("run settings carry the chosen provider even before a model is picked", () => {
  it("anthropic without a loaded model list is still anthropic (never silently the persona's gemini)", () => {
    const s = toRunSettings({ ...DEFAULT_CHOICES, mode: "auto", provider: "anthropic", model: null });
    expect(s.llm).toEqual({ provider: "anthropic", model: null });
  });
  it("rough cut sends no llm settings", () => {
    expect(toRunSettings({ ...DEFAULT_CHOICES, mode: "rough_cut" }).llm).toBeUndefined();
  });
});

describe("Free AI (auto)", () => {
  it("forces Gemini, sends auto_free and never a model; off by default and survives a corrupt save", () => {
    expect(DEFAULT_CHOICES.autoFree).toBe(false);
    const s = toRunSettings({ ...DEFAULT_CHOICES, mode: "auto", provider: "anthropic", model: "claude-x", autoFree: true });
    expect(s.llm).toEqual({ provider: "gemini", model: null });
    expect((s as { auto_free?: boolean }).auto_free).toBe(true);
    expect((toRunSettings({ ...DEFAULT_CHOICES, mode: "auto" }) as { auto_free?: boolean }).auto_free).toBeUndefined();
  });
});
