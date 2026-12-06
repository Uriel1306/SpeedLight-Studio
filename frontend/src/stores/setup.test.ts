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
