import { describe, expect, it } from "vitest";

import { rulerStep, zoomBy } from "./NleTimeline";

describe("NLE timeline maths", () => {
  it("wheel up zooms in, wheel down out, clamped between fit and 80x", () => {
    expect(zoomBy(1, -100)).toBeCloseTo(1.25);
    expect(zoomBy(1, 100)).toBe(1);
    expect(zoomBy(79, -100)).toBe(80);
  });
  it("the ruler picks a step that keeps labels at least 80 px apart", () => {
    expect(rulerStep(10)).toBe(10);
    expect(rulerStep(0.5)).toBe(300);
    expect(rulerStep(0.0001)).toBe(3600);
  });
});
