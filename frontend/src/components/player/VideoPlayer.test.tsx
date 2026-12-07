import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { VideoPlayer } from "./VideoPlayer";

const play = vi.fn(() => Promise.resolve());
const pause = vi.fn();
beforeEach(() => {
  play.mockClear();
  pause.mockClear();
  Object.defineProperty(HTMLMediaElement.prototype, "play", { configurable: true, value: play });
  Object.defineProperty(HTMLMediaElement.prototype, "pause", { configurable: true, value: pause });
  Object.defineProperty(HTMLMediaElement.prototype, "paused", { configurable: true, get: () => true });
  Object.defineProperty(HTMLMediaElement.prototype, "readyState", { configurable: true, get: () => 4 });
  (URL as unknown as { createObjectURL: () => string }).createObjectURL = () => "blob:vtt";
  (URL as unknown as { revokeObjectURL: () => void }).revokeObjectURL = () => undefined;
});

const video = () => screen.getByTestId("review-player") as HTMLVideoElement;

describe("VideoPlayer", () => {
  it("jumps to the start of the range and plays when a selection loads", () => {
    render(<VideoPlayer src="u.mp4" range={{ start: 12, end: 40 }} />);
    expect(video().currentTime).toBe(12);
    expect(play).toHaveBeenCalled();
  });

  it("auto-stops at the end of the range, or wraps around when looping", () => {
    render(<VideoPlayer src="u.mp4" range={{ start: 2, end: 8 }} loopable />);
    video().currentTime = 8;
    fireEvent.timeUpdate(video());
    expect(video().currentTime).toBe(2);                                  // loop is on for Shorts
    fireEvent.click(screen.getByLabelText("חזרה בלולאה"));
    video().currentTime = 8.1;
    fireEvent.timeUpdate(video());
    expect(pause).toHaveBeenCalled();
  });

  it("keyboard: Space toggles, arrows skip 5 seconds; speed and volume apply", () => {
    render(<VideoPlayer src="u.mp4" range={{ start: 0, end: 100 }} />);
    play.mockClear();
    const box = screen.getByTestId("player");
    fireEvent.keyDown(box, { key: " " });
    expect(play).toHaveBeenCalledTimes(1);
    video().currentTime = 20;
    fireEvent.keyDown(box, { key: "ArrowRight" });
    expect(video().currentTime).toBe(25);
    fireEvent.keyDown(box, { key: "ArrowLeft" });
    expect(video().currentTime).toBe(20);
    fireEvent.change(screen.getByLabelText("מהירות ניגון"), { target: { value: "1.5" } });
    expect(video().playbackRate).toBe(1.5);
    fireEvent.change(screen.getByLabelText("עוצמת קול"), { target: { value: "0.5" } });
    expect(video().volume).toBe(0.5);
    fireEvent.click(screen.getByLabelText("קדימה 5 שניות"));
    expect(video().currentTime).toBe(25);
  });

  it("draws cut markers and offers subtitles only when there are cues", async () => {
    const { rerender } = render(<VideoPlayer src="u.mp4" range={{ start: 0, end: 60 }} markers={[{ start: 10, end: 14 }, { start: 30, end: 31 }]} />);
    expect(screen.getAllByTestId("cut-marker")).toHaveLength(2);
    expect(screen.getByLabelText("כתוביות")).toBeDisabled();
    await act(async () => { rerender(<VideoPlayer src="u.mp4" range={{ start: 0, end: 60 }} cues={[{ start: 1, end: 2, text: "שלום" }]} />); });
    expect(screen.getByLabelText("כתוביות")).toBeEnabled();
    expect(video().querySelector("track")?.getAttribute("srclang")).toBe("he");
  });

  it("shows a Hebrew hint instead of a player when nothing is selected", () => {
    render(<VideoPlayer src={null} />);
    expect(screen.queryByTestId("player")).toBeNull();
    expect(screen.getByText(/בחרו קטע/)).toBeInTheDocument();
  });
});

describe("VideoPlayer safety", () => {
  it("never reacts to keys typed in a control, and revokes its subtitle URL on unmount", () => {
    const revoke = vi.fn();
    (URL as unknown as { revokeObjectURL: (u: string) => void }).revokeObjectURL = revoke;
    const { unmount } = render(<VideoPlayer src="u.mp4" range={{ start: 0, end: 100 }} cues={[{ start: 1, end: 2, text: "שלום" }]} />);
    play.mockClear();
    video().currentTime = 10;
    fireEvent.keyDown(screen.getByLabelText("עוצמת קול"), { key: " " });
    fireEvent.keyDown(screen.getByLabelText("עוצמת קול"), { key: "ArrowRight" });
    fireEvent.keyDown(screen.getByLabelText("מהירות ניגון"), { key: "ArrowLeft" });
    expect(play).not.toHaveBeenCalled();
    expect(video().currentTime).toBe(10);
    unmount();
    expect(revoke).toHaveBeenCalledWith("blob:vtt");
  });
});
