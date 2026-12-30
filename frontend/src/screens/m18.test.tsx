// M18: launch splash, skeletons, two-item top bar, media cards, New Project flow, background runs, YouTube-style Review.
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { SyncLive } from "../components/common/ui";
import { bootSettled, SPLASH_FADE_MS, SPLASH_MAX_MS, SPLASH_MIN_MS } from "../components/common/Splash";
import { actions, nav, useApp } from "../stores/app";
import { DEFAULT_CHOICES } from "../stores/setup";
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
const DIR = "C:/ws/פרק 81";
const hello = { type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} };
const ws = { type: "workspace_info", path: "C:/ws", workspace_id: "W", marker: true, cloud_sync: null };
const master = { kind: "master", name: "Full_Podcast_Clean.mp4", path: "output/Full_Podcast_Clean.mp4", size: 1, mtime: 1 };
const srtFull = { kind: "srt_full", name: "Full_Podcast_Clean.srt", path: "output/Full_Podcast_Clean.srt", size: 1, mtime: 1 };
const url = (p: string) => `asset://localhost/${encodeURIComponent(p)}`;

beforeEach(async () => {
  bridge = await setupBridge();
  bridge.natives["api_key_status"] = () => ({ gemini: true, anthropic: false });
});
afterEach(() => vi.useRealTimers());

async function boot(items: unknown[] = [summary()]) {
  render(<App splash={false} />);
  await flush();
  await emit(hello);
  await emit(ws);
  await emit({ type: "projects", root: "C:/ws", items });
  await flush();
}

describe("launch splash", () => {
  it("settles only when the engine answered and the saved workspace's projects arrived (or the engine is down)", () => {
    const s = (health: string, projectsLoaded: boolean) => ({ engine: { health }, projectsLoaded });
    expect(bootSettled(s("starting", true), null)).toBe(false);
    expect(bootSettled(s("ready", false), null)).toBe(true);                         // nothing to restore
    expect(bootSettled(s("ready", false), "C:/ws")).toBe(false);                     // still waiting for the project list
    expect(bootSettled(s("ready", true), "C:/ws")).toBe(true);
    expect(bootSettled(s("down", false), "C:/ws")).toBe(true);                       // a dead engine is the pill's job, not the splash's
  });

  it("stays at least 600 ms, fades out smoothly, then leaves the DOM; never longer than the cap", async () => {
    vi.useFakeTimers();
    render(<App />);
    await act(async () => { bridge.emit(hello); });
    const sp = screen.getByTestId("splash");
    expect(sp.getAttribute("role")).toBe("status");
    expect(sp.querySelector("svg")).not.toBeNull();                                  // bespoke SVG, no library
    await act(async () => { vi.advanceTimersByTime(SPLASH_MIN_MS - 50); });
    expect(screen.getByTestId("splash").getAttribute("data-leaving")).toBe("false"); // settled early, still on screen
    await act(async () => { vi.advanceTimersByTime(60); });
    expect(screen.getByTestId("splash").getAttribute("data-leaving")).toBe("true");
    await act(async () => { vi.advanceTimersByTime(SPLASH_FADE_MS + 10); });
    expect(screen.queryByTestId("splash")).toBeNull();
  });

  it("waits for a slow engine but gives up at the cap", async () => {
    vi.useFakeTimers();
    render(<App />);
    await act(async () => { vi.advanceTimersByTime(SPLASH_MIN_MS * 2); });
    expect(screen.getByTestId("splash").getAttribute("data-leaving")).toBe("false");
    await act(async () => { vi.advanceTimersByTime(SPLASH_MAX_MS); });
    await act(async () => { vi.advanceTimersByTime(SPLASH_FADE_MS + 10); });
    expect(screen.queryByTestId("splash")).toBeNull();
  });
});

describe("Home: media cards, skeletons, the one primary action", () => {
  it("shows shimmer cards (no 'loading' text) until the project list arrives", async () => {
    render(<App splash={false} />);
    await flush();
    await emit(hello);
    await emit(ws);
    expect(screen.getByTestId("projects-skeleton")).toBeInTheDocument();
    expect(screen.queryByText(/טוען\.\.\./)).toBeNull();
    await emit({ type: "projects", root: "C:/ws", items: [summary()] });
    expect(screen.queryByTestId("projects-skeleton")).toBeNull();
    expect(screen.getAllByTestId("project-card")).toHaveLength(1);
  });

  it("a card shows its real still, title, status and quick actions; an older project gets the dark placeholder", async () => {
    await boot([summary({ stage: "done", outputs: [master], thumbnail_path: ".studio/thumb.jpg" }),
                summary({ dir: "C:/ws/ישן", display_name: "ישן", project_id: "Q", thumbnail_path: null })]);
    const [card, old] = screen.getAllByTestId("project-card");
    await flush();
    expect(within(card!).getByRole("img", { name: "פרק 81" }).getAttribute("src")).toBe(url(`${DIR}/.studio/thumb.jpg`));
    expect(within(card!).getByText("הושלם")).toBeInTheDocument();
    for (const a of ["פתח תוצאות", "הפק שורטס נוספים"]) expect(within(card!).getByRole("button", { name: a })).toBeInTheDocument();
    expect(within(card!).getByRole("button", { name: /נקה קובצי ביניים/ })).toBeEnabled();
    expect(within(old!).getByTestId("thumb").getAttribute("data-state")).toBe("none");
    expect(within(old!).queryByRole("img")).toBeNull();
  });

  it("'+ פתיחת פרויקט חדש' opens the New Project screen; the top bar keeps only three places", async () => {
    await boot();
    const nav_ = screen.getByRole("navigation", { name: "ניווט ראשי" });
    expect(within(nav_).getAllByRole("button").map((b) => b.textContent)).toEqual(["פרויקטים", "מאגר למידה", "הגדרות"]);
    fireEvent.click(screen.getByRole("button", { name: "+ פתיחת פרויקט חדש" }));
    expect(useApp.getState().screen).toBe("new");
    expect(screen.getByTestId("breadcrumb").textContent).toContain("פרויקט חדש");
  });
});

describe("New Project: one screen from a raw video to a running job", () => {
  async function openNew() {
    await boot([]);
    await emit({ type: "persona", scope: "app", path: "p.yaml", text: "", parsed: { editor_prompt: "את עורכת פודקאסטים בעברית.\nשמרי על הסיפור." }, errors: [], is_default: false });
    await emit({ type: "short_examples", library_dir: "C:/lib", items: [{ id: "short_001", display_name: "א", rating: 5 }, { id: "short_002", display_name: "ב", rating: 2 }] });
    fireEvent.click(screen.getByRole("button", { name: "+ פתיחת פרויקט חדש" }));
  }

  it("previews the calibrated prompt, picks every library example by default, and names the project after the video", async () => {
    await openNew();
    expect(screen.getByTestId("prompt-preview").textContent).toContain("את עורכת פודקאסטים בעברית.");
    expect(([screen.getByLabelText("דוגמה short_001"), screen.getByLabelText("דוגמה short_002")] as HTMLInputElement[]).map((b) => b.checked)).toEqual([true, true]);
    expect(screen.getByLabelText("כמות שורטס לפרק: מינימום")).toHaveAttribute("type", "number");
    expect(screen.getByRole("button", { name: "צור והתחל עיבוד" })).toBeDisabled();
    bridge.natives["pick_videos"] = () => ["D:/raw/פרק_82.mp4"];
    fireEvent.click(screen.getByRole("button", { name: "בחירת קובץ וידאו מהמחשב" }));
    await flush();
    expect((screen.getByLabelText("שם הפרויקט") as HTMLInputElement).value).toBe("פרק 82");
    expect(screen.getByTestId("chosen-video").textContent).toContain("פרק_82.mp4");
    expect(screen.getByRole("button", { name: "צור והתחל עיבוד" })).toBeEnabled();
  });

  it("'צור והתחל עיבוד' creates the project, copies the video, saves the example choice, selects it and starts", async () => {
    await openNew();
    fireEvent.change(screen.getByLabelText("נתיב לקובץ וידאו"), { target: { value: "\"D:/raw/גולמי.mp4\"" } });
    fireEvent.click(screen.getByRole("button", { name: "הוספה" }));
    fireEvent.click(screen.getByLabelText("דוגמה short_002"));                           // keep only the 5-star example
    fireEvent.click(screen.getByRole("button", { name: "צור והתחל עיבוד" }));
    await flush();
    const create = bridge.commands("create_project")[0]!;
    expect(create).toMatchObject({ display_name: "גולמי" });
    expect(screen.getByTestId("launch-progress").textContent).toContain("יוצר את תיקיית הפרויקט");
    await emit({ type: "project_created", re: create["id"], dir: "C:/ws/גולמי", project_id: "N", meta: {} });
    await flush();
    expect(bridge.commands("update_project_meta").at(-1)).toMatchObject({ project_dir: "C:/ws/גולמי", selected_short_example_ids: ["short_001"] });
    const imp = bridge.commands("import_input_video")[0]!;
    expect(imp).toMatchObject({ project_dir: "C:/ws/גולמי", source: "D:/raw/גולמי.mp4" });
    await emit({ type: "input_copy_progress", re: imp["id"], project_dir: "C:/ws/גולמי", name: "גולמי.mp4", copied_bytes: 1, total_bytes: 4 });
    expect(screen.getByTestId("launch-progress").textContent).toContain("מעתיק");
    await emit({ type: "input_copied", project_dir: "C:/ws/גולמי", path: "input/גולמי.mp4", already_inside: false,
                 summary: summary({ dir: "C:/ws/גולמי", display_name: "גולמי", project_id: "N" }) });
    const sel = bridge.commands("select_inputs")[0]!;
    expect(sel).toMatchObject({ project_dir: "C:/ws/גולמי", video: ["input/גולמי.mp4"] });
    expect(bridge.commands("start_job")).toHaveLength(0);                               // never before the engine confirmed the selection
    await emit({ type: "inputs_selected", re: sel["id"], selection: {} });
    await flush();
    expect(bridge.commands("start_job")[0]).toMatchObject({ project_dir: "C:/ws/גולמי", mode: "auto", until_stage: "decide" });
    expect(useApp.getState().screen).toBe("processing");
    expect(useApp.getState().launch).toBeNull();
  });

  it("a refused copy stops the chain with a Hebrew reason, and a retry copies into the same project", async () => {
    await openNew();
    fireEvent.change(screen.getByLabelText("נתיב לקובץ וידאו"), { target: { value: "D:/raw/גדול.mp4" } });
    fireEvent.click(screen.getByRole("button", { name: "הוספה" }));
    fireEvent.click(screen.getByRole("button", { name: "צור והתחל עיבוד" }));
    await flush();
    await emit({ type: "project_created", re: bridge.commands("create_project")[0]!["id"], dir: "C:/ws/גדול", project_id: "N", meta: {} });
    await flush();
    const imp = bridge.commands("import_input_video")[0]!;
    await emit({ type: "error", re: imp["id"], code: "E_DISK_SPACE", he_message: "אין מספיק מקום פנוי בדיסק", retryable: true, details: {} });
    expect(screen.getByTestId("launch-error").textContent).toContain("אין מספיק מקום פנוי בדיסק");
    expect(bridge.commands("start_job")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "צור והתחל עיבוד" }));
    await flush();
    expect(bridge.commands("create_project")).toHaveLength(1);                         // no second project folder
    expect(bridge.commands("import_input_video")).toHaveLength(2);
  });

  it("supports creating a project from a YouTube video URL (even inside a playlist) with download progress", async () => {
    await openNew();
    fireEvent.click(screen.getByRole("tab", { name: /קישור/ }));
    const input = screen.getByLabelText("קישור לסרטון YouTube");
    // Pure playlist URL without a video ID is rejected clearly
    fireEvent.change(input, { target: { value: "https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I" } });
    fireEvent.click(screen.getByRole("button", { name: "אישור" }));
    expect(screen.getByTestId("youtube-url-error").textContent).toContain("סרטון YouTube בודד");
    expect(screen.getByRole("button", { name: "צור והתחל עיבוד" })).toBeDisabled();

    // Single video URL copied from inside a playlist is accepted cleanly
    const ytUrl = "https://www.youtube.com/watch?v=7GOjkJK6748&list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I&index=2";
    fireEvent.change(input, { target: { value: ytUrl } });
    fireEvent.click(screen.getByRole("button", { name: "אישור" }));
    expect(screen.queryByTestId("youtube-url-error")).toBeNull();
    expect(screen.getByTestId("chosen-video").textContent).toContain("7GOjkJK6748");
    expect((screen.getByLabelText("שם הפרויקט") as HTMLInputElement).value).toBe("פרק 7GOjkJK6748");

    // Non-URL text or invalid URL in the YouTube tab clears stale source instead of treating it as a local file
    fireEvent.change(input, { target: { value: "youtube.com/watch?v=7GOjkJK6748" } });
    fireEvent.click(screen.getByRole("button", { name: "אישור" }));
    expect(screen.getByTestId("youtube-url-error")).toBeInTheDocument();
    expect(screen.queryByTestId("chosen-video")).toBeNull();
    expect(screen.getByRole("button", { name: "צור והתחל עיבוד" })).toBeDisabled();

    // Re-enter valid URL, cancel mid-download, and retry cleanly
    fireEvent.change(input, { target: { value: ytUrl } });
    fireEvent.click(screen.getByRole("button", { name: "אישור" }));

    fireEvent.click(screen.getByRole("button", { name: "צור והתחל עיבוד" }));
    await flush();
    const create = bridge.commands("create_project")[0]!;
    await emit({ type: "project_created", re: create["id"], dir: "C:/ws/פרק 7GOjkJK6748", project_id: "Y", meta: {} });
    await flush();
    const imp = bridge.commands("import_input_video")[0]!;
    expect(imp).toMatchObject({ project_dir: "C:/ws/פרק 7GOjkJK6748", source: ytUrl });
    await emit({ type: "input_copy_progress", re: imp["id"], project_dir: "C:/ws/פרק 7GOjkJK6748", name: "YouTube (7GOjkJK6748)", copied_bytes: 500, total_bytes: 1000, phase: "download" });
    expect(screen.getByTestId("launch-progress").textContent).toContain("מוריד את הווידאו מ-YouTube");
    fireEvent.click(screen.getByRole("button", { name: "ביטול" }));
    await flush();
    expect(bridge.commands("cancel")).toHaveLength(1);
    await emit({ type: "error", re: imp["id"], code: "E_CANCELLED", he_message: "העיבוד בוטל", retryable: false, details: {} });
    expect(screen.getByTestId("launch-error").textContent).toContain("העיבוד בוטל");

    // Retry reuses the existing project dir and updates examples if changed
    fireEvent.click(screen.getByLabelText("דוגמה short_002"));
    fireEvent.change(screen.getByLabelText("כמות שורטס לפרק: מינימום"), { target: { value: "4" } });
    await act(async () => { actions.setChoices({ pauseForReview: false }); });
    fireEvent.click(screen.getByRole("button", { name: "צור והתחל עיבוד" }));
    await flush();
    expect(bridge.commands("create_project")).toHaveLength(1);
    expect(bridge.commands("update_project_meta").at(-1)).toMatchObject({ project_dir: "C:/ws/פרק 7GOjkJK6748", selected_short_example_ids: ["short_001"] });
    const imp2 = bridge.commands("import_input_video")[1]!;

    // Switch mid-download (before input_copied) to an existing project on the Review screen with loaded review_data and distinct choices
    localStorage.setItem(`ps.setup.${DIR}`, JSON.stringify({ ...DEFAULT_CHOICES, shorts: { ...DEFAULT_CHOICES.shorts, min_count: 2 } }));
    await emit({ type: "projects", root: "C:/ws", items: [summary({ stage: "awaiting_review", allow_cloud: false })] });
    await act(async () => { await nav.open(DIR); });
    await emit({
      type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 120,
      unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts: [], edit_sheet: "דוח",
      keeps: [{ id: "K01", start_sec: 0, end_sec: 30, confidence: "green", tags: [], w_start: 0, w_end: 30, start_opts: [], end_opts: [], alternatives: [] }],
    });
    expect(useApp.getState().screen).toBe("review");
    expect(useApp.getState().pausedForReview).toBe(true);
    expect(useApp.getState().review).not.toBeNull();
    expect(useApp.getState().choices.shorts.min_count).toBe(2);

    await emit({ type: "input_copied", re: imp2["id"], project_dir: "C:/ws/פרק 7GOjkJK6748", path: "input/פרק.mp4", already_inside: false,
                 summary: summary({ dir: "C:/ws/פרק 7GOjkJK6748", display_name: "פרק 7GOjkJK6748", project_id: "Y" }) });
    const sel = bridge.commands("select_inputs")[0]!;
    expect(sel).toMatchObject({ project_dir: "C:/ws/פרק 7GOjkJK6748", video: ["input/פרק.mp4"] });
    await emit({ type: "inputs_selected", re: sel["id"], selection: {} });
    await flush();
    const jobCmd = bridge.commands("start_job")[0]!;
    expect(jobCmd).toMatchObject({ project_dir: "C:/ws/פרק 7GOjkJK6748", settings: { shorts: { min_count: 4 } } });
    expect(jobCmd).not.toHaveProperty("until_stage");                                    // used launch.choices (pauseForReview=false), not DIR's
    expect(useApp.getState().launch).toBeNull();
    expect(useApp.getState().jobDir).toBe("C:/ws/פרק 7GOjkJK6748");
    // Active Review screen, review data, currentDir, choices, and pausedForReview for DIR remain completely intact
    expect(useApp.getState().screen).toBe("review");
    expect(useApp.getState().currentDir).toBe(DIR);
    expect(useApp.getState().review).not.toBeNull();
    expect(useApp.getState().pausedForReview).toBe(true);
    expect(useApp.getState().choices.shorts.min_count).toBe(2);
    expect(useApp.getState().choices.allowCloud).toBe(false);

    // Watching the background job (dir !== currentDir) restores jobChoices + exact pausedForReview and clears DIR's stale review
    await act(async () => { nav.watchJob(); });
    expect(useApp.getState().screen).toBe("processing");
    expect(useApp.getState().currentDir).toBe("C:/ws/פרק 7GOjkJK6748");
    expect(useApp.getState().choices.shorts.min_count).toBe(4);
    expect(useApp.getState().pausedForReview).toBe(false);
    expect(useApp.getState().review).toBeNull();
  });

  it("handles leaving New Project during creating, returning via nav.go('new'), and launching with launch.choices", async () => {
    await openNew();
    localStorage.setItem(`ps.setup.${DIR}`, JSON.stringify({ ...DEFAULT_CHOICES, shorts: { ...DEFAULT_CHOICES.shorts, min_count: 2 } }));
    await emit({ type: "projects", root: "C:/ws", items: [summary({ stage: "awaiting_review", allow_cloud: true })] });
    fireEvent.click(screen.getByRole("tab", { name: /קישור/ }));
    fireEvent.change(screen.getByLabelText("קישור לסרטון YouTube"), { target: { value: "https://youtu.be/7GOjkJK6748" } });
    fireEvent.click(screen.getByRole("button", { name: "אישור" }));
    fireEvent.change(screen.getByLabelText("כמות שורטס לפרק: מינימום"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "צור והתחל עיבוד" }));
    await flush();
    const create = bridge.commands("create_project")[0]!;

    // User switches to DIR before project_created arrives
    await act(async () => { await nav.open(DIR); });
    await emit({ type: "project_created", re: create["id"], dir: "C:/ws/פרק ב", project_id: "Y2", meta: {} });
    await flush();
    expect(useApp.getState().currentDir).toBe(DIR);
    expect(bridge.commands("import_input_video")[0]).toMatchObject({ project_dir: "C:/ws/פרק ב", source: "https://youtu.be/7GOjkJK6748" });

    // User returns to New Project before inputs_selected; remount seeds launch fields and transitions to Processing on the new dir
    await act(async () => { nav.go("new"); });
    expect(useApp.getState().currentDir).toBe("C:/ws/פרק ב");
    expect(useApp.getState().choices.shorts.min_count).toBe(5);
    expect(screen.getByTestId("chosen-video").textContent).toContain("7GOjkJK6748");
    expect((screen.getByLabelText("שם הפרויקט") as HTMLInputElement).value).toBe("פרק 7GOjkJK6748");
    await emit({ type: "input_copied", project_dir: "C:/ws/פרק ב", path: "input/v.mp4", already_inside: false,
                 summary: summary({ dir: "C:/ws/פרק ב", display_name: "פרק ב", project_id: "Y2" }) });
    const sel = bridge.commands("select_inputs")[0]!;
    await emit({ type: "inputs_selected", re: sel["id"], selection: {} });
    await flush();
    expect(useApp.getState().screen).toBe("processing");
    expect(useApp.getState().currentDir).toBe("C:/ws/פרק ב");
    expect(useApp.getState().jobDir).toBe("C:/ws/פרק ב");
    expect(useApp.getState().choices.shorts.min_count).toBe(5);
    expect(bridge.commands("start_job")[0]).toMatchObject({ project_dir: "C:/ws/פרק ב", settings: { shorts: { min_count: 5 } } });
  });

  it("watchJob restores pausedForReview=true and awaits review even when currentDir === jobDir after hub navigation", async () => {
    await openNew();
    // Simulate having previously visited a finished project (pausedForReview=false) before opening New Project
    await act(async () => { useApp.setState({ pausedForReview: false }); });
    fireEvent.click(screen.getByRole("tab", { name: /קישור/ }));
    fireEvent.change(screen.getByLabelText("קישור לסרטון YouTube"), { target: { value: "https://youtu.be/7GOjkJK6748" } });
    fireEvent.click(screen.getByRole("button", { name: "אישור" }));
    fireEvent.click(screen.getByRole("button", { name: "צור והתחל עיבוד" }));
    await flush();
    const create = bridge.commands("create_project")[0]!;
    await emit({ type: "project_created", re: create["id"], dir: "C:/ws/פרק ג", project_id: "Y3", meta: {} });
    await flush();
    // Navigate to Hub while copying (`currentDir` remains "C:/ws/פרק ג")
    await act(async () => { nav.go("hub"); });
    await emit({ type: "input_copied", project_dir: "C:/ws/פרק ג", path: "input/v.mp4", already_inside: false,
                 summary: summary({ dir: "C:/ws/פרק ג", display_name: "פרק ג", project_id: "Y3" }) });
    const sel = bridge.commands("select_inputs")[0]!;
    await emit({ type: "inputs_selected", re: sel["id"], selection: {} });
    await flush();
    await act(async () => { nav.watchJob(); });
    expect(useApp.getState().screen).toBe("processing");
    expect(useApp.getState().currentDir).toBe("C:/ws/פרק ג");
    expect(useApp.getState().pausedForReview).toBe(true);
    await emit({ type: "job_done", job: "j", outputs: [], duration_sec: 1, warnings: [] });
    await flush();
    expect(bridge.commands("get_review").at(-1)).toMatchObject({ project_dir: "C:/ws/פרק ג" });
  });

  it("Setup supports pasting a YouTube URL, clamping >100% progress, and rejecting credentials", async () => {
    await boot([summary({ inputs: [] })]);
    await act(async () => { await nav.open(DIR); });
    const setupInput = screen.getByLabelText("נתיב לקובץ וידאו");
    fireEvent.change(setupInput, { target: { value: "https://user:pw@youtube.com/watch?v=7GOjkJK6748" } });
    fireEvent.click(screen.getByRole("button", { name: "הוספה" }));
    expect(screen.getByTestId("setup-url-error")).toBeInTheDocument();
    expect(bridge.commands("import_input_video")).toHaveLength(0);

    fireEvent.change(setupInput, { target: { value: "https://youtu.be/7GOjkJK6748" } });
    fireEvent.click(screen.getByRole("button", { name: "הוספה" }));
    await flush();
    const imp = bridge.commands("import_input_video").at(-1)!;
    expect(imp).toMatchObject({ project_dir: DIR, source: "https://youtu.be/7GOjkJK6748" });
    await emit({ type: "input_copy_progress", re: imp["id"], project_dir: DIR, name: "YouTube (7GOjkJK6748)", copied_bytes: 120, total_bytes: 100, phase: "download" });
    expect(screen.getByTestId("copy-progress").textContent).toContain("מוריד את");
    expect(screen.getByTestId("copy-progress").textContent).toContain("100%");
  });
});

describe("Processing in the background", () => {
  async function running() {
    await boot([summary()]);
    await act(async () => { await nav.open(DIR); });
    await act(async () => { await (await import("../stores/app")).actions.start(); });
    await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] });
    await emit({ type: "stage", job: "j", stage: "transcribe", status: "started" });
    await emit({ type: "live_thought", job: "j", stage: "transcribe", text_he: "מתמלל את הדקה השלישית" });
  }

  it("shows the studio loader, a stage bar and the live thought; 'continue in background' keeps the job and the card shows it", async () => {
    await running();
    expect(screen.getByTestId("processing-hero").querySelector("svg")).not.toBeNull();
    expect(screen.getByTestId("live-thought").textContent).toBe("מתמלל את הדקה השלישית");
    expect(screen.queryByTestId("xray-drawer")).toBeNull();                          // the drawer starts collapsed
    fireEvent.click(screen.getByRole("button", { name: "חזור לפרויקטים (המשך ברקע)" }));
    expect(useApp.getState().screen).toBe("hub");
    expect(bridge.commands("cancel")).toHaveLength(0);
    const card = screen.getByTestId("project-card");
    expect(within(card).getByTestId("bg-running").textContent).toContain("מעבד ברקע...");
    expect(within(card).getByTestId("card-thought").textContent).toBe("מתמלל את הדקה השלישית");
    expect(within(card).queryByRole("button", { name: /נקה קובצי ביניים/ })).toBeDisabled();
    fireEvent.click(within(card).getByRole("button", { name: "חזור למסך העיבוד" }));
    expect(useApp.getState().screen).toBe("processing");
  });

  it("finishing while the editor watches opens the results; finishing in the background does not move her", async () => {
    await running();
    await act(async () => { useApp.setState({ pausedForReview: false }); });
    await emit({ type: "job_done", job: "j", outputs: [], duration_sec: 9 });
    expect(useApp.getState().screen).toBe("review");
    await act(async () => { nav.go("hub"); });
    await act(async () => { await nav.open(DIR); });
    await act(async () => { await (await import("../stores/app")).actions.start(); });
    await emit({ type: "job_accepted", job: "k", stages: [], memory_tier: "standard", warnings: [] });
    await act(async () => { nav.go("hub"); useApp.setState({ pausedForReview: false }); });
    await emit({ type: "job_done", job: "k", outputs: [], duration_sec: 9 });
    expect(useApp.getState().screen).toBe("hub");
  });
});

describe("Review: player stage + playlist", () => {
  const shorts = [
    { id: "Short_01", title_he: "הרגע שהכול השתנה", virality: 92, start_sec: 100, end_sec: 145, fit: "in_range", rationale_line: "פתיחה חזקה", thumbnail_path: ".studio/thumbs/short_01.jpg" },
    { id: "Short_02", title_he: "צחוק באולפן", virality: 70, start_sec: 300, end_sec: 330, fit: "in_range", rationale_line: "רגע מצחיק", thumbnail_path: null },
  ];
  const short01 = { kind: "short", name: "Short_01.mp4", path: "output/Shorts/Short_01.mp4", size: 1, mtime: 1 };
  const short01srt = { kind: "short", name: "Short_01.srt", path: "output/Shorts/Short_01.srt", size: 1, mtime: 1 };
  async function open(outputs: unknown[]) {
    Object.assign(URL, { createObjectURL: () => "blob:vtt", revokeObjectURL: () => undefined });     // jsdom has no blob URLs
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, text: async () => "1\n00:00:01,000 --> 00:00:02,000\nשלום\n" })));
    await boot([summary({ stage: "done", outputs, thumbnail_path: ".studio/thumb.jpg" })]);
    await act(async () => { await nav.open(DIR); });
  }
  afterEach(() => vi.unstubAllGlobals());

  const metrics = { type: "episode_metrics", project_dir: DIR, metrics: { schema_version: 1, raw_duration_sec: 600, clean_duration_sec: 500, teaser_sec: 0, added_sec: 0, saved_sec: 100, saved_percent: 16.7,
    cut_count: 2, cuts_by_reason: {}, inserts: 0, shorts_count: 2, chapters_count: 0, confidence: { green: 1, yellow: 0, red: 0 }, mode: "auto", run_sec: 40, stages: {} } };
  const reviewData = { type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
    keeps: [{ id: "K01", start_sec: 0, end_sec: 60, confidence: "green", tags: [], w_start: 0, w_end: 600, start_opts: [], end_opts: [], alternatives: [] }], shorts };
  const STALE = "גרסה קודמת — יש לייצא מחדש כדי לראות את התוצאה העדכנית";

  it.each(["awaiting_review", "failed"])("a stale export (%s) is marked as a previous version and its numbers and Shorts files are not used", async (stage) => {
    await open([master, srtFull, short01, short01srt]);
    await emit({ type: "projects", root: "C:/ws", items: [summary({ stage, outputs: [master, srtFull, short01, short01srt] })] });
    await emit(metrics);
    await emit(reviewData);
    await flush();
    const banner = screen.getByTestId("stale-export");
    expect(banner.textContent).toBe(STALE);
    expect(banner.getAttribute("dir")).toBe("rtl");
    expect(screen.queryByTestId("metric-strip")).toBeNull();
    expect(screen.queryByText("הכול מיוצא ומעודכן.")).toBeNull();
    const pl = screen.getByTestId("playlist");
    expect(within(pl).queryByText("מוכן")).toBeNull();
    expect(within(pl).getByTestId("playlist-full").textContent).toContain("01:00");               // the current cut, not the 500 s of the old export
    fireEvent.click(within(pl).getByTestId("playlist-Short_01"));
    await flush();
    expect(bridge.commands("preview_request").at(-1)).toMatchObject({ src_in: 100, src_out: 145 });
    expect(document.querySelector(`[src="${url(`${DIR}/output/Shorts/Short_01.mp4`)}"]`)).toBeNull();
  });

  it("a fresh export keeps its numbers, ready badges and files, and a first review has no previous version", async () => {
    await open([master, srtFull, short01, short01srt]);
    await emit(metrics);
    await emit(reviewData);
    await flush();
    expect(screen.queryByTestId("stale-export")).toBeNull();
    expect(screen.getByTestId("metric-strip")).toBeInTheDocument();
    expect(screen.getByText("הכול מיוצא ומעודכן.")).toBeInTheDocument();
    expect(within(screen.getByTestId("playlist")).getAllByText("מוכן")).toHaveLength(2);
    fireEvent.click(screen.getByTestId("playlist-Short_01"));
    await flush();
    expect((screen.getByTestId("review-player") as HTMLVideoElement).getAttribute("src")).toBe(url(`${DIR}/output/Shorts/Short_01.mp4`));
    expect(bridge.commands("preview_request")).toHaveLength(0);
    await act(async () => { useApp.setState({ metrics: {} }); });
    await emit({ type: "projects", root: "C:/ws", items: [summary({ stage: "awaiting_review", outputs: [] })] });
    expect(screen.queryByTestId("stale-export")).toBeNull();
  });

  it("shows skeletons for the stage details and the playlist until the review data arrives", async () => {
    await open([master, srtFull]);
    const pl = screen.getByTestId("playlist");
    expect(within(pl).getByRole("status", { name: "טוען את רשימת הניגון" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "טוען את תוצאות העריכה" })).toBeInTheDocument();
  });

  it("pins the full edited podcast first, lists every Short with its still, duration and score, and plays files with their own subtitles", async () => {
    await open([master, srtFull, short01, short01srt]);
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                 keeps: [{ id: "K01", start_sec: 0, end_sec: 60, confidence: "green", tags: [], w_start: 0, w_end: 600, start_opts: [], end_opts: [], alternatives: [] }], shorts });
    await flush();
    const rows = within(screen.getByTestId("playlist")).getAllByRole("button").filter((b) => b.dataset["testid"]?.startsWith("playlist-"));
    expect(rows.map((r) => r.dataset["testid"])).toEqual(["playlist-full", "playlist-Short_01", "playlist-Short_02"]);
    expect(rows[0]!.getAttribute("aria-current")).toBe("true");
    expect(rows[0]!.textContent).toContain("הפודקאסט המלא (ערוך)");
    expect(rows[1]!.textContent).toContain("00:45");                                   // the duration pill
    expect(rows[1]!.textContent).toContain("92");
    expect(within(rows[1]!).getByRole("img").getAttribute("src")).toBe(url(`${DIR}/.studio/thumbs/short_01.jpg`));
    expect(within(rows[2]!).getByTestId("thumb").getAttribute("data-state")).toBe("none");
    expect((screen.getByTestId("review-player") as HTMLVideoElement).getAttribute("src")).toBe(url(`${DIR}/output/Full_Podcast_Clean.mp4`));
    expect(fetch).toHaveBeenCalledWith(url(`${DIR}/output/Full_Podcast_Clean.srt`));
    const cc = screen.getByRole("button", { name: "כתוביות" });
    expect(cc.textContent).toBe("כתוביות (CC)");
    expect(cc.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(cc);
    expect(cc.getAttribute("aria-pressed")).toBe("false");

    fireEvent.click(rows[1]!);                                                          // a rendered Short: its own file + its own .srt
    await flush();
    expect((screen.getByTestId("review-player") as HTMLVideoElement).getAttribute("src")).toBe(url(`${DIR}/output/Shorts/Short_01.mp4`));
    expect(fetch).toHaveBeenCalledWith(url(`${DIR}/output/Shorts/Short_01.srt`));
    expect(screen.getByTestId("short-details").textContent).toContain("פתיחה חזקה");
    expect(screen.queryByTestId("keeps")).toBeNull();
    expect(bridge.commands("preview_request")).toHaveLength(0);

    fireEvent.click(rows[2]!);                                                          // not rendered: a preview from the source
    await flush();
    expect(bridge.commands("preview_request").at(-1)).toMatchObject({ src_in: 300, src_out: 330 });
  });

  it("paused for review: no full file yet, an honest placeholder, and the final approval is the glowing primary", async () => {
    await boot([summary({ stage: "awaiting_review" })]);
    await act(async () => { await nav.open(DIR); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                 keeps: [{ id: "K01", start_sec: 0, end_sec: 60, confidence: "green", tags: [], w_start: 0, w_end: 600, start_opts: [], end_opts: [], alternatives: [] }], shorts });
    expect(screen.getByTestId("player-empty").textContent).toContain("ייווצר אחרי האישור");
    const approve = within(screen.getByTestId("review-actions")).getByRole("button", { name: "אשר וייצא סופית" });
    expect(approve).toBeEnabled();
    expect(approve.className).toContain("shadow-glow");
  });
});

describe("Settings loading states", () => {
  it("the prompt, the model list and the Shorts library shimmer instead of showing loading text", async () => {
    await boot();
    await act(async () => { nav.go("settings"); });
    expect(screen.getByTestId("prompt-skeleton")).toBeInTheDocument();
    expect(screen.getByTestId("lib-skeleton")).toBeInTheDocument();
    expect(screen.queryByText(/טוען/)).toBeNull();
    await emit({ type: "persona", scope: "app", path: "p.yaml", text: "", parsed: { editor_prompt: "פרומפט" }, errors: [], is_default: false });
    await emit({ type: "short_examples", library_dir: "C:/lib", items: [] });
    expect(screen.queryByTestId("prompt-skeleton")).toBeNull();
    expect((screen.getByLabelText("פרומפט העורכת") as HTMLTextAreaElement).value).toBe("פרומפט");
    expect(screen.getByText("הספרייה ריקה.")).toBeInTheDocument();
  });
});


/** Free-only routing is derived now: a paid Gemini key + a cap above ₪0 is what opens the manual model picker / paid routing. */
const PAID_KEY_STATUS = { gemini: true, anthropic: false, gemini_keys: [{ id: "p", tier: "paid" as const, label: "", last4: "9999" }] };
const withPaidRouting = (cap: number | null = 50) => act(async () => { useApp.setState((s) => ({ ...s, keys: PAID_KEY_STATUS, budget: { ...(s.budget ?? {}), cap_ils: cap } as never })); });

describe("Processing: top error banner, active model pill, live telemetry", () => {
  async function run(over: Record<string, unknown> = {}) {
    await boot([summary()]);
    await act(async () => { await nav.open(DIR); });
    await act(async () => { (await import("../stores/app")).actions.setChoices({ model: "gemini-2.5-flash", ...over }); });
    await withPaidRouting();
    await act(async () => { await (await import("../stores/app")).actions.start(); });
    await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] });
  }

  it("a failed stage shows the Hebrew reason AND the raw technical text above the stage list, with copy and retry", async () => {
    await run();
    const writeText = vi.fn(async () => undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    await emit({ type: "stage", job: "j", stage: "decide", status: "started" });
    await emit({ type: "error", job: "j", stage: "decide", code: "E_API_NETWORK", retryable: true, he_message: "שלב קבלת החלטות עריכה נכשל: אין חיבור לרשת (SSLError)",
                 details: {}, error_code: "E_API_NETWORK", message_he: "x", technical_detail: "SSLError: handshake failed" });
    const card = screen.getByTestId("error-card");
    expect(card.textContent).toContain("שלב קבלת החלטות עריכה נכשל");
    expect(screen.getByTestId("technical-detail").textContent).toBe("SSLError: handshake failed");   // visible, not collapsed
    expect(card.compareDocumentPosition(screen.getByTestId("stage-decide")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();   // above the stage grid
    fireEvent.click(within(card).getByRole("button", { name: "העתק שגיאה" }));
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining("SSLError: handshake failed"));
    expect(within(card).getByRole("button", { name: "נסה שוב" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "חזרה להגדרות" })).toBeInTheDocument();
  });

  it("shows the active model and follows an auto-fallback switch live", async () => {
    await run();
    expect(screen.getByTestId("model-pill").textContent).toBe("מודל פעיל: gemini-2.5-flash");
    await withPaidRouting(0);                      // a ₪0 cap derives free-only routing even with a paid key
    await emit({ type: "log", job: "j", level: "info", code: "I_AUTO_MODEL", args: { model: "gemini-2.5-flash-lite" } });
    expect(screen.getByTestId("model-pill").textContent).toBe("AI חינמי אוטומטי · gemini-2.5-flash-lite");
  });

  it("the drawer is a live monitor: counters, real free RAM / RSS / threads / encoder from heartbeats, and the last 5 milestones", async () => {
    await run();
    await emit({ type: "stage", job: "j", stage: "transcribe", status: "started" });
    await emit({ type: "progress", job: "j", stage: "transcribe", percent: 40, eta_sec: 90, detail_code: "asr_chunk", detail_args: { chunk: 4, chunks: 10 }, rss_mb: 120 });
    await emit({ type: "heartbeat", rss_mb: 120, ram_free_gb: 7.5, cpu_threads: 12, encoder: "h264_mf" });
    for (let i = 1; i <= 7; i++) await emit({ type: "live_thought", job: "j", stage: "transcribe", text_he: `מתמלל חתיכה ${i}` });
    fireEvent.click(screen.getByRole("button", { name: /מה קורה מאחורה/ }));
    const pipe = screen.getByTestId("tele-pipeline").textContent!;
    expect(pipe).toContain("תמלול");
    expect(pipe).toContain("4/10");
    expect(pipe).toContain("40%");
    expect(pipe).toContain("00:00");                                                   // the elapsed timer is running
    const sys = screen.getByTestId("tele-system").textContent!;
    expect(sys).toContain("7.5 GB");
    expect(sys).toContain("120");
    expect(sys).toContain("12");
    expect(sys).toContain("h264_mf");
    expect(sys).not.toMatch(/זיכרון פנוי—/);
    const feed = within(screen.getByTestId("tele-feed")).getAllByRole("listitem");
    expect(feed).toHaveLength(5);                                                      // only the last five
    expect(feed.at(-1)!.textContent).toContain("מתמלל חתיכה 7");
    expect(feed[0]!.textContent).toMatch(/\d\d:\d\d:\d\d/);
  });
});

describe("Review: interactive NLE timeline", () => {
  const keeps = [
    { id: "K01", start_sec: 0, end_sec: 100, confidence: "green", tags: [], w_start: 0, w_end: 50, start_opts: [], end_opts: [], alternatives: [] },
    { id: "K02", start_sec: 200, end_sec: 400, confidence: "yellow", tags: [], w_start: 60, w_end: 90, start_opts: [], end_opts: [], alternatives: [] },
  ];
  async function open() {
    await boot([summary({ stage: "awaiting_review" })]);
    await act(async () => { await nav.open(DIR); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [],
                 sponsor_blocks: [{ start_sec: 120, end_sec: 150 }], keeps, shorts: [{ id: "Short_01", title_he: "א", virality: 90, start_sec: 210, end_sec: 240, fit: "in_range", rationale_line: "x", thumbnail_path: null }] });
    await flush();
  }

  it("draws keeps, automatic cuts, sponsors and shorts on a timecode ruler", async () => {
    await open();
    const tl = screen.getByTestId("nle-timeline");
    expect(within(tl).getByTestId("tl-keep-K01")).toBeInTheDocument();
    expect(within(tl).getAllByTestId("tl-cut")).toHaveLength(2);                       // the gaps 100-200 and 400-600
    expect(within(tl).getAllByTestId("tl-sponsor")).toHaveLength(1);
    expect(within(tl).getAllByTestId("tl-short")).toHaveLength(1);
    expect(within(tl).getByTestId("tl-ruler").textContent).toContain("00:00");
  });

  it("selecting a block seeks the player to its start, and the switch cuts it from the episode", async () => {
    await open();
    expect(screen.queryByTestId("tl-selected")).toBeNull();
    fireEvent.click(screen.getByTestId("tl-keep-K02"));
    await flush();
    expect(bridge.commands("preview_request").at(-1)).toMatchObject({ src_in: 200, src_out: 400 });
    const bar = screen.getByTestId("tl-selected");
    expect(bar.textContent).toContain("השאר בפרק");
    fireEvent.click(within(bar).getByRole("switch"));
    expect(screen.getByTestId("tl-switch-label").textContent).toBe("חתוך מהפרק");
    expect((screen.getByLabelText("לכלול K02") as HTMLInputElement).checked).toBe(false);     // the synced list row follows
    expect(screen.getByTestId("tl-keep-K02").getAttribute("aria-label")).toContain("חתוך");
  });

  it("clicking the ruler opens a source preview from that time; the zoom buttons and fit work", async () => {
    await open();
    fireEvent.click(screen.getByTestId("tl-ruler"), { clientX: 0 });
    await flush();
    expect(bridge.commands("preview_request").at(-1)).toMatchObject({ src_in: 0 });
    const z = () => screen.getByTestId("tl-zoom").textContent;
    expect(z()).toContain("1.0");
    fireEvent.click(screen.getByRole("button", { name: "הגדלה" }));
    expect(z()).toContain("1.3");
    fireEvent.click(screen.getByRole("button", { name: "התאם למסך" }));
    expect(z()).toContain("1.0");
  });
});

describe("Edit sheet + appearance", () => {
  it("Review offers the Hebrew rough-cut sheet with a copy button and a preview", async () => {
    const writeText = vi.fn(async () => undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    await boot([summary({ stage: "awaiting_review" })]);
    await act(async () => { await nav.open(DIR); });
    const sheet = "פרק\nעריכה מהראף\n\nלהיכנס 08:35 ״שלום לכולם״\nלצאת 09:30 אחרי ״להתראות״\n\nסגיר 💌\n";
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [], shorts: [], edit_sheet: sheet,
                 keeps: [{ id: "K01", start_sec: 0, end_sec: 60, confidence: "green", tags: [], w_start: 0, w_end: 600, start_opts: [], end_opts: [], alternatives: [] }] });
    await flush();
    expect(screen.getByTestId("edit-sheet-text").textContent).toBe(sheet);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "העתק דוח עריכה (עריכה מהראף)" })); });
    expect(writeText).toHaveBeenCalledWith(sheet);
    expect(screen.getByRole("button", { name: "הועתק ✓" })).toBeInTheDocument();
  });

  it("the theme toggle and the text size persist and set the root attributes", async () => {
    await boot();
    fireEvent.click(screen.getByTestId("theme-toggle"));
    expect(document.documentElement.dataset["theme"]).toBe("light");
    expect(JSON.parse(localStorage.getItem("ps.appearance")!).theme).toBe("light");
    await act(async () => { nav.go("settings"); });
    fireEvent.click(screen.getByRole("radio", { name: "גדול מאוד" }));
    expect(document.documentElement.style.getPropertyValue("--ts")).toBe("1.3");
    expect(JSON.parse(localStorage.getItem("ps.appearance")!).text).toBe("xlarge");
    fireEvent.click(screen.getByRole("radio", { name: "רגיל" }));
    fireEvent.click(screen.getByTestId("theme-toggle"));
    expect(document.documentElement.dataset["theme"]).toBe("dark");
  });
});

describe("Channel Style Intelligence: Settings + Review", () => {
  const status = (over: Record<string, unknown> = {}) => ({
    type: "intelligence_status", busy: false, youtube_items: 12, tiktok_items: 8, synced_at: "2026-12-01T10:00:00+00:00",
    files: [], sources: [
      { url: "https://www.tiktok.com/@einatholland/playlist/x-1", platform: "tiktok", last_count: 8, last_synced_at: null, seen: 8 },
      { url: "https://www.youtube.com/playlist?list=PLZPgleW4baxqGFbLkDkHlCh2I_cdENV-I", platform: "youtube", last_count: 12, last_synced_at: null, seen: 12 }], ...over });

  async function settings() {
    await boot();
    await act(async () => { nav.go("settings"); });
    await emit(status());
  }

  it("lists the saved playlists with the last sync summary, adds and removes sources", async () => {
    await settings();
    const sec = screen.getByTestId("intelligence");
    expect(within(sec).getAllByRole("button", { name: "הסר פלייליסט" })).toHaveLength(2);
    expect(screen.getByTestId("intel-summary").textContent).toContain("12");
    fireEvent.change(within(sec).getByLabelText("כתובת פלייליסט"), { target: { value: "https://www.youtube.com/playlist?list=PLabcdefghij" } });
    fireEvent.click(within(sec).getByRole("button", { name: "הוסף פלייליסט" }));
    await flush();
    expect(bridge.commands("save_playlist_sources").at(-1)).toMatchObject({ urls: expect.arrayContaining(["https://www.youtube.com/playlist?list=PLabcdefghij"]) });
    fireEvent.click(within(sec).getAllByRole("button", { name: "הסר פלייליסט" })[0]!);
    await flush();
    expect(bridge.commands("save_playlist_sources").at(-1)).toMatchObject({ urls: [expect.stringContaining("youtube.com")] });
  });

  it("sync shows live progress, can be cancelled, and reports 'all up to date'", async () => {
    await settings();
    fireEvent.click(screen.getByRole("button", { name: "בדוק וסנכרן סרטונים חדשים" }));
    await flush();
    expect(bridge.commands("sync_playlists").at(-1)).toMatchObject({ insights_only: false });
    await emit({ type: "intelligence_progress", text_he: "מעבד 14/86...", index: 14, total: 86 });
    expect(screen.getByTestId("intel-progress").textContent).toContain("מעבד 14/86");
    expect(screen.getByRole("button", { name: "בדוק וסנכרן סרטונים חדשים" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "ביטול" }));
    await flush();
    expect(bridge.commands("cancel")).toHaveLength(1);
    await emit({ type: "intelligence_done", he_message: "הכול מעודכן — אין סרטונים חדשים", up_to_date: true, new: 0, failed: 0, written: [], warnings: [], errors: [] });
    expect(screen.getByTestId("intel-progress").textContent).toBe("הכול מעודכן — אין סרטונים חדשים");
    fireEvent.click(screen.getByRole("button", { name: "רענן תובנות" }));
    await flush();
    expect(bridge.commands("sync_playlists").at(-1)).toMatchObject({ insights_only: true });
  });

  it("sync surfaces fatal errors and failed=N / new=0 results via ErrorBanner instead of silent 0", async () => {
    await settings();
    fireEvent.click(screen.getByRole("button", { name: "בדוק וסנכרן סרטונים חדשים" }));
    await flush();
    const firstId = bridge.commands("sync_playlists").at(-1)?.["id"] as string;
    // An unrelated command error with a different `re` must NOT abort the active sync
    await emit({ type: "error", re: "unrelated-cmd", code: "E_API_AUTH", retryable: false, he_message: "מפתח שגוי", details: {}, technical_detail: "401" });
    expect(screen.getByRole("button", { name: "בדוק וסנכרן סרטונים חדשים" })).toBeDisabled();
    expect(screen.queryByTestId("intel-error")).toBeNull();

    // A matching `re` surfaces the error even before intelligence_progress arrives
    await emit({ type: "error", re: firstId, code: "E_YTDLP_MISSING", retryable: false, he_message: "רכיב ההורדה yt-dlp לא מותקן.", details: {}, technical_detail: "E_YTDLP_MISSING" });
    expect(screen.getByTestId("intel-error").textContent).toContain("yt-dlp");

    fireEvent.click(screen.getByRole("button", { name: "בדוק וסנכרן סרטונים חדשים" }));
    await flush();
    await emit({ type: "intelligence_progress", text_he: "בודק פלייליסטים...", index: 0, total: 0 });
    await emit({ type: "intelligence_done", he_message: "הסנכרון נכשל — נוספו 0 סרטונים (2 שגיאות)", up_to_date: false, new: 0, failed: 2, written: [], warnings: [], errors: ["youtube:abc: HTTP 403"] });
    const failBanner = screen.getByTestId("intel-sync-failed");
    expect(failBanner.textContent).toContain("הסנכרון נכשל");
    expect(failBanner.textContent).toContain("youtube:abc: HTTP 403");
  });

  it("the viewer is read-only: guides as text, scanned items with platform badge, link and preview", async () => {
    await settings();
    fireEvent.click(screen.getByRole("tab", { name: "מדריך סגנון יוטיוב" }));
    await flush();
    expect(bridge.commands("read_intelligence_file").at(-1)).toMatchObject({ name: "youtube_style_guide" });
    await emit({ type: "intelligence_file", name: "youtube_style_guide", text: "# תמצית\n- כותרות קצרות", items: [] });
    const v = screen.getByTestId("intel-viewer");
    expect(v.textContent).toContain("כותרות קצרות");
    expect(v.tagName).toBe("PRE");
    expect(screen.queryByRole("textbox", { name: /מדריך/ })).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "סרטונים שנסרקו" }));
    await emit({ type: "intelligence_file", name: "catalog", text: "", items: [{ id: "1", platform: "tiktok", title: "כותרת טיק", url: "https://tiktok.com/v/1", preview: "תמלול לדוגמה", source: "whisper" }] });
    const row = within(screen.getByTestId("intel-catalog")).getByRole("link", { name: "כותרת טיק" });
    expect(row.getAttribute("href")).toBe("https://tiktok.com/v/1");
    expect(screen.getByTestId("intel-catalog").textContent).toContain("תמלול לדוגמה");
  });

  it("each guide preview shows a DD/MM/YYYY HH:MM last-updated line and a copy button that flips to \"הועתק ✓\"", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await settings();
    fireEvent.click(screen.getByRole("tab", { name: "מדריך סגנון יוטיוב" }));
    await flush();
    const sec = new Date(2026, 11, 22, 21, 45).getTime() / 1000;
    await emit({ type: "intelligence_file", name: "youtube_style_guide", text: "# תמצית", items: [], mtime: sec });
    expect(screen.getByTestId("intel-preview-updated").textContent).toBe("עודכן: 22/12/2026 21:45");
    fireEvent.click(screen.getByTestId("intel-preview-copy"));
    await flush();
    expect(writeText).toHaveBeenCalledWith("# תמצית");
    expect(screen.getByTestId("intel-preview-copy").textContent).toBe("הועתק ✓");
  });

  it("the title-ideas counts are numeric steppers next to the Shorts count (default 5 and 2)", async () => {
    await boot([]);
    fireEvent.click(screen.getByRole("button", { name: "+ פתיחת פרויקט חדש" }));
    const ep = screen.getByLabelText("כמות רעיונות לכותרות פודקאסט") as HTMLInputElement;
    const sh = screen.getByLabelText("כמות רעיונות לכותרות לכל שורט") as HTMLInputElement;
    expect([ep.type, sh.type]).toEqual(["number", "number"]);
  });

  it("Review offers to create missing titles from the finished cut and says why they are missing", async () => {
    await boot([summary({ stage: "done", outputs: [master], thumbnail_path: ".studio/thumb.jpg" })]);
    await act(async () => { await nav.open(DIR); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                 episode_title_ideas: [], youtube_description: "", warnings: ["W_IDEAS_QUOTA"],
                 keeps: [{ id: "K01", start_sec: 0, end_sec: 60, confidence: "green", tags: [], w_start: 0, w_end: 600, start_opts: [], end_opts: [], alternatives: [] }],
                 shorts: [{ id: "Short_01", title_he: "ישן", virality: 90, start_sec: 10, end_sec: 50, fit: "in_range", rationale_line: "x", thumbnail_path: null, title_ideas: [] }] });
    await flush();
    expect(screen.getByTestId("ideas-warning").textContent).toContain("מכסת Gemini");
    await act(async () => { fireEvent.click(within(screen.getByTestId("titles-missing")).getByRole("button", { name: "צור כותרות" })); });
    await flush();
    expect(bridge.commands("generate_titles").at(-1)).toMatchObject({ project_dir: DIR });
  });

  it("Review shows the episode title ideas (click copies), the YouTube description and per-Short ideas that set the title", async () => {
    const writeText = vi.fn(async () => undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    await boot([summary({ stage: "awaiting_review" })]);
    await act(async () => { await nav.open(DIR); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                 episode_title_ideas: ["כותרת א", "כותרת ב"], youtube_description: "תקציר מוכן\nקרדיטים",
                 keeps: [{ id: "K01", start_sec: 0, end_sec: 60, confidence: "green", tags: [], w_start: 0, w_end: 600, start_opts: [], end_opts: [], alternatives: [] }],
                 shorts: [{ id: "Short_01", title_he: "ישן", virality: 90, start_sec: 10, end_sec: 50, fit: "in_range", rationale_line: "x", thumbnail_path: null, title_ideas: ["רעיון טיקטוק"] }] });
    await flush();
    await act(async () => { fireEvent.click(within(screen.getByTestId("episode-ideas")).getByText("כותרת ב")); });
    expect(writeText).toHaveBeenCalledWith("כותרת ב");
    expect(screen.getByTestId("youtube-description").textContent).toContain("תקציר מוכן");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "העתק תקציר" })); });
    expect(writeText).toHaveBeenLastCalledWith("תקציר מוכן\nקרדיטים");
    fireEvent.click(screen.getByTestId("playlist-Short_01"));
    await flush();
    fireEvent.click(within(screen.getByTestId("ideas-Short_01")).getByText("רעיון טיקטוק"));
    expect((screen.getByLabelText("כותרת Short_01") as HTMLInputElement).value).toBe("רעיון טיקטוק");
  });
});

describe("Top bar: GPU pill", () => {
  const gpu = (over: Record<string, unknown> = {}) => ({ type: "heartbeat", rss_mb: 100, gpu: {
    gpu_detected: true, gpu_name: "Intel(R) Arc(TM) 140T GPU", vendor: "intel", driver: "32.0", memory_label: "משותף עם זיכרון המערכת (32 GB)", video_encoder: "h264_qsv", hw_accel: true,
    asr_device: "cpu", asr_label: "CPU int8", cpu_threads: 8, qsv_look_ahead: true, fallback_encoder: "libx264", quality_tier: "high", ...over } });

  it("shows nothing until the probe finishes, then `GPU פעיל` with the details on hover and on keyboard focus", async () => {
    await boot();
    expect(screen.queryByTestId("gpu-pill")).toBeNull();
    await emit(gpu());
    const pill = screen.getByTestId("gpu-pill");
    expect(pill.textContent).toContain("GPU פעיל");
    expect(screen.queryByTestId("gpu-popover")).toBeNull();
    fireEvent.mouseEnter(pill.parentElement!);
    const pop = screen.getByTestId("gpu-popover");
    for (const t of ["Intel(R) Arc(TM) 140T GPU", "משותף עם זיכרון המערכת (32 GB)", "h264_qsv", "איכות גבוהה", "CPU int8", "האצת חומרה פעילה לקידוד הפרק והשורטס"]) expect(pop.textContent).toContain(t);
    fireEvent.mouseLeave(pill.parentElement!);
    expect(screen.queryByTestId("gpu-popover")).toBeNull();
    fireEvent.focus(pill);
    expect(screen.getByTestId("gpu-popover")).toBeInTheDocument();
    fireEvent.keyDown(pill, { key: "Escape" });
    expect(screen.queryByTestId("gpu-popover")).toBeNull();
  });

  it("is a muted `CPU בלבד` pill when no GPU encoder works", async () => {
    await boot();
    await emit(gpu({ gpu_detected: false, gpu_name: "", vendor: "cpu", memory_label: "", video_encoder: "libx264", hw_accel: false }));
    const pill = screen.getByTestId("gpu-pill");
    expect(pill.textContent).toContain("CPU בלבד");
    fireEvent.focus(pill);
    expect(screen.getByTestId("gpu-popover").textContent).toContain("לא זוהה");
  });
});

describe("GPU pending pill, edit-sheet card button, ready tabs", () => {
  it("shows `בודק GPU...` while the probe is pending and replaces it by the real pill when the profile arrives", async () => {
    await boot();
    act(() => { useApp.setState({ gpuPending: true } as never); });
    expect(screen.getByTestId("gpu-pending").textContent).toContain("בודק");
    expect(screen.queryByTestId("gpu-pill")).toBeNull();
    await emit({ type: "heartbeat", rss_mb: 1, gpu: { gpu_detected: false, gpu_name: "", vendor: "cpu", driver: "", memory_label: "", video_encoder: "libx264", hw_accel: false, asr_device: "cpu", asr_label: "CPU int8", cpu_threads: 4, qsv_look_ahead: false, fallback_encoder: "libx264", quality_tier: "high" } });
    expect(screen.queryByTestId("gpu-pending")).toBeNull();
    expect(screen.getByTestId("gpu-pill").textContent).toContain("CPU בלבד");
  });

  it("pollGpu asks /health every 1.5 s until the hardware profile is there", async () => {
    vi.useFakeTimers();
    const { pollGpu } = await import("../stores/app");
    const lib = await import("../lib/tauriBridge");
    vi.spyOn(lib, "bridgeMode").mockReturnValue("http");
    const answers = [null, null, { gpu_name: "X", hw_accel: true, video_encoder: "h264_qsv", asr_label: "CPU int8" }];
    (bridge as unknown as { hardware: () => Promise<unknown> }).hardware = vi.fn(async () => answers.shift() ?? null);
    const p = pollGpu(1500, 10);
    await vi.advanceTimersByTimeAsync(0);
    expect(useApp.getState().gpuPending).toBe(true);
    await vi.advanceTimersByTimeAsync(3100);
    await p;
    expect(useApp.getState().gpu).toMatchObject({ gpu_name: "X" });
    expect(useApp.getState().gpuPending).toBe(false);
    vi.restoreAllMocks();
  });

  const sheetOut = { kind: "edit_sheet", name: "Edit_Sheet_HE.txt", path: "output/Edit_Sheet_HE.txt", size: 1, mtime: 1 };
  it("the project card offers `דוח עריכה (להיכנס/לצאת)` (disabled with a hint before the export) and opens it with a WhatsApp/Docs copy button", async () => {
    await boot([summary({ stage: "awaiting_review", outputs: [] })]);
    expect(screen.getByRole("button", { name: /דוח עריכה \(להיכנס\/לצאת\)/ })).toBeDisabled();
    expect(screen.queryByText("דוח זמנים")).toBeNull();
    await emit({ type: "projects", root: "C:/ws", items: [summary({ stage: "done", outputs: [sheetOut] })] });
    await flush();
    const btn = screen.getByRole("button", { name: "דוח עריכה (להיכנס/לצאת)" });
    expect(btn).toBeEnabled();
    fireEvent.click(btn);
    await flush();
    expect(bridge.commands("preview_text").at(-1)).toMatchObject({ path: expect.stringContaining("Edit_Sheet_HE.txt") });
    const NL = String.fromCharCode(10);
    const sheet = ["פרק", "עריכה מהראף", "", "להיכנס 08:35 ״שלום״", "לצאת 09:30 אחרי ״להתראות״", "", "סגיר 💌", ""].join(NL);
    const writeText = vi.fn(async () => undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    await emit({ type: "text", path: `${DIR}/output/Edit_Sheet_HE.txt`, content: sheet });
    expect(screen.getByTestId("viewer-text").textContent).toContain("להיכנס 08:35");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "העתק לוואטסאפ / דוקס" })); });
    expect(writeText).toHaveBeenCalledWith(sheet);
    expect(screen.getByRole("button", { name: "הועתק ✓" })).toBeInTheDocument();
  });

  it("Settings auto-opens the first guide when any intelligence file exists and marks ready tabs with a dot", async () => {
    await boot();
    await act(async () => { nav.go("settings"); });
    await emit({ type: "intelligence_status", busy: false, youtube_items: 0, tiktok_items: 0, synced_at: null, sources: [],
                 files: [{ name: "youtube_style_guide", exists: true, mtime: 1 }, { name: "tiktok_shorts_insights", exists: false, mtime: null }, { name: "editor_thinking_playbook", exists: false, mtime: null }] });
    await flush();
    expect(screen.getByRole("tab", { name: /מדריך סגנון יוטיוב/ }).getAttribute("aria-selected")).toBe("true");
    expect(bridge.commands("read_intelligence_file").at(-1)).toMatchObject({ name: "youtube_style_guide" });
    expect(screen.getByTestId("ready-youtube_style_guide")).toBeInTheDocument();
    expect(screen.queryByTestId("ready-tiktok_shorts_insights")).toBeNull();
  });
});

describe("budget cap card + intelligence folder button", () => {
  it("shows spent/cap with a progress bar, shows the read-only summary, resets the counter and opens the folder", async () => {
    await boot();
    await act(async () => { nav.go("settings"); });
    await emit({ type: "budget_status", cap_ils: 35, spent_ils: 4.2, usd_to_ils: 3.7, calls: 3 });
    await flush();
    expect(screen.getByTestId("budget-text").textContent).toContain("נוצלו ₪4.20 מתוך ₪35.00");
    expect(within(screen.getByTestId("budget-card")).getByRole("progressbar").getAttribute("aria-valuenow")).toBe("12");
    expect(screen.queryByLabelText("תקרת מקסימום בשקלים")).toBeNull();
    expect(screen.getByTestId("budget-caps-summary").textContent).toContain("סה״כ הוצאה: ₪4.20");
    expect(screen.queryByRole("button", { name: "אפס מונה הוצאות" })).toBeNull();          // merged into the single "אפס עלויות שנצברו"
    fireEvent.click(screen.getByRole("button", { name: "פתח תיקיית תובנות" }));
    await flush();
    expect(bridge.commands("open_intelligence_folder")).toHaveLength(1);
  });

  it("surfaces E_BUDGET_CAP_REACHED from a synthesis as a red banner", async () => {
    await boot();
    await act(async () => { nav.go("settings"); });
    await emit({ type: "intelligence_done", he_message: "התובנות לא עודכנו", up_to_date: false, new: 2, failed: 0, written: [], warnings: ["E_BUDGET_CAP_REACHED"] });
    await flush();
    expect(screen.getByTestId("intel-budget").textContent).toContain("הגעת לתקרת התקציב");
  });
});

describe("reset AI insights (confirm popup)", () => {
  it("opens a popup without sending, closes on ביטול/Escape/backdrop with zero IPC, and sends reset_ai_insights once on confirm", async () => {
    await boot();
    await act(async () => { nav.go("settings"); });
    await flush();
    const open = () => fireEvent.click(screen.getByRole("button", { name: "אפס תובנות ודירוגי AI" }));
    open();
    const dlg = screen.getByRole("dialog");
    expect(dlg).toHaveAttribute("aria-modal", "true");
    expect(within(dlg).getByRole("button", { name: "ביטול" })).toHaveFocus();
    expect(dlg.textContent).toContain("מה יימחק"); expect(dlg.textContent).toContain("מה יישמר");
    expect(dlg.textContent).toContain("כותרות, צפיות, קישורים"); expect(dlg.textContent).toContain("cap_ils");
    expect(bridge.commands("reset_ai_insights")).toHaveLength(0);
    fireEvent.click(within(dlg).getByRole("button", { name: "ביטול" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    open(); fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    open(); fireEvent.click(screen.getByRole("dialog"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(bridge.commands("reset_ai_insights")).toHaveLength(0);
    open();
    fireEvent.click(screen.getByRole("button", { name: "אישור איפוס" }));
    await flush();
    expect(bridge.commands("reset_ai_insights")).toHaveLength(1);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(bridge.commands("reset_budget_spend")).toHaveLength(0);                                  // keys, caps and the ledger are never touched
    expect(bridge.commands("set_budget")).toHaveLength(0);
  });

  it("after the reset the catalog shows 0 rated and דרג ונתח עם AI is enabled again", async () => {
    await boot();
    fireEvent.click(screen.getByRole("button", { name: "מאגר למידה" }));
    await flush();
    const row = (o = {}) => ({ id: "v1", platform: "youtube", url: "u", title: "ט", thumbnail_url: null, upload_date: "20260105", duration_sec: 60, view_count: 5, like_count: 1, comment_count: 1, engagement_rate: 0.1, ai_rating: 4, ai_explanation: "x", editor_rating: null, editor_note: null, ...o });
    await emit({ type: "learning_catalog", total: 1, tiktok: 0, youtube: 1, rated: 1, items: [row()] });
    expect(screen.getByTestId("ai-rate")).toBeDisabled();
    await emit({ type: "learning_catalog", total: 1, tiktok: 0, youtube: 1, rated: 0, items: [row({ ai_rating: null, ai_explanation: null })] });
    expect(screen.getByTestId("ai-rate")).toBeEnabled();
  });
});

describe("spend-only reset (two-step, no window.confirm)", () => {
  it("asks first, cancel sends nothing, confirm sends reset_budget_spend, then spend and the pill show ₪0 with the cap kept", async () => {
    await boot();
    await act(async () => { nav.go("settings"); });
    await emit({ type: "budget_status", cap_ils: 35, spent_ils: 4.2, usd_to_ils: 3.7, calls: 3 });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "אפס עלויות שנצברו" }));
    expect(screen.getByTestId("budget-reset-spend").textContent).toContain("cap_ils");
    fireEvent.click(screen.getByRole("button", { name: "ביטול" }));
    await flush();
    expect(bridge.commands("reset_budget_spend")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "אפס עלויות שנצברו" }));
    fireEvent.click(screen.getByRole("button", { name: "אישור איפוס" }));
    await flush();
    expect(bridge.commands("reset_budget_spend")).toHaveLength(1);
    expect(bridge.commands("set_budget")).toHaveLength(0);
    await emit({ type: "budget_status", cap_ils: 35, spent_ils: 0, usd_to_ils: 3.7, calls: 0 });
    await flush();
    expect(screen.getByTestId("budget-reset-done").textContent).toContain("אופסו");
    expect(screen.getByTestId("budget-text").textContent).toContain("נוצלו ₪0.00 מתוך ₪35.00");
    expect(screen.getByTestId("budget-pill").textContent).toContain("₪0.00 / ₪35");
  });
});

describe("effective total cap over several paid keys", () => {
  const twoPaid = [{ id: "a", tier: "paid", label: "", last4: "UEEg", cap_ils: 10 }, { id: "b", tier: "paid", label: "שני", last4: "9999", cap_ils: 14 }, { id: "c", tier: "free", label: "", last4: "TfDQ", cap_ils: 0 }];
  it("shows / ₪24 (not ₪10) in the pill and the card, with a per-key popover on hover and focus", async () => {
    await boot();
    useApp.setState({ keys: { gemini: true, anthropic: false, gemini_keys: twoPaid as never } });
    await act(async () => { nav.go("settings"); });
    await emit({ type: "budget_status", cap_ils: 10, spent_ils: 1.93, usd_to_ils: 3.7, calls: 2, active_model: "gemini-4-helium" });
    await flush();
    const pill = screen.getByTestId("budget-pill");
    expect(pill.textContent).toContain("₪1.93 / ₪24");
    expect(pill.textContent).not.toContain("₪10");
    expect(screen.getByTestId("budget-text").textContent).toContain("נוצלו ₪1.93 מתוך ₪24.00");
    expect(within(screen.getByTestId("budget-card")).getByRole("progressbar").getAttribute("aria-valuenow")).toBe(String(Math.round((1.93 / 24) * 100)));
    expect(screen.getByTestId("budget-key-lines").textContent).toContain("מפתח ••••UEEg: עד ₪10.00");
    expect(screen.queryByTestId("budget-popover")).toBeNull();
    fireEvent.mouseEnter(pill.parentElement!);
    const lines = screen.getAllByTestId("budget-popover-key").map((l) => l.textContent);
    expect(lines).toEqual(["••••UEEg (בתשלום): עד ₪10.00", "שני (בתשלום): עד ₪14.00", "••••TfDQ (חינמי): ₪0"]);
    expect(screen.getByTestId("budget-popover-total").textContent).toBe("סה״כ: ₪1.93 / ₪24.00 · gemini-4-helium");
    fireEvent.mouseLeave(pill.parentElement!);
    expect(screen.queryByTestId("budget-popover")).toBeNull();
    fireEvent.focus(pill);
    expect(screen.getAllByTestId("budget-popover-key")).toHaveLength(3);
  });

  it("an unlimited paid key shows ללא הגבלה with no NaN and no stale ₪10", async () => {
    await boot();
    useApp.setState({ keys: { gemini: true, anthropic: false, gemini_keys: [twoPaid[0], { id: "u", tier: "paid", label: "", last4: "1234", cap_ils: null }] as never } });
    await act(async () => { nav.go("settings"); });
    await emit({ type: "budget_status", cap_ils: 10, spent_ils: 2, usd_to_ils: 3.7, calls: 2 });
    await flush();
    expect(screen.getByTestId("budget-pill").textContent).toContain("ללא הגבלה");
    expect(screen.getByTestId("budget-text").textContent).toContain("ללא הגבלה");
    for (const id of ["budget-pill", "budget-text"]) { expect(screen.getByTestId(id).textContent).not.toContain("NaN"); expect(screen.getByTestId(id).textContent).not.toContain("₪10"); }
  });
});

describe("top-bar budget pill", () => {
  it("appears only with a cap, turns amber at 80 % and red at the cap", async () => {
    await boot();
    expect(screen.getByTestId("budget-pill").textContent).toContain("₪0.00");
    await emit({ type: "budget_status", cap_ils: 35, spent_ils: 4.2, usd_to_ils: 3.7, calls: 1 });
    expect(screen.getByTestId("budget-pill").textContent).toContain("₪4.20 / ₪35");
    expect(screen.getByTestId("budget-pill").className).toContain("text-sky-200");
    await emit({ type: "budget_status", cap_ils: 35, spent_ils: 30, usd_to_ils: 3.7, calls: 2 });
    expect(screen.getByTestId("budget-pill").className).toContain("amber");
    await emit({ type: "budget_status", cap_ils: 35, spent_ils: 35.5, usd_to_ils: 3.7, calls: 3 });
    expect(screen.getByTestId("budget-pill").className).toContain("red");
    await emit({ type: "budget_status", cap_ils: null, spent_ils: 35.5, usd_to_ils: 3.7, calls: 3 });
    expect(screen.getByTestId("budget-pill").textContent).toBe("💸 AI: ₪35.50 / ללא הגבלה");
  });
});

describe("single-item Shorts add + מאגר למידה", () => {
  it("adds ONE Short straight from the form with its stars and explanation, and still stages a multi-line paste", async () => {
    await boot();
    await act(async () => { nav.go("settings"); });
    const input = screen.getByLabelText("הדבקת קישור או נתיב קובץ");
    expect(screen.getByRole("button", { name: "הוסף לספרייה" })).toBeDisabled();
    expect(within(screen.getByTestId("add-one")).getByRole("radio", { name: /5 כוכבים/ }).getAttribute("aria-checked")).toBe("true");     // default 5
    fireEvent.change(input, { target: { value: "https://www.tiktok.com/@a/video/1" } });
    fireEvent.click(within(screen.getByTestId("add-one")).getByRole("radio", { name: /3 כוכבים/ }));
    fireEvent.change(screen.getByLabelText("למה השורט הזה עבד / לא עבד?"), { target: { value: "הפתיח איטי" } });
    fireEvent.click(screen.getByRole("button", { name: "הוסף לספרייה" }));
    await flush();
    expect(bridge.commands("import_short_examples").at(-1)).toMatchObject({ items: [{ source: "https://www.tiktok.com/@a/video/1", rating: 3, reason: "הפתיח איטי" }] });
    expect((input as HTMLInputElement).value).toBe("");
    expect(screen.queryAllByTestId("staged-row")).toHaveLength(0);
    fireEvent.paste(input, { clipboardData: { getData: () => "C:/a.mp4\nC:/b.mp4" } });                  // batch import still works
    expect(screen.getAllByTestId("staged-row")).toHaveLength(2);
  });

  const cat = (over: object = {}) => ({ id: "v1", platform: "tiktok", url: "https://www.tiktok.com/@a/video/1", title: "שורט ראשון", thumbnail_url: null, upload_date: "20260105", view_count: 12000,
    like_count: 600, comment_count: 30, share_count: null, engagement_rate: 0.05, rel_views: 2, ai_rating: 4, ai_explanation: "הפתיח חד והנושא בוער", editor_rating: null, editor_note: null, ...over });

  it("the learning page lists stats, filters, sorts, saves the editor's stars/note and runs the AI rating", async () => {
    await boot();
    fireEvent.click(screen.getByRole("button", { name: "מאגר למידה" }));
    await flush();
    expect(bridge.commands("get_learning_catalog").length).toBeGreaterThan(0);
    await emit({ type: "learning_catalog", total: 2, tiktok: 1, youtube: 1, rated: 1, items: [cat(), cat({ id: "y1", platform: "youtube", title: "פרק ארוך", view_count: 90000, upload_date: "20250101", ai_rating: null, ai_explanation: null, thumbnail_url: "https://i/x.jpg" })] });
    expect(screen.getByTestId("learning-summary").textContent).toMatch(/סה״כ סרטונים\s*2.*TikTok\s*1.*YouTube\s*1.*מדורגים\s*1/);
    const rows = () => screen.getAllByTestId("learning-row");
    expect(rows()[0]!.textContent).toContain("שורט ראשון");                                                // newest first
    expect(rows()[0]!.textContent).toMatch(/צפיות\s*12,000/); expect(rows()[0]!.textContent).toMatch(/אחוז מעורבות\s*5\.0%/);
    expect(within(rows()[0]!).getByTestId("thumb-fallback")).toBeInTheDocument();
    expect(within(rows()[0]!).getByTestId("ai-explanation").textContent).toContain("הפתיח חד");
    expect(within(rows()[0]!).queryByTestId("editor-badge")).toBeNull();
    fireEvent.change(screen.getByLabelText("מיון"), { target: { value: "views" } });
    expect(rows()[0]!.textContent).toContain("פרק ארוך");
    fireEvent.click(screen.getByRole("button", { name: "TikTok" }));
    expect(rows()).toHaveLength(1);
    fireEvent.click(within(rows()[0]!).getByRole("radio", { name: /2 כוכבים/ }));
    await flush();
    expect(bridge.commands("save_catalog_rating").at(-1)).toMatchObject({ platform: "tiktok", video_id: "v1", editor_rating: 2 });
    const note = screen.getByLabelText(/הערת העורכת/);
    fireEvent.change(note, { target: { value: "לא עבד" } });
    fireEvent.blur(note);
    await flush();
    expect(bridge.commands("save_catalog_rating").at(-1)).toMatchObject({ video_id: "v1", editor_note: "לא עבד" });
    await emit({ type: "learning_catalog", total: 2, tiktok: 1, youtube: 1, rated: 1, items: [cat({ editor_rating: 2, editor_note: "לא עבד" })] });
    expect(screen.getByTestId("editor-badge").textContent).toBe("נערך ע״י העורכת");
    fireEvent.click(screen.getByRole("button", { name: "דרג ונתח עם AI" }));
    await flush();
    expect(bridge.commands("rate_catalog_videos")).toHaveLength(1);
    await emit({ type: "error", re: "x", code: "E_BUDGET_CAP_REACHED", he_message: "הגעת לתקרת התקציב שהגדרת (₪35.00 מתוך ₪35.00).", retryable: false, details: {} });
    expect(screen.getByTestId("learning-budget").textContent).toContain("הגעת לתקרת התקציב");
  });

  it("the AI-rate button is disabled with an explanation when every unrated video is under 7 days old", async () => {
    await boot();
    fireEvent.click(screen.getByRole("button", { name: "מאגר למידה" }));
    await flush();
    await emit({ type: "learning_catalog", total: 2, tiktok: 1, youtube: 1, rated: 1, items: [cat(), cat({ id: "n1", ai_rating: null, is_new: true })] });
    const btn = screen.getByTestId("ai-rate") as HTMLButtonElement;
    expect(btn.disabled).toBe(true);
    expect(btn.title).toContain("7 ימים");
    await emit({ type: "learning_catalog", total: 2, tiktok: 1, youtube: 1, rated: 1, items: [cat(), cat({ id: "o1", ai_rating: null, is_new: false })] });
    expect((screen.getByTestId("ai-rate") as HTMLButtonElement).disabled).toBe(false);
  });

  it("plots views/likes over upload date, follows the platform filter and can be hidden", async () => {
    await boot();
    fireEvent.click(screen.getByRole("button", { name: "מאגר למידה" }));
    await flush();
    await emit({ type: "learning_catalog", total: 2, tiktok: 1, youtube: 1, rated: 0, items: [cat({ upload_date: "20260105", view_count: 500, like_count: 40 }), cat({ id: "y1", platform: "youtube", upload_date: "20260201", view_count: 9000, like_count: 300 })] });
    fireEvent.click(screen.getByRole("button", { name: "הצג גרף" }));                       // the chart starts collapsed
    expect(screen.getAllByTestId("perf-dot")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "TikTok" }));
    expect(screen.getAllByTestId("perf-dot")).toHaveLength(1);
    fireEvent.change(screen.getByLabelText("מדד בגרף"), { target: { value: "likes" } });
    expect(screen.getByTestId("perf-chart")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "הסתר גרף" }));
    expect(screen.queryByTestId("perf-chart")).toBeNull();
  });

  it("hover card shows both metrics and a readable date; the date range filters the plot", async () => {
    await boot();
    fireEvent.click(screen.getByRole("button", { name: "מאגר למידה" }));
    await flush();
    await emit({ type: "learning_catalog", total: 2, tiktok: 1, youtube: 1, rated: 0, items: [cat({ upload_date: "20260105", view_count: 500, like_count: 40 }), cat({ id: "y1", platform: "youtube", upload_date: "20260301", view_count: 9000, like_count: 300 })] });
    fireEvent.click(screen.getByRole("button", { name: "הצג גרף" }));                       // the chart starts collapsed
    fireEvent.change(screen.getByLabelText("מדד בגרף"), { target: { value: "likes" } });
    fireEvent.mouseEnter(screen.getAllByTestId("perf-dot")[0]!);
    const hover = screen.getByTestId("perf-hover").textContent ?? "";
    expect(hover).toContain("2026-01-05");
    expect(hover).toContain("צפיות"); expect(hover).toContain("לייקים");
    expect(hover).toContain("500"); expect(hover).toContain("40");
    fireEvent.change(screen.getByLabelText("מתאריך"), { target: { value: "2026-02-01" } });
    expect(screen.getAllByTestId("perf-dot")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "אפס טווח" }));
    expect(screen.getAllByTestId("perf-dot")).toHaveLength(2);
  });

  it("resets AI ratings behind an inline confirm and opens the catalog folder", async () => {
    await boot();
    fireEvent.click(screen.getByRole("button", { name: "מאגר למידה" }));
    await flush();
    await emit({ type: "learning_catalog", total: 1, tiktok: 1, youtube: 0, rated: 1, items: [cat()] });
    fireEvent.click(screen.getByRole("button", { name: "פתח תיקיית מאגר" }));
    await flush();
    expect(bridge.commands("open_intelligence_folder")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "אפס דירוגי AI" }));
    expect(bridge.commands("reset_ai_ratings")).toHaveLength(0);                                  // nothing happens before the confirm
    fireEvent.click(screen.getByRole("button", { name: "כן, אפס" }));
    await flush();
    expect(bridge.commands("reset_ai_ratings").at(-1)).toMatchObject({ include_editor_overrides: false });
    expect(screen.queryByTestId("reset-confirm")).toBeNull();
  });
});

describe("duration badge + force metadata refresh", () => {
  it("formats duration as MM:SS / HH:MM:SS on the thumbnail and refreshes every video's metrics from both screens", async () => {
    const { durationText } = await import("./LearningHub");
    expect([durationText(5), durationText(125), durationText(3599), durationText(3725), durationText(null)]).toEqual(["00:05", "02:05", "59:59", "01:02:05", ""]);
    await boot();
    fireEvent.click(screen.getByRole("button", { name: "מאגר למידה" }));
    await flush();
    const row = { id: "v1", platform: "tiktok", url: "u", title: "ט", thumbnail_url: null, upload_date: "20260105", duration_sec: 125, view_count: 1, like_count: 1, comment_count: 1, engagement_rate: 1, ai_rating: null, ai_explanation: null, editor_rating: null, editor_note: null };
    await emit({ type: "learning_catalog", total: 1, tiktok: 1, youtube: 0, rated: 0, items: [row] });
    expect(screen.getByTestId("duration-badge").textContent).toBe("02:05");
    fireEvent.click(screen.getByRole("button", { name: "רענן מדדים לכל הסרטונים" }));
    await flush();
    expect(bridge.commands("sync_playlists").at(-1)).toMatchObject({ force_refresh_metadata: true });
    await emit({ type: "intelligence_done", he_message: "רועננו נתוני 1 סרטונים", up_to_date: false, new: 0, failed: 0, written: [], warnings: [] });
    await act(async () => { nav.go("settings"); });
    await emit({ type: "intelligence_status", busy: false, youtube_items: 0, tiktok_items: 1, synced_at: null, sources: [], files: [], dir: "C:/x" });
    fireEvent.click(within(screen.getByTestId("intelligence")).getByRole("button", { name: "רענן מדדים לכל הסרטונים" }));
    await flush();
    expect(bridge.commands("sync_playlists")).toHaveLength(2);
  });
});

describe("live model badges + prices", () => {
  it("shows generation, free/paid tier and the live per-1M price in ₪ and $ for the selected model, and the refresh button re-lists", async () => {
    bridge.natives["api_key_status"] = () => ({ gemini: true, anthropic: false });
    await boot();
    await act(async () => { nav.go("settings"); });
    await withPaidRouting();
    await emit({ type: "models", provider: "gemini", items: [
      { id: "gemini-4-hydrogen", display_name: "Gemini 4 Hydrogen", input_token_limit: 1000000, output_token_limit: 1000000, generation: 4, free_tier: true, input_usd: 1.5, output_usd: 7.5, input_ils: 5.55, output_ils: 27.75 },
      { id: "gemini-4-carbon", display_name: "Gemini 4 Carbon", input_token_limit: 1000000, output_token_limit: 1000000, generation: 4, free_tier: false, input_usd: 4, output_usd: 20, input_ils: 14.8, output_ils: 74 }] });
    const live = () => within(screen.getAllByTestId("model-live")[0]!);
    expect(live().getByTestId("model-gen").textContent).toBe("דור 4");
    expect(live().getByTestId("model-tier").textContent).toBe("חינמי");
    expect(live().getByTestId("model-price").textContent).toBe("₪5.55 / ₪27.75 ל-1M טוקנים · $1.50 / $7.50");
    const dd = screen.getAllByLabelText("מודל")[0] as HTMLSelectElement;
    expect([...dd.options].map((o) => o.textContent)[0]).toContain("דור 4 · חינמי");
    fireEvent.change(dd, { target: { value: "gemini-4-carbon" } });
    expect(live().getByTestId("model-tier").textContent).toBe("בתשלום");
    expect(live().getByTestId("model-price").textContent).toContain("₪14.80 / ₪74.00");
    fireEvent.click(screen.getAllByRole("button", { name: "בדוק זמינות מחדש" })[0]!);
    await flush();
    expect(bridge.invoked.filter((i) => i.cmd === "list_models").pop()?.args).toMatchObject({ forceRefresh: true });
  });
  it("Review lists removed stretches with continuous numbers, restores them, trims a Short by a second and orders blocks", async () => {
    await boot([summary({ stage: "done", outputs: [master] })]);
    await act(async () => { await nav.open(DIR); });
    const opts = (c: number) => [-2, -1, 0, 1, 2].map((d) => ({ w: c + d, t: (c + d) * 0.5 }));
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                 episode_title_ideas: [], youtube_description: "", warnings: [], ideas_stale: true, restore_gaps: [], short_edges: {}, order_ids: [],
                 suggested_order: ["K02", "K01"], reordered_blocks: [{ block_id: "K02", role: "cold_open", reason_he: "טיזר" }],
                 gaps: [{ id: "G01", w_start: 100, w_end: 149, start_sec: 50, end_sec: 75 }],
                 keeps: [{ id: "K01", start_sec: 0, end_sec: 50, confidence: "green", tags: [], w_start: 0, w_end: 99, start_opts: [], end_opts: [], alternatives: [] },
                         { id: "K02", start_sec: 75, end_sec: 120, confidence: "green", tags: [], w_start: 150, w_end: 239, start_opts: [], end_opts: [], alternatives: [] }],
                 shorts: [{ id: "Short_01", title_he: "קליפ", virality: 90, start_sec: 10, end_sec: 50, fit: "in_range", rationale_line: "x", thumbnail_path: null, title_ideas: [],
                            w_start: 20, w_end: 100, start_opts: opts(20), end_opts: opts(100) }] });
    await flush();
    expect(screen.getByTestId("ideas-stale")).toBeInTheDocument();
    const list = screen.getByTestId("keeps");
    const rowsText = [...list.querySelectorAll("li")].map((li) => li.textContent ?? "");
    expect(rowsText).toHaveLength(3);
    expect(rowsText[1]).toContain("G01");
    expect(rowsText[1]).toContain("הוסר");
    expect((within(list).getByLabelText("לכלול G01") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(within(list).getByLabelText("לכלול G01"));                                   // one click puts it back
    expect(within(list).queryByText("הוסר")).toBeNull();
    fireEvent.click(within(list).getByLabelText("AI", { exact: false }) as HTMLElement);
    expect(within(list).getAllByRole("button", { name: /^הזז למעלה/ })).toHaveLength(2);        // arrows exist only in the AI order
    fireEvent.click(within(list).getByLabelText("הזז למטה K02"), {});
    fireEvent.click(screen.getByTestId("playlist-Short_01"));
    await flush();
    expect(screen.getByTestId("short-range-Short_01").textContent).toContain("0:10");
    fireEvent.click(screen.getByLabelText("התחלה שנייה קדימה Short_01"));
    expect(screen.getByTestId("short-range-Short_01").textContent).toContain("0:11");
    await act(async () => { fireEvent.click(within(screen.getByTestId("review-actions")).getByRole("button", { name: "החלת השינויים וייצוא מחדש" })); });
    await flush();
    const sent = bridge.commands("submit_review").at(-1) as { review: Record<string, unknown> };
    expect(sent.review.restore_gaps).toEqual(["G01"]);
    expect(sent.review.short_edges).toEqual({ Short_01: { start: 22 } });
    expect((sent.review.order_ids as string[]).length).toBe(2);
  });
  it("Review shows block scores, the teaser choice and the hook line with the archetype pill of a Short", async () => {
    await boot([summary({ stage: "done", outputs: [master] })]);
    await act(async () => { await nav.open(DIR); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                 episode_title_ideas: [], youtube_description: "", warnings: [], restore_gaps: [], short_edges: {}, order_ids: [], suggested_order: ["T1", "K01", "K02"],
                 reordered_blocks: [{ block_id: "T1", role: "cold_open", reason_he: "" }],
                 teaser_options: [{ id: "T1", start_sec: 5, end_sec: 22, angle_he: "וידוי", quote_he: "לא אמרתי לאף אחד" }, { id: "T2", start_sec: 90, end_sec: 108, angle_he: "שאלה פתוחה", quote_he: "" }],
                 gaps: [{ id: "G01", w_start: 100, w_end: 149, start_sec: 50, end_sec: 75, score: 3, category: "tangent" }],
                 keeps: [{ id: "K01", start_sec: 0, end_sec: 50, confidence: "green", tags: [], w_start: 0, w_end: 99, start_opts: [], end_opts: [], alternatives: [], score: 9, category: "banter" },
                         { id: "K02", start_sec: 75, end_sec: 120, confidence: "green", tags: [], w_start: 150, w_end: 239, start_opts: [], end_opts: [], alternatives: [], score: 6, category: "story" }],
                 shorts: [{ id: "Short_01", title_he: "קליפ", virality: 90, start_sec: 10, end_sec: 50, fit: "in_range", rationale_line: "x", thumbnail_path: null, title_ideas: [],
                            archetype: "hot_take", hook_quote_he: "זה פשוט לא נכון", w_start: 20, w_end: 100, start_opts: [], end_opts: [] }] });
    await flush();
    expect(screen.getByTestId("score-K01").textContent).toBe("9/10 · שיא שיחה");
    expect(within(screen.getByTestId("keeps")).getByText("3/10 · סטייה — הוסר")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("הצעת סדר של ה-AI"));
    const opts = screen.getByTestId("teaser-options");
    expect((within(opts).getByLabelText("ללא טיזר") as HTMLInputElement).checked).toBe(true);      // no teaser unless the editor picks one
    fireEvent.click(within(opts).getByLabelText(/וידוי/));
    expect((within(opts).getByLabelText(/וידוי/) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(opts).getByLabelText(/שאלה פתוחה/));
    fireEvent.click(within(opts).getByLabelText("ללא טיזר"));
    expect((within(opts).getByLabelText("ללא טיזר") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByTestId("playlist-Short_01"));
    await flush();
    expect(screen.getByTestId("hook-Short_01").textContent).toContain("זה פשוט לא נכון");
    expect(screen.getByText("הצהרה חריפה")).toBeInTheDocument();
  });
  it("Review: teaser cards play their range, row 0 shows the teaser, rows carry a snippet and a moved badge, and the full podcast plays from the start", async () => {
    await boot([summary({ stage: "done", outputs: [master] })]);
    await act(async () => { await nav.open(DIR); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                 episode_title_ideas: [], youtube_description: "", warnings: [], restore_gaps: [], short_edges: {}, order_ids: [], suggested_order: ["T1", "K02", "K01"], gaps: [],
                 reordered_blocks: [], cues: [{ start: 0, end: 10, text: "אחת שתיים שלוש ארבע חמש שש שבע שמונה תשע עשר אחד עשר" }],
                 teaser_options: [{ id: "T1", start_sec: 351, end_sec: 365, angle_he: "וידוי", quote_he: "לא אמרתי לאף אחד" }],
                 keeps: [{ id: "K01", start_sec: 0, end_sec: 50, confidence: "green", tags: [], w_start: 0, w_end: 99, start_opts: [], end_opts: [], alternatives: [] },
                         { id: "K02", start_sec: 460, end_sec: 520, confidence: "green", tags: [], w_start: 150, w_end: 239, start_opts: [], end_opts: [], alternatives: [] }],
                 shorts: [] });
    await flush();
    expect(screen.getByTestId("snippet-K01").textContent).toBe("אחת שתיים שלוש ארבע חמש שש שבע שמונה תשע עשר");        // first ten words
    fireEvent.click(screen.getByLabelText("הצעת סדר של ה-AI"));
    expect(screen.getByTestId("teaser-time-T1").textContent).toContain("5:51");
    expect(screen.queryByTestId("teaser-row")).toBeNull();                                                          // default: no teaser row
    fireEvent.click(screen.getByLabelText(/וידוי/));
    expect(screen.getByTestId("teaser-row").textContent).toContain("פתיח טיזר");
    expect(within(screen.getByTestId("keeps")).getAllByText(/^הוזז מ-/).length).toBe(2);                              // K02 first, K01 second: both moved
    fireEvent.click(screen.getByLabelText("הזז למטה K02"));
    expect(within(screen.getByTestId("keeps")).queryAllByText(/^הוזז מ-/).length).toBe(0);                            // back to chronological
    await act(async () => { fireEvent.click(screen.getByLabelText("נגן טיזר T1")); });
    await flush();
    expect(bridge.commands("preview_request").at(-1)).toMatchObject({ src_in: 351, src_out: 365 });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "▶ נגן פודקאסט מלא מההתחלה" })); });
    expect(screen.getByTestId("stage")).toBeInTheDocument();
  });
  it("Review: re-run AI decisions starts decide only, the export folder opens natively; Settings maintenance and the top-bar refresh send their commands", async () => {
    await boot([summary({ stage: "done", outputs: [master] })]);
    await act(async () => { await nav.open(DIR); });
    await emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                 episode_title_ideas: [], youtube_description: "", warnings: [], restore_gaps: [], short_edges: {}, order_ids: [], suggested_order: [], gaps: [], reordered_blocks: [], cues: [],
                 teaser_options: [], keeps: [{ id: "K01", start_sec: 0, end_sec: 50, confidence: "green", tags: [], w_start: 0, w_end: 99, start_opts: [], end_opts: [], alternatives: [] }], shorts: [] });
    await flush();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "פתח תיקיית ייצוא" })); });
    expect(bridge.invoked.at(-1)).toMatchObject({ cmd: "open_folder" });
    expect(String(bridge.invoked.at(-1)?.args?.["path"])).toContain("Full_Podcast_Clean.mp4");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "הרץ מחדש החלטות AI" })); });
    await flush();
    expect(bridge.commands("start_job").at(-1)).toMatchObject({ from_stage: "decide", until_stage: "decide", fresh_ai: true });
    const before = bridge.commands("list_projects").length;
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "רענן חיבור" })); });
    await flush();
    expect(bridge.commands("list_projects").length).toBeGreaterThan(before);
    fireEvent.click(screen.getByRole("button", { name: "הגדרות" }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "ייצא לוג תקלות" }));
    fireEvent.click(screen.getByRole("button", { name: "נקה קבצי תצוגה מקדימה" }));
    await flush();
    expect(bridge.commands("export_diagnostics").length).toBe(1);
    expect(bridge.commands("clean_preview_cache").at(-1)).toMatchObject({ project_dir: null });
    await emit({ type: "preview_cache_cleaned", freed_bytes: 5_000_000, projects: 2 });
    expect(screen.getByTestId("diagnostics").textContent).toContain("5.0 MB");
  });
  it("Results: the exported version is shown, the keeps panel starts collapsed and the order radio matches the export", async () => {
    await boot([summary({ stage: "done", outputs: [master] })]);
    await act(async () => { await nav.open(DIR); });
    await act(async () => {
      bridge.emit({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
                    episode_title_ideas: [], youtube_description: "", warnings: [], restore_gaps: [], short_edges: {}, order_ids: ["K02", "K01"], suggested_order: ["T1", "K02", "K01"], gaps: [],
                    reordered_blocks: [], cues: [], exported: { order: "ai", teaser: null },
                    teaser_options: [{ id: "T1", start_sec: 351, end_sec: 365, angle_he: "וידוי", quote_he: "x" }],
                    keeps: [{ id: "K01", start_sec: 0, end_sec: 50, confidence: "green", tags: [], w_start: 0, w_end: 99, start_opts: [], end_opts: [], alternatives: [] },
                            { id: "K02", start_sec: 460, end_sec: 520, confidence: "green", tags: [], w_start: 150, w_end: 239, start_opts: [], end_opts: [], alternatives: [] }], shorts: [] });
    });
    await flush();
    expect(screen.getByTestId("exported-badge").textContent).toBe("גרסה מיוצאת: הצעת סדר של ה-AI · ללא טיזר");
    expect(screen.queryByTestId("keeps")).toBeNull();                                                              // finished Results: no inline re-edit
    fireEvent.click(screen.getByRole("button", { name: "ערוך קטעים וייצא מחדש" }));
    expect((screen.getByLabelText("הצעת סדר של ה-AI") as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText("ללא טיזר") as HTMLInputElement).checked).toBe(true);
  });
  it("the project card shows the number of exported Short videos", async () => {
    await boot([summary({ stage: "done", outputs: [master], shorts_count: 3 })]);
    expect(screen.getByTestId("project-card").textContent).toContain("3 שורטס");
  });
  it("Review shows descriptive ColdOpen/filename labels and matches playlist full duration to exported master", async () => {
    await boot([summary({
      stage: "done",
      outputs: [
        master,
        { kind: "cold_open", name: "ColdOpen.mp4", path: "output/ColdOpen.mp4", size: 1, mtime: 1 },
        { kind: "cold_open_srt", name: "ColdOpen.srt", path: "output/ColdOpen.srt", size: 1, mtime: 1 },
        { kind: "cold_open_ass", name: "ColdOpen.ass", path: "output/ColdOpen.ass", size: 1, mtime: 1 },
        { kind: "other", name: "CustomNotes.txt", path: "output/CustomNotes.txt", size: 1, mtime: 1 },
      ],
    })]);
    await act(async () => { await nav.open(DIR); });
    await emit({
      type: "episode_metrics",
      project_dir: DIR,
      metrics: {
        schema_version: 1, raw_duration_sec: 533, clean_duration_sec: 538.7, teaser_sec: 22.7, added_sec: 22.7,
        saved_sec: 17, saved_percent: 3.2, cut_count: 2, cuts_by_reason: {}, inserts: 0, shorts_count: 0,
        chapters_count: 0, confidence: { green: 2, yellow: 0, red: 0 }, mode: "auto", run_sec: 40, stages: {},
      },
    });
    await emit({
      type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 533,
      unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [], sponsor_blocks: [],
      episode_title_ideas: [], youtube_description: "", warnings: [], restore_gaps: [], short_edges: {},
      order_ids: ["T1", "K01"], suggested_order: ["T1", "K01"], gaps: [], reordered_blocks: [], cues: [],
      exported: { order: "ai", teaser: "T1" },
      teaser_options: [{ id: "T1", start_sec: 10, end_sec: 32.7, angle_he: "פתיח", quote_he: "x" }],
      keeps: [{ id: "K01", start_sec: 0, end_sec: 516, confidence: "green", tags: [], w_start: 0, w_end: 100, start_opts: [], end_opts: [], alternatives: [] }],
      shorts: [],
    });
    await flush();
    expect(screen.getByTestId("metric-time").textContent).toBe("00:08:53 ← 00:08:36 (-3%) · +פתיח 23 ש׳");
    expect(screen.getByTestId("playlist-full").textContent).toContain("00:08:59");
    expect(screen.getByText("פתיח טיזר (MP4)")).toBeInTheDocument();
    expect(screen.getByText("כתוביות פתיח טיזר (SRT)")).toBeInTheDocument();
    expect(screen.getByText("כתוביות מעוצבות לפתיח")).toBeInTheDocument();
    expect(screen.getByText("CustomNotes.txt")).toBeInTheDocument();
  });
});

describe("Re-run retry, re-export gating and block order", () => {
  const keep = (id: string, start: number, w: number) => ({ id, start_sec: start, end_sec: start + 40, confidence: "green", tags: [], w_start: w, w_end: w + 99, start_opts: [], end_opts: [], alternatives: [] });
  const data = (over: Record<string, unknown> = {}) => ({ type: "review_data", drop_keeps: [], drop_shorts: [], project_dir: DIR, source_duration_sec: 600, unresolved_lines: 0, drift_sec: 0, chapters: [], markers: [],
    sponsor_blocks: [], restore_gaps: [], short_edges: {}, order_ids: [], suggested_order: [], teaser_options: [], cut_ready: true, shorts: [],
    gaps: [{ id: "G01", w_start: 100, w_end: 149, start_sec: 50, end_sec: 75 }], keeps: [keep("K01", 0, 0), keep("K02", 100, 150), keep("K03", 200, 250)], ...over });
  const EXPORT = /^(אשר וייצא סופית|החלת השינויים וייצוא מחדש)$/;
  const cta = () => within(screen.getByTestId("review-actions")).getByRole("button", { name: EXPORT });
  const open = async (stage: string) => { await boot([summary({ stage, outputs: [master] })]); await act(async () => { await nav.open(DIR); }); };
  const rowIds = () => [...screen.getByTestId("keeps").querySelectorAll("[data-keep],[data-gap]")].map((r) => r.getAttribute("data-keep") ?? r.getAttribute("data-gap"));
  const aiRadio = () => screen.getByLabelText("הצעת סדר של ה-AI") as HTMLInputElement;

  it.each([["cancelled", { type: "job_cancelled", job: "j", stage: "decide" }], ["failed", { type: "error", job: "j", code: "E_API_NETWORK", he_message: "אין רשת", retryable: true, stage: "decide", details: {} }]])(
    "B1/B2: after a %s AI re-run the retry repeats the same command, and the project entry is refreshed", async (_n, end) => {
      await open("done");
      await emit(data());
      await act(async () => { await actions.rerunDecide(); });
      const first = bridge.commands("start_job").at(-1)!;
      await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] });
      const scans = bridge.commands("scan_project").length;
      await emit(end);
      expect(bridge.commands("scan_project")).toHaveLength(scans + 1);
      expect(bridge.commands("scan_project").at(-1)).toMatchObject({ project_dir: DIR });
      await act(async () => { await actions.resume(); });
      expect(bridge.commands("start_job")).toHaveLength(2);
      const { id: _a, ...sent } = first;
      const { id: _b, ...again } = bridge.commands("start_job").at(-1)!;
      expect(again).toEqual(sent);
      expect(again).toMatchObject({ from_stage: "decide", until_stage: "decide", fresh_ai: true });
      expect(useApp.getState().pausedForReview).toBe(true);
    });

  it("B2: a stale export with a finished cut can be exported again without any edit", async () => {
    await open("failed");
    await emit(data());
    expect(cta()).toBeEnabled();
    fireEvent.click(cta());
    await flush();
    expect(bridge.commands("submit_review")).toHaveLength(1);
  });

  it("a Short whose stretch is dropped gets a live warning, and loses it when the stretch is back or the Short is not exported", async () => {
    await open("awaiting_review");
    await emit(data({ shorts: [{ id: "Short_01", title_he: "א", virality: 90, start_sec: 0, end_sec: 30, fit: "in_range", rationale_line: "", w_start: 10, w_end: 60, keeps: [[10, 60]] }] }));
    const sent = bridge.sent.length;
    const box = screen.getByLabelText("לכלול K01");
    expect(screen.queryByTestId("coverage-Short_01")).toBeNull();
    fireEvent.click(box);
    expect(screen.getByTestId("coverage-Short_01").getAttribute("aria-label")).toContain("כל הקטע");
    fireEvent.click(box);
    expect(screen.queryByTestId("coverage-Short_01")).toBeNull();
    fireEvent.click(box);
    expect(bridge.sent).toHaveLength(sent);                                                         // local only
    fireEvent.click(screen.getByTestId("playlist-Short_01"));
    expect(screen.getByTestId("coverage-detail-Short_01")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("לכלול Short_01"));
    expect(screen.queryByTestId("coverage-Short_01")).toBeNull();
  });

  const refuseExport = async (details: Record<string, unknown>) => {
    await open("done");
    await emit(data());
    fireEvent.click(screen.getByLabelText("לכלול K01"));
    fireEvent.click(cta());
    await flush();
    await emit({ type: "ack", re: bridge.commands("submit_review")[0]!["id"] });
    await flush();
    await emit({ type: "job_accepted", job: "j", stages: [], memory_tier: "standard", warnings: [] });
    await emit({ type: "error", job: "j", code: "E_CUT_OUTDATED", he_message: "החיתוך לא מעודכן", retryable: false, stage: "decide", details });
    await flush();
    await emit(data({ drop_keeps: ["K01"] }));                                                     // the engine answers with the saved edits
  };
  const EXPORT_AS_IS = "ייצא את החיתוך כמו שהוא";
  const RERUN = "הרץ מחדש החלטות AI";

  it("an outdated cut returns to Review with the edits, and exporting it as it is needs an explicit yes", async () => {
    await refuseExport({ reason: "inputs", can_accept: true });
    expect(useApp.getState().screen).toBe("review");
    expect(bridge.commands("start_job")).toHaveLength(1);                                          // nothing runs by itself
    expect(bridge.commands("start_job")[0]).not.toHaveProperty("accept_outdated_cut");
    expect((screen.getByLabelText("לכלול K01") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(within(screen.getByTestId("outdated-cut")).getByRole("button", { name: EXPORT_AS_IS }));
    await flush();
    expect(bridge.commands("start_job")).toHaveLength(2);
    expect(bridge.commands("start_job")[1]).toMatchObject({ from_stage: "review", accept_outdated_cut: true });
    expect(bridge.commands("submit_review")).toHaveLength(1);
    expect(screen.queryByTestId("outdated-cut")).toBeNull();
  });

  it("the other choice asks the AI again, and closing the dialog runs nothing", async () => {
    await refuseExport({ reason: "inputs", can_accept: true });
    fireEvent.click(screen.getByRole("button", { name: "סגירה" }));
    expect(screen.queryByTestId("outdated-cut")).toBeNull();
    expect(bridge.commands("start_job")).toHaveLength(1);
    await emit({ type: "project_scan", summary: { ...useApp.getState().projects.find((x) => x.dir === DIR)!, stage: "awaiting_review" } });      // the engine marked the old export stale
    expect(cta()).toBeEnabled();
    expect(screen.getByTestId("stale-export")).toBeInTheDocument();
    await act(async () => { useApp.setState({ outdatedCut: { dir: DIR, canAccept: true } }); });
    fireEvent.click(within(screen.getByTestId("outdated-cut")).getByRole("button", { name: RERUN }));
    await flush();
    expect(bridge.commands("start_job")[1]).toMatchObject({ from_stage: "decide", until_stage: "decide", fresh_ai: true });
  });

  it("retrying an accepted export that failed does not ask again", async () => {
    await refuseExport({ reason: "inputs", can_accept: true });
    fireEvent.click(within(screen.getByTestId("outdated-cut")).getByRole("button", { name: EXPORT_AS_IS }));
    await flush();
    await act(async () => { await actions.resume(); });
    expect(bridge.commands("start_job").at(-1)).toMatchObject({ from_stage: "review", accept_outdated_cut: true });
  });

  it("a changed source video cannot be exported as it is", async () => {
    await refuseExport({ reason: "source" });
    const box = within(screen.getByTestId("outdated-cut"));
    expect(box.queryByRole("button", { name: EXPORT_AS_IS })).toBeNull();
    expect(box.getByRole("button", { name: RERUN })).toBeInTheDocument();
  });

  it("B3: when the last AI run did not finish, nothing can be exported even after an edit, and the banner says what to do", async () => {
    await open("transcribed");
    await emit(data({ cut_ready: false }));
    fireEvent.click(screen.getByLabelText("לכלול K01"));
    screen.getAllByRole("button", { name: EXPORT }).forEach((b) => expect(b).toBeDisabled());
    expect(screen.getByTestId("stale-export").textContent).toContain("הרץ מחדש החלטות AI");
  });

  it("M4: approving waits for the review data; both buttons share state and handler, only the bottom one glows", async () => {
    await open("awaiting_review");
    const both = () => screen.getAllByRole("button", { name: "אשר וייצא סופית" });
    expect(both()).toHaveLength(2);
    both().forEach((b) => expect(b).toBeDisabled());
    await emit(data());
    both().forEach((b) => expect(b).toBeEnabled());
    const top = both().find((b) => b !== cta())!;
    expect(top.previousElementSibling!.textContent).toBe("חזרה לפרויקטים");
    expect(top.nextElementSibling).toBeNull();
    expect(top.className).not.toContain("shadow-glow");
    expect(cta().className).toContain("shadow-glow");
    fireEvent.click(top);
    await flush();
    expect(bridge.commands("submit_review")).toHaveLength(1);
  });

  it("B4: in AI order a restored gap is listed right after the keep that precedes it in the source", async () => {
    await open("awaiting_review");
    await emit(data({ order_ids: ["K03", "K01", "K02"], restore_gaps: ["G01"] }));
    expect(rowIds()).toEqual(["K03", "K01", "G01", "K02"]);
    expect(screen.getByLabelText("הזז למטה K02")).toBeDisabled();
    expect(screen.getByLabelText("הזז למעלה K03")).toBeDisabled();
    fireEvent.click(screen.getByLabelText("הזז למעלה K01"));
    expect(rowIds()).toEqual(["K01", "G01", "K03", "K02"]);
    fireEvent.click(screen.getByLabelText("הזז למעלה K02"));                       // back to the source order: the extra row is not a move
    expect(within(screen.getByTestId("keeps")).queryAllByText(/^הוזז מ-/)).toHaveLength(0);
  });

  it("B5: the order comes from the saved edits while the export is stale, and from the export only while it is current", async () => {
    await open("awaiting_review");
    await emit(data({ exported: { order: "ai", teaser: null }, suggested_order: ["K02", "K01", "K03"] }));
    expect(aiRadio().checked).toBe(false);
    fireEvent.click(cta());
    await flush();
    expect(bridge.commands("submit_review")[0]!["review"]).toMatchObject({ order_ids: [] });
    await emit(data({ exported: { order: "chrono", teaser: null }, order_ids: ["K02", "K01", "K03"] }));
    expect(aiRadio().checked).toBe(true);
    await act(async () => { useApp.setState({ pausedForReview: false }); });
    await emit({ type: "projects", root: "C:/ws", items: [summary({ stage: "done", outputs: [master] })] });
    await emit(data({ exported: { order: "ai", teaser: null }, suggested_order: ["K02", "K01", "K03"] }));
    expect(aiRadio().checked).toBe(true);
  });
});

describe("SyncLive", () => {
  it("is one pulsing line (no skeleton bars) with stage, percent and model, and drops them when absent", () => {
    const { container, rerender } = render(<SyncLive current={1} total={19} title="סרטון" stage="מנתח עם AI" percent={65} model="gemini-3.8-flash" />);
    expect(container.querySelector(".skeleton")).toBeNull();
    const line = screen.getByTestId("sync-live-title");
    expect(line.className).toContain("animate-pulse");
    expect(line.textContent).toBe('מסנכרן (1/19): "סרטון" — מנתח עם AI (65%) · gemini-3.8-flash');
    rerender(<SyncLive current={1} total={19} title="סרטון" />);
    expect(screen.getByTestId("sync-live-title").textContent).toBe('מסנכרן (1/19): "סרטון"');
  });
});
