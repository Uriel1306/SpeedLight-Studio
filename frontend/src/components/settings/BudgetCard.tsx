import { useEffect, useState } from "react";

import { budget, useApp } from "../../stores/app";
import { Bidi, Button, Card, Progress } from "../common/ui";

const ils = (n: number) => `₪${n.toFixed(2)}`;

/** Settings: the hard AI spending cap in ₪ (the engine refuses every paid call once it is spent). */
export function BudgetCard() {
  const b = useApp().budget;
  const [draft, setDraft] = useState("");
  useEffect(() => { void budget.get(); }, []);
  useEffect(() => { if (b) setDraft(b.cap_ils ? String(b.cap_ils) : ""); }, [b?.cap_ils]);       // eslint-disable-line react-hooks/exhaustive-deps
  const cap = b?.cap_ils ?? null;
  const spent = b?.spent_ils ?? 0;
  const pct = cap ? (spent / cap) * 100 : 0;
  const n = Number(draft);
  const valid = draft.trim() === "" || (Number.isFinite(n) && n >= 0);

  return (
    <Card className="space-y-3" data-testid="budget-card">
      <h2 className="font-semibold">תקרת תקציב AI (₪)</h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1 text-[13px] text-slate-400">
          <span className="block">תקרת מקסימום בשקלים</span>
          <input type="number" min={0} step={1} inputMode="decimal" dir="ltr" aria-label="תקרת מקסימום בשקלים" placeholder="ללא הגבלה" value={draft}
                 onChange={(e) => setDraft(e.target.value)} className="w-32 px-2 py-1.5 text-[13px]" />
        </label>
        <Button disabled={!valid} onClick={() => void budget.set(draft.trim() === "" ? null : n)}>שמור תקרה</Button>
        <Button variant="ghost" disabled={spent === 0} onClick={() => void budget.reset()}>אפס מונה הוצאות</Button>
      </div>
      {cap ? (
        <div className="space-y-1">
          <p data-testid="budget-text" className="text-[13px] text-slate-200">נוצלו <Bidi mono>{ils(spent)}</Bidi> מתוך <Bidi mono>{ils(cap)}</Bidi></p>
          <Progress percent={pct} tone={pct >= 100 ? "bad" : pct >= 80 ? "info" : "ok"} />
          {pct >= 100 && <p role="alert" className="text-[12px] text-red-300">התקרה הושגה — קריאות ה-AI נחסמות עד שתגדילו אותה או תאפסו את המונה.</p>}
        </div>
      ) : (
        <p data-testid="budget-text" className="text-[13px] text-slate-400">ללא הגבלה · נוצלו עד כה <Bidi mono>{ils(spent)}</Bidi></p>
      )}
    </Card>
  );
}
