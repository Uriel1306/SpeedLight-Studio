import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../App";
import { actions, intelligence, nav, useApp } from "../../stores/app";
import { setupBridge, type MockBridge } from "../../test/mockBridge";

let bridge: MockBridge;
const flush = () => act(async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); });
const emit = async (e: Record<string, unknown>) => { await act(async () => { bridge.emit(e); }); await flush(); };
const NEUTRAL = { show: { name: "" }, sponsors: [], editor_prompt: "פרומפט מוכן" };
const persona = (parsed: Record<string, unknown> = NEUTRAL, source = "neutral") => emit({ type: "persona", scope: "app", yaml_text: "", is_default: source !== "saved", source, errors: [], parsed });
const URL1 = "https://www.youtube.com/playlist?list=PLabcdefghij";
const src = (url: string) => ({ url, platform: "youtube", last_count: 0, last_synced_at: null, seen: 0 });
const status = (urls: string[] = [], re: string | null = null, busy = false) =>
  emit({ type: "intelligence_status", re, sources: urls.map(src), files: [], youtube_items: 0, tiktok_items: 0, synced_at: null, busy, dir: "" });
const WRITES = ["patch_persona", "save_persona", "save_playlist_sources", "sync_playlists"];
const writes = () => bridge.sent.filter((c) => WRITES.includes(String(c["type"])));
const step = () => screen.queryByTestId("onboarding")?.getAttribute("data-step") ?? null;
const click = async (name: string) => { fireEvent.click(screen.getByRole("button", { name })); await flush(); };
const lastId = (type: string) => bridge.commands(type).at(-1)?.["id"] as string;
const SAVE = "שמור והמשך", SKIP = "דלג";

async function boot(source = "neutral", parsed: Record<string, unknown> = NEUTRAL, urls: string[] = []) {
  render(<App splash={false} />);
  await flush();
  await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
  await persona(parsed, source);
  await status(urls);
}
const toPlaylists = async () => { await click(SKIP); await click(SKIP); await click(SKIP); };

beforeEach(async () => { bridge = await setupBridge(); });
afterEach(() => { vi.useRealTimers(); });

describe("first-run pop-up", () => {
  it("opens only for a neutral profile", async () => {
    await boot("saved");
    expect(step()).toBeNull();
    expect(screen.getByTestId("setup-warning")).toBeInTheDocument();
    await persona(NEUTRAL, "local_default");
    expect(step()).toBeNull();
    await persona();
    expect(step()).toBe("ai_key");
    expect(screen.queryByTestId("setup-warning")).toBeNull();
  });

  it("skipping every step sends nothing to the engine, is remembered, and the top bar lists the required items", async () => {
    await boot();
    for (const id of ["ai_key", "show", "prompt", "playlists"]) { expect(step()).toBe(id); await click(SKIP); }
    expect(step()).toBeNull();
    expect(writes()).toEqual([]);
    expect(JSON.stringify(bridge.sent)).not.toContain("onboarding");
    expect(bridge.invoked.some((c) => c.cmd === "set_gemini_keys")).toBe(false);
    expect(JSON.parse(localStorage.getItem("ps.onboarding")!)).toEqual({ done: true, skipped: ["ai_key", "show", "prompt", "playlists"] });
    await persona();                                                                                        // the engine restarted: no second round
    expect(step()).toBeNull();
    const tip = within(screen.getByTestId("setup-warning")).getByRole("img").getAttribute("aria-label")!;
    for (const w of ["מפתח AI", "שם הפודקאסט", "פלייליסטים"]) expect(tip).toContain(w);
    expect(tip).not.toContain("פרומפט");
    fireEvent.click(screen.getByTestId("setup-warning"));
    expect(useApp.getState().screen).toBe("settings");
  });

  it("'save and continue' with nothing entered never blocks and sends nothing; an emptied prompt keeps the saved one", async () => {
    await boot();
    await click(SAVE); await click(SAVE);
    expect(step()).toBe("prompt");
    fireEvent.change(screen.getByLabelText("פרומפט העורכת"), { target: { value: "" } });
    await click(SAVE);
    expect(step()).toBe("playlists");
    await click(SAVE);
    expect(step()).toBeNull();
    expect(writes()).toEqual([]);
  });

  it("closing with Escape or the X counts as an answer, even when the storage cannot be written", async () => {
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("full"); });
    try {
      await boot();
      fireEvent.keyDown(document, { key: "Escape" });
      await flush();
      expect(step()).toBeNull();
      await persona();
      expect(step()).toBeNull();
    } finally { set.mockRestore(); }
  });

  it("stays open with the same steps after its first save turned the profile into a saved one, and sends only what changed", async () => {
    await boot();
    await click(SKIP);
    await userEvent.type(screen.getByLabelText("שם הפודקאסט"), "השם שלי");                                    // the field keeps the focus for the whole word
    expect((screen.getByLabelText("שם הפודקאסט") as HTMLInputElement).value).toBe("השם שלי");
    await click(SAVE);
    expect(step()).toBe("show");                                                                            // waits for the engine
    expect(writes()).toHaveLength(1);
    expect(writes()[0]).toMatchObject({ type: "patch_persona", scope: "app", fields: { "show.name": "השם שלי" } });
    expect(Object.keys(writes()[0]!["fields"] as object)).toEqual(["show.name"]);
    const re = lastId("patch_persona");
    await emit({ type: "persona_saved", re, path: "p", sha256: "x" });
    await persona({ ...NEUTRAL, show: { name: "השם שלי" } }, "saved");
    expect(step()).toBe("prompt");
    await click(SKIP);
    expect(step()).toBe("playlists");
  });

  it("a refused save stays on the step with the reason, without a toast behind it, and can still be skipped", async () => {
    await boot();
    await click(SKIP);
    fireEvent.change(screen.getByLabelText("שם הפודקאסט"), { target: { value: "x" } });
    await click(SAVE);
    await emit({ type: "error", re: lastId("patch_persona"), code: "E_PERSONA_INVALID", he_message: "הפרופיל לא תקין", retryable: false, details: {} });
    expect(screen.getByTestId("onboarding-error").textContent).toBe("הפרופיל לא תקין");
    expect(screen.queryByTestId("toast")).toBeNull();
    expect(step()).toBe("show");
    await click(SKIP);
    expect(step()).toBe("prompt");
  });

  it("an engine that never answers or cannot be reached releases the footer, and a late answer changes nothing", async () => {
    await boot();
    await click(SKIP);
    fireEvent.change(screen.getByLabelText("שם הפודקאסט"), { target: { value: "x" } });
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole("button", { name: SAVE }));
    await flush();
    expect(screen.getByRole("button", { name: "שומר…" })).toBeDisabled();
    const re = lastId("patch_persona");
    await act(async () => { await vi.advanceTimersByTimeAsync(15_100); });
    vi.useRealTimers();
    expect(screen.getByTestId("onboarding-error").textContent).toBe("המנוע לא ענה בזמן");
    expect(screen.getByRole("button", { name: SAVE })).toBeEnabled();
    await emit({ type: "persona_saved", re, path: "p", sha256: "x" });
    expect(step()).toBe("show");
    bridge.failSends = true;
    await click(SAVE);
    expect(screen.getByTestId("onboarding-error")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: SAVE })).toBeEnabled();
  });

  it("a step skipped while it was saving is not advanced twice by the late answer", async () => {
    await boot();
    await click(SKIP);
    fireEvent.change(screen.getByLabelText("שם הפודקאסט"), { target: { value: "x" } });
    await click(SAVE);
    const re = lastId("patch_persona");
    await click(SKIP);
    expect(step()).toBe("prompt");
    await emit({ type: "persona_saved", re, path: "p", sha256: "x" });
    expect(step()).toBe("prompt");
  });

  it("a double click answers one step only", async () => {
    await boot();
    await userEvent.dblClick(screen.getByRole("button", { name: SKIP }));
    expect(step()).toBe("show");
    await userEvent.dblClick(screen.getByRole("button", { name: SAVE }));
    expect(step()).toBe("prompt");
  });

  it("Escape asks before it throws away typed text", async () => {
    await boot();
    await click(SKIP);
    fireEvent.change(screen.getByLabelText("שם הפודקאסט"), { target: { value: "x" } });
    const confirm = vi.spyOn(window, "confirm");
    const escape = async () => { fireEvent.keyDown(document, { key: "Escape" }); await flush(); };
    await escape(); await escape();                                                                          // a second Escape is not a yes
    expect(step()).toBe("show");
    await click("להמשיך למלא");
    expect((screen.getByLabelText("שם הפודקאסט") as HTMLInputElement).value).toBe("x");
    expect(screen.getByRole("button", { name: SAVE })).toBeEnabled();
    await click("סגירה");
    await click("לסגור בלי לשמור");
    expect(step()).toBeNull();
    expect(writes()).toEqual([]);
    expect(confirm).not.toHaveBeenCalled();
    confirm.mockRestore();
  });

  it("a key list that could not be read is not reported as a missing key", async () => {
    bridge.natives["api_key_status"] = () => { throw new Error("keychain"); };
    useApp.setState({ keysLoaded: false });
    await boot();
    expect(step()).toBeNull();
    expect(screen.queryByTestId("setup-warning")).toBeNull();
  });

  it("saves a Gemini key with the existing command; the open row without a key is no error", async () => {
    await boot();
    expect(screen.queryByText("הזינו מפתח API או מחקו את השורה")).toBeNull();
    expect(screen.queryByRole("button", { name: "שמירת מפתחות" })).toBeNull();
    fireEvent.change(screen.getByLabelText("מפתח API"), { target: { value: "AIza-test-1234" } });
    bridge.natives["api_key_status"] = () => ({ gemini: true, gemini_keys: [{ id: "a", tier: "free", label: "", last4: "1234" }] });
    await click(SAVE);
    expect(bridge.invoked.find((c) => c.cmd === "set_gemini_keys")?.args).toMatchObject({ entries: [{ key: "AIza-test-1234", tier: "free" }] });
    expect(step()).toBe("show");
  });
});

describe("playlist step", () => {
  const typeUrl = (v: string) => fireEvent.change(screen.getByLabelText("כתובת פלייליסט"), { target: { value: v } });
  const startSync = async () => {
    await boot();
    await toPlaylists();
    typeUrl(URL1);
    await click(SAVE);
    expect(bridge.commands("save_playlist_sources").at(-1)).toMatchObject({ urls: [URL1] });
    await status([URL1], lastId("save_playlist_sources"));
    return lastId("sync_playlists");
  };
  const done = (re: string, over: Record<string, unknown> = {}) => emit({ type: "intelligence_done", re, he_message: "נוסף סרטון", up_to_date: false, new: 1, failed: 0, written: [], warnings: [], errors: [], ...over });

  it("saves, syncs with live progress, blocks 'continue' until it ends, then closes", async () => {
    const re = await startSync();
    expect(re).toBeTruthy();
    await emit({ type: "intelligence_progress", re, text_he: "מסנכרן סרטון 1/2", index: 0, total: 2, current_title: "כותרת" });
    expect(screen.getByTestId("intel-sync-live").textContent).toContain("כותרת");
    expect(screen.getByRole("button", { name: "מסנכרן…" })).toBeDisabled();
    expect(screen.queryByRole("tablist", { name: "קבצי הלמידה" })).toBeNull();
    await done(re);
    expect(step()).toBeNull();
  });

  it("a partial failure shows the failed item and lets the user continue without a second sync", async () => {
    const re = await startSync();
    await done(re, { failed: 1, errors: [`${URL1}: לא נמצא`] });
    expect(screen.getByTestId("intel-sync-partial").textContent).toContain("לא נמצא");
    expect(step()).toBe("playlists");
    await click("המשך");
    expect(step()).toBeNull();
    expect(bridge.commands("sync_playlists")).toHaveLength(1);
  });

  it("skipping while the address is still being saved does not start a sync afterwards", async () => {
    await boot();
    await toPlaylists();
    typeUrl(URL1);
    await click(SAVE);
    await click(SKIP);
    expect(step()).toBeNull();
    await status([URL1], lastId("save_playlist_sources"));
    expect(bridge.commands("sync_playlists")).toEqual([]);
  });

  it("a sync that only warns (a rejected key) points to Settings and allows continuing", async () => {
    const re = await startSync();
    await done(re, { warnings: ["E_API_AUTH"] });
    expect(screen.getByTestId("intel-auth").textContent).toContain("בהגדרות");
    expect(screen.getByTestId("intel-auth").textContent).not.toContain("למעלה");
    await click("המשך");
    expect(step()).toBeNull();
  });

  it("a refused address stays in the box with its reason and nothing is synced", async () => {
    await boot();
    await toPlaylists();
    typeUrl("https://example.com/x");
    await click(SAVE);
    await emit({ type: "error", re: lastId("save_playlist_sources"), code: "E_INVALID_ARGUMENT", he_message: "נתמכים רק פלייליסטים של YouTube ו-TikTok", retryable: false, details: {} });
    expect(screen.getByTestId("playlist-url-error").textContent).toContain("נתמכים רק");
    expect((screen.getByLabelText("כתובת פלייליסט") as HTMLInputElement).value).toBe("https://example.com/x");
    expect(bridge.commands("sync_playlists")).toEqual([]);
    expect(screen.getByRole("button", { name: SAVE })).toBeEnabled();
  });

  it("can leave a running sync in the background, and a cancelled or refused sync still allows continuing", async () => {
    let re = await startSync();
    await emit({ type: "error", re, code: "E_BUSY", he_message: "עסוק", retryable: true, details: {} });
    expect(screen.getByTestId("intel-error").textContent).toContain("עסוק");
    expect(screen.getByRole("button", { name: "המשך" })).toBeEnabled();
    await act(async () => { void intelligence.sync(false); });
    await flush();
    re = lastId("sync_playlists");
    await click("המשך ברקע");
    expect(step()).toBeNull();
    expect(useApp.getState().intel.running).toBe(true);
    await done(re);
    expect(step()).toBeNull();
  });

  it("in Settings the same section never blocks: the sync runs while the user moves on", async () => {
    await boot("saved", { ...NEUTRAL, show: { name: "א" } }, [URL1]);
    await act(async () => { nav.go("settings"); });
    await click("בדוק וסנכרן סרטונים חדשים");
    expect(screen.queryByRole("dialog")).toBeNull();
    await act(async () => { nav.go("hub"); });
    expect(useApp.getState().screen).toBe("hub");
    expect(useApp.getState().intel.running).toBe(true);
  });

  it("a refused removal in Settings is shown too", async () => {
    await boot("saved", NEUTRAL, [URL1]);
    await act(async () => { nav.go("settings"); });
    await click("הסר פלייליסט");
    await emit({ type: "error", re: lastId("save_playlist_sources"), code: "E_INTERNAL", he_message: "לא נשמר", retryable: false, details: {} });
    expect(screen.getByTestId("playlist-url-error").textContent).toBe("לא נשמר");
  });

  it("an unreadable playlist file is an error, not 'no playlists'", async () => {
    await boot("saved", { ...NEUTRAL, show: { name: "א" } }, [URL1]);
    await act(async () => { await actions.saveKey("anthropic", "k"); useApp.setState({ keys: { gemini: false, anthropic: true } }); });
    await emit({ type: "error", re: "s1", code: "E_STATE_CORRUPT", he_message: "פגום", retryable: false, details: {} });
    await status([], "s1");
    expect(screen.queryByTestId("setup-warning")).toBeNull();
    await status([], "s2");
    expect(screen.getByTestId("setup-warning")).toBeInTheDocument();
  });
});
