import { describe, expect, it } from "vitest";

import type { Event } from "../types/protocol";
import { blankJob, defaultAutoSetupSteps, engineDown, initialData, reduce } from "./reduce";

const ev = (e: Record<string, unknown>) => ({ v: 1, id: null, job: null, re: null, ts: null, ...e }) as unknown as Event;
const run = (events: Record<string, unknown>[]) => events.reduce((s, e) => reduce(s, ev(e)), initialData());

describe("event reducer", () => {
  it("tracks the six stages, cache hits and chunk progress", () => {
    const s = run([
      { type: "hello", engine_version: "1", pid: 1, protocol: 1, capabilities: {} },
      { type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] },
      { type: "stage", job: "j", stage: "ingest", status: "skipped_cached" },
      { type: "stage", job: "j", stage: "transcribe", status: "started" },
      { type: "progress", job: "j", stage: "transcribe", percent: 33, eta_sec: 90, detail_code: "asr_chunk", detail_args: { chunk: 4, chunks: 12 }, rss_mb: 800 },
    ]);
    expect(s.engine.health).toBe("ready");
    expect(s.job.stages.ingest.status).toBe("cached");
    expect(s.job.stages.transcribe).toMatchObject({ status: "running", percent: 33, chunk: 4, chunks: 12, etaSec: 90 });
    expect(s.job.status).toBe("running");
    expect(s.job.memoryTier).toBe("standard");
  });

  it("routes auto-fixes and drift to the drawer, real warnings to the list", () => {
    const s = run([
      { type: "job_accepted", job: "j", stages: [], memory_tier: "low", warnings: [{ code: "W_LOW_RAM", args: {} }] },
      { type: "warning", job: "j", code: "W_VFR_CONFORMED", args: {}, severity: "low" },
      { type: "warning", job: "j", code: "W_ASSET_MISSING", args: { asset: "beat" }, severity: "high" },
      { type: "log", job: "j", level: "info", code: "I_REPORT_DRIFT", args: { drift_sec: -3.2 } },
    ]);
    expect(s.job.autoFixes).toEqual(["W_VFR_CONFORMED"]);
    expect(s.job.warnings.map((w) => w.code)).toEqual(["W_LOW_RAM", "W_ASSET_MISSING"]);
    expect(s.job.driftSec).toBe(-3.2);
  });

  it("a job error fails the job; a command error is only a toast", () => {
    const failed = run([{ type: "job_accepted", job: "j", stages: [], memory_tier: "low", warnings: [] },
      { type: "error", job: "j", stage: "export", code: "E_OUTPUT_LOCKED", he_message: "נעול", retryable: true, details: {} }]);
    expect(failed.job.status).toBe("failed");
    expect(failed.job.stages.export.status).toBe("failed");
    expect(failed.job.error?.retryable).toBe(true);
    const toast = run([{ type: "error", job: null, code: "E_BUSY", he_message: "עסוק", retryable: true, details: {} }]);
    expect(toast.job.status).toBe("idle");
    expect(toast.lastError?.code).toBe("E_BUSY");
  });

  it("scan and cache cleanup replace the project in place", () => {
    const p = (cache: number) => ({ dir: "d", display_name: "x", cache_bytes: cache, total_bytes: 100, inputs: [], outputs: [] });
    const s = run([{ type: "projects", root: "r", items: [p(50)] }, { type: "cache_cleaned", freed_bytes: 50, summary: p(0) }]);
    expect(s.projects).toHaveLength(1);
    expect(s.projects[0]!.cache_bytes).toBe(0);
    expect(s.lastCleaned).toEqual({ dir: "d", freed: 50 });
  });

  it("model list and model test events land per provider", () => {
    const s = run([{ type: "models", provider: "gemini", items: [{ id: "gemini-3.8-flash", display_name: "F", input_token_limit: 1, output_token_limit: 2 }] },
      { type: "model_test", provider: "gemini", model_id: "gemini-3.8-flash", ok: true, latency_ms: 780, error_code: null, message_he: "המודל זמין ותקין (780ms)" }]);
    expect(s.models["gemini"]).toHaveLength(1);
    expect((s.modelTest["gemini"] as { ok: boolean }).ok).toBe(true);
  });

  it("an engine crash during a job becomes a resumable failure", () => {
    const running = { ...initialData(), job: { ...blankJob(), status: "running" as const } };
    const s = engineDown(running, "crashed", "C:/logs/engine.log");
    expect(s.engine.health).toBe("down");
    expect(s.job.status).toBe("failed");
    expect(s.job.error).toMatchObject({ retryable: true });

    const syncing = { ...initialData(), intel: { re: "intel-1", status: null, running: true, text: "מעבד...", done: null, file: null, error: null } };
    const s2 = engineDown(syncing, "crashed", null);
    expect(s2.intel.running).toBe(false);
    expect(s2.intel.re).toBeNull();
    expect(s2.intel.error).toMatchObject({ code: "E_ENGINE_DOWN" });
  });

  it("ignores unknown stages and heartbeat does not count as activity", () => {
    const s = run([{ type: "stage", stage: "bogus", status: "started" }, { type: "heartbeat", rss_mb: 10 }]);
    expect(s.job.status).toBe("idle");
    expect(s.job.rssMb).toBe(10);
    expect(s.rawEvents).toBe(1);
  });
});

describe("live thoughts and the auto model", () => {
  it("keeps the latest thought and the active free model", () => {
    const s = run([
      { type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] },
      { type: "live_thought", job: "j", stage: "transcribe", text_he: "מתמלל (חתיכה 4/12): ״שלום״" },
      { type: "live_thought", job: "j", stage: "decide", text_he: "סורק חלון 3/12 (18:00–36:00)" },
      { type: "log", job: "j", level: "info", code: "I_AUTO_MODEL", args: { model: "gemini-3.8-flash" } },
    ]);
    expect(s.job.thought).toBe("סורק חלון 3/12 (18:00–36:00)");
    expect(s.job.autoModel).toBe("gemini-3.8-flash");
  });

  it("a progress event carries the active model, so a fallback model shows at once", () => {
    const s = run([
      { type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] },
      { type: "progress", job: "j", stage: "decide", percent: 30, eta_sec: null, rss_mb: null, detail_code: null, detail_args: {}, model: "gemma-4-31b-it" },
      { type: "progress", job: "j", stage: "decide", percent: 31, eta_sec: null, rss_mb: null, detail_code: null, detail_args: {} },
    ]);
    expect(s.job.autoModel).toBe("gemma-4-31b-it");
  });

  it("tracks full_auto_setup progress, completion, cancellation, error, and engineDown", () => {
    const steps = defaultAutoSetupSteps();
    const prog = run([
      {
        type: "auto_setup_progress", re: "setup-1", step: "model", step_index: 2, total_steps: 4,
        text_he: "מוריד מודל תמלול (50%)…", done_bytes: 500, total_bytes: 1000,
        steps: steps.map((st) => (st.id === "cleanup" ? { ...st, status: "done", detail_he: "נוקה" } : st.id === "model" ? { ...st, status: "running" } : st)),
      },
    ]);
    expect(prog.autoSetup).toMatchObject({ re: "setup-1", running: true, step: "model", stepIndex: 2, doneBytes: 500, totalBytes: 1000 });

    const done = reduce(prog, ev({
      type: "auto_setup_done", re: "setup-1", ok: true, he_message: "הושלם",
      steps: steps.map((st) => ({ ...st, status: st.id === "insights" ? "skipped" : "done" })),
      ai_skipped_no_key: true, warnings: ["W_AI_SKIPPED_NO_KEY"],
    }));
    expect(done.autoSetup.running).toBe(false);
    expect(done.autoSetup.done?.ai_skipped_no_key).toBe(true);
    expect(done.autoSetup.error).toBeNull();

    const cancelled = reduce(prog, ev({ type: "error", re: "setup-1", code: "E_CANCELLED", he_message: "בוטל", retryable: false, details: {} }));
    expect(cancelled.autoSetup.running).toBe(false);
    expect(cancelled.autoSetup.error).toBeNull();

    const failed = reduce(prog, ev({ type: "error", re: "setup-1", code: "E_MODEL_DOWNLOAD", he_message: "הורדה נכשלה", retryable: true, details: {} }));
    expect(failed.autoSetup.running).toBe(false);
    expect(failed.autoSetup.error?.code).toBe("E_MODEL_DOWNLOAD");
    expect(failed.autoSetup.steps.find((st) => st.id === "model")?.status).toBe("error");

    const crashed = engineDown(prog, "crashed", null);
    expect(crashed.autoSetup.running).toBe(false);
    expect(crashed.autoSetup.error?.code).toBe("E_ENGINE_DOWN");

    // Standalone download failure/cancel clears incomplete modelDownload so AutoSetupCard does not stay locked
    const standalone = { ...initialData(), modelDownload: { done: 100, total: 1000, file: "model.bin", finished: false } };
    expect(reduce(standalone, ev({ type: "error", job: null, re: "dl-1", code: "E_MODEL_DOWNLOAD", he_message: "נכשל", retryable: true, details: {} })).modelDownload).toBeNull();
    expect(reduce(standalone, ev({ type: "error", job: null, re: null, code: "E_CANCELLED", he_message: "בוטל", retryable: false, details: {} })).modelDownload).toBeNull();
  });
});

describe("live active model", () => {
  it("intelligence_progress and I_AUTO_MODEL update the budget's active model at once", () => {
    const base = { ...initialData(), budget: { cap_ils: 0, spent_ils: 0, usd_to_ils: 3.7, calls: 0, active_model: "gemini-3.8-flash" } } as never;
    const a = reduce(base, { type: "intelligence_progress", text_he: "x", index: 0, total: 0, model: "gemini-4-hydrogen" } as never);
    expect(a.budget?.active_model).toBe("gemini-4-hydrogen");
    const b = reduce(a, { type: "log", level: "info", code: "I_AUTO_MODEL", args: { model: "gemini-3.7-flash" } } as never);
    expect(b.budget?.active_model).toBe("gemini-3.7-flash");
  });
});

describe("live item stage / percent / active model", () => {
  const steps = [{ id: "sync", label_he: "סנכרון", status: "running", detail_he: "" }];
  it("is stored from auto_setup_progress and intelligence_progress, then cleared on done / error", () => {
    const a = reduce(initialData(), { type: "auto_setup_progress", re: "s1", step: "sync", step_index: 3, total_steps: 4, text_he: "x", current_title: "t", item_stage: "מתמלל", item_percent: 65, active_model: "whisper-x", steps } as never);
    expect([a.autoSetup.itemStage, a.autoSetup.itemPercent, a.autoSetup.activeModel]).toEqual(["מתמלל", 65, "whisper-x"]);
    const aDone = reduce(a, { type: "auto_setup_done", ok: true, he_message: "ok", steps } as never);
    expect([aDone.autoSetup.itemStage, aDone.autoSetup.itemPercent, aDone.autoSetup.activeModel]).toEqual([null, null, null]);
    const aErr = reduce(a, { type: "error", job: null, re: "s1", code: "E_CANCELLED", he_message: "בוטל", retryable: false, details: {} } as never);
    expect([aErr.autoSetup.itemStage, aErr.autoSetup.itemPercent, aErr.autoSetup.activeModel]).toEqual([null, null, null]);
    const i = reduce(initialData(), { type: "intelligence_progress", text_he: "x", index: 1, total: 3, item_stage: "מנתח סגנון", item_percent: 40, active_model: "gemini-3.8-flash" } as never);
    expect([i.intel.itemStage, i.intel.itemPercent, i.intel.activeModel]).toEqual(["מנתח סגנון", 40, "gemini-3.8-flash"]);
    const iDone = reduce(i, { type: "intelligence_done", he_message: "ok", up_to_date: false, new: 0, failed: 0, written: [], warnings: [], errors: [] } as never);
    expect([iDone.intel.itemStage, iDone.intel.itemPercent, iDone.intel.activeModel]).toEqual([null, null, null]);
  });
});
