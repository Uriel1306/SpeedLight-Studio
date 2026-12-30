import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "../../App";
import { actions, nav, useApp } from "../../stores/app";
import { DEFAULT_CHOICES } from "../../stores/setup";
import { setupBridge, summary } from "../../test/mockBridge";
import { EpisodeLength } from "./EpisodeLength";

const range = { mode: "range" as const, min_min: 55, max_min: 70 };

describe("episode length", () => {
  it("switches between a range and the AI's choice without losing the numbers", () => {
    const onChange = vi.fn();
    const { rerender } = render(<EpisodeLength value={range} onChange={onChange} />);
    expect(screen.queryByTestId("source-duration")).toBeNull();
    fireEvent.click(screen.getByLabelText("שה-AI יחליט"));
    expect(onChange).toHaveBeenLastCalledWith({ ...range, mode: "ai_decides" });
    rerender(<EpisodeLength value={{ ...range, mode: "ai_decides" }} onChange={onChange} />);
    expect(screen.queryByRole("group", { name: "אורך הפרק" })).toBeNull();
    fireEvent.click(screen.getByLabelText("טווח דקות"));
    expect(onChange).toHaveBeenLastCalledWith(range);
  });
  it.each([["מקסימום", ["9", "90"], [55, 90]], ["מקסימום", ["1", "12", "120"], [55, 120]], ["מינימום", ["9", "90"], [90, 90]], ["מקסימום", ["9", "90", "9"], [9, 9]]])("typing the %s digit by digit (%s) gives %s", (side, typed, want) => {
    let value = { ...range } as typeof DEFAULT_CHOICES.episode;
    const view = () => <EpisodeLength value={value} onChange={(v) => { value = v; }} />;
    const { rerender } = render(view());
    const box = screen.getByLabelText(`אורך הפרק: ${side}`);
    fireEvent.focus(box);
    for (const t of typed) {
      fireEvent.change(box, { target: { value: t } });
      rerender(view());
    }
    fireEvent.blur(box);
    expect([value.min_min, value.max_min]).toEqual(want);
  });
  it("shows the recording's length and says when nothing will be shortened", () => {
    const { rerender } = render(<EpisodeLength value={range} onChange={vi.fn()} sourceSec={7384} />);
    expect(screen.getByTestId("source-duration").textContent).toContain("02:03:04");
    expect(screen.queryByTestId("already-short")).toBeNull();
    rerender(<EpisodeLength value={range} onChange={vi.fn()} sourceSec={3000} />);
    expect(screen.getByTestId("already-short")).toBeInTheDocument();
  });
  it("the measured length arrives late and changes nothing the user already set, nor newer project state", async () => {
    const bridge = await setupBridge();
    const emit = (e: Record<string, unknown>) => act(async () => { bridge.emit(e); });
    const input = { name: "a.mp4", path: "input/a.mp4", size: 1, mtime: 1, settled: true, kind: "video" };
    const p = summary({ allow_cloud: true, inputs: [input] } as never) as unknown as { dir: string };
    render(<App splash={false} />);
    await emit({ type: "projects", root: "C:/ws", items: [p] });
    const mine = { ...DEFAULT_CHOICES, allowCloud: true, episode: { mode: "ai_decides" as const, min_min: 20, max_min: 35 }, shorts: { ...DEFAULT_CHOICES.shorts, max_count: 3 } };
    await act(async () => { useApp.setState({ screen: "setup", currentDir: p.dir, choices: mine }); });
    const before = useApp.getState().projects;
    await emit({ type: "source_durations", project_dir: p.dir, inputs: [{ ...input, duration_sec: 7384 }] });
    expect(screen.getByTestId("source-duration").textContent).toContain("02:03:04");
    expect(useApp.getState().choices).toEqual(mine);
    expect(useApp.getState().projects).toEqual(before.map((x) => ({ ...x, inputs: [{ ...input, duration_sec: 7384 }] })));
    await emit({ type: "source_durations", project_dir: p.dir, inputs: [{ ...input, size: 2, duration_sec: 10 }] });           // another version of the file
    await emit({ type: "source_durations", project_dir: "C:/ws/deleted", inputs: [input] });                                     // a project that is gone stays gone
    expect(useApp.getState().projects[0]!.inputs[0]!.duration_sec).toBe(7384);
    expect(useApp.getState().projects).toHaveLength(1);
  });
  it("Setup shows it next to the source length and sends the choice with the job; the New Project screen has it too", async () => {
    const bridge = await setupBridge();
    const emit = (e: Record<string, unknown>) => act(async () => { bridge.emit(e); });
    const p = summary({ inputs: [{ name: "a.mp4", path: "input/a.mp4", size: 1, mtime: 1, settled: true, kind: "video", duration_sec: 7384 }] } as never);
    render(<App splash={false} />);
    await emit({ type: "hello", engine_version: "0.1", pid: 1, protocol: 1, capabilities: {} });
    await emit({ type: "workspace_info", path: "C:/ws", workspace_id: "W", marker: true, cloud_sync: null });
    await emit({ type: "projects", root: "C:/ws", items: [p] });
    await act(async () => { useApp.setState({ screen: "setup", currentDir: (p as { dir: string }).dir, choices: DEFAULT_CHOICES }); });
    const box = within(screen.getByTestId("episode-length"));
    expect(box.getByTestId("source-duration").textContent).toContain("02:03:04");
    fireEvent.click(box.getByLabelText("שה-AI יחליט"));
    await act(async () => { await actions.start(); });
    expect((bridge.commands("start_job").at(-1)!["settings"] as Record<string, unknown>)["episode"]).toEqual({ ...DEFAULT_CHOICES.episode, mode: "ai_decides" });
    await act(async () => { nav.go("new"); });
    expect(within(screen.getByTestId("new-episode")).getByTestId("episode-length")).toBeInTheDocument();
  });
});
