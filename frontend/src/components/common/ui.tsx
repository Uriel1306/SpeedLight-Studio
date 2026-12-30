import { useEffect, useRef, useState, type ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";

/** Isolates LTR runs (file names, timecodes, numbers) inside RTL text so they never mirror. */
export function Bidi({ children, mono = false }: { children: ReactNode; mono?: boolean }) {
  return <bdi className={mono ? "mono" : undefined}>{children}</bdi>;
}

type Tone = "neutral" | "ok" | "warn" | "bad" | "info";
const TONES: Record<Tone, string> = {
  neutral: "bg-white/[0.06] text-slate-300 ring-white/[0.08]", ok: "bg-green-500/10 text-green-300 ring-green-400/20", warn: "bg-yellow-500/10 text-yellow-300 ring-yellow-400/20",
  bad: "bg-red-500/10 text-red-300 ring-red-400/25", info: "bg-brand-500/12 text-blue-200 ring-brand-400/25",
};

export function Badge({ tone = "neutral", children, title, testId }: { tone?: Tone; children: ReactNode; title?: string; testId?: string }) {
  return (
    <span data-testid={testId} title={title} className={`inline-flex items-center gap-1 rounded-full px-2 py-px text-[11px] font-medium ring-1 ring-inset ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export type Platform = "youtube" | "tiktok" | "instagram";
const PLATFORMS: Record<Platform, [string, Tone]> = { youtube: ["YouTube", "info"], tiktok: ["TikTok", "warn"], instagram: ["Instagram", "neutral"] };

export function PlatformBadge({ platform }: { platform: Platform }) {
  const [name, tone] = PLATFORMS[platform];
  return <Badge tone={tone}><Bidi>{name}</Bidi></Badge>;
}

const ISSUES_SHOWN = 5;

/** The videos a sync could not read in full, by reason: what happened, then which videos. */
export function ItemIssues({ issues }: { issues: { video_id: string; title: string; platform: Platform; reason_code: string; user_message: string }[] }) {
  const [all, setAll] = useState(false);
  const groups = new Map<string, typeof issues>();
  for (const i of issues) groups.set(i.user_message, [...(groups.get(i.user_message) ?? []), i]);
  return (
    <div data-testid="item-issues" className="max-h-60 space-y-2 overflow-auto">
      {[...groups].map(([message, rows]) => (
        <div key={message}>
          <p>{message}{rows.length > 1 && <> (<Bidi mono>{rows.length}</Bidi> סרטונים)</>}</p>
          <ul className="mt-1 space-y-0.5 ps-3 text-yellow-100/90">
            {(all ? rows : rows.slice(0, ISSUES_SHOWN)).map((r) => <li key={`${r.platform}:${r.video_id}`} className="flex items-center gap-1.5"><PlatformBadge platform={r.platform} /><span className="min-w-0 truncate" title={r.title}>{r.title}</span></li>)}
          </ul>
        </div>
      ))}
      {!all && [...groups.values()].some((r) => r.length > ISSUES_SHOWN) && <button type="button" onClick={() => setAll(true)} className="underline">הצג את כולם</button>}
    </div>
  );
}

/** `glow` = the screen's ONE primary action (docs/DESIGN_SYSTEM.md: glow is never decoration). */
export function Button({ variant = "primary", glow = false, className = "", ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" | "quiet"; glow?: boolean }) {
  const v = {
    primary: `bg-brand-600 text-white hover:bg-brand-500 ${glow ? "shadow-glow" : "shadow-hair"}`,
    ghost: "bg-ink-800 text-slate-200 shadow-hair ring-1 ring-inset ring-white/[0.06] hover:bg-ink-750",
    quiet: "bg-transparent text-slate-300 hover:bg-white/[0.05] hover:text-slate-100",
    danger: "bg-red-600/90 text-white shadow-hair hover:bg-red-600",
  }[variant];
  return <button {...p} className={`inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium disabled:pointer-events-none disabled:opacity-40 ${v} ${className}`} />;
}

export function Card({ children, className = "", ...rest }: { children: ReactNode; className?: string } & HTMLAttributes<HTMLElement>) {
  return <section {...rest} className={`surface p-4 ${className}`}>{children}</section>;
}

/** Panel with a compact header bar: the building block of the settings screens. */
export function Panel({ title, aside, children, className = "", ...rest }: { title: ReactNode; aside?: ReactNode; children: ReactNode; className?: string } & Omit<HTMLAttributes<HTMLElement>, "title">) {
  return (
    <section {...rest} className={`surface ${className}`}>
      <header className="flex items-center justify-between border-b border-white/[0.05] px-4 py-2.5">
        <h2 className="text-[13px] font-semibold text-slate-100">{title}</h2>
        {aside}
      </header>
      <div className="space-y-3 p-4">{children}</div>
    </section>
  );
}

export function Progress({ percent, tone = "info" }: { percent: number; tone?: Tone }) {
  const p = Math.max(0, Math.min(100, percent));
  const bar = tone === "ok" ? "bg-ok" : tone === "bad" ? "bg-bad" : "bg-brand-500";
  return (
    <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p)} className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
      <div className={`h-full rounded-full ${bar} transition-[width] duration-300 ease-studio`} style={{ width: `${p}%` }} />
    </div>
  );
}

/** One numeric box with the browser's up/down stepper arrows. Typing is free (a draft is kept while it is out of range); a valid number commits at once, blur restores the saved value. */
export function NumberBox({ label, value, min, max, step = 1, onCommit }: { label: string; value: number; min: number; max: number; step?: number; onCommit: (v: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = (raw: string) => {
    setDraft(raw);
    const n = Number(raw);
    if (raw.trim() !== "" && Number.isFinite(n) && Number.isInteger(n) && n >= min && n <= max) onCommit(n);
  };
  return (
    <input aria-label={label} type="number" inputMode="numeric" dir="ltr" min={min} max={max} step={step}
           value={draft ?? String(value)} onChange={(e) => commit(e.target.value)} onBlur={() => setDraft(null)} aria-invalid={draft !== null && draft !== String(value)}
           className="w-20 px-2 py-1 text-center tabular-nums text-slate-100 aria-[invalid=true]:border-red-500" />
  );
}

/** One labelled numeric stepper (e.g. the title-ideas counts). */
export function NumberField({ label, value, min, max, onChange }: { label: string; value: number; min: number; max: number; onChange: (v: number) => void }) {
  return (
    <div className="space-y-1">
      <div className="text-[12px] text-slate-300">{label}</div>
      <NumberBox label={label} value={value} min={min} max={max} onCommit={onChange} />
    </div>
  );
}

/** A min/max pair as two numeric steppers (replaces the old dual slider). `onChange` may refuse a pair (the caller keeps its own value then). */
export function NumberRange({ min, max, step = 1, low, high, onChange, label, unit = "", clamp = false }: {
  min: number; max: number; step?: number; low: number; high: number; unit?: string; label: string;
  /** Live clamp instead of refusing: a minimum above the maximum pulls the maximum up, a maximum below the minimum pulls the minimum down. */
  clamp?: boolean;
  onChange: (low: number, high: number) => void;
}) {
  // Typing "90" passes through "9": the other bound is clamped against what it was when typing began, so a half-typed number never destroys it.
  const held = useRef<{ low: number; high: number } | null>(null);
  const otherHigh = () => (clamp && held.current ? held.current.high : high);
  const otherLow = () => (clamp && held.current ? held.current.low : low);
  return (
    <div className="space-y-1" role="group" aria-label={label} onFocus={() => { held.current = { low, high }; }} onBlur={() => { held.current = null; }}>
      <div className="text-[12px] text-slate-300">{label}{unit && <span className="text-slate-500"> ({unit.trim()})</span>}</div>
      <div className="flex items-center gap-2 text-[12px] text-slate-400">
        <span>מ־</span>
        <NumberBox label={`${label}: מינימום`} value={low} min={min} max={max} step={step} onCommit={(v) => (v <= otherHigh() ? onChange(v, otherHigh()) : clamp && onChange(v, v))} />
        <span>עד</span>
        <NumberBox label={`${label}: מקסימום`} value={high} min={min} max={max} step={step} onCommit={(v) => (v >= otherLow() ? onChange(otherLow(), v) : clamp && onChange(v, v))} />
      </div>
    </div>
  );
}

/** 1-5 stars as a radio group (one accessible name per star: "N כוכבים, <label>"). */
export function StarRating({ value, onChange, label, disabled = false }: { value: number; onChange: (n: number) => void; label: string; disabled?: boolean }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex gap-px" dir="ltr">
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" role="radio" aria-checked={value === n} aria-label={`${n} כוכבים, ${label}`} disabled={disabled}
                onClick={() => onChange(n)} className={`px-px text-[15px] leading-none ${n <= value ? "text-yellow-300" : "text-ink-700 hover:text-slate-500"}`}>
          {n <= value ? "★" : "☆"}
        </button>
      ))}
    </div>
  );
}

/** `onClose` must be a stable function: a new one on every render would pull the focus out of the field being typed in. `footer` stays visible while the body scrolls. */
export function Modal({ title, onClose, children, footer }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); prev?.focus?.(); };
  }, [onClose]);
  return (
    <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-6 backdrop-blur-[2px]">
      <div className="anim-in flex max-h-full w-full max-w-4xl flex-col rounded-lg bg-ink-900 shadow-elev-3">
        <header className="flex items-center justify-between border-b border-white/[0.05] px-4 py-2.5">
          <h2 className="text-[14px] font-semibold">{title}</h2>
          <Button variant="quiet" onClick={onClose} aria-label="סגירה">✕</Button>
        </header>
        <div className="overflow-auto p-4">{children}</div>
        {footer && <footer className="flex shrink-0 items-center gap-2 border-t border-white/[0.05] px-4 py-2.5">{footer}</footer>}
      </div>
    </div>
  );
}

/** In-app destructive-action confirmation (never window.confirm): states exactly what is erased and what stays; focus starts on the safe "ביטול";
 *  Escape, a backdrop click and "ביטול" close it without running anything. */
export function ConfirmDialog({ title, erase, keep, confirmLabel = "אישור איפוס", busy = false, testId, children, onConfirm, onCancel }: {
  title: string; erase: ReactNode; keep: ReactNode; confirmLabel?: string; busy?: boolean; testId?: string; children?: ReactNode; onConfirm: () => void; onCancel: () => void;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    cancelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onCancel(); };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); prev?.focus?.(); };
  }, [onCancel]);
  return (
    <div role="dialog" aria-modal="true" aria-label={title} dir="rtl" data-testid={testId} onClick={(e) => { if (e.target === e.currentTarget) onCancel(); }}
         className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-6 backdrop-blur-[2px]">
      <div className="anim-in w-full max-w-lg space-y-3 rounded-lg bg-ink-900 p-4 text-[13px] shadow-elev-3">
        <h2 className="text-[14px] font-semibold">{title}</h2>
        <div data-testid={testId ? `${testId}-erase` : undefined} className="rounded-md bg-red-500/10 p-2.5 text-red-100"><p className="mb-1 font-semibold">מה יימחק</p>{erase}</div>
        <div data-testid={testId ? `${testId}-keep` : undefined} className="rounded-md bg-emerald-500/10 p-2.5 text-emerald-100"><p className="mb-1 font-semibold">מה יישמר</p>{keep}</div>
        {children}
        <div className="flex gap-2">
          <Button variant="danger" disabled={busy} onClick={onConfirm}>{confirmLabel}</Button>
          <button ref={cancelRef} type="button" disabled={busy} onClick={onCancel} className="inline-flex h-8 items-center rounded-md px-3 text-slate-200 hover:bg-white/5">ביטול</button>
        </div>
      </div>
    </div>
  );
}

/** Shimmer placeholder shaped like the content that will replace it (same box = no layout shift). Hidden from screen readers. */
export function Skeleton({ className = "", lines = 0, testId }: { className?: string; lines?: number; testId?: string }) {
  if (lines > 0) {
    return (
      <div aria-hidden="true" data-testid={testId} className="space-y-2">
        {Array.from({ length: lines }, (_, i) => <div key={i} className={`skeleton h-3 rounded-sm ${i === lines - 1 ? "w-2/3" : "w-full"}`} />)}
      </div>
    );
  }
  return <div aria-hidden="true" data-testid={testId} className={`skeleton rounded-md ${className}`} />;
}

/** Live playlist-sync status: one pulsing line — counter, current video title, live sub-stage + its 0-100 %, and the exact active model id. */
export function SyncLive({ current, total, title, stage, percent, model, testId = "sync-live" }: { current: number; total: number; title: string; stage?: string | null; percent?: number | null; model?: string | null; testId?: string }) {
  const live = stage ? ` — ${stage}${percent != null ? ` (${percent}%)` : ""}` : "";
  const text = `מסנכרן (${current}/${total}): "${title}"${live}${model ? ` · ${model}` : ""}`;
  return (
    <div data-testid={testId}>
      <p data-testid={`${testId}-title`} className="animate-pulse truncate text-[12px] text-slate-300" title={text}>{text}</p>
    </div>
  );
}

/** A region that is still loading: skeleton blocks for the eye, one polite status for screen readers. */
export function Loading({ label, children }: { label: string; children: ReactNode }) {
  return <div role="status" aria-busy="true" aria-label={label}>{children}</div>;
}
