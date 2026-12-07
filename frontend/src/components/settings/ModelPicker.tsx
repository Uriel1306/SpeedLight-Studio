import { useEffect, useRef, useState } from "react";

import { PROVIDER_HE } from "../../i18n/he";
import { actions, useApp } from "../../stores/app";
import { Badge, Bidi, Button, Loading, Skeleton } from "../common/ui";

type Provider = "gemini" | "anthropic";
interface Live { generation?: number | null; free_tier?: boolean | null; input_usd?: number | null; output_usd?: number | null; input_ils?: number | null; output_ils?: number | null }
const gen = (m: Live) => (m.generation ? `דור ${m.generation}` : "");
const tier = (m: Live) => (m.free_tier === true ? "חינמי" : m.free_tier === false ? "בתשלום" : "");
const ils = (n: number) => `₪${n.toFixed(2)}`;
const usd = (n: number) => `$${n.toFixed(2)}`;

/** Provider + key + LIVE model list + custom id + a real structured-output test. Shared by Settings and the Setup drawer. */
export function ModelPicker() {
  const { choices, keys, models, modelsLoading, modelTest, engine } = useApp();
  const provider = choices.provider;
  const [typedKey, setTypedKey] = useState("");
  const list = models[provider] ?? [];
  const inList = list.some((m) => m.id === choices.model);
  const custom = choices.model && !inList ? choices.model : "";            // a model id that is not in the live list = a custom override
  const effective = choices.model || list[0]?.id || "";
  const live = (list.find((m) => m.id === effective) ?? null) as (Live & { id: string }) | null;
  const test = modelTest[provider] ?? null;
  const attempted = useRef(new Set<string>());

  useEffect(() => {                                                          // one automatic fetch per provider+key state, never a retry loop
    const k = `${provider}:${keys[provider]}`;
    if (engine.health === "ready" && keys[provider] && !models[provider] && !attempted.current.has(k)) {
      attempted.current.add(k);
      void actions.listModels(provider);
    }
  }, [engine.health, keys, provider, models]);
  useEffect(() => {                                                          // the dropdown shows list[0]: make it what the run really uses
    if (!choices.model && list[0]) actions.setChoices({ model: list[0].id });
  }, [choices.model, list]);

  const saveKey = async () => {
    if (!typedKey.trim()) return;
    if (!(await actions.saveKey(provider, typedKey.trim()))) return;
    setTypedKey("");
    void actions.listModels(provider, true);
  };

  return (
    <div className="space-y-3" data-testid="model-picker">
      <label className="flex items-start gap-2 rounded-lg border border-ink-700 bg-ink-950 p-3 text-sm">
        <input type="checkbox" aria-label="מצב AI חינמי אוטומטי" checked={choices.autoFree} onChange={(e) => actions.setChoices({ autoFree: e.target.checked, ...(e.target.checked ? { provider: "gemini" as const, model: null } : {}) })} />
        <span>
          <span className="font-semibold">✨ מצב AI חינמי אוטומטי (Gemini Free)</span>
          <span className="block text-slate-400">בוחר לבד רק מודלי Flash / Flash-Lite, עובר למודל הבא כשיש חריגת מכסה או שהמודל לא קיים, ומשהה מעט בין הקריאות. אין צורך לבחור מודל.</span>
        </span>
      </label>
      <label className="block text-sm">
        <span className="mb-1 block text-slate-300">ספק</span>
        <select aria-label="ספק" value={provider} disabled={choices.autoFree} onChange={(e) => { setTypedKey(""); actions.setChoices({ provider: e.target.value as Provider, model: null }); }}
                className="w-full rounded-lg border border-ink-700 bg-ink-950 px-3 py-2">
          {(Object.keys(PROVIDER_HE) as Provider[]).map((p) => <option key={p} value={p}>{PROVIDER_HE[p]}</option>)}
        </select>
      </label>

      <div className="flex items-end gap-2">
        <label className="block flex-1 text-sm">
          <span className="mb-1 block text-slate-300">מפתח API {keys[provider] && <span className="text-green-300">(שמור במחזיק המפתחות של Windows)</span>}</span>
          <input aria-label="מפתח API" type="password" autoComplete="off" dir="ltr" value={typedKey} onChange={(e) => setTypedKey(e.target.value)}
                 placeholder={keys[provider] ? "••••••••••••" : "הדביקו מפתח"} className="w-full rounded-lg border border-ink-700 bg-ink-950 px-3 py-2" />
        </label>
        <Button variant="ghost" disabled={!typedKey.trim()} onClick={() => void saveKey()}>שמירת מפתח</Button>
        {keys[provider] && <Button variant="ghost" onClick={() => void actions.deleteKey(provider)}>מחיקה</Button>}
      </div>

      {!choices.autoFree && <>
      <div className="flex items-end gap-2">
        <label className="block flex-1 text-sm">
          <span className="mb-1 block text-slate-300">מודל</span>
          {modelsLoading[provider] && list.length === 0 ? <Loading label="טוען את רשימת המודלים"><Skeleton className="h-[38px] w-full" testId="models-skeleton" /></Loading> : (
          <select aria-label="מודל" value={inList ? (choices.model ?? "") : ""} disabled={list.length === 0}
                  onChange={(e) => actions.setChoices({ model: e.target.value || null })}
                  className="w-full px-3 py-2">
            {list.length === 0 && <option value="">לחצו על ״רענן מודלים ומחירים״</option>}
            {custom && <option value="">(מזהה מותאם אישית)</option>}
            {list.map((m) => (
              <option key={m.id} value={m.id}>
                {m.display_name} ({m.id}){m.input_token_limit ? ` · ${Math.round(m.input_token_limit / 1000)}K` : ""}{[gen(m), tier(m)].filter(Boolean).map((x) => ` · ${x}`).join("")}
              </option>
            ))}
          </select>)}
        </label>
        <Button variant="ghost" disabled={modelsLoading[provider] || engine.health !== "ready"}
                onClick={() => void actions.listModels(provider, true, typedKey.trim() || undefined)}>רענן מודלים ומחירים</Button>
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
      {choices.autoFree && <p className="text-sm text-slate-400">המודל הפעיל ייבחר אוטומטית ויוצג במסך העיבוד, בחלונית ״מה קורה מאחורה״.</p>}
    </div>
  );
}
