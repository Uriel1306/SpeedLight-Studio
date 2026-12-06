import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { allCodes, codeText, formatBytes, formatClock } from "./he";

const py = readFileSync(resolve(__dirname, "../../../backend/podcast_engine/core/errors.py"), "utf-8");

describe("every engine code has Hebrew text", () => {
  const codes = [...py.matchAll(/^\s*"([EW]_[A-Z0-9_]+)"\s*:/gm)].map((m) => m[1]!);
  it("found the catalog", () => expect(codes.length).toBeGreaterThan(40));
  it.each(codes)("%s", (c) => {
    expect(allCodes()).toContain(c);
    const t = codeText(c);
    expect(t).not.toBe(c);
    expect(/[\u0590-\u05ff]/.test(t)).toBe(true);
  });
  it("unknown codes fall back to the code, never to English prose", () => expect(codeText("E_NOPE")).toBe("E_NOPE"));
});

describe("formatting", () => {
  it("bytes and clocks", () => {
    expect(formatBytes(14_200_000_000)).toBe("14.2 GB");
    expect(formatBytes(999)).toBe("999 B");
    expect(formatClock(6840)).toBe("01:54:00");
  });
});
