import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { TransportError } from "../engine";
import { actions, nav, probe, useApp } from "../stores/app";
import { setupBridge, summary, type MockBridge } from "../test/mockBridge";

let bridge: MockBridge;
const flush = () => act(async () => { await Promise.resolve(); });
const emit = async (e: Record<string, unknown>) => {
  await act(async () => { bridge.emit(e); });
  if (e["type"] === "review_data") {                                         // a finished export hides the keeps panel behind a toggle: open it for the editing tests
    const t = screen.queryByRole("button", { name: "ערוך קטעים וייצא מחדש" });
    if (t && t.getAttribute("aria-pressed") !== "true") await act(async () => { fireEvent.click(t); });
  }
};

beforeEach(async () => { bridge = await setupBridge(); });

/** A review keep as the engine now sends it: words (10 per second) with 5 offered word boundaries on each side of both edges. */
function kp(id: string, start: number, end: number, confidence = "green", tags: string[] = [], alternatives: unknown[] = []) {
  const ws = Math.round(start * 10), we = Math.round(end * 10);
  const opts = (w: number, t0: number) => Array.from({ length: 11 }, (_, i) => ({ w: w - 5 + i, t: Math.round((t0 + (i - 5) * 0.1) * 10) / 10 })).filter((o) => o.w >= 0);
  return { id, start_sec: start, end_sec: end, confidence, tags, w_start: ws, w_end: we, start_opts: opts(ws, start), end_opts: opts(we, end), alternatives };
}

async function mountWithProject(over: Record<string, unknown> = {}) {
  render(<App splash={false} />);
  await flush();
  await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
  await emit({ type: "projects", root: "C:/ws", items: [summary(over)] });
}

/** Free-only routing is derived now: a paid Gemini key + a cap above ₪0 is what opens the manual model picker / paid routing. */
const PAID_KEY_STATUS = { gemini: true, anthropic: false, gemini_keys: [{ id: "p", tier: "paid" as const, label: "", last4: "9999" }] };
const withPaidRouting = (cap: number | null = 50) => act(async () => { useApp.setState((s) => ({ ...s, keys: PAID_KEY_STATUS, budget: { ...(s.budget ?? {}), cap_ils: cap } as never })); });

describe("Hub workspace warnings", () => {
  it("warns softly when the workspace is inside a cloud-sync folder without blocking, and persists dismissal per workspace", async () => {
    await mountWithProject();
    await emit({ type: "workspace_info", path: "C:/Users/x/OneDrive/ws", workspace_id: "w", marker_present: true, created_marker: false, cloud_sync: "OneDrive" });
    expect(screen.getByRole("alert").textContent).toContain("OneDrive");
    expect(screen.getByRole("button", { name: "+ פתיחת פרויקט חדש" })).not.toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "הסתר התראה" }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(JSON.parse(window.localStorage.getItem("ps.dismissedCloudSync") || "[]")).toEqual(["C:/Users/x/OneDrive/ws"]);

    // Navigating away and back keeps the notice dismissed for the same workspace
    await act(async () => { nav.go("settings"); });
    await act(async () => { nav.go("hub"); });
    expect(screen.queryByRole("alert")).toBeNull();

    // A different cloud-sync workspace path still shows the notice
    await emit({ type: "workspace_info", path: "C:/Users/x/OneDrive/other", workspace_id: "w2", marker_present: true, created_marker: false, cloud_sync: "OneDrive" });
    expect(screen.getByRole("alert").textContent).toContain("OneDrive");
  });

  it("cleans quotes and BiDi marks in manual Hub connect and clears stale E_WORKSPACE_NOT_FOUND on success", async () => {
    await mountWithProject();
    await emit({ type: "error", job: null, re: "ws-manual", code: "E_WORKSPACE_NOT_FOUND", he_message: "תיקיית סביבת העבודה לא נמצאה", retryable: true, details: {} });
    expect(screen.getByTestId("toast").textContent).toContain("תיקיית סביבת העבודה לא נמצאה");

    const pathInput = screen.getByLabelText("נתיב תיקיית עבודה");
    fireEvent.change(pathInput, { target: { value: '\u202a"C:\\Users\\עוזר\\OneDrive\\פרויקטים"\u200f' } });
    fireEvent.click(screen.getByRole("button", { name: "חיבור" }));
    await flush();
    expect(bridge.commands("workspace_connect").at(-1)).toMatchObject({ path: "C:\\Users\\עוזר\\OneDrive\\פרויקטים", create_marker: true });
    expect(screen.queryByTestId("toast")).toBeNull();

    await emit({ type: "workspace_info", path: "C:/Users/עוזר/OneDrive/פרויקטים", workspace_id: "w3", marker_present: true, created_marker: false, cloud_sync: "OneDrive" });
    expect(useApp.getState().lastError).toBeNull();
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

  it("gates project deletion behind the in-app confirmation (cancel / Escape / backdrop = no IPC, confirm = once)", async () => {
    await mountWithProject();
    const open = () => fireEvent.click(screen.getByRole("button", { name: /מחיקת/ }));
    open();
    const dlg = screen.getByRole("dialog");
    expect(dlg.getAttribute("aria-modal")).toBe("true");
    expect(dlg.textContent).toContain("פרק 81");
    expect(bridge.commands("delete_project")).toHaveLength(0);
    expect(document.activeElement).toBe(within(dlg).getByRole("button", { name: "ביטול" }));
    fireEvent.click(within(dlg).getByRole("button", { name: "ביטול" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    open();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    open();
    fireEvent.click(screen.getByRole("dialog"));                                        // backdrop
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(bridge.commands("delete_project")).toHaveLength(0);
    open();
    fireEvent.click(screen.getByRole("button", { name: "מחק פרויקט" }));
    await flush();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(bridge.commands("delete_project")).toEqual([expect.objectContaining({ project_dir: "C:/ws/פרק 81" })]);
    await emit({ type: "project_deleted", project_dir: "C:/ws/פרק 81", freed_bytes: 1 });
    expect(screen.queryByTestId("project-card")).toBeNull();
  });

  it("shows the active background task on every screen and stops it from the top bar", async () => {
    await mountWithProject();
    expect(screen.queryByTestId("active-task")).toBeNull();
    await act(async () => { useApp.setState((s) => ({ ...s, intel: { ...s.intel, running: true, text: "מסנכרן", currentTitle: "סרטון א", itemStage: "תמלול", itemPercent: 40, activeModel: "gemini-x" } })); });
    for (const scr of ["hub", "settings", "learning"] as const) {
      await act(async () => { nav.go(scr); });
      const pill = screen.getByTestId("active-task");
      expect(pill.textContent).toContain("סרטון א");
      expect(pill.textContent).toContain("40%");
      expect(pill.textContent).toContain("gemini-x");
    }
    fireEvent.click(screen.getByTestId("active-task-cancel"));
    await flush();
    expect(bridge.commands("cancel")).toHaveLength(1);
    await emit({ type: "error", job: null, re: null, code: "E_CANCELLED", he_message: "בוטל", retryable: false, details: {} });
    expect(screen.queryByTestId("active-task")).toBeNull();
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
    expect(within(screen.getByTestId("setup-actions")).getByRole("button", { name: "התחלת עיבוד" })).toBeDisabled();
  });

  it("goes green and starts the job with the chosen settings; names a missing asset when red", async () => {
    await mountWithProject({ missing_assets: ["פתיח"] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(screen.getByTestId("readiness").textContent).toBe("🔴 חסר קובץ 'פתיח' שהוזכר בדוח");
    await emit({ type: "project_scan", summary: summary() });
    act(() => useApp.setState({ keys: { gemini: true, anthropic: false } }));
    expect(screen.getByTestId("readiness").textContent).toBe("🟢 הכול מוכן להרצה");
    fireEvent.click(within(screen.getByTestId("setup-actions")).getByRole("button", { name: "התחלת עיבוד" }));
    await flush();
    expect(bridge.commands("start_job")).toEqual([expect.objectContaining({ project_dir: "C:/ws/פרק 81", mode: "auto", until_stage: "decide" })]);   // AI auto-edit, human review before the export
    expect(screen.getByRole("heading", { name: /מעבד/ })).toBeInTheDocument();
  });

  it("the start button is also last in the header (top-left in RTL): same label, same disabled state, same start", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    act(() => useApp.setState({ keys: { gemini: false, anthropic: false } }));
    const both = () => screen.getAllByRole("button", { name: "התחלת עיבוד" });
    expect(both()).toHaveLength(2);
    both().forEach((b) => expect(b).toBeDisabled());
    act(() => useApp.setState({ keys: { gemini: true, anthropic: false } }));
    both().forEach((b) => expect(b).toBeEnabled());
    const top = both().find((b) => !screen.getByTestId("setup-actions").contains(b))!;
    expect(top.previousElementSibling!.textContent).toBe("חזרה לפרויקטים");
    expect(top.nextElementSibling).toBeNull();
    fireEvent.click(top);
    await flush();
    expect(bridge.commands("start_job")).toEqual([expect.objectContaining({ until_stage: "decide" })]);
  });

  it("is ONE flow: no mode, offline or pause-for-review controls, and Shorts on by default", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(screen.getAllByRole("radio").map((r) => r.getAttribute("name"))).toEqual(["episode-length", "episode-length"]);      // the only choice of its kind
    expect(screen.queryByText(/Rough-Cut/)).toBeNull();
    expect(screen.queryByLabelText(/אופליין מלא/)).toBeNull();
    expect(screen.queryByLabelText(/עצירה לבדיקה אנושית/)).toBeNull();
    expect(useApp.getState().choices).toMatchObject({ mode: "auto", allowCloud: true, pauseForReview: true, shortsOn: true });
    expect(screen.getByRole("heading", { name: /הגדרת פרק/ })).toBeInTheDocument();
  });

  it("an older offline project is never switched to the cloud silently: a banner asks, one click consents", async () => {
    await mountWithProject({ allow_cloud: false });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(bridge.commands("update_project_meta")).toEqual([]);
    expect(useApp.getState().choices.allowCloud).toBe(false);
    fireEvent.click(within(screen.getByTestId("offline-banner")).getByRole("button", { name: "אישור שליחת טקסט ל-AI" }));
    await flush();
    expect(bridge.commands("update_project_meta")).toEqual([expect.objectContaining({ allow_cloud: true })]);
  });

  it("Shorts count and length are numeric steppers (not sliders) that keep min <= max and a 10 s gap", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(document.querySelector("input[type=range]")).toBeNull();
    const maxCount = screen.getByLabelText("כמות שורטס לפרק: מקסימום") as HTMLInputElement;
    expect(maxCount.type).toBe("number");
    expect(maxCount.className).toContain("tabular-nums");
    fireEvent.change(maxCount, { target: { value: "12" } });
    expect(useApp.getState().choices.shorts.max_count).toBe(12);
    fireEvent.change(screen.getByLabelText("כמות שורטס לפרק: מינימום"), { target: { value: "13" } });      // above the max: refused
    expect(useApp.getState().choices.shorts.min_count).toBe(3);
    fireEvent.change(screen.getByLabelText("אורך שורט: מקסימום"), { target: { value: "35" } });            // gap of 5 s: refused
    expect(useApp.getState().choices.shorts.max_duration_sec).toBe(95);
    fireEvent.change(screen.getByLabelText("אורך שורט: מקסימום"), { target: { value: "90" } });
    expect(useApp.getState().choices.shorts.max_duration_sec).toBe(90);
    fireEvent.blur(maxCount);
  });

  it("picks a raw video from anywhere with the native dialog, copies it into input with live progress, then selects it", async () => {
    await mountWithProject({ inputs: [] });
    bridge.natives["pick_videos"] = () => ["D:/raw/הקלטה.mp4"];
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    expect(screen.getByText(/עדיין לא נבחר וידאו/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "בחירת קובץ וידאו מהמחשב" }));
    await flush();
    expect(bridge.commands("import_input_video")).toEqual([expect.objectContaining({ project_dir: "C:/ws/פרק 81", source: "D:/raw/הקלטה.mp4" })]);
    await emit({ type: "input_copy_progress", re: useApp.getState().inputCopy!.re, project_dir: "C:/ws/פרק 81", name: "הקלטה.mp4", copied_bytes: 50, total_bytes: 200 });
    expect(screen.getByTestId("copy-progress").textContent).toContain("הקלטה.mp4");
    expect(screen.getByTestId("copy-progress").textContent).toContain("25%");
    expect(within(screen.getByTestId("setup-actions")).getByRole("button", { name: "התחלת עיבוד" })).toBeDisabled();
    await emit({ type: "input_copied", project_dir: "C:/ws/פרק 81", path: "input/הקלטה.mp4", already_inside: false, summary: summary({ inputs: [{ kind: "video", name: "הקלטה.mp4", path: "input/הקלטה.mp4", size: 200, mtime: 1, settled: true }] }) });
    expect(screen.queryByTestId("copy-progress")).toBeNull();
    expect(bridge.commands("select_inputs")).toEqual([expect.objectContaining({ video: ["input/הקלטה.mp4"] })]);
    expect(screen.getByText("הקלטה.mp4")).toBeInTheDocument();
  });

  it("a pasted path goes through the same copy; a refused copy (full disk) clears the progress and says why", async () => {
    await mountWithProject({ inputs: [] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    fireEvent.change(screen.getByLabelText("נתיב לקובץ וידאו"), { target: { value: '"E:/big/ep.mp4"' } });
    fireEvent.click(screen.getByRole("button", { name: "הוספה" }));
    await flush();
    expect(bridge.commands("import_input_video")).toEqual([expect.objectContaining({ source: "E:/big/ep.mp4" })]);
    expect(useApp.getState().inputCopy).not.toBeNull();
    await emit({ type: "error", re: useApp.getState().inputCopy!.re, code: "E_DISK_SPACE", he_message: "אין מספיק מקום פנוי בדיסק", retryable: false });
    expect(useApp.getState().inputCopy).toBeNull();
    expect(useApp.getState().lastError?.code).toBe("E_DISK_SPACE");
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
    expect(screen.getByTestId("privacy-badge").textContent).toContain("טקסט בלבד");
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
    fireEvent.click(screen.getByLabelText("לכלול K01"));
    expect(screen.queryByTestId("rationale-Short_01")).toBeNull();                           // the full episode is selected first
    fireEvent.click(screen.getByTestId("playlist-Short_01"));
    expect(screen.getByTestId("rationale-Short_01").textContent).toBe("פתיחה חזקה (ציון 90)");
    fireEvent.click(within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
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
    render(<App splash={false} />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    await withPaidRouting();      // the manual picker needs a paid key and a cap above ₪0 (free-only is derived)
    await flush();
    expect(bridge.invoked.find((i) => i.cmd === "list_models")?.args).toMatchObject({ provider: "gemini", forceRefresh: false });
    await emit({ type: "models", provider: "gemini", items: [
      { id: "gemini-3.8-flash", display_name: "Gemini 3.8 Flash", input_token_limit: 1048576, output_token_limit: 65536 },
      { id: "gemini-3.8-pro", display_name: "Gemini 3.8 Pro", input_token_limit: 2000000, output_token_limit: 65536 }] });
    const dd = screen.getAllByLabelText("מודל")[0] as HTMLSelectElement;
    expect([...dd.options].map((o) => o.value)).toEqual(["gemini-3.8-flash", "gemini-3.8-pro"]);
    fireEvent.change(dd, { target: { value: "gemini-3.8-pro" } });
    fireEvent.click(screen.getAllByRole("button", { name: "בדוק זמינות מחדש" })[0]!);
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
    render(<App splash={false} />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    await withPaidRouting();      // the manual picker needs a paid key and a cap above ₪0 (free-only is derived)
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
    // the stale red banner is gone and a primary "start now" button resumes the run
    expect(screen.queryByTestId("error-card")).toBeNull();
    expect(useApp.getState().job.error).toBeNull();
    const before = bridge.commands("start_job").length;
    fireEvent.click(screen.getByRole("button", { name: "התחל עיבוד עכשיו" }));
    await flush();
    expect(bridge.commands("start_job")).toHaveLength(before + 1);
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
    const btn = within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" });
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
    expect(within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" })).toBeDisabled();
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

  it("the retired gemini-4-argon is neither pre-selected nor offered, unless explicitly saved", async () => {
    await mountWithProject();
    await act(async () => { nav.go("settings"); });
    await withPaidRouting();
    await flush();
    await emit({ type: "models", provider: "gemini", items: [{ id: "gemini-4-argon", display_name: "Argon", input_token_limit: 1000, output_token_limit: 100 },
                                                           { id: "gemini-4-helium", display_name: "Helium", input_token_limit: 1000, output_token_limit: 100 }] });
    const sel = screen.getAllByTestId("model-select")[0] as HTMLSelectElement;
    expect([...sel.options].map((o) => o.value)).toEqual(["gemini-4-helium"]);
    expect(sel.value).not.toBe("gemini-4-argon");
    await act(async () => { (await import("../stores/app")).actions.setChoices({ model: "gemini-4-argon" }); });
    expect([...(screen.getAllByTestId("model-select")[0] as HTMLSelectElement).options].map((o) => o.value)).toContain("gemini-4-argon");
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

  it("pause-for-review stops after decide, opens Review, and 'אשר וייצא סופית' continues from review", async () => {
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
    fireEvent.click(within(screen.getByTestId("review-actions")).getByRole("button", { name: "אשר וייצא סופית" }));
    await flush();
    await emit({ type: "ack", re: bridge.commands("submit_review")[0]!["id"] });
    await flush();
    expect(bridge.commands("start_job")[1]).toMatchObject({ from_stage: "review" });
    expect(bridge.commands("start_job")[1]!["until_stage"]).toBeUndefined();
  });

  describe("Gemini key list (Settings)", () => {
    const openSettings = async (status: Record<string, unknown> = { gemini: false, anthropic: false }, cap: number | null = 50) => {
      bridge.natives["api_key_status"] = () => status;
      await mountWithProject();
      await act(async () => { nav.go("settings"); });
      await act(async () => { useApp.setState((s) => ({ ...s, budget: { ...(s.budget ?? {}), cap_ils: cap } as never })); });
      await flush();
    };
    const add = () => fireEvent.click(screen.getAllByRole("button", { name: "+ הוסף מפתח API" })[0]!);
    const rows = () => screen.getAllByTestId("gemini-key-row");

    it("adds a free row by default, deletes it, and shows the helper note", async () => {
      await openSettings();
      expect(screen.queryAllByTestId("gemini-key-row")).toHaveLength(0);
      add();
      expect(rows()).toHaveLength(1);
      expect((within(rows()[0]!).getByLabelText("סוג מפתח") as HTMLSelectElement).value).toBe("free");
      expect(screen.getAllByTestId("gemini-keys-note")[0]!.textContent).toContain("כל מפתח חינמי צריך להיות מפרויקט נפרד");
      fireEvent.click(within(rows()[0]!).getByRole("button", { name: "מחיקת מפתח" }));
      expect(screen.queryAllByTestId("gemini-key-row")).toHaveLength(0);
    });

    it("blocks an empty new key and a duplicate key with inline Hebrew errors", async () => {
      await openSettings();
      add();
      fireEvent.change(within(rows()[0]!).getByLabelText("מפתח API"), { target: { value: "  " } });
      expect(within(rows()[0]!).getByRole("alert").textContent).toBe("הזינו מפתח API או מחקו את השורה");
      expect((screen.getAllByRole("button", { name: "שמירת מפתחות" })[0] as HTMLButtonElement).disabled).toBe(true);
      add();
      fireEvent.change(within(rows()[0]!).getByLabelText("מפתח API"), { target: { value: "AIza-same" } });
      fireEvent.change(within(rows()[1]!).getByLabelText("מפתח API"), { target: { value: " AIza-same " } });
      expect(within(rows()[1]!).getByRole("alert").textContent).toBe("המפתח הזה כבר הוזן בשורה אחרת");
      expect((screen.getAllByRole("button", { name: "שמירת מפתחות" })[0] as HTMLButtonElement).disabled).toBe(true);
      expect(bridge.invoked.some((i) => i.cmd === "set_gemini_keys")).toBe(false);
    });

    it("saving with zero Gemini keys (Anthropic alone) is valid", async () => {
      await openSettings({ gemini: true, anthropic: true, gemini_keys: [{ id: "a", tier: "free", label: "", last4: "1111" }] });
      fireEvent.click(within(rows()[0]!).getByRole("button", { name: "מחיקת מפתח" }));
      fireEvent.click(screen.getAllByRole("button", { name: "שמירת מפתחות" })[0]!);
      await flush();
      expect(bridge.invoked.find((i) => i.cmd === "set_gemini_keys")?.args).toEqual({ entries: [] });
    });

    it("keeps saved keys untouched across restart hydration: placeholder ••••last4, and relabel / tier change send no key", async () => {
      await openSettings({ gemini: false, anthropic: false, gemini_keys: [{ id: "a", tier: "free", label: "א", last4: "1234" }, { id: "b", tier: "paid", label: "ב", last4: "5678" }] });
      expect(rows()).toHaveLength(2);
      expect((within(rows()[0]!).getByLabelText("מפתח API") as HTMLInputElement).placeholder).toBe("••••1234");
      expect((within(rows()[1]!).getByLabelText("מפתח API") as HTMLInputElement).value).toBe("");
      fireEvent.change(within(rows()[0]!).getByLabelText("תווית למפתח"), { target: { value: "פרויקט א'" } });
      expect((within(rows()[0]!).getByLabelText("תווית למפתח") as HTMLInputElement).placeholder).toBe("שם לזיהוי (לא חובה)");
      fireEvent.change(within(rows()[1]!).getByLabelText("סוג מפתח"), { target: { value: "free" } });
      fireEvent.click(screen.getAllByRole("button", { name: "שמירת מפתחות" })[0]!);
      await flush();
      expect(bridge.invoked.find((i) => i.cmd === "set_gemini_keys")?.args).toEqual({ entries: [{ id: "a", tier: "free", label: "פרויקט א'", cap_ils: 0 }, { id: "b", tier: "free", label: "ב", cap_ils: 0 }] });
    });

    it("paid-only keys show the calm budget note; there is no Free-AI checkbox, warning or switch-off button; the cap field explains the ₪0 rule", async () => {
      await openSettings({ gemini: false, anthropic: false, gemini_keys: [{ id: "b", tier: "paid", label: "", last4: "5678" }] });
      expect(screen.getAllByTestId("only-paid-note")[0]!.textContent).toContain("helium/hydrogen");
      expect(screen.queryByLabelText("מצב AI חינמי אוטומטי")).toBeNull();
      expect(screen.queryAllByTestId("need-free-key")).toHaveLength(0);
      expect(screen.queryAllByTestId("free-only-note")).toHaveLength(0);
      expect(screen.queryByRole("button", { name: "כיבוי המצב החינמי" })).toBeNull();
      expect(screen.getByTestId("budget-zero-note").textContent).toBe("הגדרת תקרה של ₪0 למפתח בתשלום משביתה אותו ומשאירה את המערכת על מפתחות חינמיים בלבד.");
      expect(screen.getAllByTestId("model-mode").length).toBeGreaterThan(0);          // a paid key + cap 50 = the manual picker is open (not free-only)
    });

    it("derives free-only (automatic model, no manual picker) when no paid key is saved", async () => {
      await openSettings({ gemini: true, anthropic: false, gemini_keys: [{ id: "a", tier: "free", label: "", last4: "1111" }] });
      expect(screen.queryAllByTestId("model-mode")).toHaveLength(0);
    });

    it("derives free-only when the cap is ₪0, even with a paid key saved", async () => {
      await openSettings({ gemini: true, anthropic: false, gemini_keys: [{ id: "b", tier: "paid", label: "", last4: "5678" }] }, 0);
      expect(screen.queryAllByTestId("model-mode")).toHaveLength(0);
    });
  });

  it("the typed API key is never written to localStorage", async () => {
    bridge.natives["api_key_status"] = () => ({ gemini: false, anthropic: false });
    await mountWithProject();
    await act(async () => { nav.go("settings"); });
    fireEvent.click(screen.getAllByRole("button", { name: "+ הוסף מפתח API" })[0]!);
    fireEvent.change(screen.getAllByLabelText("מפתח API")[0]!, { target: { value: "TYPED-SECRET" } });
    fireEvent.click(screen.getAllByRole("button", { name: "שמירת מפתחות" })[0]!);
    await flush();
    expect(JSON.stringify({ ...localStorage })).not.toContain("TYPED-SECRET");
    expect(bridge.invoked.find((i) => i.cmd === "set_gemini_keys")?.args).toMatchObject({ entries: [{ tier: "free", key: "TYPED-SECRET" }] });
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
    fireEvent.click(within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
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
    fireEvent.click(within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
    await flush();
    expect(((bridge.commands("submit_review")[0]!["review"] as Record<string, unknown>)["edges"] as Record<string, { start: number }>)["K01"]!.start).toBe(200);
  });

  it("Short titles are editable and submitted; unchanged state does not enable submit", async () => {
    await openReview([kp("K01", 0, 5)], [{ id: "Short_01", title_he: "הוק", virality: 90, start_sec: 0, end_sec: 5, fit: "in_range", rationale_line: "x" }]);
    expect(within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" })).toBeDisabled();
    fireEvent.click(screen.getByTestId("playlist-Short_01"));
    fireEvent.change(screen.getByLabelText("כותרת Short_01"), { target: { value: "כותרת חדשה" } });
    expect(screen.getByTestId("playlist-Short_01").textContent).toContain("כותרת חדשה");      // the playlist follows the edit
    fireEvent.click(within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
    await flush();
    expect((bridge.commands("submit_review")[0]!["review"] as Record<string, unknown>)["short_titles"]).toEqual({ Short_01: "כותרת חדשה" });
  });

  it("items dropped in an earlier review stay visible and restorable", async () => {
    await mountWithProject({ stage: "done", outputs: [{ kind: "master", name: "m.mp4", path: "output/m.mp4", size: 1, mtime: 1 }] });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    await emit({ type: "review_data", drop_keeps: ["K02"], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 100, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts: [], keeps: [kp("K01", 0, 5), kp("K02", 6, 9)] });
    expect((screen.getByLabelText("לכלול K02") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(screen.getByLabelText("לכלול K02"));
    fireEvent.click(within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" }));
    await flush();
    expect((bridge.commands("submit_review")[0]!["review"] as Record<string, unknown>)["drop_keeps"]).toEqual([]);
  });
});

describe("branding, live thoughts and click-to-play", () => {
  it("shows the Hebrew brand in the header and the copyright footer", async () => {
    await mountWithProject();
    expect(screen.getByRole("button", { name: "סטודיו במהירות האור" })).toBeInTheDocument();
    expect(screen.getByTestId("app-footer").textContent).toContain("© גוגיאל — כל הזכויות שמורות");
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

  it("choosing a Short in the playlist or a keep row asks the engine for that range", async () => {
    await mountWithProject();
    await act(async () => { await nav.open("C:/ws/פרק 81"); nav.go("review"); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: "C:/ws/פרק 81", source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
      keeps: [kp("K01", 0, 60), kp("K02", 70, 90)],
      shorts: [{ id: "Short_01", title_he: "הוק", virality: 90, start_sec: 100, end_sec: 140, fit: "in_range", rationale_line: "x" }] });
    fireEvent.click(screen.getByTestId("playlist-Short_01"));
    await flush();
    expect(bridge.commands("preview_request").at(-1)).toMatchObject({ src_in: 100, src_out: 140 });
    expect(screen.getByTestId("playlist-Short_01").getAttribute("aria-current")).toBe("true");
    fireEvent.click(screen.getByTestId("playlist-full"));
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

describe("Editor customisation: one prompt + four technical controls (no YAML)", () => {
  const PROMPT = "<role>\nאת העורכת הראשית של «למי אכפת»\n</role>\n";
  const parsed = { show: { name: "למי אכפת" }, editor_prompt: PROMPT, asr: { beam_size: 5, hotwords: ["גוגיאל"] },
    shorts: { min_duration_sec: 30, max_duration_sec: 60, min_count: 3, max_count: 8, overlap_dedup_threshold: 0.7 } };
  async function open() {
    render(<App splash={false} />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    await emit({ type: "persona", yaml_text: "x: 1", is_default: false, errors: [], parsed });
  }
  const sentFields = () => (bridge.sent.filter((c) => c["type"] === "patch_persona").pop() as { fields: Record<string, unknown> }).fields;

  it("shows the calibrated prompt in a resizable editor, never YAML, and none of the old sliders", async () => {
    await open();
    expect(bridge.sent.some((c) => c["type"] === "get_persona")).toBe(true);
    expect(screen.queryByLabelText("עורך פרסונה")).toBeNull();
    expect(screen.queryByLabelText("עורך מפת נכסים")).toBeNull();
    expect(document.body.textContent).not.toMatch(/YAML/i);
    const box = screen.getByLabelText("פרומפט העורכת") as HTMLTextAreaElement;
    expect(box.value).toBe(PROMPT);
    expect(box.className).toContain("resize-y");
    for (const gone of ["רמת הידוק העריכה", "קשיחות חיתוך סטיות מהנושא", "סובלנות להומור", "קצב כללי", "מוסכמות הפרק", "קהל יעד", "מה אסור לחתוך (קווים אדומים)"]) {
      expect(screen.queryByLabelText(gone)).toBeNull();
      expect(screen.queryByRole("radiogroup", { name: gone })).toBeNull();
    }
  });

  it("saves the prompt only when it changed, and restores the shipped default with null after confirmation", async () => {
    await open();
    const save = screen.getByRole("button", { name: "שמור שינויים" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);                                                   // nothing changed yet
    fireEvent.change(screen.getByLabelText("פרומפט העורכת"), { target: { value: "פרומפט חדש\nבשתי שורות" } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await flush();
    expect(sentFields()).toEqual({ editor_prompt: "פרומפט חדש\nבשתי שורות" });         // line breaks survive
    fireEvent.change(screen.getByLabelText("פרומפט העורכת"), { target: { value: "   " } });
    expect((screen.getByRole("button", { name: "שמור שינויים" }) as HTMLButtonElement).disabled).toBe(true);   // an empty prompt cannot be saved
    const native = vi.spyOn(window, "confirm");
    const patches = () => bridge.commands("patch_persona").length;
    const ask = () => fireEvent.click(screen.getByRole("button", { name: "שחזר ברירת מחדל" }));
    const draft = () => (screen.getByLabelText("פרומפט העורכת") as HTMLTextAreaElement).value;
    fireEvent.change(screen.getByLabelText("פרומפט העורכת"), { target: { value: "טיוטה" } });
    ask();
    await flush();
    expect(patches()).toBe(1);                                                          // asking alone replaces nothing
    expect(screen.getByRole("button", { name: "ביטול" })).toHaveFocus();                // Enter cannot confirm by accident
    fireEvent.click(screen.getByRole("button", { name: "ביטול" }));
    expect(screen.queryByTestId("restore-confirm")).toBeNull();
    expect(screen.getByRole("button", { name: "שחזר ברירת מחדל" })).toHaveFocus();
    ask();
    fireEvent.keyDown(screen.getByRole("button", { name: "ביטול" }), { key: "Escape" });
    expect(screen.queryByTestId("restore-confirm")).toBeNull();
    ask();
    fireEvent.click(screen.getByRole("button", { name: "כן, לשחזר" }), { detail: 2 });     // the second half of a double click
    await flush();
    expect([patches(), draft()]).toEqual([1, "טיוטה"]);
    fireEvent.click(screen.getByRole("button", { name: "כן, לשחזר" }));
    expect(screen.queryByTestId("restore-confirm")).toBeNull();
    expect(native).not.toHaveBeenCalled();
    native.mockRestore();
    await flush();
    expect(sentFields()).toEqual({ editor_prompt: null });
    const answer = (e: Record<string, unknown>) => emit({ re: bridge.commands("patch_persona").at(-1)!["id"], ...e });
    await answer({ type: "error", code: "E_INTERNAL", he_message: "לא נשמר", retryable: false, details: {} });
    expect(draft()).toBe("טיוטה");                                                      // a failed restore never drops the draft
    expect(screen.getByText("לא נשמר")).toBeInTheDocument();
    ask();
    fireEvent.click(screen.getByRole("button", { name: "כן, לשחזר" }));
    await flush();
    expect(draft()).toBe("טיוטה");                                                      // not before the engine saved it
    await answer({ type: "persona_saved", path: "p", sha256: "x" });
    await answer({ type: "persona", yaml_text: "x", is_default: false, errors: [], parsed });
    expect(draft()).toBe(PROMPT);                                                       // the default was already saved: the unsaved draft still goes
  });

  it("has exactly the four technical controls, prefilled, and saves them as engine fields", async () => {
    await open();
    const strip = screen.getByTestId("tech-strip");
    expect((within(strip).getByLabelText("סף מיזוג שורטס חופפים") as HTMLInputElement).value).toBe("70");
    expect(within(strip).getByRole("radio", { name: "דיוק מרבי" }).getAttribute("aria-checked")).toBe("true");
    expect((within(strip).getByLabelText("מילות מפתח לתמלול") as HTMLInputElement).value).toBe("גוגיאל");
    fireEvent.change(within(strip).getByLabelText("אורך שורט: מקסימום"), { target: { value: "90" } });
    fireEvent.change(within(strip).getByLabelText("כמות שורטס לפרק: מקסימום"), { target: { value: "5" } });
    fireEvent.change(within(strip).getByLabelText("סף מיזוג שורטס חופפים"), { target: { value: "55" } });
    fireEvent.click(within(strip).getByRole("radio", { name: "מהיר" }));
    fireEvent.change(within(strip).getByLabelText("מילות מפתח לתמלול"), { target: { value: "גוגיאל, למי אכפת ,  עינת  " } });
    fireEvent.click(within(strip).getByRole("button", { name: "שמירת המדדים" }));
    await flush();
    expect(sentFields()).toEqual({ "shorts.min_duration_sec": 30, "shorts.max_duration_sec": 90, "shorts.min_count": 3, "shorts.max_count": 5,
      "shorts.episode_title_ideas_count": 5, "shorts.short_title_ideas_count": 2, "shorts.overlap_dedup_threshold": 0.55, "asr.beam_size": 1, "asr.hotwords": ["גוגיאל", "למי אכפת", "עינת"] });
  });

  it("the podcast's name, sponsors and episode length save only what changed, and a new project starts from the saved numbers", async () => {
    await open();
    const box = screen.getByTestId("show-block");
    const save = within(box).getByRole("button", { name: "שמירת פרטי הפודקאסט" }) as HTMLButtonElement;
    expect((within(box).getByLabelText("שם הפודקאסט") as HTMLInputElement).value).toBe("למי אכפת");
    expect(save.disabled).toBe(true);
    fireEvent.change(within(box).getByLabelText("נותני חסות"), { target: { value: "חברה א, בע״מ\n\n חברה ב " } });
    fireEvent.click(save);
    await flush();
    expect(sentFields()).toEqual({ sponsors: ["חברה א, בע״מ", "חברה ב"] });             // one per line: a comma stays inside a name
    const saved = { ...parsed, sponsors: [{ name: "חברה א, בע״מ", terms: ["חברה א"] }, { name: "חברה ב", terms: ["ב"] }] };
    await emit({ type: "persona", yaml_text: "x", is_default: false, errors: [], parsed: saved });
    expect(save.disabled).toBe(true);
    fireEvent.click(within(box).getByLabelText("שה-AI יחליט"));
    fireEvent.click(save);
    await flush();
    expect(sentFields()).toEqual({ "episode.mode": "ai_decides", "episode.min_minutes": 55, "episode.max_minutes": 70 });
    await emit({ type: "persona", yaml_text: "x", is_default: false, errors: [], parsed: { ...saved, episode: { mode: "range", min_minutes: 40, max_minutes: 50 } } });
    localStorage.setItem("ps.prefs", JSON.stringify({ shorts: { max_count: 19 }, episode: { mode: "range", min_min: 5, max_min: 6 }, provider: "anthropic", autoFree: false }));
    await act(async () => { nav.go("new"); });
    expect(useApp.getState().choices).toMatchObject({ shorts: { min_duration_sec: 30, max_duration_sec: 60, max_count: 8 }, episode: { mode: "range", min_min: 40, max_min: 50 }, provider: "anthropic", autoFree: false });
  });

  it("the metrics button is active only while something really changed", async () => {
    await open();
    const save = screen.getByRole("button", { name: "שמירת המדדים" }) as HTMLButtonElement;
    const slider = screen.getByLabelText("סף מיזוג שורטס חופפים"), hot = screen.getByLabelText("מילות מפתח לתמלול");
    expect(save.disabled).toBe(true);
    fireEvent.change(slider, { target: { value: "60" } });
    expect(save.disabled).toBe(false);
    fireEvent.change(slider, { target: { value: "70" } });
    fireEvent.change(hot, { target: { value: "גוגיאל, " } });                                        // the same keywords
    expect(save.disabled).toBe(true);
    fireEvent.change(slider, { target: { value: "60" } });
    fireEvent.click(save);
    await flush();
    await emit({ type: "persona", yaml_text: "x", is_default: false, errors: [], parsed: { ...parsed, shorts: { ...parsed.shorts, overlap_dedup_threshold: 0.6 } } });
    expect(save.disabled).toBe(true);
    expect(within(screen.getByTestId("tech-strip")).getByRole("status").textContent).toBe("נשלח לשמירה");
  });

  it("saving the technical metrics keeps unsaved prompt edits (and the other way round)", async () => {
    await open();
    fireEvent.change(screen.getByLabelText("פרומפט העורכת"), { target: { value: "טיוטה שלא נשמרה" } });
    fireEvent.change(screen.getByLabelText("סף מיזוג שורטס חופפים"), { target: { value: "60" } });
    fireEvent.click(screen.getByRole("button", { name: "שמירת המדדים" }));
    await flush();
    await emit({ type: "persona", yaml_text: "x", is_default: false, errors: [], parsed: { ...parsed, shorts: { ...parsed.shorts, overlap_dedup_threshold: 0.6 } } });
    expect((screen.getByLabelText("פרומפט העורכת") as HTMLTextAreaElement).value).toBe("טיוטה שלא נשמרה");
    expect((screen.getByLabelText("סף מיזוג שורטס חופפים") as HTMLInputElement).value).toBe("60");
  });

  it("tells the editor when no prompt is saved yet (an older persona) instead of silently replacing her settings", async () => {
    render(<App splash={false} />);
    await flush();
    await act(async () => { nav.go("settings"); });
    await emit({ type: "persona", yaml_text: "x", is_default: false, errors: [], parsed: { show: { name: "תוכנית" }, audience: "קהל" } });
    expect(screen.getByRole("note").textContent).toContain("עדיין אין פרומפט שמור");
    expect((screen.getByLabelText("פרומפט העורכת") as HTMLTextAreaElement).value).toBe("");
  });

  it("keeps the Shorts length range at least 10 seconds wide and lists what the engine keeps in plain words", async () => {
    await open();
    const strip = screen.getByTestId("tech-strip");
    for (const l of ["אורך שורט: מינימום", "אורך שורט: מקסימום", "כמות שורטס לפרק: מינימום", "כמות שורטס לפרק: מקסימום"]) expect((within(strip).getByLabelText(l) as HTMLInputElement).type).toBe("number");
    expect(within(strip).getByLabelText("סף מיזוג שורטס חופפים")).toBeInTheDocument();                  // only the merge threshold stays a slider
    fireEvent.change(screen.getByLabelText("אורך שורט: מקסימום"), { target: { value: "35" } });          // would be 30-35: the range is clamped to a 10 s gap
    fireEvent.change(screen.getByLabelText("כמות שורטס לפרק: מינימום"), { target: { value: "15" } });    // above the max (8): the max follows
    expect((screen.getByLabelText("כמות שורטס לפרק: מקסימום") as HTMLInputElement).value).toBe("15");
    fireEvent.click(screen.getByRole("button", { name: "שמירת המדדים" }));
    await flush();
    expect(sentFields()["shorts.max_duration_sec"]).toBe(40);
    const box = screen.getByTestId("engine-contract");
    expect(box.textContent).toContain("מה המנוע שומר אוטומטית");
    expect(within(box).queryAllByRole("textbox")).toHaveLength(0);
  });
});

describe("Shorts library (global)", () => {
  const item = { id: "short_001", display_name: "פתיח חזק", rating: 4, is_good: true, duration_sec: 42, platform: "tiktok", hook: "אתם לא תאמינו", reason: "שאלה בשנייה הראשונה" };
  async function open() {
    render(<App splash={false} />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    await flush();
    await emit({ type: "short_examples", items: [item], library_dir: "C:/app/profiles/shorts_library" });
  }
  const sent = (t: string) => bridge.sent.filter((c) => c["type"] === t);
  const rowsOf = () => screen.queryAllByTestId("staged-row");
  const paste = (text: string) => fireEvent.paste(screen.getByLabelText("הדבקת קישור או נתיב קובץ"), { clipboardData: { getData: () => text } });

  it("lists the saved Shorts with stars and edits name/reason/stars, deletes after confirmation, and previews through the player", async () => {
    await open();
    expect(sent("list_short_examples").length).toBeGreaterThanOrEqual(1);
    expect(bridge.invoked.find((i) => i.cmd === "allow_shorts_library")?.args).toMatchObject({ path: "C:/app/profiles/shorts_library" });
    const card = screen.getByTestId("lib-short_001");
    expect(card.textContent).toContain("★★★★☆");
    expect(card.textContent).toContain("אתם לא תאמינו");
    const nameInput = screen.getByLabelText("שם short_001") as HTMLInputElement;
    fireEvent.change(nameInput, { target: { value: "שם חדש" } });
    fireEvent.blur(nameInput);
    fireEvent.change(screen.getByLabelText("סיבה short_001"), { target: { value: "קצר וחד" } });
    fireEvent.blur(screen.getByLabelText("סיבה short_001"));
    fireEvent.click(within(screen.getByRole("radiogroup", { name: "דירוג short_001" })).getByRole("radio", { name: "2 כוכבים, דירוג short_001" }));
    await flush();
    expect(sent("update_short_example").map((c) => c["fields"])).toEqual([{ display_name: "שם חדש" }, { reason: "קצר וחד" }, { rating: 2 }]);
    fireEvent.click(screen.getByRole("button", { name: "נגן short_001" }));
    await flush();
    expect(screen.getByTestId("output-player")).toBeInTheDocument();
    const spy = vi.spyOn(window, "confirm");
    fireEvent.click(screen.getByRole("button", { name: "מחיקה short_001" }));                       // 1. opens the popup, nothing sent yet
    const dlg = screen.getByRole("dialog", { name: /מחיקת שורט/ });
    expect(dlg).toHaveAttribute("aria-modal", "true");
    expect(within(dlg).getByRole("button", { name: "ביטול" })).toHaveFocus();                        // safe default focus
    expect(dlg.textContent).toContain("מה יימחק"); expect(dlg.textContent).toContain("מה יישמר");
    expect(sent("delete_short_example")).toHaveLength(0);
    fireEvent.click(within(dlg).getByRole("button", { name: "ביטול" }));                            // 2a. cancel
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "מחיקה short_001" }));
    fireEvent.keyDown(document, { key: "Escape" });                                                 // 2b. Escape
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "מחיקה short_001" }));
    fireEvent.click(screen.getByRole("dialog"));                                                    // 2c. backdrop
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(sent("delete_short_example")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "מחיקה short_001" }));
    fireEvent.click(screen.getByRole("button", { name: "כן, מחק" }));                               // 3. confirm sends once and closes
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
    await flush();
    expect(sent("delete_short_example")).toHaveLength(1);
    expect(sent("delete_short_example")[0]).toMatchObject({ short_id: "short_001" });
  });

  it("every pasted line becomes its own row with its own name, stars and explanation; one import sends them all independently", async () => {
    await open();
    expect(screen.queryByLabelText("קישורים או נתיבי קבצים")).toBeNull();                 // the old single shared box is gone
    paste("https://vt.tiktok.com/ZSsTXmYpe/\n\nhttps://example.com/b\nhttps://vt.tiktok.com/ZSsTXmYpe/");   // the repeated link is not added twice
    expect(rowsOf()).toHaveLength(2);
    const importBtn = () => screen.getByRole("button", { name: /ייבא ושמור את כל השורטס לספרייה/ }) as HTMLButtonElement;
    expect(importBtn().textContent).toContain("(2)");
    fireEvent.change(screen.getByLabelText("שם ייחודי 1"), { target: { value: "  הראשון " } });
    fireEvent.click(screen.getByRole("radio", { name: "1 כוכבים, דירוג שורט 1" }));
    fireEvent.change(screen.getByLabelText("הסבר קצר לעורכת 1"), { target: { value: "פתיח חלש" } });
    fireEvent.click(screen.getByRole("radio", { name: "4 כוכבים, דירוג שורט 2" }));
    fireEvent.change(screen.getByLabelText("הסבר קצר לעורכת 2"), { target: { value: "ויראלי" } });
    fireEvent.click(screen.getByLabelText("נסח תובנות אוטומטית עם AI"));
    fireEvent.click(importBtn());
    await flush();
    const cmd = sent("import_short_examples")[0] as { items: Record<string, unknown>[]; analyze_with_ai: boolean };
    expect(cmd.analyze_with_ai).toBe(true);
    expect(cmd.items).toEqual([
      { source: "https://vt.tiktok.com/ZSsTXmYpe/", rating: 1, display_name: "הראשון", reason: "פתיח חלש" },
      { source: "https://example.com/b", rating: 4, reason: "ויראלי" },
    ]);
    expect(rowsOf()).toHaveLength(0);                                                       // the queue is emptied after sending
  });

  it("the Explorer picker adds one row per file (named after the file); a typed link joins with Enter; rows can be removed", async () => {
    bridge.natives["pick_videos"] = () => ["C:/clips/א.mp4", "C:/clips/ב.mov"];
    await open();
    fireEvent.click(screen.getByRole("button", { name: "בחר קובץ MP4" }));
    await flush();
    expect(rowsOf()).toHaveLength(2);
    expect((screen.getByLabelText("שם ייחודי 1") as HTMLInputElement).value).toBe("א");
    expect((screen.getByLabelText("שם ייחודי 2") as HTMLInputElement).value).toBe("ב");
    const input = screen.getByLabelText("הדבקת קישור או נתיב קובץ");
    fireEvent.change(input, { target: { value: "https://example.com/c" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(rowsOf()).toHaveLength(3);
    expect((input as HTMLInputElement).value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "הסרת שורה 1" }));
    expect(rowsOf()).toHaveLength(2);
    expect((screen.getByLabelText("שם ייחודי 1") as HTMLInputElement).value).toBe("ב");
  });

  it("blocks an import while two rows (or a row and a saved Short) share a name, and explains why", async () => {
    await open();
    expect((screen.getByRole("button", { name: /ייבא ושמור את כל השורטס לספרייה/ }) as HTMLButtonElement).disabled).toBe(true);   // nothing staged
    paste("C:/a.mp4\nC:/b.mp4");
    fireEvent.change(screen.getByLabelText("שם ייחודי 1"), { target: { value: "הדגמה" } });
    fireEvent.change(screen.getByLabelText("שם ייחודי 2"), { target: { value: " הדגמה  " } });
    expect(screen.getAllByRole("alert").some((a) => a.textContent?.includes("כבר יש שורט בשם הזה"))).toBe(true);
    expect((screen.getByRole("button", { name: /ייבא ושמור את כל השורטס לספרייה/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("שם ייחודי 2"), { target: { value: "פתיח חזק" } });     // clashes with the saved Short
    fireEvent.change(screen.getByLabelText("שם ייחודי 1"), { target: { value: "שם פנוי" } });
    expect((screen.getByRole("button", { name: /ייבא ושמור את כל השורטס לספרייה/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("שם ייחודי 2"), { target: { value: "שם פנוי אחר" } });
    expect((screen.getByRole("button", { name: /ייבא ושמור את כל השורטס לספרייה/ }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("shows progress, failures and one-click suggested rules after an import", async () => {
    await open();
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
});

describe("Workstation chrome + honest engine status", () => {
  const pill = () => screen.getByTestId("engine-badge").textContent ?? "";
  async function boot(mode: "http" | "tauri" | "mock" | "injected" = "http") {
    render(<App splash={false} />);
    await flush();
    await act(async () => { useApp.setState((s) => ({ ...s, engine: { ...s.engine, mode } })); });
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
  }

  it("shows the persistent top bar (brand, two nav items, breadcrumb, engine pill) and the bottom status bar", async () => {
    await mountWithProject();
    await emit({ type: "workspace_info", path: "C:/Podcasts", workspace_id: "W", marker: true, cloud_sync: null });
    await act(async () => { await nav.open("C:/ws/פרק 81"); });
    const top = screen.getByTestId("top-bar");
    expect(top.className).toContain("h-11");                                               // 44px workstation bar
    const navBar = within(top).getByRole("navigation", { name: "ניווט ראשי" });
    expect(within(navBar).getAllByRole("button").map((b) => b.textContent)).toEqual(["פרויקטים", "מאגר למידה", "הגדרות"]);   // no pipeline tabs
    for (const t of ["הגדרת פרק", "עיבוד", "סקירה"]) expect(within(top).queryByRole("button", { name: t })).toBeNull();
    expect(within(navBar).getByRole("button", { name: "פרויקטים" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByTestId("breadcrumb").textContent).toContain("פרק 81");
    expect(screen.getByTestId("breadcrumb").textContent).toContain("הגדרת פרק");
    const bar = screen.getByTestId("app-footer");
    expect(bar.className).toContain("h-7");                                                // 28px status bar
    expect(screen.getByTestId("status-workspace").textContent).toContain("C:/Podcasts");
    await withPaidRouting();
    expect(screen.getByTestId("status-ai").textContent).toBe("מודל: gemini");
    act(() => useApp.setState((s) => ({ ...s, choices: { ...s.choices, allowCloud: false } })));
    expect(screen.getByTestId("status-ai").textContent).toBe("אופליין");
    expect(bar.textContent).toContain("© גוגיאל — כל הזכויות שמורות");
    act(() => useApp.setState((s) => ({ ...s, choices: { ...s.choices, mode: "auto", allowCloud: true } })));
    await withPaidRouting(0);
    expect(screen.getByTestId("status-ai").textContent).toBe("AI חינמי אוטומטי");
    await withPaidRouting();
    act(() => useApp.setState((s) => ({ ...s, choices: { ...s.choices, model: "gemini-3.8-flash" } })));
    expect(screen.getByTestId("status-ai").textContent).toContain("gemini-3.8-flash");
  });

  it("is green with the connection tag only while the engine answers", async () => {
    await boot("http");
    expect(pill()).toContain("🟢 מנוע מחובר");
    expect(pill()).toContain("שרת מקומי");
    expect(screen.queryByRole("button", { name: "התחבר מחדש" })).toBeNull();
    await act(async () => { useApp.setState((s) => ({ ...s, engine: { ...s.engine, mode: "tauri" } })); });
    expect(pill()).toContain("דסקטופ");
  });

  it("turns red with a reconnect button when a health poll fails, and never says the old 'active' text", async () => {
    await boot("http");
    bridge.ping = async () => false;
    await act(async () => { await probe(); });
    expect(pill()).toContain("🔴 מנוע מנותק");
    expect(document.body.textContent).not.toContain("המנוע פעיל");
    expect(screen.getByRole("button", { name: "התחבר מחדש" })).toBeInTheDocument();
    bridge.ping = async () => true;                                                      // the server came back
    await act(async () => { await probe(); });
    expect(pill()).toContain("🟢 מנוע מחובר");
  });

  it("turns red immediately when a call cannot reach the engine (no waiting for the next poll)", async () => {
    await boot("http");
    bridge.send = async () => { throw new TransportError(); };
    await act(async () => { await actions.send({ type: "list_projects" } as never).catch(() => undefined); });
    expect(pill()).toContain("🔴 מנוע מנותק");
    expect(screen.getByRole("button", { name: "התחבר מחדש" })).toBeInTheDocument();
  });

  it("a dropped stream flips the pill but never fails a running job; only three failed health checks in a row do", async () => {
    await boot("http");
    await act(async () => { useApp.setState((s) => ({ ...s, job: { ...s.job, status: "running" } })); });
    bridge.send = async () => { throw new TransportError(); };
    await act(async () => { await actions.send({ type: "list_projects" } as never).catch(() => undefined); });
    expect(pill()).toContain("🔴 מנוע מנותק");
    expect(useApp.getState().job.status).toBe("running");                                  // one blip: the job is still alive
    bridge.ping = async () => false;
    await act(async () => { await probe(); await probe(); });
    expect(useApp.getState().job.status).toBe("running");
    await act(async () => { await probe(); });
    expect(useApp.getState().job.status).toBe("failed");                                    // confirmed outage
  });

  it("an engine-side error reply is not an outage", async () => {
    await boot("http");
    bridge.send = async () => { throw new Error("dev-server 400"); };
    await act(async () => { await actions.send({ type: "list_projects" } as never).catch(() => undefined); });
    expect(pill()).toContain("🟢 מנוע מחובר");
  });

  it("the browser mock (no engine behind it) is always shown as disconnected, even though it greets", async () => {
    await boot("mock");
    expect(pill()).toContain("🔴 מנוע מנותק");
    expect(document.body.textContent).not.toContain("המנוע פעיל");
  });

  it("reconnect in the desktop app restarts the sidecar", async () => {
    await boot("tauri");
    await act(async () => { useApp.setState((s) => ({ ...s, engine: { ...s.engine, health: "down", reason: "crashed" } })); });
    fireEvent.click(screen.getByRole("button", { name: "התחבר מחדש" }));
    await flush();
    expect(bridge.invoked.some((i) => i.cmd === "engine_restart")).toBe(true);
  });

  it("the workspace picker opens the native dialog and connects the chosen folder; typing a path stays available", async () => {
    bridge.natives["pick_folder"] = () => "C:/Podcasts/פרקים";
    await mountWithProject();
    expect(screen.getByLabelText("נתיב תיקיית עבודה")).toBeInTheDocument();                // the typed-path fallback
    fireEvent.click(screen.getByRole("button", { name: /תיקיית עבודה|בחירת|החלפת/ }));
    await flush();
    expect(bridge.invoked.some((i) => i.cmd === "pick_folder")).toBe(true);
    expect(bridge.commands("workspace_connect").pop()).toMatchObject({ path: "C:/Podcasts/פרקים" });
  });

  it("a dialog that cannot open says so in Hebrew and points at the typed path; a dead server is left to the status pill", async () => {
    bridge.natives["pick_folder"] = () => { throw new Error("dev-server 501"); };
    await mountWithProject();
    fireEvent.click(screen.getByRole("button", { name: /בחירת תיקיית עבודה|החלפת תיקייה/ }));
    await flush();
    expect(screen.getByTestId("toast").textContent).toContain("אפשר להקליד או להדביק נתיב ידנית");
    expect(bridge.commands("workspace_connect")).toHaveLength(0);
    act(() => actions.dismissError());
    bridge.natives["pick_folder"] = () => { throw new TransportError(); };
    fireEvent.click(screen.getByRole("button", { name: /בחירת תיקיית עבודה|החלפת תיקייה/ }));
    await flush();
    expect(screen.queryByTestId("toast")).toBeNull();
    expect(screen.getByTestId("engine-badge").textContent).toContain("מנוע מנותק");
  });
});

describe("Per-project Shorts selector (Setup)", () => {
  it("lists every library Short checked by default and sends null/list/empty selections", async () => {
    await mountWithProject({ stage: "ready", allow_cloud: true });
    await act(async () => { await nav.open(summary().dir); });
    await act(async () => { useApp.setState((s) => ({ ...s, choices: { ...s.choices, mode: "auto", shortsOn: true } })); });
    await emit({ type: "short_examples", library_dir: "C:/app/profiles/shorts_library", items: [
      { id: "short_001", display_name: "א", rating: 5 }, { id: "short_002", display_name: "ב", rating: 2 }] });
    fireEvent.click(screen.getByRole("button", { name: /דוגמאות שורטס פעילות לפרק זה/ }));
    const boxes = [screen.getByLabelText("דוגמה short_001"), screen.getByLabelText("דוגמה short_002")] as HTMLInputElement[];
    expect(boxes.map((b) => b.checked)).toEqual([true, true]);
    const metaCalls = () => bridge.sent.filter((c) => c["type"] === "update_project_meta").map((c) => c["selected_short_example_ids"]);
    fireEvent.click(boxes[1]!);
    await flush();
    expect(metaCalls().pop()).toEqual(["short_001"]);
    fireEvent.click(screen.getByRole("button", { name: "נקה" }));
    await flush();
    expect(metaCalls().pop()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "בחר הכל" }));
    await flush();
    expect(metaCalls().pop()).toBeNull();
  });
});


describe("More Shorts for a finished episode (M17)", () => {
  const master = { kind: "master", name: "Full_Podcast_Clean.mp4", path: "output/Full_Podcast_Clean.mp4", size: 1, mtime: 1 };
  const wait = (ms: number) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

  it("offers the action only on a project that has its output, and the panel starts the targeted run with the project's settings", async () => {
    await mountWithProject({ stage: "done", outputs: [master], display_name: "פרק גמור" });
    act(() => useApp.setState({ keys: { gemini: true, anthropic: false } }));
    fireEvent.click(screen.getByRole("button", { name: "הפק שורטס נוספים" }));
    const panel = screen.getByTestId("more-shorts");
    expect((within(panel).getByLabelText("אורך שורט: מינימום") as HTMLInputElement).value).toBe("30");
    expect((within(panel).getByLabelText("כמה שורטס נוספים") as HTMLInputElement).value).toBe("5");
    fireEvent.change(within(panel).getByLabelText("כמה שורטס נוספים"), { target: { value: "4" } });
    fireEvent.change(within(panel).getByLabelText("הכוונה לעורכת"), { target: { value: "רגעים מצחיקים" } });
    fireEvent.click(within(panel).getByRole("button", { name: "התחל הפקת שורטס נוספים" }));
    await flush();
    const cmd = bridge.commands("generate_more_shorts")[0] as Record<string, unknown>;
    expect(cmd).toMatchObject({ project_dir: "C:/ws/פרק 81", count: 4, min_sec: 30, max_sec: 95, guidance: "רגעים מצחיקים", render: false });
    await emit({ type: "more_shorts_progress", re: cmd["id"], percent: 40, text_he: "סורק את הפרק לשורטס נוספים…" });
    expect(screen.getByTestId("more-shorts-progress").textContent).toContain("סורק");
    const shorts = [{ id: "Short_03", title_he: "חדש א", virality: 88, rationale: { why_he: "בגלל זה" } }, { id: "Short_04", title_he: "חדש ב", virality: 70, rationale: {} }];
    await emit({ type: "more_shorts_ready", re: cmd["id"], project_dir: "C:/ws/פרק 81", shorts, rendered: false, summary: summary({ stage: "done", outputs: [master] }) });
    fireEvent.click(screen.getByLabelText("הפק Short_04"));                                        // un-tick one
    fireEvent.click(screen.getByRole("button", { name: "הפקת הווידאו של הנבחרים" }));
    await flush();
    expect(bridge.commands("render_more_shorts")).toEqual([expect.objectContaining({ project_dir: "C:/ws/פרק 81", ids: ["Short_03"] })]);
  });

  it("no action on a project without output, none while no key, and an engine refusal ends the progress", async () => {
    await mountWithProject({ stage: "ready", outputs: [] });
    expect(screen.queryByRole("button", { name: "הפק שורטס נוספים" })).toBeNull();
    await emit({ type: "projects", root: "C:/ws", items: [summary({ stage: "done", outputs: [master] })] });
    fireEvent.click(screen.getByRole("button", { name: "הפק שורטס נוספים" }));
    expect(within(screen.getByTestId("more-shorts")).getByRole("button", { name: "התחל הפקת שורטס נוספים" })).toBeDisabled();       // no key yet
    act(() => useApp.setState({ keys: { gemini: true, anthropic: false } }));
    fireEvent.click(within(screen.getByTestId("more-shorts")).getByRole("button", { name: "התחל הפקת שורטס נוספים" }));
    await flush();
    const id = (bridge.commands("generate_more_shorts")[0] as Record<string, unknown>)["id"];
    await emit({ type: "error", re: id, code: "E_NOT_READY_FOR_MORE_SHORTS", he_message: "לא מוכן", retryable: false });
    expect(useApp.getState().moreShorts?.running).toBe(false);
    expect(useApp.getState().lastError?.code).toBe("E_NOT_READY_FOR_MORE_SHORTS");
  });

  describe("restart persistence", () => {
    it("reconnects the last workspace and reopens the last project and screen, and preloads the persona and the library", async () => {
      localStorage.setItem("ps.session", JSON.stringify({ workspace: "C:/ws", projectDir: "C:/ws/פרק 81", screen: "settings" }));
      render(<App splash={false} />);
      await flush();
      await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
      expect(bridge.commands("get_persona").length).toBeGreaterThan(0);
      expect(bridge.commands("list_short_examples").length).toBeGreaterThan(0);
      await wait(450);
      expect(bridge.commands("workspace_connect")).toEqual([expect.objectContaining({ path: "C:/ws" })]);
      await emit({ type: "workspace_info", path: "C:/ws", workspace_id: "w", marker_present: true, created_marker: false });
      await emit({ type: "projects", root: "C:/ws", items: [summary()] });
      await flush();
      expect(useApp.getState().currentDir).toBe("C:/ws/פרק 81");
      expect(useApp.getState().screen).toBe("settings");
    });

    it("does not reconnect when the engine already has a workspace (the dev server replays it), and a different workspace forgets the old project", async () => {
      localStorage.setItem("ps.session", JSON.stringify({ workspace: "C:/ws", projectDir: "C:/ws/פרק 81", screen: "setup" }));
      render(<App splash={false} />);
      await flush();
      await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
      await emit({ type: "workspace_info", path: "C:/other", workspace_id: "w2", marker_present: true, created_marker: false });
      await wait(450);
      expect(bridge.commands("workspace_connect")).toEqual([]);
      expect(JSON.parse(localStorage.getItem("ps.session")!)).toMatchObject({ workspace: "C:/other", projectDir: null });
    });

    it("remembers the project and the Settings screen when the editor navigates", async () => {
      await mountWithProject();
      await act(async () => { await nav.open("C:/ws/פרק 81"); });
      expect(JSON.parse(localStorage.getItem("ps.session")!)).toMatchObject({ projectDir: "C:/ws/פרק 81", screen: "setup" });
      act(() => nav.go("settings"));
      expect(JSON.parse(localStorage.getItem("ps.session")!).screen).toBe("settings");
      act(() => nav.go("hub"));
      expect(JSON.parse(localStorage.getItem("ps.session")!)).toMatchObject({ projectDir: null, screen: "hub" });
    });

    it("startup auto-reconnect failure resets missing saved workspace cleanly without flashing E_WORKSPACE_NOT_FOUND", async () => {
      localStorage.setItem("ps.session", JSON.stringify({ workspace: "C:/missing/ws", projectDir: "C:/missing/ws/ep1", screen: "setup" }));
      render(<App splash={false} />);
      await flush();
      await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
      await wait(450);
      const req = bridge.commands("workspace_connect")[0] as Record<string, unknown>;
      expect(req).toMatchObject({ path: "C:/missing/ws" });
      await emit({ type: "error", job: null, re: req["id"], code: "E_WORKSPACE_NOT_FOUND", he_message: "תיקיית סביבת העבודה לא נמצאה", retryable: true, details: {} });
      await flush();
      expect(useApp.getState().lastError).toBeNull();
      expect(screen.queryByTestId("toast")).toBeNull();
      expect(useApp.getState().workspace.path).toBeNull();
      expect(useApp.getState().projectsLoaded).toBe(true);
      expect(screen.getByTestId("welcome")).toBeInTheDocument();
      expect(JSON.parse(localStorage.getItem("ps.session")!).workspace).toBeNull();
    });

    it("ignores a late startup auto-reconnect error if the user already connected to another workspace", async () => {
      localStorage.setItem("ps.session", JSON.stringify({ workspace: "C:/missing/ws", projectDir: null, screen: "hub" }));
      render(<App splash={false} />);
      await flush();
      await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
      await wait(450);
      const restoreReq = bridge.commands("workspace_connect")[0] as Record<string, unknown>;

      await act(async () => { await actions.connect("C:/Users/עוזר/OneDrive/פרקים"); });
      await emit({ type: "workspace_info", path: "C:/Users/עוזר/OneDrive/פרקים", workspace_id: "w-od", marker_present: true, created_marker: false, cloud_sync: "OneDrive" });
      await emit({ type: "error", job: null, re: restoreReq["id"], code: "E_WORKSPACE_NOT_FOUND", he_message: "תיקיית סביבת העבודה לא נמצאה", retryable: true, details: {} });
      await flush();
      expect(useApp.getState().lastError).toBeNull();
      expect(useApp.getState().workspace.path).toBe("C:/Users/עוזר/OneDrive/פרקים");
      expect(JSON.parse(localStorage.getItem("ps.session")!).workspace).toBe("C:/Users/עוזר/OneDrive/פרקים");
    });

    it("cancels the 400ms startup restore timer when the user connects manually and preserves project/screen for dirty saved paths", async () => {
      localStorage.setItem("ps.session", JSON.stringify({ workspace: '\u202a"C:/ws"\u200f', projectDir: "C:/ws/פרק 81", screen: "settings" }));
      render(<App splash={false} />);
      await flush();
      await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });

      // Manual connect within the 400ms window cancels the stale timer even before workspace_info arrives
      await act(async () => { await actions.connect("C:/ws"); });
      await wait(450);
      expect(bridge.commands("workspace_connect")).toHaveLength(1);
      await emit({ type: "workspace_info", path: "C:/ws", workspace_id: "w", marker_present: true, created_marker: false });
      await emit({ type: "projects", root: "C:/ws", items: [summary()] });
      await flush();
      expect(useApp.getState().currentDir).toBe("C:/ws/פרק 81");
      expect(useApp.getState().screen).toBe("settings");
    });
  });

  describe("Settings Full Auto Setup card", () => {
    async function openSettings() {
      await mountWithProject();
      act(() => nav.go("settings"));
      await flush();
    }

    it("triggers full_auto_setup, disables the button while running, shows live download progress and cancel button, and completes with missing-key notice", async () => {
      await openSettings();
      const card = screen.getByTestId("auto-setup-card");
      const btn = within(card).getByRole("button", { name: "הגדרה וסנכרון אוטומטי מלא" });
      expect(btn).toBeEnabled();

      fireEvent.click(btn);
      await flush();
      const sent = bridge.commands("full_auto_setup");
      expect(sent).toHaveLength(1);
      const reqId = (sent[0] as Record<string, unknown>)["id"] as string;
      expect(btn).toBeDisabled();
      expect(within(card).getByRole("button", { name: "ביטול" })).toBeInTheDocument();

      await emit({
        type: "auto_setup_progress", re: reqId, step: "model", step_index: 2, total_steps: 4,
        text_he: "מוריד מודל תמלול (50%)…", done_bytes: 524_288_000, total_bytes: 1_048_576_000,
        steps: [
          { id: "cleanup", label_he: "ניקוי קבצים זמניים ואיפוס מצב סנכרון", status: "done", detail_he: "הסביבה נקייה" },
          { id: "model", label_he: "הורדת מודל תמלול", status: "running", detail_he: "" },
          { id: "sync", label_he: "סנכרון פלייליסטים מ-YouTube ו-TikTok", status: "pending", detail_he: "" },
          { id: "insights", label_he: "הפקת תובנות AI", status: "pending", detail_he: "" },
        ],
      });
      expect(within(card).getByTestId("auto-setup-progress").textContent).toContain("מוריד מודל תמלול (50%)");
      expect(within(card).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");

      await emit({
        type: "auto_setup_done", re: reqId, ok: true,
        he_message: "ההגדרה והסנכרון הושלמו (שלבים 1–3). הפקת תובנות AI דולגה עד להזנת מפתח Gemini.",
        steps: [
          { id: "cleanup", label_he: "ניקוי קבצים זמניים ואיפוס מצב סנכרון", status: "done", detail_he: "הסביבה נקייה" },
          { id: "model", label_he: "הורדת מודל תמלול", status: "done", detail_he: "המודל מוכן" },
          { id: "sync", label_he: "סנכרון פלייליסטים מ-YouTube ו-TikTok", status: "done", detail_he: "נוספו 3 סרטונים" },
          { id: "insights", label_he: "הפקת תובנות AI", status: "skipped", detail_he: "דולג — לא הוזן מפתח Gemini API בהגדרות" },
        ],
        cleaned_parts: 1, reset_failures: 2, model_downloaded: true, synced_new: 3, synced_youtube: 1, synced_tiktok: 2,
        synced_failed: 0, guides_written: [], rated_count: 0, ai_skipped_no_key: true, warnings: ["W_AI_SKIPPED_NO_KEY"], errors: [],
      });
      expect(btn).toBeEnabled();
      expect(within(card).getByTestId("auto-setup-no-key").textContent).toContain("Gemini API");
      expect(within(card).getByTestId("auto-setup-step-sync").textContent).toContain("נוספו 3 סרטונים");
    });

    it("cancels and handles failure cleanly via ErrorBanner", async () => {
      await openSettings();
      const card = screen.getByTestId("auto-setup-card");
      fireEvent.click(within(card).getByRole("button", { name: "הגדרה וסנכרון אוטומטי מלא" }));
      await flush();
      const reqId = (bridge.commands("full_auto_setup")[0] as Record<string, unknown>)["id"] as string;
      fireEvent.click(within(card).getByRole("button", { name: "ביטול" }));
      await flush();
      expect(bridge.commands("cancel")).toHaveLength(1);

      await emit({ type: "error", job: null, re: reqId, code: "E_MODEL_DOWNLOAD", he_message: "הורדת המודל נכשלה", retryable: true, technical_detail: "timeout", details: {} });
      expect(within(card).getByTestId("auto-setup-error").textContent).toContain("הורדת המודל נכשלה");
      expect(within(card).getByRole("button", { name: "הגדרה וסנכרון אוטומטי מלא" })).toBeEnabled();
    });

    it("marks step 1 as error cleanly if sending full_auto_setup fails immediately", async () => {
      await openSettings();
      bridge.send = async () => { throw new TransportError(); };
      const card = screen.getByTestId("auto-setup-card");
      fireEvent.click(within(card).getByRole("button", { name: "הגדרה וסנכרון אוטומטי מלא" }));
      await flush();
      expect(within(card).getByTestId("auto-setup-step-cleanup").textContent).toContain("שגיאה");
      expect(within(card).getByTestId("auto-setup-error")).toBeInTheDocument();
      expect(useApp.getState().autoSetup.running).toBe(false);
    });
  });

  describe("Actionable Hebrew quota & auth alerts", () => {
    it("global toast shows direct Settings API button on E_API_DAILY_QUOTA and dismisses cleanly", async () => {
      await mountWithProject();
      await emit({ type: "error", job: null, re: "cmd-1", code: "E_API_DAILY_QUOTA", he_message: "מכסת ה-AI היומית נוצלה", retryable: true, details: {} });
      const toast = screen.getByTestId("toast");
      expect(toast.textContent).toContain("מכסת ה-AI היומית נוצלה");
      fireEvent.click(within(toast).getByRole("button", { name: "הגדרות מפתח API" }));
      await flush();
      expect(useApp.getState().screen).toBe("settings");
      expect(screen.queryByTestId("toast")).toBeNull();
    });

    it("Processing screen shows direct Settings API button and resume label on E_API_DAILY_QUOTA", async () => {
      await mountWithProject();
      await act(async () => { await nav.open("C:/ws/פרק 81"); });
      act(() => useApp.setState({ keys: { gemini: true, anthropic: false } }));
      fireEvent.click(within(screen.getByTestId("setup-actions")).getByRole("button", { name: "התחלת עיבוד" }));
      await flush();
      await emit({ type: "job_accepted", job: "j1", stages: ["ingest", "transcribe", "decide", "review", "optimize", "export"], memory_tier: "standard", warnings: [] });
      await emit({ type: "error", job: "j1", stage: "decide", code: "E_API_DAILY_QUOTA", he_message: "מכסת ה-AI היומית נוצלה", retryable: true, details: {} });
      const card = screen.getByTestId("error-card");
      expect(within(card).getByRole("button", { name: "המשך מהנקודה שבה נעצר" })).toBeInTheDocument();
      fireEvent.click(within(card).getByRole("button", { name: "הגדרות מפתח API" }));
      await flush();
      expect(useApp.getState().screen).toBe("settings");
    });

    it("LearningHub surfaces E_API_DAILY_QUOTA via learning-error banner with Settings API shortcut", async () => {
      await mountWithProject();
      act(() => nav.go("learning"));
      await flush();
      await emit({ type: "learning_catalog", items: [{ id: "v1", platform: "youtube", url: "https://youtu.be/v1", title: "פרק", ai_rating: null, editor_rating: null }], total: 1, youtube: 1, tiktok: 0, rated: 0 });
      fireEvent.click(screen.getByRole("button", { name: /דרג ונתח עם/ }));
      await flush();
      const cmdId = (bridge.commands("rate_catalog_videos")[0] as Record<string, unknown>)["id"] as string;
      await emit({ type: "error", job: null, re: cmdId, code: "E_API_DAILY_QUOTA", he_message: "מכסת ה-AI היומית נוצלה", retryable: true, details: {} });
      const errBanner = screen.getByTestId("learning-error");
      expect(errBanner.textContent).toContain("מכסת ה-AI היומית נוצלה");
      expect(screen.queryByTestId("toast")).toBeNull();                                      // inline error suppresses duplicate top toast
      fireEvent.click(within(errBanner).getByRole("button", { name: "הגדרות מפתח API" }));
      await flush();
      expect(useApp.getState().screen).toBe("settings");
    });

    it("dismissing Processing error via Settings shortcut clears toast, saveKey clears stale quota errors, and budget banner never flips to learning-error", async () => {
      await mountWithProject();
      await act(async () => { await nav.open("C:/ws/פרק 81"); });
      act(() => useApp.setState({ keys: { gemini: true, anthropic: false } }));
      fireEvent.click(within(screen.getByTestId("setup-actions")).getByRole("button", { name: "התחלת עיבוד" }));
      await flush();
      await emit({ type: "job_accepted", job: "j2", stages: ["ingest", "transcribe", "decide", "review", "optimize", "export"], memory_tier: "standard", warnings: [] });
      await emit({ type: "error", job: "j2", stage: "decide", code: "E_API_DAILY_QUOTA", he_message: "מכסת ה-AI היומית נוצלה", retryable: true, details: {} });
      fireEvent.click(within(screen.getByTestId("error-card")).getByRole("button", { name: "הגדרות מפתח API" }));
      await flush();
      expect(useApp.getState().screen).toBe("settings");
      expect(screen.queryByTestId("toast")).toBeNull();

      act(() => useApp.setState((s) => ({
        lastError: { code: "E_API_DAILY_QUOTA", he_message: "מכסה", re: null },
        intel: { ...s.intel, error: { code: "E_API_DAILY_QUOTA", he_message: "מכסה", technical: null } },
        autoSetup: { ...s.autoSetup, error: { code: "E_API_DAILY_QUOTA", he_message: "מכסה", technical: null } },
      })));
      expect(await actions.saveKey("anthropic", "sk-ant-new")).toBe(true);
      expect(useApp.getState().lastError).toBeNull();
      expect(useApp.getState().intel.error).toBeNull();
      expect(useApp.getState().autoSetup.error).toBeNull();

      act(() => nav.go("learning"));
      await flush();
      await emit({ type: "learning_catalog", items: [{ id: "v1", platform: "youtube", url: "https://youtu.be/v1", title: "פרק", ai_rating: null, editor_rating: null }], total: 1, youtube: 1, tiktok: 0, rated: 0 });
      fireEvent.click(screen.getByRole("button", { name: /דרג ונתח עם/ }));
      await flush();
      const rateId = (bridge.commands("rate_catalog_videos")[0] as Record<string, unknown>)["id"] as string;
      await emit({ type: "error", job: null, re: rateId, code: "E_BUDGET_CAP_REACHED", he_message: "הגעת לתקרת התקציב", retryable: false, details: {} });
      expect(screen.getByTestId("learning-budget")).toBeInTheDocument();
      act(() => actions.dismissError());
      expect(screen.getByTestId("learning-budget")).toBeInTheDocument();
      expect(screen.queryByTestId("learning-error")).toBeNull();
    });

    it("AutoSetupCard shows live Step 3 percentage + progressbar, Copy Error includes details fallback, and IntelligenceSection refreshes open TikTok tab after sync", async () => {
      const writeText = vi.fn(async () => undefined);
      Object.assign(navigator, { clipboard: { writeText } });
      await mountWithProject();
      act(() => nav.go("settings"));
      await flush();

      // 1) Step 3 live percentage + progressbar inside AutoSetupCard
      const card = screen.getByTestId("auto-setup-card");
      fireEvent.click(within(card).getByRole("button", { name: "הגדרה וסנכרון אוטומטי מלא" }));
      await flush();
      const reqId = (bridge.commands("full_auto_setup")[0] as Record<string, unknown>)["id"] as string;
      await emit({
        type: "auto_setup_progress", re: reqId, step: "sync", step_index: 3, total_steps: 4,
        text_he: "סורק 2/5 פלייליסטים (40%)...", done_items: 2, total_items: 5, percent: 40,
        steps: [
          { id: "cleanup", label_he: "ניקוי קבצים זמניים ואיפוס מצב סנכרון", status: "done", detail_he: "הסביבה נקייה" },
          { id: "model", label_he: "הורדת מודל תמלול", status: "done", detail_he: "מוכן" },
          { id: "sync", label_he: "סנכרון פלייליסטים מ-YouTube ו-TikTok", status: "running", detail_he: "סורק 2/5 פלייליסטים (40%)..." },
          { id: "insights", label_he: "הפקת תובנות AI", status: "pending", detail_he: "" },
        ],
      });
      expect(within(card).getByTestId("auto-setup-percent").textContent).toContain("2/5 (40%)");
      const syncRow = within(card).getByTestId("auto-setup-step-sync");
      expect(syncRow.textContent).toContain("40%");
      expect(within(syncRow).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "40");
      // live title (pulsing text, no skeleton bars) only while syncing
      await emit({
        type: "auto_setup_progress", re: reqId, step: "sync", step_index: 3, total_steps: 4,
        text_he: "מסנכרן סרטון 3/5 (40%)...", done_items: 2, total_items: 5, percent: 40, current_title: "כותרת הסרטון",
        steps: [{ id: "sync", label_he: "סנכרון פלייליסטים מ-YouTube ו-TikTok", status: "running", detail_he: "" }],
      });
      expect(within(card).getByTestId("auto-setup-sync-live-title").textContent).toBe('מסנכרן (3/5): "כותרת הסרטון"');
      expect(card.querySelector(".skeleton")).toBeNull();
      expect(within(card).getByTestId("auto-setup-sync-live-title").className).toContain("animate-pulse");
      // live sub-stage + per-video % + exact active model on the same line; the sync row never repeats the header text
      await emit({
        type: "auto_setup_progress", re: reqId, step: "sync", step_index: 3, total_steps: 4,
        text_he: "מסנכרן סרטון 3/5 (40%)...", done_items: 2, total_items: 5, percent: 40, current_title: "כותרת הסרטון",
        item_stage: "מתמלל", item_percent: 65, active_model: "ivrit-ai/whisper-large-v3-turbo-ct2",
        steps: [{ id: "sync", label_he: "סנכרון פלייליסטים מ-YouTube ו-TikTok", status: "running", detail_he: "מסנכרן סרטון 3/5 (40%)..." }],
      });
      expect(within(card).getByTestId("auto-setup-sync-live-title").textContent).toBe('מסנכרן (3/5): "כותרת הסרטון" — מתמלל (65%) · ivrit-ai/whisper-large-v3-turbo-ct2');
      expect(within(within(card).getByTestId("auto-setup-step-sync")).queryByText("מסנכרן סרטון 3/5 (40%)...")).toBeNull();
      await emit({
        type: "auto_setup_progress", re: reqId, step: "sync", step_index: 3, total_steps: 4,
        text_he: "מסנכרן סרטון 3/5 (40%)...", done_items: 2, total_items: 5, percent: 40, current_title: "כותרת הסרטון",
        steps: [{ id: "sync", label_he: "סנכרון פלייליסטים מ-YouTube ו-TikTok", status: "running", detail_he: "" }],
      });
      expect(within(card).getByTestId("auto-setup-sync-live-title").textContent).toBe('מסנכרן (3/5): "כותרת הסרטון"');   // live fields cleared with the next event

      // 2) E_PROTOCOL with technical_detail=null still exposes details in ErrorBanner and copies it
      await emit({
        type: "error", job: null, re: reqId, code: "E_PROTOCOL",
        he_message: "הודעה לא תקינה בין הממשק למנוע", retryable: false,
        details: { reason: ": union_tag_invalid" }, technical_detail: null,
      });
      const errCard = within(card).getByTestId("auto-setup-error");
      expect(within(errCard).getByTestId("technical-detail").textContent).toContain("union_tag_invalid");
      fireEvent.click(within(errCard).getByRole("button", { name: "העתק שגיאה" }));
      await flush();
      expect(writeText).toHaveBeenCalledWith(expect.stringContaining("union_tag_invalid"));

      // 3) IntelligenceSection refreshes an already-open TikTok insights tab when status updates after first sync
      await emit({
        type: "intelligence_status", busy: false, youtube_items: 1, tiktok_items: 0, synced_at: "2026-12-20T10:00:00Z", sources: [],
        files: [
          { name: "youtube_style_guide", exists: true, mtime: 1 },
          { name: "tiktok_shorts_insights", exists: false, mtime: null },
          { name: "editor_thinking_playbook", exists: true, mtime: 1 },
        ],
      });
      await flush();
      fireEvent.click(screen.getByRole("tab", { name: /תובנות שורטס מטיקטוק/ }));
      await flush();
      const readsBefore = bridge.commands("read_intelligence_file").filter((c) => c["name"] === "tiktok_shorts_insights").length;
      await emit({
        type: "intelligence_status", busy: false, youtube_items: 1, tiktok_items: 21, synced_at: "2026-12-20T10:05:00Z", sources: [],
        files: [
          { name: "youtube_style_guide", exists: true, mtime: 1 },
          { name: "tiktok_shorts_insights", exists: true, mtime: 2 },
          { name: "editor_thinking_playbook", exists: true, mtime: 2 },
        ],
      });
      await flush();
      const readsAfter = bridge.commands("read_intelligence_file").filter((c) => c["name"] === "tiktok_shorts_insights").length;
      expect(readsAfter).toBe(readsBefore + 1);
    });

    it("LearningHub resolves local cached TikTok thumbnails via fileUrl, sets no-referrer, preserves YouTube URLs, and recovers from broken images on refresh", async () => {
      bridge.fileUrl = async (p: string) => `http://asset.localhost/${encodeURIComponent(p)}`;
      await mountWithProject();
      act(() => nav.go("learning"));
      await flush();
      await emit({
        type: "learning_catalog", total: 2, youtube: 1, tiktok: 1, rated: 0,
        items: [
          { id: "tt1", platform: "tiktok", url: "https://www.tiktok.com/@a/video/tt1", title: "טיק מקומי", thumbnail_url: "C:/app/profiles/channel_intelligence/thumbs/tiktok_tt1.webp", upload_date: "20261220", duration_sec: 30, view_count: 100, like_count: 10, comment_count: 1, engagement_rate: 0.1, ai_rating: null, ai_explanation: null, editor_rating: null, editor_note: null },
          { id: "yt1", platform: "youtube", url: "https://www.youtube.com/watch?v=yt1", title: "יוטיוב", thumbnail_url: "https://i.ytimg.com/vi/yt1/hqdefault.jpg", upload_date: "20261219", duration_sec: 600, view_count: 500, like_count: 20, comment_count: 2, engagement_rate: 0.04, ai_rating: null, ai_explanation: null, editor_rating: null, editor_note: null },
        ],
      });
      await flush();
      const rows = screen.getAllByTestId("learning-row");
      const ttImg = rows[0]!.querySelector("img")!;
      const ytImg = rows[1]!.querySelector("img")!;
      expect(ttImg.getAttribute("src")).toContain("http://asset.localhost/");
      expect(ttImg.getAttribute("referrerpolicy")).toBe("no-referrer");
      expect(ytImg.getAttribute("src")).toBe("https://i.ytimg.com/vi/yt1/hqdefault.jpg");
      expect(ytImg.getAttribute("referrerpolicy")).toBe("no-referrer");

      // Simulate broken thumbnail -> fallback shown -> catalog refresh with new local path recovers image
      fireEvent.error(ttImg);
      expect(within(rows[0]!).getByTestId("thumb-fallback")).toBeInTheDocument();
      await emit({
        type: "learning_catalog", total: 2, youtube: 1, tiktok: 1, rated: 0,
        items: [
          { id: "tt1", platform: "tiktok", url: "https://www.tiktok.com/@a/video/tt1", title: "טיק מקומי", thumbnail_url: "C:/app/profiles/channel_intelligence/thumbs/tiktok_tt1.jpg", upload_date: "20261220", duration_sec: 30, view_count: 100, like_count: 10, comment_count: 1, engagement_rate: 0.1, ai_rating: null, ai_explanation: null, editor_rating: null, editor_note: null },
          { id: "yt1", platform: "youtube", url: "https://www.youtube.com/watch?v=yt1", title: "יוטיוב", thumbnail_url: "https://i.ytimg.com/vi/yt1/hqdefault.jpg", upload_date: "20261219", duration_sec: 600, view_count: 500, like_count: 20, comment_count: 2, engagement_rate: 0.04, ai_rating: null, ai_explanation: null, editor_rating: null, editor_note: null },
        ],
      });
      await flush();
      expect(rows[0]!.querySelector("img")?.getAttribute("src")).toContain("tiktok_tt1.jpg");
    });
  });
});
