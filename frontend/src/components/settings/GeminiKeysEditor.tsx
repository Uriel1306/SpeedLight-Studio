import { useEffect, useMemo, useState } from "react";

import { actions, useApp, type KeyCheckResult } from "../../stores/app";
import {
  GEMINI_KEYS_NOTE, ONLY_PAID_NOTE, hydrateRows, newRow, onlyPaidKeys, rowsSignature, validCap, validateRows, type GeminiKeyRow,
} from "../../stores/geminiKeys";
import type { StepRef } from "../../stores/onboarding";
import { Button } from "../common/ui";

const FIELD = "rounded-lg border border-ink-700 bg-ink-950 px-3 py-2 text-sm";

/** The calm paid-only note. Shared by Settings, the Setup drawer and the auto-setup card. */
export function GeminiKeyNotices({ rows }: { rows?: GeminiKeyRow[] }) {
  const { keys } = useApp();
  const list = rows ?? hydrateRows(keys);
  return (
    <>
      {onlyPaidKeys(list) && <p role="note" data-testid="only-paid-note" className="text-sm text-slate-400">{ONLY_PAID_NOTE}</p>}
    </>
  );
}

/** Dynamic Gemini key list: label + masked key + tier + delete per row. Saved keys are never shown or re-sent unless the user types a new one.
 *  `step` = shown in the first-run pop-up: one row is ready to type in, a row without a key is ignored, and the pop-up's footer saves. */
export function GeminiKeysEditor({ onTyped, step }: { onTyped?: (key: string) => void; step?: StepRef } = {}) {
  const { keys } = useApp();
  const saved = useMemo(() => hydrateRows(keys), [keys]);
  const savedSig = JSON.stringify(saved);
  const [rows, setRows] = useState<GeminiKeyRow[]>(saved);
  const start = () => (step && !saved.length ? [newRow()] : saved);
  const baseline = useMemo(() => rowsSignature(saved), [savedSig]);          // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setRows(start()), [savedSig]);                              // eslint-disable-line react-hooks/exhaustive-deps -- a refresh after save / restart replaces the draft
  useEffect(() => onTyped?.(rows.find((r) => r.key.trim())?.key.trim() ?? ""), [rows]);   // eslint-disable-line react-hooks/exhaustive-deps -- the one-shot key for "test model" before saving
  const [checks, setChecks] = useState<Record<string, "busy" | KeyCheckResult>>({});
  const filled = step ? rows.filter((r) => r.saved || r.key.trim()) : rows;
  const errors = validateRows(filled);
  const dirty = rowsSignature(filled) !== baseline;
  const patch = (id: string, p: Partial<GeminiKeyRow>) => setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...p } : r)));

  /** Tests the TYPED key only (a saved key's raw value never reaches the UI). Nothing is saved; the result lives in this component. */
  const check = async (id: string, key: string) => {
    setChecks((c) => ({ ...c, [id]: "busy" }));
    const res = await actions.checkGeminiKey(key.trim());
    setChecks((c) => ({ ...c, [id]: res }));
  };

  const save = async () => {
    const ok = await actions.saveGeminiKeys(filled);
    if (ok) void actions.listModels("gemini", true);
    return ok;
  };
  useEffect(() => {
    if (!step) return;
    step.current = { dirty, save: async () => {
      if (!dirty) return { ok: true, empty: true };
      const bad = Object.values(errors)[0];
      if (bad) return { ok: false, error: bad };
      return (await save()) ? { ok: true } : { ok: false, error: "שמירת המפתחות נכשלה. אפשר לנסות שוב או לדלג ולהוסיף מפתח בהגדרות." };
    } };
  });

  return (
    <div className="space-y-2" data-testid="gemini-keys">
      <span className="block text-sm text-slate-300">מפתחות Gemini API</span>
      {rows.map((r) => (
        <div key={r.id} data-testid="gemini-key-row" className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <input aria-label="תווית למפתח" value={r.label} maxLength={40} onChange={(e) => patch(r.id, { label: e.target.value })} placeholder="שם לזיהוי (לא חובה)" className={`${FIELD} w-32`} />
            <input aria-label="מפתח API" type="password" autoComplete="off" dir="ltr" value={r.key} onChange={(e) => { patch(r.id, { key: e.target.value }); setChecks(({ [r.id]: _drop, ...rest }) => rest); }}
                   placeholder={r.saved ? `••••${r.last4}` : "הדביקו מפתח"} className={`${FIELD} min-w-[12rem] flex-1`} />
            <select aria-label="סוג מפתח" value={r.tier} onChange={(e) => patch(r.id, e.target.value === "free" ? { tier: "free", cap: "0" } : { tier: "paid", cap: "" })} className={FIELD}>
              <option value="free">חינמי</option>
              <option value="paid">בתשלום</option>
            </select>
            <input aria-label="תקרת ₪ למפתח" dir="ltr" inputMode="decimal" value={r.tier === "free" ? "0" : r.cap} disabled={r.tier === "free"} readOnly={r.tier === "free"}
                   onChange={(e) => patch(r.id, { cap: e.target.value })} placeholder="מקסימום ₪" aria-invalid={r.tier === "paid" && !validCap(r.cap)} className={`${FIELD} w-28`} />
            <Button variant="ghost" aria-label="בדיקת מפתח" disabled={!r.key.trim() || checks[r.id] === "busy"} title={r.key.trim() ? "בדיקה ללא עלות — לא שומרת את המפתח" : "הדביקו מפתח כדי לבדוק"}
                    onClick={() => void check(r.id, r.key)}>בדוק</Button>
            {checks[r.id] && (
              <span role="status" data-testid="key-check" className={`text-[12px] ${checks[r.id] === "busy" ? "text-slate-400" : (checks[r.id] as KeyCheckResult).ok ? "text-emerald-300" : "text-red-300"}`}>
                {checks[r.id] === "busy" ? "בודק..." : (checks[r.id] as KeyCheckResult).ok ? `✓ תקין · ${(checks[r.id] as { count: number }).count} מודלים` : `✗ מפתח לא תקין · ${(checks[r.id] as { why: string }).why}`}
              </span>
            )}
            <Button variant="ghost" aria-label="מחיקת מפתח" onClick={() => setRows((rs) => rs.filter((x) => x.id !== r.id))}>🗑</Button>
          </div>
          {errors[r.id] && <p role="alert" className="text-[12px] text-red-300">{errors[r.id]}</p>}
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" onClick={() => setRows((rs) => [...rs, newRow()])}>+ הוסף מפתח API</Button>
        {!step && <Button variant="ghost" disabled={!dirty || Object.keys(errors).length > 0} onClick={() => void save()}>שמירת מפתחות</Button>}
      </div>
      <p className="text-[12px] text-slate-400" data-testid="gemini-keys-note">{GEMINI_KEYS_NOTE}</p>
      <GeminiKeyNotices rows={rows} />
    </div>
  );
}
