import { useEffect, useRef, useState } from "react";

import { actions, intelligence, useApp } from "../../stores/app";
import { keyTierSuffix } from "../../stores/geminiKeys";
import type { StepRef } from "../../stores/onboarding";
import { ErrorBanner } from "../common/ErrorBanner";
import { Bidi, Button, Card, ItemIssues, PlatformBadge, SyncLive, type Platform } from "../common/ui";

const TABS = [
  { id: "youtube_style_guide", label: "מדריך סגנון יוטיוב" },
  { id: "tiktok_shorts_insights", label: "תובנות שורטס מטיקטוק" },
  { id: "editor_thinking_playbook", label: "מדריך חשיבה לעורך" },
  { id: "catalog", label: "סרטונים שנסרקו" },
] as const;

interface Src { url: string; platform: Platform; last_count: number; seen: number }
interface Item { id: string; platform: Platform; title: string; url: string; preview: string }

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("he-IL", { dateStyle: "short", timeStyle: "short" }) : "טרם סונכרן");

const pad = (n: number) => String(n).padStart(2, "0");
/** Epoch seconds -> `DD/MM/YYYY HH:MM` (local time). */
export const stamp = (sec: number | null | undefined) => {
  if (sec == null) return "";
  const d = new Date(sec * 1000);
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

async function copyText(text: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* fall through to the textarea fallback */ }
  try {
    const ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch { return false; }
}

function PreviewBar({ mtime, text, testId }: { mtime: number | null | undefined; text: string; testId: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const onCopy = async () => {
    if (!(await copyText(text))) return;
    setCopied(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div className="flex items-center justify-between gap-2 text-[11px] text-slate-500">
      <span data-testid={`${testId}-updated`}>{mtime != null ? `עודכן: ${stamp(mtime)}` : ""}</span>
      <Button variant="ghost" data-testid={`${testId}-copy`} disabled={!text} onClick={() => void onCopy()}>{copied ? "הועתק ✓" : "העתק"}</Button>
    </div>
  );
}

/** Settings: the learned channel style. Playlists -> incremental sync -> three read-only guides + the scraped items.
 *  `step` = shown in the first-run pop-up: only the playlists and the live sync. There the footer saves, syncs and waits; here a sync runs in the background. */
export function IntelligenceSection({ step }: { step?: StepRef } = {}) {
  const { intel, autoSetup, engine, budget } = useApp();
  const busy = intel.running || autoSetup.running;
  const [url, setUrl] = useState("");
  const [urlError, setUrlError] = useState<string | null>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const syncedFor = useRef<string | null>(null);         // pop-up: the playlists the last sync was asked for (a second click then moves on instead of syncing again)
  const [tab, setTab] = useState<(typeof TABS)[number]["id"] | null>(null);
  useEffect(() => { if (engine.health !== "down") void intelligence.status().catch(() => undefined); }, [engine.health]);
  const st = intel.status;
  const sources = (st?.sources ?? []) as unknown as Src[];
  const urls = sources.map((s) => s.url);
  const items = (intel.file && intel.file.name === "catalog" ? intel.file.items : []) as unknown as Item[];
  const open = (id: (typeof TABS)[number]["id"]) => { setTab(id); void intelligence.read(id); };
  const ready = (id: string) => id === "catalog" ? (st?.youtube_items ?? 0) + (st?.tiktok_items ?? 0) + (st?.instagram_items ?? 0) > 0 : !!st?.files.some((f) => (f as unknown as { name: string; exists: boolean }).name === id && (f as unknown as { exists: boolean }).exists);
  const firstReady = TABS.find((t) => ready(t.id))?.id ?? null;
  useEffect(() => { if (!step && tab === null && firstReady) open(firstReady); }, [tab, firstReady]);       // eslint-disable-line react-hooks/exhaustive-deps
  const statusStamp = st
    ? `${st.synced_at ?? ""}:${st.youtube_items}:${st.tiktok_items}:${st.instagram_items ?? 0}:${st.files.map((f) => `${(f as { name?: string }).name ?? ""}=${(f as { mtime?: number | null }).mtime ?? ""}`).join(",")}`
    : "";
  const prevStamp = useRef("");
  useEffect(() => {
    if (!statusStamp || busy) return;
    if (prevStamp.current && prevStamp.current !== statusStamp && tab !== null) {
      void intelligence.read(tab).catch(() => undefined);
    }
    prevStamp.current = statusStamp;
  }, [statusStamp, busy, tab]);
  /** The engine refuses the whole list for one bad address, so the saved list stays as it was and the reason is shown here. */
  const save = async (next: string[]) => {
    const err = await intelligence.save(next);
    setUrlError(err);
    return err;
  };
  const add = async () => {
    const typed = url.trim();
    if (!typed) return null;
    const err = await save([...urls, typed]);
    if (!err) setUrl((cur) => (cur.trim() === typed ? "" : cur));      // a refused address stays in the box to be fixed
    return err;
  };
  useEffect(() => {
    if (!step) return;
    step.current = { dirty: Boolean(url.trim()), save: async () => {
      if (await add()) return { ok: false, error: null };              // the reason is already next to the address
      if (!mounted.current) return { ok: true };                      // skipped or closed meanwhile: the address is saved, but no sync starts behind the user's back
      const list = JSON.stringify((useApp.getState().intel.status?.sources ?? []).map((s) => (s as unknown as Src).url));
      if (list === "[]") return { ok: true, empty: true };
      if (syncedFor.current === list) return { ok: true };
      syncedFor.current = list;
      await intelligence.sync(false);
      await intelligence.settled();
      const { done, error } = useApp.getState().intel;
      return done && !error && done.failed === 0 && done.warnings.length === 0 ? { ok: true } : { ok: false, error: null, canContinue: true };
    } };
  });
  const file = intel.file && intel.file.name === tab ? intel.file : null;
  const fileMtime = (file as unknown as { mtime?: number | null } | null)?.mtime ?? (st?.files.find((f) => (f as unknown as { name: string }).name === tab) as unknown as { mtime?: number | null } | undefined)?.mtime ?? null;
  const issues = intel.done?.item_issues ?? [];
  const noneRead = !!intel.done && intel.done.failed > 0 && intel.done.new === 0 && ((intel.done.listing_failed ?? 0) > 0 || issues.length === 0);      // a playlist failed: more than single videos
  const catalogText = items.map((i) => `${i.title || i.id}\n${i.url}`).join("\n\n");

  return (
    <Card className="space-y-4" data-testid="intelligence">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">למידת סגנון מהפלייליסטים (<Bidi>YouTube</Bidi> + <Bidi>TikTok</Bidi>)</h2>
        <span data-testid="intel-summary" className="text-[12px] text-slate-400">
          <Bidi>YouTube</Bidi>: <Bidi mono>{st?.youtube_items ?? 0}</Bidi> · <Bidi>TikTok</Bidi>: <Bidi mono>{st?.tiktok_items ?? 0}</Bidi>{(st?.instagram_items ?? 0) > 0 && <> · <Bidi>Instagram</Bidi>: <Bidi mono>{st?.instagram_items}</Bidi></>} · סונכרן לאחרונה: {when(st?.synced_at ?? null)}
        </span>
      </div>

      <ul className="space-y-1.5">
        {sources.map((s) => (
          <li key={s.url} className="flex items-center gap-2 rounded-md bg-ink-950 px-2.5 py-1.5 text-[12px] shadow-hair">
            <PlatformBadge platform={s.platform} />
            <span dir="ltr" className="min-w-0 flex-1 truncate font-mono text-slate-300" title={s.url}>{decodeURIComponent(s.url)}</span>
            <span className="text-slate-500"><Bidi mono>{s.seen}</Bidi>/<Bidi mono>{s.last_count}</Bidi></span>
            <Button variant="ghost" aria-label="הסר פלייליסט" disabled={busy} onClick={() => void save(urls.filter((u) => u !== s.url))}>✕</Button>
          </li>
        ))}
      </ul>
      <div className="flex gap-2">
        <input aria-label="כתובת פלייליסט" dir="ltr" placeholder="הדביקו כתובת של פלייליסט או סרטון בודד" value={url} onChange={(e) => { setUrl(e.target.value); setUrlError(null); }} onKeyDown={(e) => e.key === "Enter" && void add()} aria-invalid={!!urlError} className="min-w-0 flex-1 px-2 py-1.5 text-[13px]" />
        <Button variant="ghost" disabled={!url.trim() || busy} onClick={() => void add()}>הוסף פלייליסט</Button>
      </div>
      {urlError && <p role="alert" data-testid="playlist-url-error" className="text-[12px] text-red-300">{urlError}</p>}

      {!step && (
        <label className="flex flex-wrap items-center gap-2 text-[12px] text-slate-400">שפת הכתוביות
          <select aria-label="שפת הכתוביות" value={st?.subtitle_lang ?? "he"} disabled={busy || !st} onChange={(e) => void intelligence.setSubtitleLang(e.target.value as "he" | "en").then(setUrlError)} className="px-2 py-1 text-[12px]">
            <option value="he">עברית</option><option value="en">אנגלית</option>
          </select>
          <span className="text-slate-500">אחרי שינוי השפה, הכתוביות נאספות בסנכרון הבא.</span>
        </label>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {!step && <><Button glow disabled={busy || urls.length === 0} onClick={() => void intelligence.sync(false)}>בדוק וסנכרן סרטונים חדשים</Button>
        <Button variant="ghost" disabled={busy} onClick={() => void intelligence.sync(true)}>רענן תובנות</Button>
        <Button variant="ghost" disabled={busy || (st?.youtube_items ?? 0) + (st?.tiktok_items ?? 0) + (st?.instagram_items ?? 0) === 0} onClick={() => void intelligence.refreshMetrics()}>רענן מדדים לכל הסרטונים</Button>
        <Button variant="ghost" onClick={() => void intelligence.openFolder()} title={st?.dir || undefined}>פתח תיקיית תובנות</Button></>}
        {intel.running && <Button variant="ghost" onClick={() => void actions.cancel()}>ביטול</Button>}
        <span role="status" data-testid="intel-progress" className="text-[12px] text-slate-300">
          {intel.running ? (intel.text || "בודק פלייליסטים...") + (budget?.active_model && !intel.text.includes(budget.active_model) ? ` · ${budget.active_model}${keyTierSuffix(budget.active_key_tier, budget.active_key_label)}` : "") : intel.done ? intel.done.he_message : ""}
        </span>
      </div>
      {intel.running && intel.currentTitle && (intel.total ?? 0) > 0 && (
        <SyncLive testId="intel-sync-live" current={Math.min(intel.total ?? 0, (intel.index ?? 0) + 1)} total={intel.total ?? 0} title={intel.currentTitle} stage={intel.itemStage} percent={intel.itemPercent} model={intel.activeModel} />
      )}
      {intel.error && !intel.running && <ErrorBanner testId="intel-error" code={intel.error.code} message={intel.error.he_message} technical={intel.error.technical} onRetry={() => void intelligence.sync(false)} />}
      {intel.done && noneRead && !intel.running && (
        <ErrorBanner testId="intel-sync-failed" message={intel.done.he_message} technical={intel.done.errors?.length ? intel.done.errors.join("\n") : null} onRetry={() => void intelligence.sync(false)} />
      )}
      {intel.done && (issues.length > 0 || (intel.done.failed > 0 && intel.done.new > 0)) && !intel.running && (
        <div role="alert" data-testid="intel-sync-partial" className="space-y-2 rounded-md bg-yellow-500/10 p-2.5 text-[12px] text-yellow-200 shadow-hair">
          <p>{issues.length > 0 ? "⚠ חלק מהסרטונים לא נקראו במלואם. שאר הסרטונים נשמרו." : `⚠ ${intel.done.failed} סרטונים נכשלו בסנכרון.`}</p>
          {issues.length > 0 && <ItemIssues issues={issues} />}
          {!noneRead && intel.done.errors?.length ? (
            <details open={issues.length === 0 || (intel.done.listing_failed ?? 0) > 0}>
              <summary className="cursor-pointer">פרטים טכניים</summary>
              <pre dir="ltr" className="mt-1 max-h-24 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-yellow-100/90">{intel.done.errors.join("\n")}</pre>
            </details>
          ) : null}
        </div>
      )}
      {intel.done && intel.done.warnings.includes("E_BUDGET_CAP_REACHED") && !intel.running && <ErrorBanner testId="intel-budget" code="E_BUDGET_CAP_REACHED" message={step ? "הגעת לתקרת התקציב שהגדרת. אפשר להמשיך ולשנות אותה אחר כך בהגדרות." : "הגעת לתקרת התקציב שהגדרת. ניתן להגדיל או לאפס בכרטיס תקרת התקציב למעלה."} />}
      {intel.done && intel.done.warnings.includes("E_API_DAILY_QUOTA") && !intel.running && (
        <ErrorBanner testId="intel-quota" code="E_API_DAILY_QUOTA" message={step ? "מכסת Gemini היומית (או כל המודלים החינמיים) נוצלה. הסרטונים שנסרקו נשמרו. אפשר להמשיך ולהוסיף מפתח אחר בהגדרות." : "מכסת Gemini היומית (או כל המודלים החינמיים) נוצלה. הסרטונים שנסרקו נשמרו — הזינו מפתח API אחר למעלה ונסו שוב."} onRetry={() => void intelligence.sync(true)} />
      )}
      {intel.done && intel.done.warnings.includes("E_API_AUTH") && !intel.running && (
        <ErrorBanner testId="intel-auth" code="E_API_AUTH" message={step ? "מפתח ה-API של Gemini נדחה. הסרטונים שנסרקו נשמרו. אפשר להמשיך ולהחליף מפתח בהגדרות." : "מפתח ה-API של Gemini נדחה. הסרטונים שנסרקו נשמרו — בדקו או החליפו מפתח למעלה."} />
      )}
      {intel.done && intel.done.warnings.some((w) => !["E_BUDGET_CAP_REACHED", "E_API_DAILY_QUOTA", "E_API_AUTH"].includes(w)) && !intel.running && <p role="alert" className="text-[12px] text-yellow-200">⚠ חלק מהשלבים דולגו: ייתכן שחסר מפתח <Bidi>Gemini</Bidi> או שה-AI נכשל. הסרטונים שנסרקו נשמרו.</p>}

      {!step && <div role="tablist" aria-label="קבצי הלמידה" className="flex flex-wrap gap-1">
        {TABS.map((t) => (
          <button key={t.id} role="tab" type="button" aria-selected={tab === t.id} onClick={() => open(t.id)}
                  className={`inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-[12px] ${tab === t.id ? "bg-ink-750 text-slate-100 shadow-hair" : "text-slate-400 hover:text-slate-200"}`}>{t.label}{ready(t.id) && <span aria-hidden="true" title="מוכן" data-testid={`ready-${t.id}`} className="h-1.5 w-1.5 rounded-full bg-ok" />}</button>
        ))}
      </div>}
      {tab && <PreviewBar mtime={fileMtime} text={tab === "catalog" ? catalogText : file?.text ?? ""} testId="intel-preview" />}
      {tab && tab !== "catalog" && (
        <pre data-testid="intel-viewer" dir="rtl" tabIndex={0} aria-readonly="true" className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-ink-950 p-3 text-[13px] leading-relaxed text-slate-200 shadow-hair">
          {file ? file.text || "הקובץ ייווצר אחרי הסנכרון הראשון." : "טוען…"}
        </pre>
      )}
      {tab === "catalog" && (
        <ul data-testid="intel-catalog" className="max-h-80 space-y-1.5 overflow-auto">
          {items.length === 0 && <li className="text-[12px] text-slate-500">{file ? "עדיין לא נסרקו סרטונים." : "טוען…"}</li>}
          {items.map((i) => (
            <li key={`${i.platform}${i.id}`} className="space-y-0.5 rounded-md bg-ink-950 p-2 text-[12px] shadow-hair">
              <div className="flex items-center gap-2">
                <PlatformBadge platform={i.platform} />
                <a href={i.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate text-brand-400 hover:underline">{i.title || i.id}</a>
              </div>
              {i.preview && <p className="line-clamp-2 text-slate-400">{i.preview}</p>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
