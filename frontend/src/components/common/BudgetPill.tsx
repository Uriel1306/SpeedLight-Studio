import { useApp } from "../../stores/app";
import { Bidi } from "./ui";

/** Top-bar spend pill, shown whenever a ₪ cap is set (₪0 = free models only). Neutral below 80 %, amber from 80 %, red once a positive cap is reached. The tooltip names the live model. */
export function BudgetPill() {
  const b = useApp().budget;
  if (!b || b.cap_ils == null) return null;
  const cap = b.cap_ils;
  const pct = cap > 0 ? (b.spent_ils / cap) * 100 : 0;
  const tone = pct >= 100 ? "bg-red-500/10 text-red-300 ring-red-400/30" : pct >= 80 ? "bg-amber-500/10 text-amber-300 ring-amber-400/30" : "bg-white/[0.04] text-slate-400 ring-white/10";
  const model = b.active_model ? ` · ${b.active_model}` : "";
  const title = cap === 0 ? `תקרת ₪0: רק מודלים חינמיים${model}` : pct >= 100 ? `תקרת התקציב הושגה — קריאות AI נחסמות${model}` : `הוצאות AI מול התקרה${model}`;
  return (
    <span data-testid="budget-pill" role="status" title={title}
          className={`inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[12px] font-medium ring-1 ring-inset ${tone}`}>
      AI: <Bidi mono>₪{b.spent_ils.toFixed(2)}</Bidi>/<Bidi mono>₪{cap.toFixed(0)}</Bidi>
    </span>
  );
}
