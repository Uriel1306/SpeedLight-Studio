import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { App } from "../../App";
import { nav } from "../../stores/app";
import { setupBridge, type MockBridge } from "../../test/mockBridge";

let bridge: MockBridge;
const flush = () => act(async () => { await Promise.resolve(); });
const emit = (e: Record<string, unknown>) => act(async () => { bridge.emit(e); });
const row = (over = {}) => ({ id: "v1", platform: "youtube", url: "https://y/1", title: "פרק א", thumbnail_url: null, upload_date: null, duration_sec: null, view_count: 1, like_count: 1, comment_count: 1,
  engagement_rate: null, ai_rating: null, ai_explanation: null, editor_rating: null, editor_note: null, has_transcript: true, ...over });
const status = (lang: string) => ({ type: "intelligence_status", sources: [], files: [], youtube_items: 1, tiktok_items: 0, subtitle_lang: lang });
const reply = (over = {}) => ({ type: "video_transcript", re: bridge.commands("get_video_transcript").at(-1)?.["id"], platform: "youtube", video_id: "v1", target_lang: "he", status: "ok", lang: "iw",
  source_kind: "auto", style_only: true, text: "שלום לכולם", char_count: 10, ...over });

async function hub(items = [row(), row({ id: "v2", title: "פרק ב" })], extra = {}) {
  render(<App splash={false} />);
  await flush();
  await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
  await emit(status("he"));
  await act(async () => { nav.go("learning"); });
  await emit({ type: "learning_catalog", total: items.length, youtube: items.length, tiktok: 0, rated: 0, items, ...extra });
}
const open = async (title: string) => { fireEvent.click(screen.getByRole("button", { name: `כתוביות ${title}` })); await flush(); };

describe("subtitle window", () => {
  beforeEach(async () => { bridge = await setupBridge(); });

  it("asks for the text only when opened, and shows Hebrew right to left", async () => {
    await hub();
    expect(bridge.commands("get_video_transcript")).toEqual([]);
    await open("פרק א");
    expect(bridge.commands("get_video_transcript")).toMatchObject([{ platform: "youtube", video_id: "v1" }]);
    expect(screen.getByRole("status", { name: "טוען כתוביות" })).toBeTruthy();
    await emit(reply());
    const text = screen.getByTestId("transcript-text");
    expect([text.textContent, text.getAttribute("dir")]).toEqual(["שלום לכולם", "rtl"]);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("English is left to right", async () => {
    await hub();
    await emit(status("en"));
    await open("פרק א");
    await emit(reply({ target_lang: "en", text: "Hello" }));
    expect(screen.getByTestId("transcript-text").getAttribute("dir")).toBe("ltr");
  });

  it("never shows the answer for another video, or text of the previous language", async () => {
    await hub();
    await open("פרק א");
    const late = reply();
    fireEvent.click(screen.getByRole("button", { name: "סגירה" }));
    await open("פרק ב");
    await emit(late);
    expect(screen.queryByTestId("transcript-text")).toBeNull();
    await emit(reply({ video_id: "v2", target_lang: "en", text: "old language" }));
    expect(screen.queryByTestId("transcript-text")).toBeNull();
    await emit(reply({ video_id: "v2" }));
    expect(screen.getByTestId("transcript-text")).toBeTruthy();
    await emit(status("en"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it.each([["missing", "אין לסרטון כתוביות בעברית"], ["lang_mismatch", "אינן בעברית"], ["error", "לא הצלחנו לקרוא"], ["none", "עוד לא נאספו"]])("explains an empty state: %s", async (s, words) => {
    await hub([row({ has_transcript: false })]);
    await open("פרק א");
    await emit(reply({ status: s, text: "", char_count: 0 }));
    expect(screen.getByTestId("transcript-empty").textContent).toContain(words);
  });

  it("an engine error is shown inside the window", async () => {
    await hub();
    await open("פרק א");
    await emit({ type: "error", re: bridge.commands("get_video_transcript").at(-1)?.["id"], code: "E_INVALID_ARGUMENT", he_message: "לא תקין", retryable: false, details: {} });
    await flush();
    expect(screen.getByTestId("transcript-error").textContent).toBe("לא תקין");
  });

  it("Instagram gets its filter only when there is something in it", async () => {
    await hub([row(), row({ id: "i", platform: "instagram", title: "ריל" })], { instagram: 1 });
    fireEvent.click(screen.getByRole("button", { name: "Instagram" }));
    expect(screen.getAllByTestId("learning-row")).toHaveLength(1);
  });
});

describe("sync warnings in Settings", () => {
  beforeEach(async () => { bridge = await setupBridge(); });
  const issue = (n: number, reason_code: string, user_message: string) => ({ video_id: `v${n}`, title: `סרטון ${n}`, platform: "youtube", reason_code, user_message });
  const done = (over: Record<string, unknown>) => ({ type: "intelligence_done", he_message: "הושלם", up_to_date: false, new: 0, failed: 0, written: [], warnings: [], errors: [], ...over });
  async function settings() {
    render(<App splash={false} />);
    await flush();
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await act(async () => { nav.go("settings"); });
    await flush();
    await emit(status("he"));
  }

  it("names the failed videos in yellow, grouped by reason, and never as an engine failure", async () => {
    await settings();
    await emit(done({ failed: 1, errors: ["youtube:v1: raw"], item_issues: [issue(1, "video_unavailable", "לא זמין"), ...[2, 3, 4, 5, 6, 7, 8].map((n) => issue(n, "captions_missing", "אין כתוביות"))] }));
    expect(screen.queryByTestId("intel-sync-failed")).toBeNull();
    const box = screen.getByTestId("intel-sync-partial");
    expect(box.textContent).toContain("סרטון 1");
    expect(box.textContent).not.toContain("סרטון 8");
    fireEvent.click(screen.getByRole("button", { name: "הצג את כולם" }));
    expect(box.textContent).toContain("סרטון 8");
  });

  it("a playlist that could not be read is still a red failure", async () => {
    await settings();
    await emit(done({ failed: 1, listing_failed: 1, errors: ["https://x: חסום"], item_issues: [issue(1, "captions_missing", "אין כתוביות")] }));
    expect(screen.getByTestId("intel-sync-failed").textContent).toContain("חסום");
    expect(screen.getByTestId("intel-sync-partial").textContent).toContain("סרטון 1");
  });

  it("changing the subtitle language sends only the language", async () => {
    await settings();
    fireEvent.change(screen.getByRole("combobox", { name: "שפת הכתוביות" }), { target: { value: "en" } });
    await flush();
    const cmd = bridge.commands("save_playlist_sources").at(-1)!;
    expect(cmd).toMatchObject({ subtitle_lang: "en" });
    expect("urls" in cmd).toBe(false);
  });
});
