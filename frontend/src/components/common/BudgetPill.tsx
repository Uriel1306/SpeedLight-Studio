import { useState } from "react";

import { useApp } from "../../stores/app";
import { effectiveCap, keyCapLines, keySpendLine, keyTierSuffix, summarizePaidCaps } from "../../stores/geminiKeys";
import { Bidi } from "./ui";

const GLOW = "bg-brand-500/12 text-sky-200 ring-brand-400/30 shadow-[0_0_12px_rgba(91,155,255,0.22)]";
const AMBER = "bg-amber-500/10 text-amber-300 ring-amber-400/30 shadow-[0_0_12px_rgba(245,158,11,0.2)]";
const RED = "bg-red-500/10 text-red-300 ring-red-400/30 shadow-[0_0_12px_rgba(239,68,68,0.22)]";

/** Top-bar AI spend pill: `💸 AI: ₪0.09` (cap ₪0) or `💸 AI: ₪0.09 / ₪24` (sum of the active paid keys' caps; `ללא הגבלה` when one is unlimited). Amber from 80 %, red at the cap. Hover/focus opens an RTL popover with one line per key and the live model. */
export function BudgetPill() {
  const { budget: b, keys } = useApp();
  const [open, setOpen] = useState(false);
  const spent = b?.spent_ils ?? 0;
  const { unlimited, totalCap } = effectiveCap(keys.gemini_keys, b ? b.cap_ils : undefined);
  const pct = !unlimited && totalCap > 0 ? (spent / totalCap) * 100 : 0;
  const tone = pct >= 100 ? RED : pct >= 80 ? AMBER : GLOW;
  const model = b?.active_model ? ` · ${b.active_model}${keyTierSuffix(b.active_key_tier, b.active_key_label)}` : "";
  const lines = keyCapLines(keys.gemini_keys, b ? b.cap_ils : undefined);
  const paidLines = summarizePaidCaps(keys.gemini_keys, b ? b.cap_ils : undefined).active.map((c) => ({ id: c.id, text: `${c.label || `••••${c.last4}`}: ${keySpendLine(b?.key_spend?.[c.id], c.cap)}` }));
  const total = unlimited ? "ללא הגבלה" : `₪${totalCap.toFixed(2)}`;
  return (
    <span className="relative inline-flex" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)}>
      <span data-testid="budget-pill" tabIndex={0} aria-describedby="budget-popover"
            className={`inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[12px] font-medium ring-1 ring-inset ${tone}`}>
        <span aria-hidden="true">💸</span> AI: <Bidi mono>₪{spent.toFixed(2)}</Bidi>{unlimited ? <> / ללא הגבלה</> : totalCap > 0 && <> / <Bidi mono>₪{totalCap.toFixed(0)}</Bidi></>}
      </span>
      {open && (
        <div id="budget-popover" role="tooltip" data-testid="budget-popover" dir="rtl"
             className="absolute end-0 top-full z-50 mt-1.5 min-w-[240px] space-y-1 rounded-lg bg-ink-900 p-3 text-start text-[12px] text-slate-100 shadow-xl ring-1 ring-slate-600">
          {lines.map((l, i) => <p key={i} data-testid="budget-popover-key">{l}</p>)}
          {paidLines.map((l) => <p key={l.id} data-testid="budget-popover-spend">{l.text}</p>)}
          <p data-testid="budget-popover-total" className="border-t border-slate-600 pt-1 font-medium">סה״כ: ₪{spent.toFixed(2)} / {total}{model}</p>
        </div>
      )}
    </span>
  );
}
