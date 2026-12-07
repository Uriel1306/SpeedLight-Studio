import { useMemo, useState } from "react";

export interface ChartRow { id: string; platform: string; title?: string | null; upload_date?: string | null; view_count?: number | null; like_count?: number | null }
type Metric = "views" | "likes";

const W = 720, H = 240, PAD = { l: 52, r: 14, t: 12, b: 28 };
const COLOR: Record<string, string> = { youtube: "#f87171", tiktok: "#5eead4" };
const day = (d?: string | null) => (d && /^\d{8}$/.test(d) ? Date.UTC(+d.slice(0, 4), +d.slice(4, 6) - 1, +d.slice(6, 8)) : null);
const short = (n: number) => (n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${+(n / 1e3).toFixed(1)}K` : String(Math.round(n)));
const label = (t: number) => new Date(t).toISOString().slice(0, 7);

/** Views / likes over upload date (x = time). `rows` is already filtered by the page's platform filter. */
export function PerformanceChart({ rows }: { rows: ChartRow[] }) {
  const [metric, setMetric] = useState<Metric>("views");
  const [hover, setHover] = useState<string | null>(null);
  const pts = useMemo(() => rows.flatMap((r) => {
    const x = day(r.upload_date), y = metric === "views" ? r.view_count : r.like_count;
    return x !== null && y != null ? [{ r, x, y }] : [];
  }), [rows, metric]);
  const xs = pts.map((p) => p.x), x0 = Math.min(...xs), x1 = Math.max(...xs), ymax = Math.max(1, ...pts.map((p) => p.y));
  const sx = (x: number) => PAD.l + (x1 === x0 ? (W - PAD.l - PAD.r) / 2 : ((x - x0) / (x1 - x0)) * (W - PAD.l - PAD.r));
  const sy = (y: number) => H - PAD.b - (y / ymax) * (H - PAD.t - PAD.b);
  const plats = ["youtube", "tiktok"].filter((p) => pts.some((q) => q.r.platform === p));
  const hv = pts.find((p) => `${p.r.platform}:${p.r.id}` === hover);

  return (
    <div data-testid="perf-chart" dir="ltr" className="space-y-2 rounded-xl bg-ink-950 p-3 shadow-hair">
      <div className="flex flex-wrap items-center gap-3 text-[13px] text-slate-400">
        <label className="flex items-center gap-2">מדד
          <select aria-label="מדד בגרף" value={metric} onChange={(e) => setMetric(e.target.value as Metric)} className="px-2 py-1 text-[13px]">
            <option value="views">צפיות</option><option value="likes">לייקים</option>
          </select>
        </label>
        {plats.map((p) => <span key={p} className="inline-flex items-center gap-1"><i className="inline-block size-2.5 rounded-full" style={{ background: COLOR[p] }} />{p === "youtube" ? "YouTube" : "TikTok"}</span>)}
        <span className="flex-1" />
        <span data-testid="perf-hover" className="text-slate-200">{hv ? `${hv.r.title ?? hv.r.id} · ${hv.y.toLocaleString("en-US")} · ${hv.r.upload_date}` : ""}</span>
      </div>
      {pts.length === 0 ? <p className="text-[13px] text-slate-500">אין נתוני תאריך ומדדים להצגה בגרף.</p> : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="גרף ביצועים לפי תאריך" className="h-auto w-full">
          {[0, 0.25, 0.5, 0.75, 1].map((f) => (
            <g key={f}><line x1={PAD.l} x2={W - PAD.r} y1={sy(ymax * f)} y2={sy(ymax * f)} stroke="rgba(255,255,255,0.07)" />
              <text x={PAD.l - 6} y={sy(ymax * f) + 4} textAnchor="end" fontSize="10" fill="#94a3b8">{short(ymax * f)}</text></g>
          ))}
          {[0, 0.5, 1].map((f) => <text key={f} x={sx(x0 + (x1 - x0) * f)} y={H - 8} textAnchor={f === 0 ? "start" : f === 1 ? "end" : "middle"} fontSize="10" fill="#94a3b8">{label(x0 + (x1 - x0) * f)}</text>)}
          {plats.map((p) => {
            const s = pts.filter((q) => q.r.platform === p).sort((a, b) => a.x - b.x);
            return <polyline key={p} fill="none" stroke={COLOR[p]} strokeOpacity="0.45" strokeWidth="1.5" points={s.map((q) => `${sx(q.x)},${sy(q.y)}`).join(" ")} />;
          })}
          {pts.map((p) => {
            const k = `${p.r.platform}:${p.r.id}`;
            return <circle key={k} data-testid="perf-dot" cx={sx(p.x)} cy={sy(p.y)} r={hover === k ? 6 : 4} fill={COLOR[p.r.platform] ?? "#93c5fd"} tabIndex={0}
                           onMouseEnter={() => setHover(k)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(k)} onBlur={() => setHover(null)}><title>{p.r.title ?? p.r.id}</title></circle>;
          })}
        </svg>
      )}
    </div>
  );
}
