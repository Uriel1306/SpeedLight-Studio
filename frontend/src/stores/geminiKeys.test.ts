import { describe, expect, it } from "vitest";

import { summarizePaidCaps, isRetiredModel, CAP_ERR, keyTierSuffix, DUP_KEY_ERR, EMPTY_KEY_ERR, deriveAutoFree, hasFreeKey, hydrateRows, newRow, onlyPaidKeys, toPayload, validateRows } from "./geminiKeys";

describe("Gemini key list helpers", () => {
  it("hydrates masked saved rows without any raw key, and a legacy `gemini: true` becomes one free row", () => {
    const rows = hydrateRows({ gemini: false, gemini_keys: [{ id: "a", tier: "paid", label: "גיבוי", last4: "1234" }] });
    expect(rows).toEqual([{ id: "a", label: "גיבוי", tier: "paid", key: "", saved: true, last4: "1234", cap: "" }]);
    expect(hydrateRows({ gemini: true })).toMatchObject([{ id: "legacy", tier: "free", saved: true }]);
    expect(hydrateRows({ gemini: false })).toEqual([]);
  });

  it("blocks an empty new key and duplicate typed keys (after trim); zero rows (Anthropic only) and untouched saved rows are valid", () => {
    const saved = hydrateRows({ gemini_keys: [{ id: "a", tier: "free", label: "", last4: "1111" }] });
    expect(validateRows([])).toEqual({});
    expect(validateRows(saved)).toEqual({});
    const blank = { ...newRow(), key: "   " };
    expect(validateRows([...saved, blank])).toEqual({ [blank.id]: EMPTY_KEY_ERR });
    const a = { ...newRow(), key: "AIza-1" }, b = { ...newRow(), key: " AIza-1 " };
    expect(validateRows([a, b])).toEqual({ [b.id]: DUP_KEY_ERR });
  });

  it("an unchanged saved row is sent WITHOUT a key (the saved key stays); a typed key is trimmed and sent", () => {
    const [s] = hydrateRows({ gemini_keys: [{ id: "a", tier: "free", label: "x", last4: "1111" }] });
    const typed = { ...newRow(), tier: "paid" as const, label: " ב ", key: " K-2 " };
    expect(toPayload([{ ...s!, tier: "paid" }, typed])).toEqual([{ id: "a", tier: "paid", label: "x", cap_ils: 0 }, { id: typed.id, tier: "paid", label: "ב", cap_ils: 0, key: "K-2" }]);
  });

  it("tells a missing free key and a paid-only setup apart", () => {
    const paid = { ...newRow(), tier: "paid" as const, key: "P" };
    expect(hasFreeKey([paid])).toBe(false);
    expect(onlyPaidKeys([paid])).toBe(true);
    expect(onlyPaidKeys([])).toBe(false);
    expect(hasFreeKey([paid, newRow()])).toBe(true);
  });

  it("derives free-only routing: no paid key, a ₪0 cap or an unloaded budget = free-only; a paid key with a cap above ₪0 or unlimited (null) is not; non-Gemini never is", () => {
    const free = { gemini_keys: [{ id: "a", tier: "free" as const, label: "", last4: "1" }] };
    const paid = { gemini_keys: [{ id: "a", tier: "free" as const, label: "", last4: "1" }, { id: "b", tier: "paid" as const, label: "", last4: "2" }] };
    expect(deriveAutoFree("gemini", free, 100)).toBe(true);
    expect(deriveAutoFree("gemini", { gemini: false }, null)).toBe(true);
    expect(deriveAutoFree("gemini", paid, 0)).toBe(true);
    expect(deriveAutoFree("gemini", paid, undefined)).toBe(true);
    expect(deriveAutoFree("gemini", paid, 50)).toBe(false);
    expect(deriveAutoFree("gemini", paid, null)).toBe(false);
    expect(deriveAutoFree("anthropic", free, 0)).toBe(false);
  });

  it("deriveAutoFree is true when every paid key has cap_ils 0, false when any paid key has a positive or null cap", () => {
    const k = (id: string, tier: "free" | "paid", cap_ils?: number | null) => ({ id, tier, label: "", last4: "1", cap_ils });
    expect(deriveAutoFree("gemini", { gemini_keys: [k("a", "paid", 0), k("b", "paid", 0)] }, 99)).toBe(true);
    expect(deriveAutoFree("gemini", { gemini_keys: [k("a", "free", 0)] }, 99)).toBe(true);
    expect(deriveAutoFree("gemini", { gemini_keys: [k("a", "paid", 0), k("b", "paid", 5)] })).toBe(false);
    expect(deriveAutoFree("gemini", { gemini_keys: [k("a", "paid", null)] })).toBe(false);
  });

  it("free rows are always cap 0; paid rows accept a positive cap and reject negative / non-numeric", () => {
    const paid = { ...newRow(), tier: "paid" as const, key: "K", cap: "25" };
    expect(validateRows([paid])).toEqual({});
    expect(toPayload([paid])[0]).toMatchObject({ cap_ils: 25 });
    expect(toPayload([{ ...paid, tier: "free", cap: "7" }])[0]).toMatchObject({ cap_ils: 0 });
    for (const bad of ["-5", "abc", "1e3"]) expect(validateRows([{ ...paid, cap: bad }])).toEqual({ [paid.id]: CAP_ERR });
  });

  it("keyTierSuffix labels the active key: free costs ₪0, paid is billed; label optional; unknown = empty", () => {
    expect(keyTierSuffix("free")).toBe(" (חינמי)");
    expect(keyTierSuffix("paid", "ראשי")).toBe(" (בתשלום · ראשי)");
    expect(keyTierSuffix(null)).toBe("");
  });
});

describe("summarizePaidCaps", () => {
  const k = (id: string, tier: "free" | "paid", cap_ils?: number | null) => ({ id, tier, label: "", last4: id, ...(cap_ils === undefined ? {} : { cap_ils }) });
  it("sums active paid caps (10 + 14 = 24) and ignores free and ₪0 keys", () => {
    expect(summarizePaidCaps([k("a", "paid", 10), k("b", "paid", 14), k("c", "free", 0), k("d", "paid", 0)], 10)).toMatchObject({ unlimited: false, totalCap: 24 });
  });
  it("any null cap = unlimited, never NaN", () => {
    const s = summarizePaidCaps([k("a", "paid", 10), k("b", "paid", null)], 10);
    expect(s.unlimited).toBe(true);
    expect(Number.isNaN(s.totalCap)).toBe(false);
  });
  it("no paid keys = 0; a legacy paid entry without cap_ils uses the global cap", () => {
    expect(summarizePaidCaps([k("c", "free", 0)], 10).totalCap).toBe(0);
    expect(summarizePaidCaps([k("a", "paid")], 35).totalCap).toBe(35);
  });
  it("flags the retired argon model", () => { expect(isRetiredModel("gemini-4-argon")).toBe(true); expect(isRetiredModel("gemini-4-helium")).toBe(false); });
});
