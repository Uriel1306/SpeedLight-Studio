import { useMemo, useState } from "react";

import { Bidi, Button } from "../common/ui";

export interface ChartRow { id: string; platform: string; title?: string | null; upload_date?: string | null; view_count?: number | null; like_count?: number | null }
type Metric = "views" | "likes";

const W = 720, H = 260, PAD = { l: 52, r: 14, t: 12, b: 28 };
const DAY = 86400000;
const COLOR: Record<string, string> = { youtube: "#f87171", tiktok: "#5eead4" };
const toMs = (d?: string | null) => (d && /^[0-9]{8}$/.test(d) ? Date.UTC(+d.slice(0, 4), +d.slice(4, 6) - 1, +d.slice(6, 8)) : null);
const isoOf = (t: number) => new Date(t).toISOString().slice(0, 10);                  // 2026-01-05
const fmtDate = (d?: string | null) => (d && /^[0-9]{8}$/.test(d) ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}` : "—");
const fromInput = (s: string) => (s ? Date.parse(`${s}T00:00:00Z`) : null);
const toInput = (s: string) => (s ? Date.parse(`${s}T00:00:00Z`) + DAY - 1 : null);
const num = (v?: number | null) => (v == null ? "—" : v.toLocaleString("en-US"));
const short = (n: number) => (n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${+(n / 1e3).toFixed(1)}K` : String(Math.round(n)));

/** Views / likes over upload date. Drag across the plot (or pick dates) to zoom into an interval; the hover card always shows both metrics. */
export function PerformanceChart({ rows }: { rows: ChartRow[] }) {
  const [metric, setMetric] = useState<Metric>("views");
  const [hover, setHover] = useState<string | null>(null);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [drag, setDrag] = useState<{ a: number; b: number } | null>(null);

  const all = useMemo(() => rows.flatMap((r) => { const x = toMs(r.upload_date); return x === null ? [] : [{ r, x }]; }), [rows]);
  const lo = fromInput(from), hi = toInput(to);
  const inRange = all.filter((p) => (lo === null || p.x >= lo) && (hi === null || p.x <= hi));
  const pts = inRange.flatMap((p) => { const y = metric === "views" ? p.r.view_count : p.r.like_count; return y != null ? [{ ...p, y }] : []; });

  const xs = pts.map((p) => p.x);
  const x0 = lo ?? (xs.length ? Math.min(...xs) : 0);
  const x1 = hi ?? (xs.length ? Math.max(...xs) : 0);
  const ymax = Math.max(1, ...pts.map((p) => p.y));
  const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
  const sx = (x: number) => PAD.l + (x1 === x0 ? iw / 2 : ((x - x0) / (x1 - x0)) * iw);
  const sy = (y: number) => H - PAD.b - (y / ymax) * ih;
  const xAt = (px: number) => x0 + ((px - PAD.l) / iw) * (x1 - x0);
  const plats = ["youtube", "tiktok"].filter((p) => pts.some((q) => q.r.platform === p));
  const hv = all.find((p) => `${p.r.platform}:${p.r.id}` === hover);

  const svgX = (e: { clientX: number; currentTarget: Element }) => {
    const r = e.currentTarget.getBoundingClientRect();
    return ((e.clientX - r.left) / r.width) * W;
  };
  const endDrag = () => {
    if (drag && Math.abs(drag.a - drag.b) > 6) {
      const p = xAt(Math.min(drag.a, drag.b)), q = xAt(Math.max(drag.a, drag.b));
      setFrom(isoOf(p)); setTo(isoOf(q));
    }
    setDrag(null);
  };

  return (
    <div data-testid="perf-chart" dir="ltr" className="space-y-2 rounded-xl bg-ink-950 p-3 shadow-hair">
      <div className="flex flex-wrap items-center gap-3 text-[13px] text-slate-400" dir="rtl">
        <label className="flex items-center gap-2">מדד
          <select aria-label="מדד בגרף" value={metric} onChange={(e) => setMetric(e.target.value as Metric)} className="px-2 py-1 text-[13px]">
            <option value="views">צפיות</option><option value="likes">לייקים</option>
          </select>
        </label>
        <label className="flex items-center gap-2">מתאריך
          <input type="date" aria-label="מתאריך" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} className="px-2 py-1 text-[13px]" />
        </label>
        <label className="flex items-center gap-2">עד תאריך
          <input type="date" aria-label="עד תאריך" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} className="px-2 py-1 text-[13px]" />
        </label>
        <Button variant="ghost" disabled={!from && !to} onClick={() => { setFrom(""); setTo(""); }}>אפס טווח</Button>
        {plats.map((p) => <span key={p} className="inline-flex items-center gap-1"><i className="inline-block size-2.5 rounded-full" style={{ background: COLOR[p] }} />{p === "youtube" ? "YouTube" : "TikTok"}</span>)}
        <span className="text-[12px] text-slate-500">גררו על הגרף כדי לזום לטווח</span>
      </div>
      {pts.length === 0 ? <p className="text-[13px] text-slate-500" dir="rtl">אין נתוני תאריך ומדדים בטווח הנבחר.</p> : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="גרף ביצועים לפי תאריך" className="h-auto w-full cursor-crosshair select-none"
             onMouseDown={(e) => { const x = svgX(e); setDrag({ a: x, b: x }); }}
             onMouseMove={(e) => drag && setDrag({ ...drag, b: svgX(e) })}
             onMouseUp={endDrag} onMouseLeave={() => setDrag(null)}>
          {[0, 0.25, 0.5, 0.75, 1].map((f) => (
            <g key={f}><line x1={PAD.l} x2={W - PAD.r} y1={sy(ymax * f)} y2={sy(ymax * f)} stroke="rgba(255,255,255,0.07)" />
              <text x={PAD.l - 6} y={sy(ymax * f) + 4} textAnchor="end" fontSize="10" fill="#94a3b8">{short(ymax * f)}</text></g>
          ))}
          {[0, 0.5, 1].map((f) => <text key={f} x={sx(x0 + (x1 - x0) * f)} y={H - 8} textAnchor={f === 0 ? "start" : f === 1 ? "end" : "middle"} fontSize="10" fill="#94a3b8">{isoOf(x0 + (x1 - x0) * f)}</text>)}
          {plats.map((p) => {
            const s = pts.filter((q) => q.r.platform === p).sort((a, b) => a.x - b.x);
            return <polyline key={p} fill="none" stroke={COLOR[p]} strokeOpacity="0.45" strokeWidth="1.5" points={s.map((q) => `${sx(q.x)},${sy(q.y)}`).join(" ")} />;
          })}
          {pts.map((p) => {
            const k = `${p.r.platform}:${p.r.id}`;
            return <circle key={k} data-testid="perf-dot" cx={sx(p.x)} cy={sy(p.y)} r={hover === k ? 6 : 4} fill={COLOR[p.r.platform] ?? "#93c5fd"} tabIndex={0}
                           onMouseEnter={() => setHover(k)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(k)} onBlur={() => setHover(null)} />;
          })}
          {drag && <rect x={Math.min(drag.a, drag.b)} y={PAD.t} width={Math.abs(drag.a - drag.b)} height={ih} fill="rgba(91,155,255,0.18)" />}
        </svg>
      )}
      <div data-testid="perf-hover" dir="rtl" className="min-h-[1.5rem] text-[13px] text-slate-200">
        {hv && (
          <span>
            <Bidi>{hv.r.title ?? hv.r.id}</Bidi> · תאריך <Bidi mono>{fmtDate(hv.r.upload_date)}</Bidi> · צפיות <Bidi mono>{num(hv.r.view_count)}</Bidi> · לייקים <Bidi mono>{num(hv.r.like_count)}</Bidi>
          </span>
        )}
      </div>
    </div>
  );
}
