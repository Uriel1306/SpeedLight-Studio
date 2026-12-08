import { describe, expect, it } from "vitest";

import type { Event } from "../types/protocol";
import { blankJob, engineDown, initialData, reduce } from "./reduce";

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
});
