import { describe, expect, it } from "vitest";

import { playedRanges, shortCoverage, type CoverageShort, type ReviewKeepT } from "./reviewEdit";

const keep = (id: string, a: number, b: number) => ({ id, w_start: a, w_end: b, start_opts: [], end_opts: [], alternatives: [] }) as unknown as ReviewKeepT;
const keeps = [keep("K01", 0, 99), keep("K02", 150, 299)];
const gaps = [{ id: "G01", w_start: 100, w_end: 149 }];
const one: CoverageShort = { id: "S", w_start: 160, w_end: 220, keeps: [[160, 220]] };
const at = (s: CoverageShort, over: { drop?: string[]; edits?: object; back?: string[]; short?: object } = {}) =>
  shortCoverage(s, keeps, new Set(over.drop ?? []), (over.edits ?? {}) as never, gaps, new Set(over.back ?? []), (over.short ?? {}) as never).state;

describe("shortCoverage: is a Short still in the episode?", () => {
  it("inside a kept stretch: ok; its stretch dropped: full; put back: ok again", () => {
    expect([at(one), at(one, { drop: ["K02"] }), at(one)]).toEqual(["ok", "full", "ok"]);
  });
  it("a real hole is partial, and restoring the removed stretch closes it", () => {
    const s = { id: "S", w_start: 90, w_end: 200, keeps: [[90, 200]] };
    expect(at(s)).toBe("partial");
    expect(at(s, { back: ["G01"] })).toBe("ok");
  });
  it("what the Short itself skips is not missing", () => {
    expect(at({ id: "S", w_start: 90, w_end: 200, keeps: [[90, 99], [150, 200]] })).toBe("ok");
  });
  it("up to five missing words in a row are ignored, a sixth is not, unless nothing is left", () => {
    expect(at(one, { edits: { K02: { start: 165 } } })).toBe("ok");
    expect(at(one, { edits: { K02: { start: 166 } } })).toBe("partial");
    expect(at({ id: "S", w_start: 100, w_end: 103, keeps: [[100, 103]] })).toBe("full");
  });
  it("the edges trimmed on screen count, also outside the original range", () => {
    const s = { id: "S", w_start: 150, w_end: 200, keeps: [[150, 170], [175, 200]] };
    expect(playedRanges(s, { start: 140, end: 172 })).toEqual([[140, 172]]);
    expect(at(s, { short: { S: { start: 140 } } })).toBe("partial");
    expect(at(s, { short: { S: { start: 160 } } })).toBe("ok");
  });
  it("a stitched Short is checked piece by piece", () => {
    const s = { id: "S", w_start: 10, w_end: 250, segments: [{ keeps: [[200, 250]] }, { keeps: [[10, 40], [50, 60]] }] };
    expect([at(s), at(s, { drop: ["K01"] }), at(s, { drop: ["K01", "K02"] })]).toEqual(["ok", "partial", "full"]);
  });
  it("an older project without played ranges falls back to the whole range", () => {
    expect(at({ id: "S", w_start: 160, w_end: 220 })).toBe("ok");
  });
});
