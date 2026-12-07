// Pure helpers behind the video player: subtitle cues -> WebVTT (client-side), SRT parsing, cut markers, range auto-stop.
export interface Cue { start: number; end: number; text: string }
export interface Span { start: number; end: number }

export const RATES = [1, 1.25, 1.5, 2] as const;
export const SKIP_SEC = 5;

export const clamp = (v: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, v));

function stamp(sec: number): string {
  const ms = Math.max(0, Math.round(sec * 1000));
  const p = (n: number, w = 2) => String(n).padStart(w, "0");
  return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)}.${p(ms % 1000, 3)}`;
}

const clean = (t: string): string => t.replace(/-->/g, "→").replace(/[<>&]/g, (c) => (c === "&" ? "&amp;" : c === "<" ? "&lt;" : "&gt;")).replace(/\r?\n+/g, "\n").trim();

/** WebVTT for cues that overlap [from, to] of the source timeline, re-based so the clip starts at 0 (`offset` = clip start). */
export function toVtt(cues: Cue[], offset = 0, from = -Infinity, to = Infinity): string {
  const out = ["WEBVTT", ""];
  for (const c of cues) {
    if (c.end <= from || c.start >= to || !c.text.trim()) continue;
    const a = Math.max(c.start, from) - offset;
    const b = Math.min(c.end, to) - offset;
    if (b <= a) continue;
    out.push(`${stamp(a)} --> ${stamp(b)}`, clean(c.text), "");
  }
  return out.join("\n");
}

/** SRT text -> cues (tolerates BOM, CRLF, missing indexes). */
export function parseSrt(text: string): Cue[] {
  const cues: Cue[] = [];
  const t = (h: string, m: string, s: string, ms: string) => Number(h) * 3600 + Number(m) * 60 + Number(s) + Number(ms.padEnd(3, "0")) / 1000;
  for (const block of text.replace(/^\uFEFF/, "").split(/\r?\n\r?\n+/)) {
    const lines = block.split(/\r?\n/).filter((l) => l.trim() !== "");
    const i = lines.findIndex((l) => l.includes("-->"));
    if (i < 0) continue;
    const m = /(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)/.exec(lines[i]!);
    if (!m) continue;
    cues.push({ start: t(m[1]!, m[2]!, m[3]!, m[4]!), end: t(m[5]!, m[6]!, m[7]!, m[8]!), text: lines.slice(i + 1).join("\n") });
  }
  return cues;
}

/** The cut gaps (between consecutive kept spans) that fall inside [a, b], re-based to the clip start `a`. */
export function cutMarkers(keeps: Span[], a: number, b: number): Span[] {
  const sorted = [...keeps].sort((x, y) => x.start - y.start);
  const out: Span[] = [];
  for (let i = 1; i < sorted.length; i++) {
    const s = sorted[i - 1]!.end;
    const e = sorted[i]!.start;
    if (e > s && e > a && s < b) out.push({ start: Math.max(s, a) - a, end: Math.min(e, b) - a });
  }
  return out;
}

/** What to do when playback reaches `range.end`: wrap around, stop, or nothing yet. */
export function atRangeEnd(t: number, range: Span | null | undefined, loop: boolean): "loop" | "stop" | null {
  if (!range || !Number.isFinite(range.end) || t < range.end - 0.02) return null;
  return loop ? "loop" : "stop";
}

export const clockLabel = (sec: number): string => {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
