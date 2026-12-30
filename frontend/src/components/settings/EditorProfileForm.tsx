import { useEffect, useState } from "react";

import { EpisodeLength } from "../common/EpisodeLength";
import { Bidi, Button, Loading, NumberField, NumberRange, Panel, Skeleton } from "../common/ui";
import { actions, useApp } from "../../stores/app";
import type { StepRef } from "../../stores/onboarding";
import { DEFAULT_CHOICES, withProfile } from "../../stores/setup";
import defaults from "../../types/generated/decisionDefaults.json";

const D = defaults.shorts;

type P = Record<string, any>;   // eslint-disable-line @typescript-eslint/no-explicit-any
const toList = (s: string) => s.split(/[\n,،]/).map((x) => x.trim()).filter(Boolean);
const PROMPT_MAX = 12000;
const BEAM = [[5, "דיוק מרבי"], [1, "מהיר"]] as const;

/** What the engine always does, whatever the prompt says. Plain words, read-only. */
export const ENGINE_CONTRACT = [
  "כל החלטת עריכה מתבססת על משפטים שבאמת קיימים בתמלול. משפט שהבינה המלאכותית המציאה נפסל.",
  "התשובה של הבינה המלאכותית חייבת להיות במבנה קבוע, אחרת היא נדחית ומתבקשת שוב.",
  "קטעי חסות מוגנים ולא נחתכים לעולם.",
  "יש תקרה למה שמותר להסיר מהפרק, כדי שלא יימחק יותר מדי.",
  "במצב אופליין מלא שום דבר לא נשלח לענן.",
  "קובץ המקור שלכם לא משתנה אף פעם. כל התוצרים נוצרים כקבצים חדשים.",
];

/** "התאמה אישית של העורכת": ONE editable prompt (the editorial brief) + four technical controls. Everything else is the engine's contract.
 *  `onboarding` = one section inside the first-run pop-up: its footer calls `save` instead of the section's own buttons. */
export function EditorProfileForm({ onboarding }: { onboarding?: { section: "show" | "prompt"; step: StepRef } } = {}) {
  const { persona } = useApp();
  const parsed = ((persona as { parsed?: P } | null)?.parsed ?? null) as P | null;
  const saved = String(parsed?.["editor_prompt"] ?? "");
  const [prompt, setPrompt] = useState("");
  const [promptSent, setPromptSent] = useState(false);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const [askRestore, setAskRestore] = useState<boolean | null>(null);      // asked in the page: Tauri's window.confirm does not wait for an answer. false = just answered: the focus goes back to the button
  const [t, setT] = useState({ dur: [D.min_duration_sec, D.max_duration_sec] as [number, number], count: [D.min_count, D.max_count] as [number, number], eps: D.episode_title_ideas_count, sps: D.short_title_ideas_count,
    dedup: Math.round(D.overlap_dedup_threshold * 100), beam: defaults.asr.beam_size, hot: "" });
  const [techSent, setTechSent] = useState(false);
  const [show, setShow] = useState({ name: "", sponsors: "", episode: DEFAULT_CHOICES.episode });
  const [showSent, setShowSent] = useState(false);

  useEffect(() => { void actions.send({ type: "get_persona", scope: "app" } as never); }, []);
  // Each group reloads only when ITS saved value changed: saving the metrics must not wipe unsaved prompt edits (and vice versa).
  useEffect(() => { if (parsed) setPrompt(saved); }, [parsed !== null, saved]);   // eslint-disable-line react-hooks/exhaustive-deps
  const sh = (parsed?.["shorts"] ?? {}) as P, asr = (parsed?.["asr"] ?? {}) as P;
  const techKey = JSON.stringify([sh["min_duration_sec"], sh["max_duration_sec"], sh["min_count"], sh["max_count"], sh["episode_title_ideas_count"], sh["short_title_ideas_count"], sh["overlap_dedup_threshold"], asr["beam_size"], asr["hotwords"]]);
  const savedTech: typeof t = {
      dur: [sh["min_duration_sec"] ?? D.min_duration_sec, sh["max_duration_sec"] ?? D.max_duration_sec], count: [sh["min_count"] ?? D.min_count, sh["max_count"] ?? D.max_count], eps: sh["episode_title_ideas_count"] ?? D.episode_title_ideas_count, sps: sh["short_title_ideas_count"] ?? D.short_title_ideas_count,
      dedup: Math.round((sh["overlap_dedup_threshold"] ?? D.overlap_dedup_threshold) * 100), beam: asr["beam_size"] ?? defaults.asr.beam_size, hot: ((asr["hotwords"] ?? []) as string[]).join(", "),
  };
  useEffect(() => { if (parsed) setT(savedTech); }, [techKey]);   // eslint-disable-line react-hooks/exhaustive-deps

  const name = String((parsed?.["show"] as P | undefined)?.["name"] ?? "");
  const savedShow = { name, sponsors: ((parsed?.["sponsors"] ?? []) as P[]).map((s) => String(s["name"] ?? "")).join("\n"), episode: withProfile(DEFAULT_CHOICES, persona).episode };
  const showKey = JSON.stringify(savedShow);
  useEffect(() => { if (parsed) setShow(savedShow); }, [parsed !== null, showKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  const editShow = (p: Partial<typeof show>) => { setShow((s) => ({ ...s, ...p })); setShowSent(false); };
  const showDirty = JSON.stringify(show) !== showKey;
  const techValue = (v: typeof t) => JSON.stringify({ ...v, hot: toList(v.hot) });      // spaces and trailing commas in the keywords are not a change
  const techDirty = techValue(t) !== techValue(savedTech);
  const dirty = prompt !== saved;
  const patch = (fields: Record<string, unknown>) => void actions.send({ type: "patch_persona", scope: "app", fields } as never);
  const savePrompt = () => { patch({ editor_prompt: prompt }); setPromptSent(true); };
  const restore = async () => {
    const draft = prompt;
    setAskRestore(false); setRestoreError(null);
    const error = await actions.saveProfile({ editor_prompt: null });
    if (error) return setRestoreError(error);                         // not restored: the draft stays
    const now = (useApp.getState().persona?.parsed as P | null | undefined)?.["editor_prompt"];
    setPrompt((cur) => (cur === draft ? String(now ?? "") : cur));   // the default may already be the saved prompt: then nothing else would replace the draft
    setPromptSent(true);
  };
  const showFields = () => {                                          // only what changed: the name and the sponsors are part of every cut's key
    const e = show.episode;
    return { ...(show.name !== savedShow.name ? { "show.name": show.name.trim() } : {}), ...(show.sponsors !== savedShow.sponsors ? { sponsors: show.sponsors.split("\n").map((x) => x.trim()).filter(Boolean) } : {}),
            ...(JSON.stringify(e) !== JSON.stringify(savedShow.episode) ? { "episode.mode": e.mode, "episode.min_minutes": e.min_min, "episode.max_minutes": e.max_min } : {}) };
  };
  const saveShow = () => { patch(showFields()); setShowSent(true); };
  const saveTech = () => {
    patch({ "shorts.min_duration_sec": t.dur[0], "shorts.max_duration_sec": t.dur[1], "shorts.min_count": t.count[0], "shorts.max_count": t.count[1], "shorts.episode_title_ideas_count": t.eps, "shorts.short_title_ideas_count": t.sps,
            "shorts.overlap_dedup_threshold": t.dedup / 100, "asr.beam_size": t.beam, "asr.hotwords": toList(t.hot) });
    setTechSent(true);
  };
  const setTech = <K extends keyof typeof t>(k: K) => (v: (typeof t)[K]) => { setT((s) => ({ ...s, [k]: v })); setTechSent(false); };

  const only = onboarding?.section;
  useEffect(() => {
    if (!onboarding) return;
    const entered = only === "show" ? showDirty && Boolean(show.name.trim() || show.sponsors.trim()) : dirty && Boolean(prompt.trim());
    onboarding.step.current = { dirty: entered, save: async () => {
      if (!parsed) return { ok: false, error: "הפרופיל עדיין לא נטען. אפשר לדלג ולהשלים בהגדרות." };
      if (!entered) return { ok: true, empty: true };                 // an emptied prompt keeps the one that is saved
      const error = await actions.saveProfile(only === "show" ? showFields() : { editor_prompt: prompt });
      return error ? { ok: false, error } : { ok: true };
    } };
  });

  const promptBlock = (
    <section data-testid="prompt-block" className="space-y-2">
      <div className="flex items-baseline justify-between">
        <h3 className="text-[13px] font-semibold text-slate-100">פרומפט העורכת</h3>
        <span className="text-[11px] text-slate-500"><Bidi mono>{prompt.length} / {PROMPT_MAX}</Bidi></span>
      </div>
      {parsed ? (
        <textarea aria-label="פרומפט העורכת" dir="auto" spellCheck={false} rows={16} maxLength={PROMPT_MAX} value={prompt}
                  onChange={(e) => { setPrompt(e.target.value); setPromptSent(false); }}
                  className="min-h-40 w-full resize-y p-2.5 font-mono text-[12px] leading-5 text-slate-200" />
      ) : <Loading label="טוען את פרומפט העורכת"><Skeleton className="h-[21rem] w-full" testId="prompt-skeleton" /></Loading>}
      {parsed && !saved && <p role="note" className="text-[11px] text-yellow-300">עדיין אין פרומפט שמור, ולכן העורכת משתמשת בהגדרות הישנות. כתבו פרומפט משלכם או לחצו על ״שחזר ברירת מחדל״.</p>}
      {prompt.length >= PROMPT_MAX && <p role="alert" className="text-[11px] text-red-300">הגעתם למגבלת האורך ({PROMPT_MAX} תווים). טקסט נוסף לא יישמר.</p>}
      <p className="text-[11px] text-slate-500">
        זה ההנחיה שהעורכת מקבלת בכל החלטה. חוזה המנוע (מזהי <Bidi mono>[U0001]</Bidi>, מבנה JSON קבוע, מגן החסויות) נשאר נעול ואין צורך לכתוב אותו כאן.
      </p>
      {askRestore ? (
        <div key="ask" role="group" aria-label="שחזור ברירת המחדל" data-testid="restore-confirm" className="flex flex-wrap items-center gap-2"
             onKeyDown={(e) => { if (e.key === "Escape") setAskRestore(false); }}>
          <Button autoFocus onClick={() => setAskRestore(false)}>ביטול</Button>
          <Button variant="danger" onClick={(e) => { if (e.detail <= 1) void restore(); }}>כן, לשחזר</Button>
          <span role="alert" className="text-[12px] text-yellow-300">לשחזר את פרומפט ברירת המחדל? השינויים שלכם בפרומפט יוחלפו.</span>
        </div>
      ) : <div key="actions" className="flex items-center gap-2">
        {!only && <Button onClick={savePrompt} disabled={!parsed || !dirty || !prompt.trim()}>שמור שינויים</Button>}
        {!only && <Button variant="ghost" autoFocus={askRestore === false} onClick={() => { setAskRestore(true); setRestoreError(null); }} disabled={!parsed}>שחזר ברירת מחדל</Button>}
        {dirty && <span className="text-[11px] text-yellow-300">יש שינויים שלא נשמרו</span>}
        {restoreError && <span role="alert" className="text-[12px] text-red-300">{restoreError}</span>}
        {promptSent && !dirty && <span role="status" className="text-[11px] text-green-300">נשלח לשמירה</span>}
      </div>}
      <details data-testid="engine-contract" className="border-t border-ink-700 pt-2 text-[12px] text-slate-400">
        <summary className="cursor-pointer text-slate-300">מה המנוע שומר אוטומטית</summary>
        <ul className="mt-1.5 list-disc space-y-1 ps-5">{ENGINE_CONTRACT.map((c) => <li key={c}>{c}</li>)}</ul>
      </details>
    </section>
  );
  const showBlock = (
    <section data-testid="show-block" className={`space-y-2 ${only ? "" : "border-t border-ink-700 pt-3"}`}>
      <h3 className="text-[13px] font-semibold text-slate-100">הפודקאסט שלכם</h3>
      <div className="grid gap-3 text-[12px] md:grid-cols-3">
        <label className="block"><span className="mb-0.5 block text-slate-300">שם הפודקאסט</span>
          <input aria-label="שם הפודקאסט" dir="auto" maxLength={80} value={show.name} onChange={(e) => editShow({ name: e.target.value })} placeholder="לא חובה"
                 className="w-full rounded-md border border-ink-700 bg-ink-950 px-2 py-1" />
        </label>
        <label className="block"><span className="mb-0.5 block text-slate-300">נותני חסות</span>
          <textarea aria-label="נותני חסות" dir="auto" rows={3} value={show.sponsors} onChange={(e) => editShow({ sponsors: e.target.value })} placeholder="שם אחד בכל שורה"
                    className="w-full resize-y rounded-md border border-ink-700 bg-ink-950 px-2 py-1" />
        </label>
        {!only && <div className="space-y-1"><span className="block text-slate-300">אורך הפרק בפרויקטים חדשים</span>
          <EpisodeLength value={show.episode} onChange={(episode) => editShow({ episode })} />
        </div>}
      </div>
      <p className="text-[11px] text-slate-500">אחרי שינוי השם או נותני החסות, פרקים שכבר נבדקו יסומנו כלא מעודכנים. העריכה שלהם לא תימחק.</p>
      {!only && <div className="flex items-center gap-2">
        <Button onClick={saveShow} disabled={!parsed || !showDirty}>שמירת פרטי הפודקאסט</Button>
        {showSent && !showDirty && <span role="status" className="text-[11px] text-green-300">נשלח לשמירה</span>}
      </div>}
    </section>
  );
  if (only) return <div data-testid={`onboarding-${only}`}>{only === "show" ? showBlock : promptBlock}</div>;

  return (
    <Panel data-testid="editor-form" title={<>התאמה אישית של העורכת{name && <> · <Bidi>{name}</Bidi></>}</>} className="overflow-hidden">
      {promptBlock}

      {showBlock}

      <section data-testid="tech-strip" className="space-y-2 border-t border-ink-700 pt-3">
        <h3 className="text-[13px] font-semibold text-slate-100">מדדים טכניים</h3>
        <div className="grid gap-3 md:grid-cols-4">
          <NumberRange clamp label="אורך שורט" unit=" שניות" min={15} max={180} step={5} low={t.dur[0]} high={t.dur[1]}
                       onChange={(lo, hi) => { const l = Math.min(lo, 170); setTech("dur")([l, Math.max(hi, l + 10)]); }} />
          <NumberRange clamp label="כמות שורטס לפרק" min={1} max={20} low={t.count[0]} high={t.count[1]} onChange={(lo, hi) => setTech("count")([lo, Math.max(lo, hi)])} />
          <NumberField label="כמות רעיונות לכותרות פודקאסט" min={0} max={20} value={t.eps} onChange={setTech("eps")} />
          <NumberField label="כמות רעיונות לכותרות לכל שורט" min={0} max={10} value={t.sps} onChange={setTech("sps")} />
          <div className="space-y-1 text-[12px]">
            <div className="flex justify-between"><span className="text-slate-300">סף מיזוג שורטס חופפים</span><Bidi mono>{t.dedup}%</Bidi></div>
            <input aria-label="סף מיזוג שורטס חופפים" type="range" min={50} max={90} step={5} value={t.dedup} className="w-full accent-brand-500"
                   onChange={(e) => setTech("dedup")(Number(e.target.value))} />
            <div className="flex justify-between text-[11px] text-slate-500"><span>מאחד יותר</span><span>מאחד פחות</span></div>
          </div>
          <div className="space-y-1.5 text-[12px]">
            <div role="radiogroup" aria-label="דיוק תמלול מקומי" className="space-y-1">
              <span className="block text-slate-300">דיוק תמלול מקומי</span>
              <div className="flex gap-1">
                {BEAM.map(([v, label]) => (
                  <button key={v} type="button" role="radio" aria-checked={t.beam === v} onClick={() => setTech("beam")(v)}
                          className={`rounded-md border px-2.5 py-0.5 ${t.beam === v ? "border-brand-500 bg-brand-600 text-white" : "border-ink-700 bg-ink-800 text-slate-300 hover:bg-ink-750"}`}>{label}</button>
                ))}
              </div>
            </div>
            <label className="block"><span className="mb-0.5 block text-slate-400">מילות מפתח לתמלול</span>
              <input aria-label="מילות מפתח לתמלול" value={t.hot} onChange={(e) => setTech("hot")(e.target.value)} placeholder="שמות ומונחים, מופרדים בפסיק"
                     className="w-full rounded-md border border-ink-700 bg-ink-950 px-2 py-1" />
            </label>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button onClick={saveTech} disabled={!parsed || !techDirty}>שמירת המדדים</Button>
          {techSent && !techDirty && <span role="status" className="text-[11px] text-green-300">נשלח לשמירה</span>}
        </div>
      </section>
    </Panel>
  );
}
