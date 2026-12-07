import { useEffect, useRef, type ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";

/** Isolates LTR runs (file names, timecodes, numbers) inside RTL text so they never mirror. */
export function Bidi({ children, mono = false }: { children: ReactNode; mono?: boolean }) {
  return <bdi className={mono ? "mono" : undefined}>{children}</bdi>;
}

type Tone = "neutral" | "ok" | "warn" | "bad" | "info";
const TONES: Record<Tone, string> = {
  neutral: "bg-ink-700 text-slate-200", ok: "bg-green-900/60 text-green-200", warn: "bg-yellow-900/60 text-yellow-200",
  bad: "bg-red-900/60 text-red-200", info: "bg-blue-900/60 text-blue-200",
};

export function Badge({ tone = "neutral", children, title, testId }: { tone?: Tone; children: ReactNode; title?: string; testId?: string }) {
  return (
    <span data-testid={testId} title={title} className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function Button({ variant = "primary", className = "", ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" }) {
  const v = { primary: "bg-brand-600 hover:bg-brand-500 text-white", ghost: "border border-ink-700 bg-ink-800 hover:bg-ink-700 text-slate-200", danger: "bg-red-700 hover:bg-red-600 text-white" }[variant];
  return <button {...p} className={`rounded-md px-3.5 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-40 ${v} ${className}`} />;
}

export function Card({ children, className = "", ...rest }: { children: ReactNode; className?: string } & HTMLAttributes<HTMLElement>) {
  return <section {...rest} className={`rounded-lg border border-ink-700 bg-ink-900 p-4 ${className}`}>{children}</section>;
}

export function Progress({ percent, tone = "info" }: { percent: number; tone?: Tone }) {
  const p = Math.max(0, Math.min(100, percent));
  const bar = tone === "ok" ? "bg-ok" : tone === "bad" ? "bg-bad" : "bg-brand-500";
  return (
    <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p)} className="h-2 w-full overflow-hidden rounded bg-ink-700">
      <div className={`h-full ${bar} transition-all`} style={{ width: `${p}%` }} />
    </div>
  );
}

/** Dual-thumb range for RTL: low/high are numbers; the track is laid out right-to-left like the rest of the UI. */
export function RangeSlider({ min, max, step = 1, low, high, onChange, label, unit = "" }: {
  min: number; max: number; step?: number; low: number; high: number; unit?: string; label: string;
  onChange: (low: number, high: number) => void;
}) {
  return (
    <div className="space-y-1" role="group" aria-label={label}>
      <div className="flex justify-between text-sm text-slate-300">
        <span>{label}</span>
        <Bidi>{low}{unit} – {high}{unit}</Bidi>
      </div>
      <div className="flex items-center gap-3">
        <input aria-label={`${label}: מינימום`} type="range" min={min} max={max} step={step} value={low} className="w-full accent-brand-500"
               onChange={(e) => onChange(Math.min(Number(e.target.value), high), high)} />
        <input aria-label={`${label}: מקסימום`} type="range" min={min} max={max} step={step} value={high} className="w-full accent-brand-500"
               onChange={(e) => onChange(low, Math.max(Number(e.target.value), low))} />
      </div>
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
    <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-6">
      <div className="flex max-h-full w-full max-w-4xl flex-col rounded-xl border border-ink-700 bg-ink-900 shadow-2xl">
        <header className="flex items-center justify-between border-b border-ink-700 px-4 py-3">
          <h2 className="text-lg font-semibold">{title}</h2>
          <Button variant="ghost" onClick={onClose} aria-label="סגירה">✕</Button>
        </header>
        <div className="overflow-auto p-4">{children}</div>
      </div>
    </div>
  );
}
