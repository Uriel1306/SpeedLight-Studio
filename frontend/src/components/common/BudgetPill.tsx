import { useApp } from "../../stores/app";
import { Bidi } from "./ui";

/** Top-bar spend pill, shown only while a ₪ cap is set: neutral < 80 %, amber from 80 %, red once the cap is reached. */
export function BudgetPill() {
  const b = useApp().budget;
  if (!b || !b.cap_ils) return null;
  const pct = (b.spent_ils / b.cap_ils) * 100;
  const tone = pct >= 100 ? "bg-red-500/10 text-red-300 ring-red-400/30" : pct >= 80 ? "bg-amber-500/10 text-amber-300 ring-amber-400/30" : "bg-white/[0.04] text-slate-400 ring-white/10";
  return (
    <span data-testid="budget-pill" role="status" title={pct >= 100 ? "תקרת התקציב הושגה — קריאות AI נחסמות" : "הוצאות AI מול התקרה"}
          className={`inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[12px] font-medium ring-1 ring-inset ${tone}`}>
      AI: <Bidi mono>₪{b.spent_ils.toFixed(2)}</Bidi>/<Bidi mono>₪{b.cap_ils.toFixed(0)}</Bidi>
    </span>
  );
}
