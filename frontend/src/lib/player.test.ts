import { describe, expect, it } from "vitest";

import { atRangeEnd, clockLabel, cutMarkers, parseSrt, toVtt } from "./player";

describe("subtitles", () => {
  const cues = [{ start: 10, end: 12, text: "שלום <עולם> & חברים" }, { start: 20, end: 22, text: "מחוץ לטווח" }, { start: 11.5, end: 14, text: "חופף" }];
  it("builds WebVTT re-based to the clip start and limited to the clip", () => {
    const v = toVtt(cues, 10, 10, 15);
    expect(v.startsWith("WEBVTT")).toBe(true);
    expect(v).toContain("00:00:00.000 --> 00:00:02.000");
    expect(v).toContain("שלום &lt;עולם&gt; &amp; חברים");
    expect(v).toContain("00:00:01.500 --> 00:00:04.000");
    expect(v).not.toContain("מחוץ לטווח");
  });
  it("parses SRT with BOM, CRLF and comma milliseconds", () => {
    const srt = "\uFEFF1\r\n00:00:01,500 --> 00:00:03,000\r\nשורה א\r\nשורה ב\r\n\r\n2\r\n00:01:00,000 --> 00:01:02,250\r\nסוף\r\n";
    expect(parseSrt(srt)).toEqual([{ start: 1.5, end: 3, text: "שורה א\nשורה ב" }, { start: 60, end: 62.25, text: "סוף" }]);
  });
});

describe("cut markers and range end", () => {
  it("marks only the gaps inside the clip, re-based", () => {
    const keeps = [{ start: 0, end: 10 }, { start: 14, end: 30 }, { start: 31, end: 50 }];
    expect(cutMarkers(keeps, 8, 40)).toEqual([{ start: 2, end: 6 }, { start: 22, end: 23 }]);
    expect(cutMarkers(keeps, 60, 80)).toEqual([]);
  });
  it("stops or loops at the end of the range", () => {
    expect(atRangeEnd(4, { start: 0, end: 5 }, false)).toBeNull();
    expect(atRangeEnd(5, { start: 0, end: 5 }, false)).toBe("stop");
    expect(atRangeEnd(5, { start: 0, end: 5 }, true)).toBe("loop");
    expect(atRangeEnd(99, null, true)).toBeNull();
  });
  it("rounds clockLabel consistently with formatClock", () => {
    expect(clockLabel(538.7)).toBe("8:59");
    expect(clockLabel(0)).toBe("0:00");
  });
});
