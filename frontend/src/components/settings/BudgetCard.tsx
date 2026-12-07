import { useEffect, useState } from "react";

import { budget, useApp } from "../../stores/app";
import { Bidi, Button, Card, Progress } from "../common/ui";

const ils = (n: number) => `₪${n.toFixed(2)}`;

/** Settings: the hard AI spending cap in ₪. ₪0 (the default) = only free-tier models; the engine refuses every paid call once a positive cap is spent. */
export function BudgetCard() {
  const b = useApp().budget;
  const [draft, setDraft] = useState("0");
  useEffect(() => { void budget.get(); }, []);
  useEffect(() => { if (b) setDraft(String(b.cap_ils ?? 0)); }, [b?.cap_ils]);       // eslint-disable-line react-hooks/exhaustive-deps
  const cap = b?.cap_ils ?? null;
  const spent = b?.spent_ils ?? 0;
  const pct = cap && cap > 0 ? (spent / cap) * 100 : 0;
  const n = draft.trim() === "" ? 0 : Number(draft);
  const valid = Number.isFinite(n) && n >= 0;

  return (
    <Card className="space-y-3" data-testid="budget-card">
      <h2 className="font-semibold">תקרת תקציב AI (₪)</h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1 text-[13px] text-slate-400">
          <span className="block">תקרת מקסימום בשקלים</span>
          <input type="number" min={0} step={1} inputMode="decimal" dir="ltr" aria-label="תקרת מקסימום בשקלים" value={draft}
                 onChange={(e) => setDraft(e.target.value)} className="w-32 px-2 py-1.5 text-[13px]" />
        </label>
        <Button disabled={!valid} onClick={() => void budget.set(n)}>שמור תקרה</Button>
        <Button variant="ghost" disabled={spent === 0} onClick={() => void budget.reset()}>אפס מונה הוצאות</Button>
      </div>
      {cap === null ? (
        <p data-testid="budget-text" className="text-[13px] text-slate-400">ללא הגבלה · נוצלו עד כה <Bidi mono>{ils(spent)}</Bidi></p>
      ) : cap === 0 ? (
        <p data-testid="budget-text" className="text-[13px] text-slate-300">נוצלו <Bidi mono>{ils(spent)}</Bidi> מתוך <Bidi mono>{ils(0)}</Bidi> · רק מודלים חינמיים (₪0 לקריאה)</p>
      ) : (
        <div className="space-y-1">
          <p data-testid="budget-text" className="text-[13px] text-slate-200">נוצלו <Bidi mono>{ils(spent)}</Bidi> מתוך <Bidi mono>{ils(cap)}</Bidi></p>
          <Progress percent={pct} tone={pct >= 100 ? "bad" : pct >= 80 ? "info" : "ok"} />
          {pct >= 100 && <p role="alert" className="text-[12px] text-red-300">התקרה הושגה — קריאות ה-AI נחסמות עד שתגדילו אותה או תאפסו את המונה.</p>}
        </div>
      )}
    </Card>
  );
}
