import { useEffect, useRef, useState, type ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";

/** Isolates LTR runs (file names, timecodes, numbers) inside RTL text so they never mirror. */
export function Bidi({ children, mono = false }: { children: ReactNode; mono?: boolean }) {
  return <bdi className={mono ? "mono" : undefined}>{children}</bdi>;
}

type Tone = "neutral" | "ok" | "warn" | "bad" | "info";
const TONES: Record<Tone, string> = {
  neutral: "bg-ink-750 text-slate-300 border-ink-700", ok: "bg-green-950 text-green-300 border-green-900", warn: "bg-yellow-950 text-yellow-300 border-yellow-900",
  bad: "bg-red-950 text-red-300 border-red-900", info: "bg-blue-950 text-blue-300 border-blue-900",
};

export function Badge({ tone = "neutral", children, title, testId }: { tone?: Tone; children: ReactNode; title?: string; testId?: string }) {
  return (
    <span data-testid={testId} title={title} className={`inline-flex items-center gap-1 rounded-[3px] border px-2 py-px text-[11px] font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function Button({ variant = "primary", className = "", ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" }) {
  const v = {
    primary: "border border-brand-500 bg-brand-600 hover:bg-brand-500 text-white",
    ghost: "border border-ink-700 bg-ink-800 hover:bg-ink-750 text-slate-200",
    danger: "border border-red-700 bg-red-800 hover:bg-red-700 text-white",
  }[variant];
  return <button {...p} className={`rounded-[4px] px-3 py-1 text-[13px] font-medium disabled:cursor-not-allowed disabled:opacity-40 ${v} ${className}`} />;
}

export function Card({ children, className = "", ...rest }: { children: ReactNode; className?: string } & HTMLAttributes<HTMLElement>) {
  return <section {...rest} className={`rounded-[4px] border border-ink-700 bg-ink-900 p-3 ${className}`}>{children}</section>;
}

/** Panel with a compact header bar: the building block of the settings screens. */
export function Panel({ title, aside, children, className = "", ...rest }: { title: ReactNode; aside?: ReactNode; children: ReactNode; className?: string } & Omit<HTMLAttributes<HTMLElement>, "title">) {
  return (
    <section {...rest} className={`rounded-[4px] border border-ink-700 bg-ink-900 ${className}`}>
      <header className="flex items-center justify-between border-b border-ink-700 px-3 py-1.5">
        <h2 className="text-[12px] font-semibold text-slate-300">{title}</h2>
        {aside}
      </header>
      <div className="space-y-3 p-3">{children}</div>
    </section>
  );
}

export function Progress({ percent, tone = "info" }: { percent: number; tone?: Tone }) {
  const p = Math.max(0, Math.min(100, percent));
  const bar = tone === "ok" ? "bg-ok" : tone === "bad" ? "bg-bad" : "bg-brand-500";
  return (
    <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p)} className="h-1.5 w-full overflow-hidden rounded-[2px] bg-ink-700">
      <div className={`h-full ${bar} transition-all`} style={{ width: `${p}%` }} />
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
           className="w-20 rounded-[3px] border border-ink-700 bg-ink-950 px-2 py-1 text-center tabular-nums text-slate-100 aria-[invalid=true]:border-red-500" />
  );
}

/** A min/max pair as two numeric steppers (replaces the old dual slider). `onChange` may refuse a pair (the caller keeps its own value then). */
export function NumberRange({ min, max, step = 1, low, high, onChange, label, unit = "" }: {
  min: number; max: number; step?: number; low: number; high: number; unit?: string; label: string;
  onChange: (low: number, high: number) => void;
}) {
  return (
    <div className="space-y-1" role="group" aria-label={label}>
      <div className="text-[12px] text-slate-300">{label}{unit && <span className="text-slate-500"> ({unit.trim()})</span>}</div>
      <div className="flex items-center gap-2 text-[12px] text-slate-400">
        <span>מ־</span>
        <NumberBox label={`${label}: מינימום`} value={low} min={min} max={max} step={step} onCommit={(v) => v <= high && onChange(v, high)} />
        <span>עד</span>
        <NumberBox label={`${label}: מקסימום`} value={high} min={min} max={max} step={step} onCommit={(v) => v >= low && onChange(low, v)} />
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

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); prev?.focus?.(); };
  }, [onClose]);
  return (
    <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-6">
      <div className="flex max-h-full w-full max-w-4xl flex-col rounded-[4px] border border-ink-700 bg-ink-900">
        <header className="flex items-center justify-between border-b border-ink-700 px-3 py-1.5">
          <h2 className="text-[13px] font-semibold">{title}</h2>
          <Button variant="ghost" onClick={onClose} aria-label="סגירה">✕</Button>
        </header>
        <div className="overflow-auto p-3">{children}</div>
      </div>
    </div>
  );
}
