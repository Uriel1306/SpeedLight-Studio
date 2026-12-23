import { useEffect, useRef, useState } from "react";

import { PROVIDER_HE } from "../../i18n/he";
import { actions, useApp } from "../../stores/app";
import { deriveAutoFree, isRetiredModel } from "../../stores/geminiKeys";
import { Badge, Bidi, Button, Loading, Skeleton } from "../common/ui";
import { GeminiKeysEditor } from "./GeminiKeysEditor";

type Provider = "gemini" | "anthropic";
interface Live { generation?: number | null; free_tier?: boolean | null; input_usd?: number | null; output_usd?: number | null; input_ils?: number | null; output_ils?: number | null }
const gen = (m: Live) => (m.generation ? `דור ${m.generation}` : "");
const tier = (m: Live) => (m.free_tier === true ? "חינמי" : m.free_tier === false ? "בתשלום" : "");
const ils = (n: number) => `₪${n.toFixed(2)}`;
const usd = (n: number) => `$${n.toFixed(2)}`;

/** Provider + key + LIVE model list + custom id + a real structured-output test. Shared by Settings and the Setup drawer. */
export function ModelPicker() {
  const { choices, keys, models, modelsLoading, modelTest, engine, budget } = useApp();
  const provider = choices.provider;
  const [typedKey, setTypedKey] = useState("");
  const list = (models[provider] ?? []).filter((m) => !isRetiredModel(m.id) || m.id === choices.model);   // retired ids (gemini-4-argon) only when explicitly saved
  const inList = list.some((m) => m.id === choices.model);
  const custom = choices.model && !inList ? choices.model : "";            // a model id that is not in the live list = a custom override
  const effective = choices.model || list.find((m) => !isRetiredModel(m.id))?.id || "";
  const live = (list.find((m) => m.id === effective) ?? null) as (Live & { id: string }) | null;
  const test = modelTest[provider] ?? null;
  const attempted = useRef(new Set<string>());
  const autoFree = deriveAutoFree(provider, keys, budget?.cap_ils);          // derived: no "paid" Gemini key or a ₪0 cap = free-only, automatic model

  useEffect(() => {                                                          // one automatic fetch per provider+key state, never a retry loop
    const k = `${provider}:${keys[provider]}`;
    if (engine.health === "ready" && keys[provider] && !models[provider] && !attempted.current.has(k)) {
      attempted.current.add(k);
      void actions.listModels(provider);
    }
  }, [engine.health, keys, provider, models]);
  const manual = !!choices.model;                                            // a saved model id = manual override; none = Automatic routing (never pin list[0] silently)
  const running = budget?.active_model ?? null;                              // the model the engine is using right now

  const saveKey = async () => {
    if (provider !== "anthropic" || !typedKey.trim()) return;                  // Gemini keys live only in GeminiKeysEditor / set_gemini_keys
    if (!(await actions.saveKey("anthropic", typedKey.trim()))) return;
    setTypedKey("");
    void actions.listModels(provider, true);
  };

  return (
    <div className="space-y-3" data-testid="model-picker">
      <label className="block text-sm">
        <span className="mb-1 block text-slate-300">ספק</span>
        <select aria-label="ספק" value={provider} onChange={(e) => { setTypedKey(""); actions.setChoices({ provider: e.target.value as Provider, model: null }); }}
                className="w-full rounded-lg border border-ink-700 bg-ink-950 px-3 py-2">
          {(Object.keys(PROVIDER_HE) as Provider[]).map((p) => <option key={p} value={p}>{PROVIDER_HE[p]}</option>)}
        </select>
      </label>

      {provider === "gemini" ? <GeminiKeysEditor onTyped={setTypedKey} /> : (
        <div className="flex items-end gap-2">
          <label className="block flex-1 text-sm">
            <span className="mb-1 block text-slate-300">מפתח API {keys[provider] && <span className="text-green-300">(שמור במחזיק המפתחות של Windows)</span>}</span>
            <input aria-label="מפתח API" type="password" autoComplete="off" dir="ltr" value={typedKey} onChange={(e) => setTypedKey(e.target.value)}
                   placeholder={keys[provider] ? "••••••••••••" : "הדביקו מפתח"} className="w-full rounded-lg border border-ink-700 bg-ink-950 px-3 py-2" />
          </label>
          <Button variant="ghost" disabled={!typedKey.trim()} onClick={() => void saveKey()}>שמירת מפתח</Button>
          {keys[provider] && <Button variant="ghost" onClick={() => void actions.deleteKey(provider)}>מחיקה</Button>}
        </div>
      )}

      {!autoFree && <>
      <div data-testid="model-mode" className="flex flex-wrap items-center gap-2 rounded-lg border border-ink-700 bg-ink-950 p-3 text-sm">
        {manual ? (
          <>
            <Badge tone="warn" testId="model-mode-badge">✋ ידני</Badge>
            <span className="flex-1 text-slate-300">הנעילה על המודל <Bidi mono>{choices.model}</Bidi> פעילה: כל הקריאות ישתמשו בו בלבד.</span>
            <Button variant="ghost" onClick={() => actions.setChoices({ model: null })}>חזרה לאוטומטי</Button>
          </>
        ) : (
          <>
            <Badge tone="ok" testId="model-mode-badge">🤖 אוטומטי</Badge>
            <span className="flex-1 text-slate-300">
              הניתוב האוטומטי פעיל: המערכת בוחרת מודל לפי סוג המשימה (חסכוני לסריקות, חזק להחלטות סופיות).
              {running && <> · כרגע: <Bidi mono>{running}</Bidi></>}
            </span>
          </>
        )}
      </div>
      <div className="flex items-end gap-2">
        <label className="block flex-1 text-sm">
          <span className="mb-1 block text-slate-300">{manual ? "מודל (ידני)" : "מודל (בחירה ידנית אופציונלית)"}</span>
          {modelsLoading[provider] && list.length === 0 ? <Loading label="טוען את רשימת המודלים"><Skeleton className="h-[38px] w-full" testId="models-skeleton" /></Loading> : (
          <select aria-label="מודל" value={inList ? (choices.model ?? "") : ""} disabled={list.length === 0} data-testid="model-select" data-mode={manual ? "manual" : "auto"}
                  onChange={(e) => actions.setChoices({ model: e.target.value || null })}
                  className={`w-full px-3 py-2 ${manual ? "" : "opacity-70"}`}>
            {list.length === 0 && <option value="">הרשימה נטענת אוטומטית · ״בדוק זמינות מחדש״ לרענון</option>}
            {custom && <option value="">(מזהה מותאם אישית)</option>}
            {list.map((m) => (
              <option key={m.id} value={m.id}>
                {m.display_name} ({m.id}){m.input_token_limit ? ` · ${Math.round(m.input_token_limit / 1000)}K` : ""}{[gen(m), tier(m)].filter(Boolean).map((x) => ` · ${x}`).join("")}
              </option>
            ))}
          </select>)}
        </label>
        <Button variant="ghost" disabled={modelsLoading[provider] || engine.health !== "ready"}
                onClick={() => void actions.listModels(provider, true, typedKey.trim() || undefined)}>בדוק זמינות מחדש</Button>
      </div>
      {live && (live.generation || live.free_tier != null || live.input_usd != null) && (
        <div data-testid="model-live" className="flex flex-wrap items-center gap-2 text-[12px]">
          {live.generation ? <Badge tone="info" testId="model-gen">{gen(live)}</Badge> : null}
          {tier(live) && <Badge tone={live.free_tier ? "ok" : "warn"} testId="model-tier">{tier(live)}</Badge>}
          {live.input_usd != null && live.output_usd != null && live.input_ils != null && live.output_ils != null && (
            <span data-testid="model-price" className="text-slate-300"><Bidi mono>{ils(live.input_ils)} / {ils(live.output_ils)}</Bidi> ל-<Bidi mono>1M</Bidi> טוקנים · <Bidi mono>{usd(live.input_usd)} / {usd(live.output_usd)}</Bidi></span>
          )}
        </div>
      )}

      <label className="block text-sm">
        <span className="mb-1 block text-slate-300">מזהה מודל מותאם (אופציונלי, גובר על הרשימה)</span>
        <input aria-label="מזהה מודל מותאם" dir="ltr" value={custom} onChange={(e) => actions.setChoices({ model: e.target.value.trim() || null })} placeholder="gemini-…"
               className="w-full rounded-lg border border-ink-700 bg-ink-950 px-3 py-2" />
      </label>

      <div className="flex items-center gap-3">
        <Button disabled={!effective || test === "pending" || engine.health !== "ready"}
                onClick={() => void actions.testModel(provider, effective, typedKey.trim() || undefined)}>
          בדוק מודל נבחר
        </Button>
        <span role="status" data-testid="model-test-status" className="text-sm">
          {test === "pending" && "בודק…"}
          {test && test !== "pending" && test.model_id === effective && (test.ok ? <>🟢 {test.message_he}</> : <>🔴 {test.message_he}</>)}
        </span>
        {effective && <Bidi mono>{effective}</Bidi>}
      </div>
      </>}
      {autoFree && <p className="text-sm text-slate-400">המודל הפעיל ייבחר אוטומטית ויוצג במסך העיבוד, בחלונית ״מה קורה מאחורה״.</p>}
    </div>
  );
}
