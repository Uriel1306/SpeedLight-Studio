import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { formatClock } from "../../i18n/he";
import { Bidi, Button } from "../common/ui";

export interface TlKeep { id: string; start: number; end: number; dropped: boolean; reason: string }
export interface TlSpan { start: number; end: number; id?: string }

export interface NleTimelineProps {
  duration: number;
  keeps: TlKeep[];
  sponsors: TlSpan[];
  shorts: TlSpan[];
  playhead: number | null;            // SOURCE seconds, null when the player is not showing the source
  selectedId: string | null;
  onSeek: (t: number) => void;
  onSelect: (id: string) => void;
  onToggle: (id: string) => void;
  onPreview: (id: string) => void;
}

const STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];
const MAX_ZOOM = 80;                                  // x the fit-to-screen scale
const HATCH = "repeating-linear-gradient(135deg, rgba(239,68,68,.45) 0 4px, rgba(239,68,68,.12) 4px 8px)";

/** Zoom factor after a wheel tick; pure so it is unit-testable. */
export const zoomBy = (z: number, deltaY: number): number => Math.min(MAX_ZOOM, Math.max(1, z * (deltaY < 0 ? 1.25 : 0.8)));
export const rulerStep = (pxPerSec: number): number => STEPS.find((s) => s * pxPerSec >= 80) ?? STEPS[STEPS.length - 1]!;

/**
 * Pro-NLE style episode timeline: wheel = zoom around the cursor, drag = pan, click the ruler = seek, click a block = select + seek.
 * Time runs left to right (like the media), so the track is `dir=ltr` and positioned with inline styles.
 */
export function NleTimeline({ duration, keeps, sponsors, shorts, playhead, selectedId, onSeek, onSelect, onToggle, onPreview }: NleTimelineProps) {
  const box = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState(1);                // 1 = the whole episode fits the box
  const [width, setWidth] = useState(0);
  const anchor = useRef<{ t: number; x: number } | null>(null);
  const drag = useRef<{ x: number; left: number; moved: boolean } | null>(null);
  const total = Math.max(1, duration);
  const base = width || 800;
  const pps = (base / total) * zoom;                  // pixels per second
  const trackW = total * pps;

  useLayoutEffect(() => { setWidth(box.current?.clientWidth ?? 0); }, []);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {                // non-passive: the page must not scroll while zooming
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const x = e.clientX - r.left;
      anchor.current = { t: (el.scrollLeft + x) / pps, x };
      setZoom((z) => zoomBy(z, e.deltaY));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [pps]);
  useLayoutEffect(() => {                             // keep the time under the cursor / the playhead where it was
    const el = box.current;
    if (el && anchor.current) { el.scrollLeft = anchor.current.t * pps - anchor.current.x; anchor.current = null; }
  }, [zoom, pps]);

  const zoomButton = (f: number) => {
    const el = box.current;
    anchor.current = { t: ((el?.scrollLeft ?? 0) + (el?.clientWidth ?? base) / 2) / pps, x: (el?.clientWidth ?? base) / 2 };
    setZoom((z) => Math.min(MAX_ZOOM, Math.max(1, z * f)));
  };

  const ticks = useMemo(() => {
    const step = rulerStep(pps);
    return Array.from({ length: Math.floor(total / step) + 1 }, (_, i) => i * step);
  }, [pps, total]);
  const gaps = useMemo(() => {
    const live = [...keeps].sort((a, b) => a.start - b.start);
    const out: TlSpan[] = [];
    let at = 0;
    for (const k of live) { if (k.start > at + 0.05) out.push({ start: at, end: k.start }); at = Math.max(at, k.end); }
    if (total > at + 0.05) out.push({ start: at, end: total });
    return out;
  }, [keeps, total]);

  const timeAt = (clientX: number) => {
    const el = box.current!;
    return Math.min(total, Math.max(0, (el.scrollLeft + clientX - el.getBoundingClientRect().left) / pps));
  };
  const onDown = (e: React.PointerEvent) => { drag.current = { x: e.clientX, left: box.current!.scrollLeft, moved: false }; };
  const onMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    if (Math.abs(e.clientX - d.x) > 4) d.moved = true;
    if (d.moved) box.current!.scrollLeft = d.left - (e.clientX - d.x);
  };
  const onUp = () => { setTimeout(() => { drag.current = null; }, 0); };
  const clicked = () => !drag.current?.moved;         // a drag that panned is not a click

  const sel = keeps.find((k) => k.id === selectedId) ?? null;
  const pos = (a: number, b: number): React.CSSProperties => ({ left: a * pps, width: Math.max(2, (b - a) * pps) });
  const lane = "relative h-7 border-b border-white/[0.04]";
  const label = "px-1 text-[10px] text-slate-500";

  return (
    <div data-testid="nle-timeline" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[15px] font-semibold">ציר זמן של הפרק</h2>
        <div className="flex items-center gap-1.5 text-[12px] text-slate-400">
          <span data-testid="tl-zoom" className="font-mono tabular-nums"><Bidi mono>{zoom.toFixed(1)}×</Bidi></span>
          <Button variant="ghost" aria-label="הקטנה" disabled={zoom <= 1} onClick={() => zoomButton(0.8)}><Bidi mono>−</Bidi></Button>
          <Button variant="ghost" aria-label="הגדלה" disabled={zoom >= MAX_ZOOM} onClick={() => zoomButton(1.25)}><Bidi mono>+</Bidi></Button>
          <Button variant="ghost" onClick={() => { anchor.current = { t: 0, x: 0 }; setZoom(1); }}>התאם למסך</Button>
        </div>
      </div>

      <div ref={box} dir="ltr" data-testid="tl-scroll" className="relative overflow-x-auto overflow-y-hidden rounded-lg bg-ink-950 shadow-hair"
           onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerLeave={onUp}>
        <div className="relative select-none" style={{ width: trackW }}>
          <div data-testid="tl-ruler" className="relative h-6 cursor-pointer border-b border-white/[0.08] bg-ink-900"
               onClick={(e) => { if (clicked()) onSeek(timeAt(e.clientX)); }}>
            {ticks.map((t) => (
              <span key={t} className="absolute top-0 h-full border-s border-white/[0.12] ps-1 font-mono text-[10px] tabular-nums leading-6 text-slate-400" style={{ left: t * pps }}>{formatClock(t)}</span>
            ))}
          </div>

          <div className={lane} data-testid="tl-lane-keeps">
            {gaps.map((g, i) => (
              <div key={`g${i}`} data-testid="tl-cut" title="נחתך אוטומטית" className="absolute top-1 h-5 cursor-pointer rounded-sm"
                   style={{ ...pos(g.start, g.end), background: HATCH }} onClick={(e) => { if (clicked()) onSeek(timeAt(e.clientX)); }} />
            ))}
            {keeps.map((k) => (
              <button key={k.id} type="button" data-testid={`tl-keep-${k.id}`} aria-label={`${k.dropped ? "חתוך" : "קטע"} ${k.id}`} aria-pressed={selectedId === k.id}
                      title={`${k.id} · ${formatClock(k.start)} – ${formatClock(k.end)}`}
                      className={`absolute top-0.5 h-6 overflow-hidden rounded-sm text-[10px] ${k.dropped ? "text-red-200 ring-1 ring-inset ring-red-400/50" : "bg-ok/30 text-emerald-100 ring-1 ring-inset ring-ok/40"} ${selectedId === k.id ? "outline outline-2 outline-brand-400" : ""}`}
                      style={{ ...pos(k.start, k.end), ...(k.dropped ? { background: HATCH } : {}) }}
                      onClick={() => { if (clicked()) onSelect(k.id); }}>
                <span className="px-1 font-mono tabular-nums">{k.id}</span>
              </button>
            ))}
          </div>
          <div className={lane} data-testid="tl-lane-sponsors">
            {sponsors.map((s, i) => <div key={i} data-testid="tl-sponsor" title="ספונסר" className="absolute top-1.5 h-4 rounded-sm bg-warn/60" style={pos(s.start, s.end)} />)}
          </div>
          <div className={lane} data-testid="tl-lane-shorts">
            {shorts.map((s) => <div key={s.id} data-testid="tl-short" title={s.id} className="absolute top-1.5 h-4 rounded-sm bg-brand-400/70" style={pos(s.start, s.end)} />)}
          </div>

          {playhead !== null && <div data-testid="tl-playhead" className="pointer-events-none absolute inset-y-0 w-px bg-white shadow-glow" style={{ left: playhead * pps }} />}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-[11px]">
        <span className={label}><span className="me-1 inline-block h-2 w-3 rounded-sm bg-ok/50" />נשאר</span>
        <span className={label}><span className="me-1 inline-block h-2 w-3 rounded-sm" style={{ background: HATCH }} />נחתך</span>
        <span className={label}><span className="me-1 inline-block h-2 w-3 rounded-sm bg-warn/60" />ספונסר</span>
        <span className={label}><span className="me-1 inline-block h-2 w-3 rounded-sm bg-brand-400/70" />שורט</span>
        <span className="text-slate-500">גלגל העכבר: זום · גרירה: הזזה · לחיצה על הסרגל: קפיצה בנגן</span>
      </div>

      {sel && (
        <div data-testid="tl-selected" role="group" aria-label={`הקטע שנבחר ${sel.id}`} className="flex flex-wrap items-center gap-3 rounded-lg bg-ink-800 px-3 py-2 text-[13px] shadow-hair">
          <Bidi mono>{sel.id}</Bidi>
          <Bidi mono>{formatClock(sel.start)} – {formatClock(sel.end)}</Bidi>
          <span className="min-w-0 flex-1 truncate text-slate-400">{sel.reason}</span>
          <label className="flex cursor-pointer items-center gap-2">
            <input type="checkbox" role="switch" aria-label={`השאר בפרק ${sel.id}`} checked={!sel.dropped} onChange={() => onToggle(sel.id)} />
            <span data-testid="tl-switch-label" className={sel.dropped ? "text-red-300" : "text-emerald-300"}>{sel.dropped ? "חתוך מהפרק" : "השאר בפרק"}</span>
          </label>
          <Button variant="ghost" aria-label={`תצוגה מקדימה ${sel.id}`} onClick={() => onPreview(sel.id)}>תצוגה מקדימה</Button>
        </div>
      )}
    </div>
  );
}
