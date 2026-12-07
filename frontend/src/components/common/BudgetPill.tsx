import { useApp } from "../../stores/app";
import { Bidi } from "./ui";

const GLOW = "bg-brand-500/12 text-sky-200 ring-brand-400/30 shadow-[0_0_12px_rgba(91,155,255,0.22)]";
const AMBER = "bg-amber-500/10 text-amber-300 ring-amber-400/30 shadow-[0_0_12px_rgba(245,158,11,0.2)]";
const RED = "bg-red-500/10 text-red-300 ring-red-400/30 shadow-[0_0_12px_rgba(239,68,68,0.22)]";

/** Top-bar AI spend pill, always visible next to the GPU pill: `💸 AI: ₪0.09` (cap ₪0 / unset) or `💸 AI: ₪0.09 / ₪35`. Amber from 80 % of a positive cap, red when reached; the tooltip names the live model. */
export function BudgetPill() {
  const b = useApp().budget;
  const spent = b?.spent_ils ?? 0;
  const cap = b?.cap_ils ?? 0;
  const pct = cap > 0 ? (spent / cap) * 100 : 0;
  const tone = pct >= 100 ? RED : pct >= 80 ? AMBER : GLOW;
  const model = b?.active_model ? ` · ${b.active_model}` : "";
  const title = cap === 0 ? `תקרת ₪0: רק מודלים חינמיים${model}` : pct >= 100 ? `תקרת התקציב הושגה — קריאות AI נחסמות${model}` : `הוצאות AI מול התקרה${model}`;
  return (
    <span data-testid="budget-pill" title={title}
          className={`inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[12px] font-medium ring-1 ring-inset ${tone}`}>
      <span aria-hidden="true">💸</span> AI: <Bidi mono>₪{spent.toFixed(2)}</Bidi>{cap > 0 && <> / <Bidi mono>₪{cap.toFixed(0)}</Bidi></>}
    </span>
  );
}
