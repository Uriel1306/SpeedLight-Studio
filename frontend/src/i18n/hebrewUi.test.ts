// Lightweight guard: every fixed user-facing string in the React source is Hebrew. Technical identifiers (paths, model ids,
// timestamps, units, product/format names) are allowed Latin tokens, ideally inside <Bidi>/<bdi dir="ltr">.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

const SRC = resolve(__dirname, "..");
const ALLOWED = new Set(["MB", "GB", "KB", "TB", "SRT", "TXT", "MP4", "YAML", "JSON", "XML", "FCPXML", "EDL", "OTIO", "Premiere", "Final", "Cut", "DaVinci",
  "Resolve", "OpenTimelineIO", "Gemini", "Claude", "Google", "Anthropic", "API", "AI", "Free", "Auto", "Rough", "Shorts", "Short", "WebVTT", "VTT", "RTL", "LTR", "ms",
  "FFmpeg", "VLC", "NLE", "ASR", "ID", "Pro", "Flash", "Lite", "Wi", "Fi", "CPU", "GPU", "RAM", "MemoryTier", "x", "fps", "kbps", "Mbps", "WAV", "MOV", "MKV",
  "H", "ProRes", "J", "cut", "YouTube", "TikTok", "Instagram", "Reels", "PodcastStudio", "SmartScreen", "Windows", "K", "gemini", "C", "Podcasts", "input", "p", "URL", "HTTP", "UI", "OK", "dB", "Hz", "px"]);

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (n === "generated" || n === "test" || n === "node_modules") return [];
    if (statSync(p).isDirectory()) return files(p);
    return /\.tsx$/.test(n) && !/\.test\./.test(n) ? [p] : [];
  });
}

const LABEL_ATTRS = new Set(["aria-label", "placeholder", "title", "alt", "aria-description"]);

/** Fixed user-facing strings: JSX text, label attributes, and string literals inside JSX child expressions. */
function userStrings(src: string): string[] {
  const sf = ts.createSourceFile("x.tsx", src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const out: string[] = [];
  const literals = (n: ts.Node) => {
    const par = n.parent;
    const technical = par && (ts.isCallExpression(par) || ts.isElementAccessExpression(par) || ts.isCaseClause(par) || ts.isLiteralTypeNode(par) || ts.isArrayLiteralExpression(par) || ts.isPropertyAssignment(par) ||
      (ts.isBinaryExpression(par) && /^[=!<>]=*$|^in$/.test(par.operatorToken.getText())));    // comparisons, call args, keys: not rendered
    if (!technical && (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n) || ts.isTemplateHead(n) || ts.isTemplateMiddle(n) || ts.isTemplateTail(n))) out.push(n.text);
    if (ts.isJsxAttribute(n) && !LABEL_ATTRS.has(n.name.getText())) return;           // className, data-testid, type, dir ...
    ts.forEachChild(n, literals);
  };
  const walk = (n: ts.Node) => {
    if (ts.isJsxElement(n) && /^(Bidi|bdi)$/.test(n.openingElement.tagName.getText())) return;        // technical identifiers live in <Bidi>/<bdi dir="ltr">
    if (ts.isJsxText(n)) out.push(n.text);
    else if (ts.isJsxAttribute(n) && LABEL_ATTRS.has(n.name.getText()) && n.initializer) {
      if (ts.isStringLiteral(n.initializer)) out.push(n.initializer.text);
      else literals(n.initializer);
    } else if (ts.isJsxExpression(n) && (ts.isJsxElement(n.parent) || ts.isJsxFragment(n.parent)) && n.expression) literals(n.expression);
    ts.forEachChild(n, walk);
  };
  walk(sf);
  return out.map((t) => t.trim()).filter(Boolean);
}

function offenders(src: string): string[] {
  return userStrings(src).filter((t) => {
    const words = t.match(/[A-Za-z][A-Za-z-]*/g) ?? [];
    return words.some((w) => !ALLOWED.has(w) && !w.split("-").filter(Boolean).every((p) => ALLOWED.has(p)) && !/^[A-Z]{2,}\d*$/.test(w));
  });
}

describe("100% Hebrew UI", () => {
  for (const f of files(SRC)) {
    it(f.slice(SRC.length + 1), () => expect(offenders(readFileSync(f, "utf-8"))).toEqual([]));
  }
  it("the brand and the footer are present", () => {
    const app = readFileSync(join(SRC, "App.tsx"), "utf-8");
    expect(app).toContain("{APP_NAME}");
    expect(app).toContain("{COPYRIGHT}");
    expect(readFileSync(join(SRC, "i18n/he.ts"), "utf-8")).toContain('"© גוגיאל — כל הזכויות שמורות"');
    expect(readFileSync(resolve(SRC, "../index.html"), "utf-8")).toContain("<title>סטודיו במהירות האור</title>");
    expect(readFileSync(resolve(SRC, "../src-tauri/tauri.conf.json"), "utf-8")).toContain('"title": "סטודיו במהירות האור"');
  });
});
