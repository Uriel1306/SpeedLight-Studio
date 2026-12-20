import { loadSession, saveSession } from "./session";
import { describe, expect, it } from "vitest";

import type { EpisodeMetrics } from "../types/protocol";
import { metricStrip } from "./metrics";
import { readiness } from "./readiness";
import { DEFAULT_CHOICES, loadChoices, saveChoices, toRunSettings, type StorageLike } from "./setup";
import { privacyBadge, stageBadge } from "./xray";

const mem = (): StorageLike => { const m = new Map<string, string>(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v) }; };

describe("KISS-4 metric strip", () => {
  const m: EpisodeMetrics = { schema_version: 1, raw_duration_sec: 6840, clean_duration_sec: 5170, saved_sec: 1670, saved_percent: 24.4, cut_count: 42,
    cuts_by_reason: {}, inserts: 0, shorts_count: 6, chapters_count: 5, confidence: { green: 38, yellow: 2, red: 0 }, mode: "auto", run_sec: 144,
    stages: { transcribe: { seconds: 0, cached: true }, ingest: { seconds: 1, cached: false } } };
  it("formats the four numbers as specified", () => {
    expect(metricStrip(m)).toEqual({ timeSaved: "01:54:00 ← 01:26:10 (-24%)", counts: "42 חיתוכים • 6 שורטס", health: "🟢 38 🟡 2 🔴 0", runTime: "2.4 דק׳ (תמלול מהקאש)" });
  });
  it("never renders a double minus: a longer result shows a plus", () => {
    const t = metricStrip({ ...m, raw_duration_sec: 100, clean_duration_sec: 101, run_sec: 5, stages: {} }).timeSaved;
    expect(t).toContain("(+1%)");
    expect(t).not.toContain("--");
  });
  it("is safe for an empty episode", () => {
    expect(metricStrip({ ...m, raw_duration_sec: 0, clean_duration_sec: 0, run_sec: 5, stages: {} }).timeSaved).toBe("00:00:00 ← 00:00:00 (0%)");
  });
  it("subtracts prepended teaser duration from body saved time instead of showing +1%", () => {
    const t = metricStrip({ ...m, raw_duration_sec: 533, clean_duration_sec: 538.7, teaser_sec: 22.7, added_sec: 22.7, run_sec: 5, stages: {} }).timeSaved;
    expect(t).toBe("00:08:53 ← 00:08:36 (-3%) · +פתיח 23 ש׳");
  });
});

describe("KISS-3 x-ray helpers", () => {
  const st = (o: object) => ({ status: "pending", percent: 0, chunk: null, chunks: null, etaSec: null, ...o }) as never;
  it("stage badges", () => {
    expect(stageBadge(st({ status: "cached" })).text).toBe("מהקאש");
    expect(stageBadge(st({ status: "running", chunk: 4, chunks: 12 })).text).toBe("רץ (4/12)");
    expect(stageBadge(st({ status: "running", percent: 41.6 })).text).toBe("רץ (42%)");
    expect(stageBadge(st({ status: "done" })).text).toBe("הושלם");
  });
  it("privacy badge", () => {
    expect(privacyBadge({ mode: "rough_cut", allowCloud: true, provider: "gemini" }).text).toBe("אופליין מלא");
    expect(privacyBadge({ mode: "auto", allowCloud: false, provider: "gemini" }).text).toBe("אופליין מלא");
    expect(privacyBadge({ mode: "auto", allowCloud: true, provider: "gemini" }).text).toBe("Gemini (טקסט בלבד)");
    expect(privacyBadge({ mode: "auto", allowCloud: true, provider: "anthropic" }).text).toBe("Claude (טקסט בלבד)");
  });
});

describe("KISS-5 inherit settings", () => {
  it("falls back to the most recent other project, then defaults; own choices win", () => {
    const s = mem();
    expect(loadChoices(s, "A")).toEqual({ choices: DEFAULT_CHOICES, inheritedFrom: null });
    saveChoices(s, "A", "פרק 80", { ...DEFAULT_CHOICES, mode: "auto", shorts: { ...DEFAULT_CHOICES.shorts, max_count: 4 } });
    const b = loadChoices(s, "B");
    expect(b.inheritedFrom).toBe("פרק 80");
    expect(b.choices.mode).toBe("auto");
    expect(b.choices.shorts.max_count).toBe(4);
    saveChoices(s, "B", "פרק 81", { ...DEFAULT_CHOICES, shortsOn: false });
    expect(loadChoices(s, "B")).toMatchObject({ inheritedFrom: null, choices: { shortsOn: false } });
    expect(loadChoices(s, "A")).toMatchObject({ inheritedFrom: null, choices: { shortsOn: true } });   // own saved choices win
  });
  it("is ONE flow: new projects default to AI auto-edit + Shorts with a review before the export, and old saved modes are normalised", () => {
    expect(DEFAULT_CHOICES).toMatchObject({ mode: "auto", allowCloud: true, pauseForReview: true, shortsOn: true });
    const s = mem();
    saveChoices(s, "OLD", "פרק ישן", { ...DEFAULT_CHOICES, mode: "rough_cut", allowCloud: false, pauseForReview: false });
    expect(loadChoices(s, "OLD").choices).toMatchObject({ mode: "auto", allowCloud: true, pauseForReview: true });
    expect(loadChoices(s, "NEW").choices).toMatchObject({ mode: "auto", allowCloud: true, pauseForReview: true });     // inherited too
  });
  it("survives corrupt storage", () => {
    const s = mem();
    s.setItem("ps.setup.last", "{oops");
    s.setItem("ps.setup.X", "nope");
    expect(loadChoices(s, "X").choices).toEqual(DEFAULT_CHOICES);
  });
  it("run settings: shorts off means zero counts; the privacy switch is never sent", () => {
    const r = toRunSettings({ ...DEFAULT_CHOICES, autoFree: false, mode: "auto", shortsOn: false, model: "gemini-3.8-pro" });
    expect(r.shorts).toMatchObject({ min_count: 0, max_count: 0 });
    expect(r.llm).toEqual({ provider: "gemini", model: "gemini-3.8-pro" });
    expect(r).not.toHaveProperty("allow_cloud");
    expect(toRunSettings(DEFAULT_CHOICES).shorts).toMatchObject({ min_count: 3, max_count: 8 });
    expect(toRunSettings({ ...DEFAULT_CHOICES, mode: "rough_cut" }).shorts).toBeUndefined();      // the legacy backend mode still maps to plain run settings
  });
});

describe("KISS-5 readiness light", () => {
  const base = { summary: { locked_by: null, inputs: [{ kind: "video", settled: true }, { kind: "report", settled: true }] } as never, choices: DEFAULT_CHOICES,
    keys: { gemini: true, anthropic: false }, missingAssets: [], reportRequired: false, engineReady: true };
  it("green when everything is there", () => expect(readiness(base)).toEqual({ ok: true, message: "🟢 הכול מוכן להרצה" }));
  it("red names the missing asset from the report", () =>
    expect(readiness({ ...base, missingAssets: ["פתיח"] })).toEqual({ ok: false, message: "🔴 חסר קובץ 'פתיח' שהוזכר בדוח" }));
  it("red without video, report, engine, or key (auto mode only)", () => {
    expect(readiness({ ...base, summary: { locked_by: null, inputs: [] } as never }).ok).toBe(false);
    expect(readiness({ ...base, engineReady: false }).ok).toBe(false);
    expect(readiness({ ...base, keys: { gemini: false, anthropic: false } }).ok).toBe(false);                 // no key = red
    expect(readiness({ ...base, summary: { locked_by: null, inputs: [{ kind: "video", settled: true }] } as never }).ok).toBe(true);   // no report needed any more
    expect(readiness({ ...base, choices: { ...DEFAULT_CHOICES, allowCloud: false } }).message).toContain("אופליין");
  });
  it("unsettled video and locked project block", () => {
    expect(readiness({ ...base, summary: { locked_by: null, inputs: [{ kind: "video", settled: false }] } as never }).ok).toBe(false);
    expect(readiness({ ...base, summary: { locked_by: { pid: 1 }, inputs: [] } as never }).ok).toBe(false);
  });
});

describe("M17 remembered preferences", () => {
  it("the last model, free-mode and Shorts settings start the next project even after a restart with no project open", () => {
    const s = mem();
    saveChoices(s, "A", "פרק", { ...DEFAULT_CHOICES, provider: "anthropic", model: "claude-opus-5-5", autoFree: true, shorts: { min_count: 2, max_count: 5, min_duration_sec: 25, max_duration_sec: 70 } });
    s.setItem("ps.setup.A", "gone");                                   // the per-project record is damaged / missing, the global prefs still apply
    s.setItem("ps.setup.last", "gone");
    expect(loadChoices(s, "NEW").choices).toMatchObject({ provider: "anthropic", model: "claude-opus-5-5", autoFree: true, shorts: { max_count: 5, max_duration_sec: 70 }, mode: "auto", allowCloud: true });
  });
  it("the session record is validated and merged", () => {
    const s = mem();
    expect(loadSession(s)).toEqual({ workspace: null, projectDir: null, screen: null });
    saveSession(s, { workspace: "C:/ws" });
    saveSession(s, { projectDir: "C:/ws/x", screen: "review" });
    expect(loadSession(s)).toEqual({ workspace: "C:/ws", projectDir: "C:/ws/x", screen: "review" });
    s.setItem("ps.session", JSON.stringify({ workspace: 5, projectDir: "", screen: "processing" }));
    expect(loadSession(s)).toEqual({ workspace: null, projectDir: null, screen: null });
  });
});
