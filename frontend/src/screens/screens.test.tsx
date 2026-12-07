import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { App } from "../App";
import { nav, useApp } from "../stores/app";
import { setupBridge, summary, type MockBridge } from "../test/mockBridge";

let bridge: MockBridge;
const flush = () => act(async () => { await Promise.resolve(); });
const emit = async (e: Record<string, unknown>) => { await act(async () => { bridge.emit(e); }); };

beforeEach(async () => { bridge = await setupBridge(); });

/** A review keep as the engine now sends it: words (10 per second) with 5 offered word boundaries on each side of both edges. */
function kp(id: string, start: number, end: number, confidence = "green", tags: string[] = [], alternatives: unknown[] = []) {
  const ws = Math.round(start * 10), we = Math.round(end * 10);
  const opts = (w: number, t0: number) => Array.from({ length: 11 }, (_, i) => ({ w: w - 5 + i, t: Math.round((t0 + (i - 5) * 0.1) * 10) / 10 })).filter((o) => o.w >= 0);
  return { id, start_sec: start, end_sec: end, confidence, tags, w_start: ws, w_end: we, start_opts: opts(ws, start), end_opts: opts(we, end), alternatives };
}

async function mountWithProject(over: Record<string, unknown> = {}) {
  render(<App />);
  await flush();
  await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
  await emit({ type: "projects", root: "C:/ws", items: [summary(over)] });
}

describe("Hub workspace warnings", () => {
  it("warns when the workspace is inside a cloud-sync folder", async () => {
    await mountWithProject();
    await emit({ type: "workspace_info", path: "C:/Users/x/OneDrive/ws", workspace_id: "w", marker_present: true, created_marker: false, cloud_sync: "OneDrive" });
    expect(screen.getByRole("alert").textContent).toContain("OneDrive");
  });
});

describe("Hub + KISS-1 cleanup", () => {
  it("shows the storage footer and cleans the cache only after confirmation", async () => {
    await mountWithProject();
    const footer = screen.getByTestId("storage-footer");
    expect(footer.textContent).toContain("14.2 GB");
    expect(footer.textContent).toContain("נקה קובצי ביניים (5.8 GB)");
    fireEvent.click(within(footer).getByRole("button", { name: /נקה קובצי ביניים/ }));
    expect(bridge.commands("clean_project_cache")).toHaveLength(0);                     // nothing happens before the confirmation
    expect(footer.textContent).toContain("התמלול והתוצרים נשארים");
    fireEvent.click(within(footer).getByRole("button", { name: "כן, נקה" }));
    await flush();
    expect(bridge.commands("clean_project_cache")).toEqual([expect.objectContaining({ project_dir: "C:/ws/פרק 81" })]);
    await emit({ type: "cache_cleaned", freed_bytes: 5_800_000_000, summary: summary({ cache_bytes: 0, total_bytes: 8_400_000_000 }) });
    expect(screen.getByRole("status").textContent).toContain("5.8 GB");
    expect(screen.getByTestId("storage-footer").textContent).toContain("8.4 GB");
    expect(within(screen.getByTestId("storage-footer")).getByRole("button", { name: /נקה קובצי ביניים/ })).toBeDisabled();
  });

  it("does not offer cleanup while a job holds the project", async () => {
    await mountWithProject({ locked_by: { pid: 4 }, stage: "running", stage_percent: 10 });
    expect(within(screen.getByTestId("storage-footer")).getByRole("button", { name: /נקה קובצי ביניים/ })).toBeDisabled();
  });

  it("opens Shorts_Rationale.md in the read-only viewer", async () => {
    await mountWithProject({ stage: "done", outputs: [{ kind: "shorts_rationale", name: "Shorts_Rationale.md", path: "output/Shorts_Rationale.md", size: 5, mtime: 1 }] });
    fireEvent.click(screen.getByRole("button", { name: "נימוקי הקליפים" }));
    await flush();
    expect(bridge.commands("preview_text")).toEqual([expect.objectContaining({ path: "C:/ws/פרק 81/output/Shorts_Rationale.md" })]);
    await emit({ type: "text", path: "C:/ws/פרק 81/output/Shorts_Rationale.md", content: "# נימוקי בחירת הקליפים\nהוק חזק" });
    expect(screen.getByTestId("viewer-text").textContent).toContain("הוק חזק");
    expect(screen.getByTestId("viewer-text")).toHaveAttribute("dir", "rtl");
    expect(screen.queryByRole("textbox", { name: /viewer/ })).toBeNull();                 // read-only: no editable field
  });
});

describe("Setup + KISS-5", () => {
  it("inherits the previous project's choices and shows the readiness light", async () => {
    localStorage.setItem("ps.setup.C:/ws/פרק 80", JSON.stringify({ mode: "auto", shorts: { min_count: 2, max_count: 4, min_duration_sec: 20, max_duration_sec: 45 } }));
    localStorage.setItem("ps.setup.last", JSON.stringify({ dir: "C:/ws/פרק 80", name: "פרק 80", at: 1 }));
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(screen.getByTestId("inherited").textContent).toContain("פרק 80");
    expect(useApp.getState().choices.mode).toBe("auto");
    expect(screen.getByTestId("readiness").textContent).toContain("🔴");                 // auto mode, no Gemini key
    expect(screen.getByRole("button", { name: "התחלת עיבוד" })).toBeDisabled();
  });

  it("goes green and starts the job with the chosen settings; names a missing asset when red", async () => {
    await mountWithProject({ missing_assets: ["פתיח"] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(screen.getByTestId("readiness").textContent).toBe("🔴 חסר קובץ 'פתיח' שהוזכר בדוח");
    await emit({ type: "project_scan", summary: summary() });
    expect(screen.getByTestId("readiness").textContent).toBe("🟢 הכול מוכן להרצה");
    fireEvent.click(screen.getByRole("button", { name: "התחלת עיבוד" }));
    await flush();
    expect(bridge.commands("start_job")).toEqual([expect.objectContaining({ project_dir: "C:/ws/פרק 81", mode: "rough_cut" })]);
    expect(screen.getByRole("heading", { name: /מעבד/ })).toBeInTheDocument();
  });

  it("the privacy switch is stored per project through the engine", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    fireEvent.click(screen.getByLabelText(/אופליין מלא: שום דבר לא נשלח/));
    await flush();
    expect(bridge.commands("update_project_meta")).toEqual([expect.objectContaining({ allow_cloud: false })]);
  });
});

describe("Live Processing 'Quiet X-Ray' (KISS-3)", () => {
  it("shows per-stage badges, the privacy badge and a collapsed drawer", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); nav.go("processing"); });
    await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] });
    await emit({ type: "stage", job: "j", stage: "ingest", status: "skipped_cached" });
    await emit({ type: "stage", job: "j", stage: "transcribe", status: "started" });
    await emit({ type: "progress", job: "j", stage: "transcribe", percent: 33, eta_sec: 120, detail_code: "asr_chunk", detail_args: { chunk: 4, chunks: 12 }, rss_mb: 900 });
    await emit({ type: "warning", job: "j", code: "W_VFR_CONFORMED", args: {}, severity: "low" });
    await emit({ type: "log", job: "j", level: "info", code: "I_REPORT_DRIFT", args: { drift_sec: 3.2 } });
    expect(within(screen.getByTestId("stage-ingest")).getByText("מהקאש")).toBeInTheDocument();
    expect(within(screen.getByTestId("stage-transcribe")).getByText("רץ (4/12)")).toBeInTheDocument();
    expect(within(screen.getByTestId("stage-export")).getByText("ממתין")).toBeInTheDocument();
    expect(screen.getByTestId("privacy-badge").textContent).toContain("אופליין מלא");
    expect(screen.queryByTestId("xray-drawer")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /מה קורה מאחורה/ }));
    const d = screen.getByTestId("xray-drawer");
    expect(d.textContent).toContain("standard");
    expect(d.textContent).toContain("VFR→CFR");
    expect(d.textContent).toContain("Δt = +3.2");
    await emit({ type: "stage", job: "j", stage: "transcribe", status: "done" });
    expect(within(screen.getByTestId("stage-transcribe")).getByText("הושלם")).toBeInTheDocument();
  });

  it("a crash mid-job shows the crash card and resumes", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); nav.go("processing"); });
    await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "low", warnings: [] });
    await act(async () => { bridge.status({ state: "crashed", exit_code: 1, log_path: "C:/logs/engine.log" }); });
    expect(screen.getByTestId("crash-card").textContent).toContain("ההתקדמות נשמרה");
    expect(screen.getByTestId("error-card").textContent).toContain("המנוע נעצר");
  });
});

describe("Review: 4-metric strip + short rationale (KISS-2/4)", () => {
  it("renders the strip and the one-line rationale under each short", async () => {
    await mountWithProject({ stage: "done", outputs: [{ kind: "master", name: "Full_Podcast_Clean.mp4", path: "output/Full_Podcast_Clean.mp4", size: 1, mtime: 1 }] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await emit({ type: "episode_metrics", project_dir: "C:/ws/פרק 81", metrics: { schema_version: 1, raw_duration_sec: 6840, clean_duration_sec: 5170, saved_sec: 1670,
      saved_percent: 24.4, cut_count: 42, cuts_by_reason: {}, inserts: 0, shorts_count: 6, chapters_count: 5, confidence: { green: 38, yellow: 2, red: 0 }, mode: "auto", run_sec: 144,
      stages: { transcribe: { seconds: 0, cached: true } } } });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 6840, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
      keeps: [kp("K01", 0, 60, "yellow", ["sponsor"]), kp("K02", 70, 90, "green", [])],
      shorts: [{ id: "Short_01", title_he: "הוק", virality: 90, start_sec: 100, end_sec: 140, fit: "in_range", rationale_line: "פתיחה חזקה (ציון 90)" }] });
    expect(screen.getByTestId("metric-time").textContent).toBe("01:54:00 ← 01:26:10 (-24%)");
    expect(screen.getByTestId("metric-counts").textContent).toBe("42 חיתוכים • 6 שורטס");
    expect(screen.getByTestId("metric-health").textContent).toBe("🟢 38 🟡 2 🔴 0");
    expect(screen.getByTestId("metric-run").textContent).toBe("2.4 דק׳ (תמלול מהקאש)");
    expect(screen.getByTestId("rationale-Short_01").textContent).toBe("פתיחה חזקה (ציון 90)");
    fireEvent.click(screen.getByLabelText("לכלול K01"));
    fireEvent.click(screen.getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
    await flush();
    expect(bridge.commands("submit_review")).toEqual([expect.objectContaining({ review: expect.objectContaining({ drop_keeps: ["K01"], drop_shorts: [] }) })]);
    expect(bridge.commands("start_job")).toHaveLength(0);                                   // nothing re-runs before the engine accepted the edits
    await emit({ type: "ack", re: bridge.commands("submit_review")[0]!["id"] });
    await flush();
    expect(bridge.commands("start_job")).toEqual([expect.objectContaining({ from_stage: "review" })]);
  });
});

describe("Live model discovery + real verification (UPGRADE-1)", () => {
  it("lists models from the engine, refreshes on demand, and reports the real test result", async () => {
    bridge.natives["api_key_status"] = () => ({ gemini: true, anthropic: false });
    render(<App />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    await flush();
    expect(bridge.invoked.find((i) => i.cmd === "list_models")?.args).toMatchObject({ provider: "gemini", forceRefresh: false });
    await emit({ type: "models", provider: "gemini", items: [
      { id: "gemini-3.8-flash", display_name: "Gemini 3.8 Flash", input_token_limit: 1048576, output_token_limit: 65536 },
      { id: "gemini-3.8-pro", display_name: "Gemini 3.8 Pro", input_token_limit: 2000000, output_token_limit: 65536 }] });
    const dd = screen.getAllByLabelText("מודל")[0] as HTMLSelectElement;
    expect([...dd.options].map((o) => o.value)).toEqual(["gemini-3.8-flash", "gemini-3.8-pro"]);
    fireEvent.change(dd, { target: { value: "gemini-3.8-pro" } });
    fireEvent.click(screen.getAllByRole("button", { name: "רענן רשימה" })[0]!);
    await flush();
    expect(bridge.invoked.filter((i) => i.cmd === "list_models").pop()?.args).toMatchObject({ forceRefresh: true });
    fireEvent.click(screen.getAllByRole("button", { name: "בדוק מודל נבחר" })[0]!);
    await flush();
    expect(bridge.invoked.find((i) => i.cmd === "test_model")?.args).toMatchObject({ provider: "gemini", modelId: "gemini-3.8-pro" });
    expect(screen.getAllByTestId("model-test-status")[0]!.textContent).toBe("בודק…");
    await emit({ type: "model_test", provider: "gemini", model_id: "gemini-3.8-pro", ok: true, latency_ms: 780, error_code: null, message_he: "המודל זמין ותקין (780ms)" });
    expect(screen.getAllByTestId("model-test-status")[0]!.textContent).toBe("🟢 המודל זמין ותקין (780ms)");
    await emit({ type: "model_test", provider: "gemini", model_id: "gemini-3.8-pro", ok: false, latency_ms: null, error_code: "E_API_RATE_LIMIT", message_he: "חרגתם ממכסת הבקשות. נסו שוב בעוד רגע" });
    expect(screen.getAllByTestId("model-test-status")[0]!.textContent).toContain("🔴 חרגתם ממכסת הבקשות");
  });

  it("a custom model id wins over the list and the key is never echoed back", async () => {
    bridge.natives["api_key_status"] = () => ({ gemini: true, anthropic: false });
    render(<App />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    fireEvent.change(screen.getAllByLabelText("מזהה מודל מותאם")[0]!, { target: { value: "gemini-4-experimental" } });
    fireEvent.change(screen.getAllByLabelText("מפתח API")[0]!, { target: { value: "TYPED-SECRET" } });
    fireEvent.click(screen.getAllByRole("button", { name: "בדוק מודל נבחר" })[0]!);
    await flush();
    const call = bridge.invoked.find((i) => i.cmd === "test_model")!;
    expect(call.args).toMatchObject({ modelId: "gemini-4-experimental", apiKey: "TYPED-SECRET" });
    expect(document.body.textContent).not.toContain("TYPED-SECRET");                       // never rendered as text (only inside the password input)
    expect(JSON.stringify(bridge.sent)).not.toContain("TYPED-SECRET");                    // and never travels through engine_send
  });
});

describe("First-run model download", () => {
  it("offers the download on E_MODEL_MISSING, shows progress and finishes", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); nav.go("processing"); });
    await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "low", warnings: [] });
    await emit({ type: "error", job: "j", code: "E_MODEL_MISSING", he_message: "מודל התמלול לא נמצא", stage: "transcribe", retryable: false, details: {} });
    fireEvent.click(screen.getByRole("button", { name: "הורדת מודל התמלול" }));
    await flush();
    expect(bridge.commands("download_model")).toHaveLength(1);
    await emit({ type: "model_download", done_bytes: 500, total_bytes: 1000, file: "model.bin", finished: false });
    expect(screen.getByTestId("model-download").textContent).toContain("model.bin");
    await emit({ type: "model_download", done_bytes: 1000, total_bytes: 1000, file: "", finished: true });
    expect(screen.getByTestId("model-download").textContent).toContain("הורד ואומת");
  });
});

describe("Critic regressions (privacy truth, error surfacing, stale replies)", () => {
  it("the privacy switch always follows project.json, not an inherited or stored copy", async () => {
    localStorage.setItem("ps.setup.C:/ws/other", JSON.stringify({ allowCloud: false, mode: "auto" }));
    localStorage.setItem("ps.setup.last", JSON.stringify({ dir: "C:/ws/other", name: "אחר", at: 1 }));
    await mountWithProject({ allow_cloud: true });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(useApp.getState().choices.allowCloud).toBe(true);
    await emit({ type: "project_scan", summary: summary({ allow_cloud: false }) });
    expect(useApp.getState().choices.allowCloud).toBe(false);
  });

  it("a start_job rejected before any job exists fails the job visibly instead of spinning forever", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await act(async () => { await (await import("../stores/app")).actions.start(); });
    const id = bridge.commands("start_job")[0]!["id"];
    await emit({ type: "error", re: id, code: "E_BUSY", he_message: "עיבוד אחר כבר רץ", retryable: true, details: {} });
    expect(screen.getByTestId("error-card").textContent).toContain("עיבוד אחר כבר רץ");
  });

  it("a rejected submit_review never starts the re-run, and a double click sends one submission", async () => {
    await mountWithProject({ stage: "done", outputs: [{ kind: "master", name: "m.mp4", path: "output/m.mp4", size: 1, mtime: 1 }] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 100, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts: [],
      keeps: [kp("K01", 0, 5, "green", []), kp("K02", 6, 9, "green", [])] });
    fireEvent.click(screen.getByLabelText("לכלול K01"));
    const btn = screen.getByRole("button", { name: "החלת השינויים וייצוא מחדש" });
    fireEvent.click(btn);
    fireEvent.click(btn);
    await flush();
    expect(bridge.commands("submit_review")).toHaveLength(1);
    await emit({ type: "error", re: bridge.commands("submit_review")[0]!["id"], code: "E_INVALID_ARGUMENT", he_message: "ערך לא תקין", retryable: false, details: {} });
    await flush();
    expect(bridge.commands("start_job")).toHaveLength(0);
    expect(screen.getByTestId("toast").textContent).toContain("ערך לא תקין");
  });

  it("reopening a project paused for review returns to Review and lets the user approve without edits", async () => {
    await mountWithProject({ stage: "awaiting_review" });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(useApp.getState().screen).toBe("review");
    expect(useApp.getState().pausedForReview).toBe(true);
    expect(bridge.commands("get_review").length).toBeGreaterThan(0);
  });

  it("a done project loads its own saved choices before a review re-export", async () => {
    localStorage.setItem("ps.setup.C:/ws/פרק 81", JSON.stringify({ mode: "auto" }));
    await mountWithProject({ stage: "done", outputs: [{ kind: "master", name: "m.mp4", path: "output/m.mp4", size: 1, mtime: 1 }] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(useApp.getState().choices.mode).toBe("auto");
  });

  it("a rejected start_job send fails the job instead of leaving it starting", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    bridge.failSends = true;
    await act(async () => { await (await import("../stores/app")).actions.start(); });
    expect(useApp.getState().job.status).toBe("failed");
  });

  it("leaving a screen closes the file viewer", async () => {
    await mountWithProject();
    useApp.setState({ viewer: { path: "x", content: "y" } });
    act(() => nav.go("hub"));
    expect(useApp.getState().viewer).toBeNull();
  });

  it("dropping every keep is blocked", async () => {
    await mountWithProject({ stage: "done", outputs: [{ kind: "master", name: "m.mp4", path: "output/m.mp4", size: 1, mtime: 1 }] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 100, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts: [],
      keeps: [kp("K01", 0, 5, "green", [])] });
    fireEvent.click(screen.getByLabelText("לכלול K01"));
    expect(screen.getByRole("button", { name: "החלת השינויים וייצוא מחדש" })).toBeDisabled();
  });

  it("review_data and previews of another project / an older request are ignored", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/אחר", source_duration_sec: 1, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts: [], keeps: [] });
    expect(useApp.getState().review).toBeNull();
    useApp.getState().preview;
    (await import("../stores/app")).actions.preview(10, 20);
    await emit({ type: "preview_ready", project_dir: "C:/ws/פרק 81", path: "C:/x/old.mp4", src_in: 1, src_out: 5 });
    expect(useApp.getState().preview).toBeNull();
    await emit({ type: "preview_ready", project_dir: "C:/ws/פרק 81", path: "C:/x/new.mp4", src_in: 10, src_out: 20 });
    expect(useApp.getState().preview?.path).toBe("C:/x/new.mp4");
  });

  it("events of an earlier job cannot pollute the current one", async () => {
    await mountWithProject();
    await emit({ type: "job_accepted", job: "new", stages: [], memory_tier: "low", warnings: [] });
    await emit({ type: "stage", job: "old", stage: "transcribe", status: "done" });
    expect(useApp.getState().job.stages.transcribe.status).toBe("pending");
    await emit({ type: "job_done", job: "old", outputs: [], duration_sec: 1 });
    expect(useApp.getState().job.status).toBe("running");
  });

  it("a model-test result is shown only for the model it was run on, and failures clear 'pending'", async () => {
    await mountWithProject();
    await emit({ type: "model_test", provider: "gemini", model_id: "gemini-3.8-pro", ok: true, latency_ms: 780, error_code: null, message_he: "המודל זמין ותקין (780ms)" });
    await act(async () => { nav.go("settings"); });
    await emit({ type: "models", provider: "gemini", items: [{ id: "gemini-3.8-flash", display_name: "Flash", input_token_limit: 1000, output_token_limit: 100 },
                                                           { id: "gemini-3.8-pro", display_name: "Pro", input_token_limit: 1000, output_token_limit: 100 }] });
    expect(screen.queryByText(/המודל זמין ותקין/)).toBeNull();                 // effective model is flash, the result is for pro
    await act(async () => { await (await import("../stores/app")).actions.testModel("gemini", "gemini-3.8-flash"); });
    await emit({ type: "error", re: "tm-x", code: "E_API_KEY_MISSING", he_message: "חסר מפתח", retryable: false, details: {} });
    expect(useApp.getState().modelTest["gemini"]).not.toBe("pending");
  });

  it("pause-for-review stops after decide, opens Review, and 'אישור וייצוא' continues from review", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await act(async () => { (await import("../stores/app")).actions.setChoices({ pauseForReview: true }); });
    await act(async () => { await (await import("../stores/app")).actions.start(); });
    expect(bridge.commands("start_job")[0]).toMatchObject({ until_stage: "decide" });
    await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "low", warnings: [] });
    await emit({ type: "job_done", job: "j", outputs: [], duration_sec: 5 });
    expect(useApp.getState().screen).toBe("review");
    expect(bridge.commands("get_review").length).toBeGreaterThan(0);
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 100, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts: [],
      keeps: [kp("K01", 0, 5, "green", [])] });
    fireEvent.click(screen.getByRole("button", { name: "אישור וייצוא" }));
    await flush();
    await emit({ type: "ack", re: bridge.commands("submit_review")[0]!["id"] });
    await flush();
    expect(bridge.commands("start_job")[1]).toMatchObject({ from_stage: "review" });
    expect(bridge.commands("start_job")[1]!["until_stage"]).toBeUndefined();
  });

  it("the typed API key is never written to localStorage", async () => {
    bridge.natives["api_key_status"] = () => ({ gemini: false, anthropic: false });
    await mountWithProject();
    await act(async () => { nav.go("settings"); });
    fireEvent.change(screen.getAllByLabelText("מפתח API")[0]!, { target: { value: "TYPED-SECRET" } });
    fireEvent.click(screen.getAllByRole("button", { name: "שמירת מפתח" })[0]!);
    await flush();
    expect(JSON.stringify({ ...localStorage })).not.toContain("TYPED-SECRET");
    expect(bridge.invoked.find((i) => i.cmd === "set_api_key")?.args).toMatchObject({ provider: "gemini", key: "TYPED-SECRET" });
  });
});

describe("Review editing: word nudges, alternatives, Short titles", () => {
  async function openReview(keeps: unknown[], shorts: unknown[] = []) {
    await mountWithProject({ stage: "done", outputs: [{ kind: "master", name: "m.mp4", path: "output/m.mp4", size: 1, mtime: 1 }] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 100, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts, keeps });
  }

  it("±1 word moves a boundary, updates the duration live and sends absolute words on submit", async () => {
    await openReview([kp("K01", 0, 5), kp("K02", 6, 9)]);
    expect(screen.getByTestId("dur-K01").textContent).toContain("5.0");
    fireEvent.click(screen.getByLabelText("סיום מילה אחורה K01"));
    expect(screen.getByTestId("dur-K01").textContent).toContain("4.9");
    fireEvent.click(screen.getByLabelText("התחלה מילה קדימה K02"));
    expect(screen.getByTestId("dur-K02").textContent).toContain("2.9");
    fireEvent.click(screen.getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
    await flush();
    const sub = bridge.commands("submit_review")[0]!["review"] as Record<string, unknown>;
    expect(sub["edges"]).toEqual({ K01: { start: 0, end: 49 }, K02: { start: 61, end: 90 } });
  });

  it("a boundary cannot cross its neighbour or leave the offered words", async () => {
    await openReview([kp("K01", 0, 5), kp("K02", 5.1, 9)]);
    expect(screen.getByLabelText("סיום מילה קדימה K01")).toBeDisabled();           // would touch K02's first word
    for (let i = 0; i < 5; i++) fireEvent.click(screen.getByLabelText("סיום מילה אחורה K01"));
    expect(screen.getByLabelText("סיום מילה אחורה K01")).toBeDisabled();           // only 5 words of context are offered
  });

  it("an alternative for an ambiguous boundary can be chosen from the dropdown", async () => {
    const alt = [{ edge: "start", w: 0, t: 0, score: 88, current: true }, { edge: "start", w: 200, t: 20, score: 80, current: false }];
    await openReview([kp("K01", 0, 5, "yellow", [], alt)]);
    fireEvent.change(screen.getByLabelText("חלופות התחלה K01"), { target: { value: "200" } });
    fireEvent.click(screen.getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
    await flush();
    expect(((bridge.commands("submit_review")[0]!["review"] as Record<string, unknown>)["edges"] as Record<string, { start: number }>)["K01"]!.start).toBe(200);
  });

  it("Short titles are editable and submitted; unchanged state does not enable submit", async () => {
    await openReview([kp("K01", 0, 5)], [{ id: "Short_01", title_he: "הוק", virality: 90, start_sec: 0, end_sec: 5, fit: "in_range", rationale_line: "x" }]);
    expect(screen.getByRole("button", { name: "החלת השינויים וייצוא מחדש" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("כותרת Short_01"), { target: { value: "כותרת חדשה" } });
    fireEvent.click(screen.getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
    await flush();
    expect((bridge.commands("submit_review")[0]!["review"] as Record<string, unknown>)["short_titles"]).toEqual({ Short_01: "כותרת חדשה" });
  });

  it("items dropped in an earlier review stay visible and restorable", async () => {
    await mountWithProject({ stage: "done", outputs: [{ kind: "master", name: "m.mp4", path: "output/m.mp4", size: 1, mtime: 1 }] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await emit({ type: "review_data", drop_keeps: ["K02"], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 100, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts: [], keeps: [kp("K01", 0, 5), kp("K02", 6, 9)] });
    expect((screen.getByLabelText("לכלול K02") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(screen.getByLabelText("לכלול K02"));
    fireEvent.click(screen.getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
    await flush();
    expect((bridge.commands("submit_review")[0]!["review"] as Record<string, unknown>)["drop_keeps"]).toEqual([]);
  });
});

describe("branding, live thoughts and click-to-play", () => {
  it("shows the Hebrew brand in the header and the copyright footer", async () => {
    await mountWithProject();
    expect(screen.getByRole("button", { name: "סטודיו במהירות האור" })).toBeInTheDocument();
    expect(screen.getByTestId("app-footer").textContent).toBe("© גוגיאל — כל הזכויות שמורות");
  });

  it("renders the latest live thought as a muted status line while a job runs", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); nav.go("processing"); });
    await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] });
    expect(screen.queryByTestId("live-thought")).toBeNull();
    await emit({ type: "live_thought", job: "j", stage: "transcribe", text_he: "מתמלל (חתיכה 4/12): ״שלום עולם״" });
    expect(screen.getByTestId("live-thought").textContent).toBe("מתמלל (חתיכה 4/12): ״שלום עולם״");
    await emit({ type: "log", job: "j", level: "info", code: "I_AUTO_MODEL", args: { model: "gemini-3.8-flash" } });
    fireEvent.click(screen.getByRole("button", { name: /מה קורה מאחורה/ }));
    expect(screen.getByTestId("xray-drawer").textContent).toContain("gemini-3.8-flash");
  });

  it("clicking a Short card or a keep row asks the engine for that range", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); nav.go("review"); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
      keeps: [kp("K01", 0, 60), kp("K02", 70, 90)],
      shorts: [{ id: "Short_01", title_he: "הוק", virality: 90, start_sec: 100, end_sec: 140, fit: "in_range", rationale_line: "x" }] });
    fireEvent.click(screen.getByTestId("rationale-Short_01"));
    await flush();
    expect(bridge.commands("preview_request").at(-1)).toMatchObject({ src_in: 100, src_out: 140 });
    fireEvent.click(screen.getByLabelText("נגן K02").closest("li")!);
    await flush();
    expect(bridge.commands("preview_request").at(-1)).toMatchObject({ src_in: 70, src_out: 90 });
  });
});

describe("audit: Review shows Hebrew labels and the audio-sync warning", () => {
  it("translates tags and marker categories and surfaces W_AUDIO_SYNC_LOW", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); nav.go("review"); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 100, unresolved_lines: 0, drift_sec: 0, chapters: [],
      markers: [{ category: "SPONSOR", at_sec: 5, note: "x" }], sponsor_blocks: [], shorts: [], keeps: [kp("K01", 0, 5, "green", ["sponsor", "both_frames"])], warnings: ["W_AUDIO_SYNC_LOW"] });
    const keeps = screen.getByTestId("keeps").textContent!;
    expect(keeps).toContain("חסות · בשני הפריימים");
    expect(keeps).not.toContain("both_frames");
    expect(screen.getByText("חסות", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByTestId("sync-warning").textContent).toContain("סנכרון");
  });
});

describe("Editor customisation form", () => {
  it("prefills from the persona, sends only whitelisted dotted fields, and shows the read-only engine contract", async () => {
    render(<App />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    await emit({ type: "persona", yaml_text: "x", is_default: false, errors: [], parsed: {
      show: { name: "למי אכפת" }, audience: "יזמים", pacing: "fast", red_lines: ["בלי פוליטיקה"],
      shorts: { hook_rules: ["שאלה בפתיחה"] }, editor_profile: { pacing: "מהיר", humor_tolerance: "high", tangent_strictness: "strict", hook_style: "טענה חריפה", conventions: ["פתיח קבוע"] } } });
    const form = screen.getByTestId("editor-form");
    expect(form.textContent).toContain("התאמה אישית של העורכת");
    expect(form.textContent).toContain("למי אכפת");
    expect((screen.getByLabelText("קהל יעד") as HTMLInputElement).value).toBe("יזמים");
    fireEvent.change(screen.getByLabelText("קווים אדומים"), { target: { value: "בלי פוליטיקה\n\n  בלי דת  " } });
    fireEvent.change(screen.getByLabelText("סובלנות להומור"), { target: { value: "low" } });
    fireEvent.click(screen.getByRole("button", { name: "שמירת ההתאמה" }));
    await flush();
    const sent = bridge.sent.filter((c) => c["type"] === "patch_persona").pop() as { fields: Record<string, unknown> };
    expect(sent.fields["red_lines"]).toEqual(["בלי פוליטיקה", "בלי דת"]);
    expect(sent.fields["editor_profile.humor_tolerance"]).toBe("low");
    expect(sent.fields["shorts.hook_rules"]).toEqual(["שאלה בפתיחה"]);
    expect(Object.keys(sent.fields).every((k) => !k.startsWith("llm") && !k.startsWith("sponsors") && !k.startsWith("cleanup"))).toBe(true);
    expect(screen.getByTestId("engine-contract").textContent).toContain("חוזה המנוע (לא ניתן לעריכה)");
    expect(within(screen.getByTestId("engine-contract")).queryAllByRole("textbox")).toHaveLength(0);
  });
});

describe("Shorts library (global)", () => {
  const item = { id: "short_001", display_name: "פתיח חזק", is_good: true, duration_sec: 42, platform: "tiktok", hook: "אתם לא תאמינו", why_it_worked: "שאלה בשנייה הראשונה", why_it_failed: "" };
  async function open() {
    render(<App />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    await flush();
    await emit({ type: "short_examples", items: [item], library_dir: "C:/app/profiles/shorts_library" });
  }
  const sent = (t: string) => bridge.sent.filter((c) => c["type"] === t);

  it("lists the saved Shorts and edits name/reason/verdict, deletes after confirmation, and previews through the player", async () => {
    await open();
    expect(sent("list_short_examples")).toHaveLength(1);
    expect(bridge.invoked.find((i) => i.cmd === "allow_shorts_library")?.args).toMatchObject({ path: "C:/app/profiles/shorts_library" });
    const card = screen.getByTestId("lib-short_001");
    expect(card.textContent).toContain("👍 שורט טוב");
    expect(card.textContent).toContain("אתם לא תאמינו");
    const nameInput = screen.getByLabelText("שם short_001") as HTMLInputElement;
    fireEvent.change(nameInput, { target: { value: "שם חדש" } });
    fireEvent.blur(nameInput);
    fireEvent.change(screen.getByLabelText("סיבה short_001"), { target: { value: "קצר וחד" } });
    fireEvent.blur(screen.getByLabelText("סיבה short_001"));
    fireEvent.click(screen.getByRole("button", { name: "החלפה לפחות טוב short_001" }));
    await flush();
    const ups = sent("update_short_example").map((c) => c["fields"]);
    expect(ups).toEqual([{ display_name: "שם חדש" }, { reason: "קצר וחד" }, { is_good: false }]);
    fireEvent.click(screen.getByRole("button", { name: "נגן short_001" }));
    await flush();
    expect(screen.getByTestId("output-player")).toBeInTheDocument();
    const confirm = window.confirm;
    window.confirm = () => false;
    fireEvent.click(screen.getByRole("button", { name: "מחיקה short_001" }));
    expect(sent("delete_short_example")).toHaveLength(0);
    window.confirm = () => true;
    fireEvent.click(screen.getByRole("button", { name: "מחיקה short_001" }));
    window.confirm = confirm;
    await flush();
    expect(sent("delete_short_example")[0]).toMatchObject({ short_id: "short_001" });
  });

  it("imports URLs and local paths with the chosen verdict, shows progress, failures, and adds suggested rules in one click", async () => {
    bridge.natives["pick_videos"] = () => ["C:/clips/א.mp4"];
    await open();
    fireEvent.change(screen.getByLabelText("קישורים או נתיבי קבצים"), { target: { value: "https://vt.tiktok.com/ZSsTXmYpe/\n\n" } });
    fireEvent.click(screen.getByRole("button", { name: "בחירת קובצי MP4" }));
    await flush();
    expect((screen.getByLabelText("קישורים או נתיבי קבצים") as HTMLTextAreaElement).value).toBe("https://vt.tiktok.com/ZSsTXmYpe/\nC:/clips/א.mp4");
    fireEvent.click(screen.getByRole("radio", { name: "👎 פחות טוב" }));
    fireEvent.click(screen.getByLabelText("נסח תובנות אוטומטית עם AI"));
    fireEvent.click(screen.getByRole("button", { name: "ייבא ושמור לספרייה" }));
    await flush();
    const cmd = sent("import_short_examples")[0] as { items: Record<string, unknown>[]; analyze_with_ai: boolean };
    expect(cmd.analyze_with_ai).toBe(true);
    expect(cmd.items).toEqual([{ source: "https://vt.tiktok.com/ZSsTXmYpe/", is_good: false }, { source: "C:/clips/א.mp4", is_good: false }]);
    await emit({ type: "short_import_progress", index: 1, total: 2, text_he: "מייבא שורט 1 מתוך 2…" });
    expect(screen.getByTestId("lib-progress").textContent).toBe("מייבא שורט 1 מתוך 2…");
    await emit({ type: "short_import_done", imported: ["short_002"], suggested_rules: ["פתחו בשאלה", "בלי הקדמות"],
                 failed: [{ source: "https://vt.tiktok.com/ZSsTXmYpe/", code: "E_DOWNLOAD_BLOCKED", he_message: "ההורדה נכשלה או נחסמה" }] });
    expect(screen.getByTestId("lib-failed").textContent).toContain("ההורדה נכשלה או נחסמה");
    await emit({ type: "persona", yaml_text: "x", is_default: false, errors: [], parsed: { show: { name: "למי אכפת" }, shorts: { hook_rules: ["כלל קיים"] } } });
    fireEvent.click(screen.getByRole("button", { name: "הוסף לחוקי השורטס שלי" }));
    await flush();
    expect((sent("patch_persona").pop() as { fields: Record<string, unknown> }).fields["shorts.hook_rules"]).toEqual(["כלל קיים", "פתחו בשאלה", "בלי הקדמות"]);
  });

  it("a single source can be named; the import button is disabled while nothing is entered", async () => {
    await open();
    expect((screen.getByRole("button", { name: "ייבא ושמור לספרייה" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("קישורים או נתיבי קבצים"), { target: { value: "C:/a.mp4" } });
    fireEvent.change(screen.getByLabelText("שם לשורט (אופציונלי)"), { target: { value: "  הדגמה " } });
    fireEvent.click(screen.getByRole("button", { name: "ייבא ושמור לספרייה" }));
    await flush();
    expect((sent("import_short_examples")[0] as { items: unknown[] }).items).toEqual([{ source: "C:/a.mp4", is_good: true, display_name: "הדגמה" }]);
  });
});
