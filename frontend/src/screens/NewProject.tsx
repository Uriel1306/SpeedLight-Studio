import { useEffect, useState } from "react";

import { EpisodeLength } from "../components/common/EpisodeLength";
import { Badge, Bidi, Button, Card, Loading, NumberField, NumberRange, Progress, Skeleton } from "../components/common/ui";
import { ExamplePicker } from "../components/settings/ExamplePicker";
import { ModelPicker } from "../components/settings/ModelPicker";
import { codeText, formatBytes } from "../i18n/he";
import { isUrlSource, validateYoutubeVideoUrl } from "../lib/youtube";
import { actions, nav, useApp } from "../stores/app";
import defaults from "../types/generated/decisionDefaults.json";

const fileName = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() ?? p;
const stem = (p: string) => fileName(p).replace(/\.[^.]+$/, "").replace(/[_]+/g, " ").trim().slice(0, 80);
const unquote = (s: string) => s.trim().replace(/^"(.*)"$/, "$1");

const STEP_HE = { creating: "יוצר את תיקיית הפרויקט…", copying: "מעתיק את הווידאו לתיקיית הפרויקט…", starting: "מתחיל את העיבוד…" } as const;

/** "+ פתיחת פרויקט חדש": one screen from a raw video to a running AI auto-edit + Shorts job. */
export function NewProject() {
  const { workspace, choices, keys, engine, persona, launch, inputCopy } = useApp();
  const [sourceMode, setSourceMode] = useState<"file" | "youtube">(() => (launch && isUrlSource(launch.source) ? "youtube" : "file"));
  const [source, setSource] = useState(() => launch?.source ?? "");
  const [typed, setTyped] = useState(() => (launch && !isUrlSource(launch.source) ? launch.source : ""));
  const [ytInput, setYtInput] = useState(() => (launch && isUrlSource(launch.source) ? launch.source : ""));
  const [urlError, setUrlError] = useState<string | null>(null);
  const [name, setName] = useState(() => launch?.name ?? "");
  const [nameTouched, setNameTouched] = useState(() => Boolean(launch?.name));
  const [selected, setSelected] = useState<string[] | null>(() => launch?.selected ?? null);         // null = every library example (the default)
  const [promptOpen, setPromptOpen] = useState(false);
  const [drawer, setDrawer] = useState(false);
  useEffect(() => { if (!persona) void actions.send({ type: "get_persona", scope: "app" } as never).catch(() => undefined); }, [persona]);

  const choose = (raw: string) => {
    const p = unquote(raw);
    if (!p) return;
    if (sourceMode === "youtube" || isUrlSource(p)) {
      const check = validateYoutubeVideoUrl(p);
      if (!check.ok) {
        setUrlError(check.error);
        setSource("");
        return;
      }
      setUrlError(null);
      setSource(check.url);
      if (!nameTouched) setName(`פרק ${check.id}`);
      return;
    }
    setUrlError(null);
    setSource(p);
    if (!nameTouched) setName(stem(p));
  };
  const pick = async () => {
    const r = await actions.pickNative<string[] | string | null>("pick_videos");
    const first = Array.isArray(r) ? r[0] : r;
    if (first) choose(first);
  };
  const prompt = String(((persona as { parsed?: Record<string, unknown> } | null)?.parsed ?? {})["editor_prompt"] ?? "");
  const busy = launch !== null && launch.step !== "failed";
  const isDownloading = launch?.step === "copying" && (inputCopy?.phase === "download" || isUrlSource(launch.source));
  const pct = inputCopy && inputCopy.total > 0 ? Math.min(100, Math.max(0, (inputCopy.copied / inputCopy.total) * 100)) : 0;
  const blocker = engine.health !== "ready" ? "המנוע עדיין לא מחובר"
    : !workspace.path ? "בחרו קודם תיקיית עבודה במסך הפרויקטים"
    : !source ? "בחרו קובץ וידאו או קישור YouTube"
    : !name.trim() ? "תנו שם לפרויקט"
    : !keys[choices.provider] ? codeText("E_API_KEY_MISSING") : null;

  return (
    <div className="mx-auto max-w-5xl space-y-5 p-6">
      <header className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-[22px] font-semibold">פרויקט חדש</h1>
          <p className="mt-1 text-[13px] text-slate-400">עריכה אוטומטית עם בינה מלאכותית והפקת שורטס. לפני הייצוא הסופי תבדקו ותאשרו את העריכה.</p>
        </div>
        <Button variant="ghost" onClick={() => nav.go("hub")} disabled={busy}>חזרה לפרויקטים</Button>
      </header>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <div className="space-y-5">
          <Card className="space-y-3" data-testid="new-video">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[15px] font-semibold">1. וידאו הפרק</h2>
              <div role="tablist" aria-label="מקור הווידאו" className="flex gap-1 rounded-md bg-ink-950 p-1 shadow-hair">
                <button type="button" role="tab" aria-selected={sourceMode === "file"} disabled={busy}
                        onClick={() => { setSourceMode("file"); setUrlError(null); }}
                        className={`rounded px-2.5 py-1 text-[12px] ${sourceMode === "file" ? "bg-ink-750 text-slate-100" : "text-slate-400 hover:text-slate-200"}`}>קובץ מהמחשב</button>
                <button type="button" role="tab" aria-selected={sourceMode === "youtube"} disabled={busy}
                        onClick={() => { setSourceMode("youtube"); setUrlError(null); }}
                        className={`rounded px-2.5 py-1 text-[12px] ${sourceMode === "youtube" ? "bg-ink-750 text-slate-100" : "text-slate-400 hover:text-slate-200"}`}>קישור <Bidi>YouTube</Bidi></button>
              </div>
            </div>
            {sourceMode === "file" ? (
              <>
                <button type="button" onClick={() => void pick()} disabled={busy} aria-label={source ? "החלפת קובץ הווידאו" : "בחירת קובץ וידאו מהמחשב"}
                        className="group flex w-full flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-white/[0.12] bg-ink-950/60 px-4 py-8 text-center hover:border-brand-400/60 hover:bg-ink-950 disabled:opacity-50">
                  <svg aria-hidden="true" width="40" height="40" viewBox="0 0 40 40"><rect x="4" y="9" width="32" height="22" rx="4" fill="none" stroke="#5B9BFF" strokeWidth="1.5" /><path d="M17 15 L25 20 L17 25 Z" fill="#5B9BFF" /></svg>
                  <span className="text-[14px] font-medium text-slate-100">{source ? "החלפת קובץ הווידאו" : "בחירת קובץ וידאו מהמחשב"}</span>
                  <span className="text-[12px] text-slate-500">מכל תיקייה או כונן. הקובץ יועתק אוטומטית לתיקיית input של הפרויקט, והמקור לא משתנה.</span>
                </button>
                <div className="flex items-center gap-2">
                  <input aria-label="נתיב לקובץ וידאו" dir="ltr" value={typed} disabled={busy} onChange={(e) => setTyped(e.target.value)} placeholder="או הדביקו נתיב מלא לקובץ"
                         onKeyDown={(e) => { if (e.key === "Enter") { choose(typed); setTyped(""); } }} className="min-w-0 flex-1 px-2.5 py-1.5 font-mono text-[12px]" />
                  <Button variant="ghost" disabled={busy || !typed.trim()} onClick={() => { choose(typed); setTyped(""); }}>הוספה</Button>
                </div>
              </>
            ) : (
              <div className="space-y-2 rounded-xl border border-white/[0.08] bg-ink-950/60 p-4">
                <div className="flex items-center gap-2">
                  <input aria-label="קישור לסרטון YouTube" dir="ltr" value={ytInput} disabled={busy} onChange={(e) => { setYtInput(e.target.value); setUrlError(null); }}
                         placeholder="הדביקו קישור לסרטון YouTube"
                         onKeyDown={(e) => { if (e.key === "Enter") choose(ytInput); }} className="min-w-0 flex-1 px-2.5 py-1.5 font-mono text-[12px]" />
                  <Button variant="ghost" disabled={busy || !ytInput.trim()} onClick={() => choose(ytInput)}>אישור</Button>
                </div>
                <p className="text-[12px] text-slate-500">אפשר להדביק גם קישור מתוך פלייליסט — יירד רק הסרטון הבודד כקובץ <Bidi>MP4</Bidi> לתיקיית הפרויקט.</p>
              </div>
            )}
            {urlError && <p role="alert" data-testid="youtube-url-error" className="text-[12px] text-red-300">{urlError}</p>}
            {source && (
              <p data-testid="chosen-video" className="flex items-center gap-2 rounded-md bg-ink-800 px-3 py-2 text-[12px] shadow-hair">
                <Badge tone={isUrlSource(source) ? "warn" : "info"}>{isUrlSource(source) ? <Bidi>YouTube</Bidi> : "וידאו"}</Badge>
                <Bidi mono><span className="truncate">{isUrlSource(source) ? source : fileName(source)}</span></Bidi>
              </p>
            )}
            <label className="block space-y-1">
              <span className="text-[12px] text-slate-300">שם הפרויקט</span>
              <input aria-label="שם הפרויקט" value={name} maxLength={80} disabled={busy} placeholder="למשל: פרק 81"
                     onChange={(e) => { setName(e.target.value); setNameTouched(true); }} className="w-full px-2.5 py-1.5" />
            </label>
          </Card>

          <Card className="space-y-3" data-testid="new-prompt">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-[15px] font-semibold">2. הפרומפט של העורכת</h2>
              <Button variant="quiet" onClick={() => nav.go("settings")} disabled={busy}>עריכה בהגדרות</Button>
            </div>
            {!persona ? <Loading label="טוען את הפרומפט"><Skeleton lines={4} /></Loading> : prompt ? (
              <>
                <pre dir="auto" data-testid="prompt-preview" className={`whitespace-pre-wrap rounded-md bg-ink-950/70 p-3 font-sans text-[12px] leading-relaxed text-slate-300 shadow-hair ${promptOpen ? "max-h-96 overflow-auto" : "line-clamp-4"}`}>{prompt}</pre>
                <button className="text-[12px] text-brand-400 hover:underline" aria-expanded={promptOpen} onClick={() => setPromptOpen(!promptOpen)}>{promptOpen ? "הצג פחות ▴" : "הצג את כל הפרומפט ▾"}</button>
              </>
            ) : <p className="text-[12px] text-slate-500">עדיין לא נשמר פרומפט מכויל. העורכת תעבוד עם ברירת המחדל.</p>}
          </Card>
        </div>

        <div className="space-y-5">
          <Card className="space-y-3" data-testid="new-episode">
            <h2 className="text-[15px] font-semibold">אורך הפרק הסופי</h2>
            <EpisodeLength value={choices.episode} disabled={busy} onChange={(episode) => actions.setChoices({ episode })} />
          </Card>
          <Card className="space-y-4" data-testid="new-shorts">
            <label className="flex items-center gap-2 text-[15px] font-semibold">
              <input type="checkbox" checked={choices.shortsOn} disabled={busy} onChange={(e) => actions.setChoices({ shortsOn: e.target.checked })} />
              3. הפקת שורטס
            </label>
            {choices.shortsOn && (
              <>
                <div className="grid gap-4 sm:grid-cols-2">
                  <NumberRange label="כמות שורטס לפרק" min={1} max={20} low={choices.shorts.min_count} high={choices.shorts.max_count}
                               onChange={(lo, hi) => actions.setChoices({ shorts: { ...choices.shorts, min_count: lo, max_count: hi } })} />
                  <NumberRange label="אורך שורט" unit=" שניות" min={15} max={180} step={5} low={choices.shorts.min_duration_sec} high={choices.shorts.max_duration_sec}
                               onChange={(lo, hi) => hi - lo >= 10 && actions.setChoices({ shorts: { ...choices.shorts, min_duration_sec: lo, max_duration_sec: hi } })} />
                  <NumberField label="כמות רעיונות לכותרות פודקאסט" min={0} max={20} value={choices.shorts.episode_title_ideas_count ?? defaults.shorts.episode_title_ideas_count}
                               onChange={(v) => actions.setChoices({ shorts: { ...choices.shorts, episode_title_ideas_count: v } })} />
                  <NumberField label="כמות רעיונות לכותרות לכל שורט" min={0} max={10} value={choices.shorts.short_title_ideas_count ?? defaults.shorts.short_title_ideas_count}
                               onChange={(v) => actions.setChoices({ shorts: { ...choices.shorts, short_title_ideas_count: v } })} />
                </div>
                <ExamplePicker selected={selected} onSelect={setSelected} defaultOpen />
              </>
            )}
            <div className="border-t border-white/[0.05] pt-3">
              <button className="text-[13px] text-brand-400 hover:underline" aria-expanded={drawer} onClick={() => setDrawer(!drawer)}>
                מפתח ומודל AI {drawer ? "▴" : "▾"} {!keys[choices.provider] && <Badge tone="warn">חסר מפתח</Badge>}
              </button>
              {drawer && <div className="mt-3"><ModelPicker /></div>}
            </div>
          </Card>
        </div>
      </div>

      <div className="sticky bottom-0 z-10 flex flex-wrap items-center justify-between gap-4 rounded-lg bg-ink-900/95 p-4 shadow-elev-3 backdrop-blur">
        <div className="min-w-0 flex-1 space-y-1.5" aria-live="polite">
          {launch && launch.step !== "failed" ? (
            <div role="status" data-testid="launch-progress" className="space-y-1.5">
              <p className="text-[13px] text-slate-200">{isDownloading ? "מוריד את הווידאו מ-YouTube…" : STEP_HE[launch.step]}</p>
              {launch.step === "copying" && inputCopy && (
                inputCopy.total > 0 ? (
                  <>
                    <Progress percent={pct} />
                    <p className="text-[11px] text-slate-500"><Bidi mono>{formatBytes(inputCopy.copied)} / {formatBytes(inputCopy.total)}</Bidi></p>
                  </>
                ) : (
                  <p className="text-[11px] text-slate-400">{isDownloading ? "מתחבר ל-YouTube ומוריד את הווידאו…" : ""}</p>
                )
              )}
            </div>
          ) : launch?.step === "failed" ? (
            <p role="alert" data-testid="launch-error" className="text-[13px] text-red-300">לא ניתן להתחיל: {launch.error}</p>
          ) : (
            <p data-testid="readiness" className={blocker ? "text-[13px] text-slate-400" : "text-[13px] text-green-300"}>{blocker ? `🔴 ${blocker}` : "🟢 הכול מוכן"}</p>
          )}
        </div>
        <div className="flex gap-2">
          {launch?.step === "copying" && <Button variant="ghost" onClick={() => void actions.cancel()}>ביטול</Button>}
          <Button glow disabled={busy || blocker !== null} onClick={() => void actions.launchProject({ name, source, selected })}>צור והתחל עיבוד</Button>
        </div>
      </div>
    </div>
  );
}
