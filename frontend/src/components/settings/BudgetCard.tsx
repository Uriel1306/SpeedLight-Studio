import { useEffect, useState } from "react";

import { budget, useApp } from "../../stores/app";
import { ZERO_CAP_NOTE, effectiveCap, keySpendLine, summarizePaidCaps } from "../../stores/geminiKeys";
import { Bidi, Button, Card, ConfirmDialog, Progress } from "../common/ui";

const ils = (n: number) => `₪${n.toFixed(2)}`;

/** Settings: the hard AI spending cap in ₪. ₪0 (the default) = only free-tier models; the engine refuses every paid call once a positive cap is spent. */
export function BudgetCard() {
  const { budget: b, keys } = useApp();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  useEffect(() => { void budget.get(); }, []);
  const spent = b?.spent_ils ?? 0;
  const { unlimited, totalCap } = effectiveCap(keys?.gemini_keys, b ? b.cap_ils : undefined);
  const hasList = !!keys?.gemini_keys?.length;
  const pct = !unlimited && totalCap > 0 ? (spent / totalCap) * 100 : 0;
  const paid = summarizePaidCaps(keys?.gemini_keys, b?.cap_ils).active;

  return (
    <Card className="space-y-3" data-testid="budget-card">
      <h2 className="font-semibold">תקרת תקציב AI (₪)</h2>
      <p data-testid="budget-caps-summary" className="text-[13px] text-slate-300">
        סה״כ הוצאה: <Bidi mono>{ils(spent)}</Bidi> · תקרות פעילות למפתחות בתשלום: {paid.length === 0 ? "אין" : paid.map((c, i) => <span key={i}>{i > 0 ? ", " : ""}<Bidi mono>{c.cap === null ? "ללא הגבלה" : ils(c.cap)}</Bidi></span>)}
        {" "}(מוגדרות לכל מפתח בהגדרות המפתחות)
      </p>
      <div className="space-y-2" data-testid="budget-reset-spend">
        <div className="space-y-1"><Button variant="ghost" disabled={spent === 0} onClick={() => { setDone(false); setConfirming(true); }}>אפס עלויות שנצברו</Button><p className="text-[12px] text-slate-400">מאפס רק את ההוצאה שנרשמה; התקרות לכל מפתח נשארות.</p></div>
        {confirming && (
          <ConfirmDialog title="אישור איפוס עלויות" busy={busy} onCancel={() => setConfirming(false)}
            onConfirm={() => { setBusy(true); void budget.resetSpend().then(() => { setDone(true); setConfirming(false); }).catch(() => undefined).finally(() => setBusy(false)); }}
            erase={<p>העלויות שנרשמו (כולל ההוצאה לכל מפתח) יאופסו ל-<Bidi mono>₪0</Bidi>.</p>}
            keep={<p>התקרות שהגדרתם (<Bidi mono>cap_ils</Bidi>), המפתחות השמורים ונתוני הסרטונים לא ישתנו.</p>} />
        )}
        {done && !confirming && <p role="status" data-testid="budget-reset-done" className="text-[12px] text-emerald-300">העלויות שנצברו אופסו ל-<Bidi mono>₪0</Bidi>. התקרות והמפתחות נשארו ללא שינוי.</p>}
      </div>
      <p data-testid="budget-zero-note" className="text-[12px] text-slate-400">{ZERO_CAP_NOTE}</p>
      {unlimited ? (
        <p data-testid="budget-text" className="text-[13px] text-slate-400">ללא הגבלה · נוצלו עד כה <Bidi mono>{ils(spent)}</Bidi></p>
      ) : totalCap === 0 ? (
        <p data-testid="budget-text" className="text-[13px] text-slate-300">נוצלו <Bidi mono>{ils(spent)}</Bidi> מתוך <Bidi mono>{ils(0)}</Bidi> · רק מודלים חינמיים (₪0 לקריאה)</p>
      ) : (
        <div className="space-y-1">
          <p data-testid="budget-text" className="text-[13px] text-slate-200">נוצלו <Bidi mono>{ils(spent)}</Bidi> מתוך <Bidi mono>{ils(totalCap)}</Bidi></p>
          <Progress percent={pct} tone={pct >= 100 ? "bad" : pct >= 80 ? "info" : "ok"} />
          {pct >= 100 && <p role="alert" className="text-[12px] text-red-300">התקרה הושגה — קריאות ה-AI נחסמות עד שתגדילו אותה או תאפסו את המונה.</p>}
        </div>
      )}
      {hasList && paid.length > 0 && (
        <p data-testid="budget-key-lines" className="text-[12px] text-slate-400">
          {paid.map((c, i) => <span key={c.id}>{i > 0 ? " · " : ""}מפתח <Bidi mono>{c.label || `••••${c.last4}`}</Bidi>: {c.cap === null ? "ללא הגבלה" : <>עד <Bidi mono>{ils(c.cap)}</Bidi></>} · <span data-testid="budget-key-spend">{keySpendLine(b?.key_spend?.[c.id], c.cap)}</span></span>)}
        </p>
      )}
    </Card>
  );
}
