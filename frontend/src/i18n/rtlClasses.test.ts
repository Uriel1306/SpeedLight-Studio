import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const walk = (d: string): string[] => readdirSync(d).flatMap((f) => {
  const p = join(d, f);
  return statSync(p).isDirectory() ? walk(p) : /\.(tsx|css)$/.test(p) ? [p] : [];
});

/** RTL: only logical utilities (ms-/me-/ps-/pe-/text-start/text-end/border-s/border-e), never physical ones. */
const PHYSICAL = /(?<![\w-])(-?(?:ml|mr|pl|pr)-(?:\d|\[|px|auto)|text-(?:left|right)\b|border-[lr]\b(?!-)|border-[lr]-\d|rounded-[lr]\b|rounded-(?:tl|tr|bl|br)\b)/;

describe("RTL logical classes", () => {
  it("no physical directional Tailwind classes in any component or stylesheet", () => {
    const hits = walk("src").filter((p) => !p.endsWith(".test.ts") && !p.endsWith(".test.tsx"))
      .flatMap((p) => readFileSync(p, "utf8").split("\n").map((l, i) => (PHYSICAL.test(l) ? `${p}:${i + 1}: ${l.trim()}` : "")).filter(Boolean));
    expect(hits).toEqual([]);
  });
});
