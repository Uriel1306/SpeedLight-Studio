import { useEffect, useState } from "react";

import * as engine from "../engine";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { PerformanceChart } from "../components/learning/PerformanceChart";
import { Badge, Bidi, Button, Card, ConfirmDialog, Loading, PlatformBadge, StarRating, type Platform } from "../components/common/ui";
import { TranscriptModal } from "../components/learning/TranscriptModal";
import { actions, intelligence, learning, nav, useApp } from "../stores/app";

interface Row {
  id: string; platform: Platform; url: string; title: string; thumbnail_url: string | null; upload_date: string | null;
  duration_sec: number | null; view_count: number | null; like_count: number | null; comment_count: number | null; engagement_rate: number | null;
  ai_rating: number | null; ai_explanation: string | null; editor_rating: number | null; editor_note: string | null; is_new?: boolean | null;
  has_transcript?: boolean;
}
type Filter = "all" | Platform;
type Sort = "date" | "views" | "rating";

const num = (n: number | null) => (n === null || n === undefined ? "—" : n.toLocaleString("en-US"));
const date = (d: string | null) => (d && /^\d{8}$/.test(d) ? `${d.slice(6)}/${d.slice(4, 6)}/${d.slice(0, 4)}` : "—");
/** `MM:SS`, or `HH:MM:SS` from one hour up. */
export const durationText = (sec: number | null) => {
  if (sec === null || sec === undefined || sec < 0) return "";
  const s = Math.round(sec), h = Math.floor(s / 3600), p = (x: number) => String(x).padStart(2, "0");
  return h > 0 ? `${p(h)}:${p(Math.floor((s % 3600) / 60))}:${p(s % 60)}` : `${p(Math.floor(s / 60))}:${p(s % 60)}`;
};
const eff = (r: Row) => r.editor_rating ?? r.ai_rating ?? 0;
const pill = "inline-flex items-center gap-1 rounded-md bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-slate-400";

function Metric({ label, value }: { label: string; value: string }) {
  return <span className={pill}>{label} <Bidi mono><span className="tabular-nums text-slate-200">{value}</span></Bidi></span>;
}

const isDirectThumbUrl = (u: string) => /^(https?:|data:|blob:|asset:)/i.test(u);

function VideoRow({ r }: { r: Row }) {
  const [note, setNote] = useState(r.editor_note ?? "");
  const [thumbSrc, setThumbSrc] = useState<string | null>(() => (r.thumbnail_url && isDirectThumbUrl(r.thumbnail_url) ? r.thumbnail_url : null));
  const [thumbBroken, setThumbBroken] = useState(false);
  useEffect(() => { setNote(r.editor_note ?? ""); }, [r.editor_note]);
  useEffect(() => {
    let alive = true;
    setThumbBroken(false);
    if (!r.thumbnail_url) {
      setThumbSrc(null);
    } else if (isDirectThumbUrl(r.thumbnail_url)) {
      setThumbSrc(r.thumbnail_url);
    } else {
      setThumbSrc(null);
      void engine.fileUrl(r.thumbnail_url).then((u) => { if (alive) setThumbSrc(u); }).catch(() => { if (alive) setThumbBroken(true); });
    }
    return () => { alive = false; };
  }, [r.thumbnail_url]);
  const rating = eff(r);
  return (
    <li data-testid="learning-row" className="flex gap-3 rounded-lg bg-ink-800 p-3 shadow-hair">
      <a href={r.url} target="_blank" rel="noreferrer" aria-label={`פתח את הסרטון: ${r.title}`} className={`relative block shrink-0 overflow-hidden rounded-md bg-ink-950 ring-1 ring-white/10 ${r.platform === "youtube" ? "h-[72px] w-32" : "h-20 w-14"}`}>
        {thumbSrc && !thumbBroken
          ? <img src={thumbSrc} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setThumbBroken(true)} className="h-full w-full object-cover" />
          : <span aria-hidden="true" data-testid="thumb-fallback" className="flex h-full w-full items-center justify-center text-xl text-slate-600">▶</span>}
        {r.duration_sec !== null && r.duration_sec !== undefined && (
          <span data-testid="duration-badge" dir="ltr" className="absolute bottom-0.5 end-0.5 rounded bg-black/75 px-1 font-mono text-[10px] tabular-nums leading-4 text-slate-100">{durationText(r.duration_sec)}</span>
        )}
      </a>
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-center gap-2">
          <PlatformBadge platform={r.platform} />
          <h3 className="min-w-0 flex-1 truncate text-[14px] font-medium text-slate-100" title={r.title}>{r.title || r.id}</h3>
          <span className="text-[11px] text-slate-500"><Bidi mono>{date(r.upload_date)}</Bidi></span>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Metric label="צפיות" value={num(r.view_count)} />
          <Metric label="לייקים" value={num(r.like_count)} />
          <Metric label="תגובות" value={num(r.comment_count)} />
          <Metric label="אחוז מעורבות" value={r.engagement_rate === null ? "—" : `${(r.engagement_rate * 100).toFixed(1)}%`} />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StarRating label={`דירוג ${r.title || r.id}`} value={rating} onChange={(n) => void learning.rate(r.platform, r.id, { editor_rating: n })} />
          {r.editor_rating !== null && <Badge tone="ok" testId="editor-badge">נערך ע״י העורכת</Badge>}
          {r.editor_rating === null && r.ai_rating !== null && <span className="text-[11px] text-slate-500">דירוג <Bidi>AI</Bidi></span>}
          <span className="flex-1" />
          <Button variant={r.has_transcript ? "ghost" : "quiet"} aria-label={`כתוביות ${r.title || r.id}`} title={r.has_transcript ? undefined : "אין כתוביות שמורות לסרטון"}
                  onClick={() => void learning.openTranscript(r.platform, r.id, r.title || r.id)}>כתוביות</Button>
        </div>
        {r.ai_explanation && <p data-testid="ai-explanation" className="text-[12px] leading-relaxed text-slate-300">{r.ai_explanation}</p>}
        <textarea aria-label={`הערת העורכת ${r.title || r.id}`} rows={1} placeholder="ההערה שלי (נשמרת מיד)" value={note} maxLength={600}
                  onChange={(e) => setNote(e.target.value)} onBlur={() => note !== (r.editor_note ?? "") && void learning.rate(r.platform, r.id, { editor_note: note })}
                  className="w-full rounded-md border border-ink-700 bg-ink-950 px-2 py-1 text-[12px]" />
      </div>
    </li>
  );
}

/** מאגר למידה: the scraped channel catalog, read-only stats + the editor's own 1-5 rating / note per video (feeds the AI's contrastive examples). */
export function LearningHub() {
  const { learning: cat, intel, lastError, engine } = useApp();
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("date");
  const [showChart, setShowChart] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [alsoEditor, setAlsoEditor] = useState(false);
  useEffect(() => { if (engine.health !== "down") void learning.get().catch(() => undefined); }, [engine.health]);
  const items = ((cat?.items ?? []) as unknown as Row[]).filter((r) => filter === "all" || r.platform === filter);
  const sorted = [...items].sort((a, b) => sort === "views" ? (b.view_count ?? 0) - (a.view_count ?? 0) : sort === "rating" ? eff(b) - eff(a) : String(b.upload_date ?? "").localeCompare(String(a.upload_date ?? "")));
  const all = (cat?.items ?? []) as unknown as Row[];
  const ratable = all.filter((r) => r.platform !== "instagram");         // the AI rates YouTube and TikTok only
  const unrated = ratable.filter((r) => r.editor_rating == null && r.ai_rating == null);
  const waiting = unrated.filter((r) => r.is_new).length;                 // under 7 days old: the engine rates them once they mature
  const nothingToRate = all.length === (cat?.total ?? 0) && unrated.length > 0 && unrated.length === waiting;
  const allRated = all.length > ratable.length && unrated.length === 0;
  const FILTERS: [Filter, string][] = [["all", "הכול"], ["tiktok", "TikTok"], ["youtube", "YouTube"], ...((cat?.instagram ?? 0) > 0 ? [["instagram", "Instagram"] as [Filter, string]] : [])];
  const budgetHit = lastError?.code === "E_BUDGET_CAP_REACHED" || (!intel.running && intel.error?.code === "E_BUDGET_CAP_REACHED");
  const showIntelErr = Boolean(intel.error && !intel.running && intel.error.code !== "E_BUDGET_CAP_REACHED");

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-6" data-testid="learning-hub">
      <header className="space-y-3">
        <h1 className="text-2xl font-bold">מאגר למידה</h1>
        <p data-testid="learning-summary" className="text-[13px] text-slate-400">
          סה״כ סרטונים <Bidi mono>{cat?.total ?? 0}</Bidi> · <Bidi>TikTok</Bidi> <Bidi mono>{cat?.tiktok ?? 0}</Bidi> · <Bidi>YouTube</Bidi> <Bidi mono>{cat?.youtube ?? 0}</Bidi>{(cat?.instagram ?? 0) > 0 && <> · <Bidi>Instagram</Bidi> <Bidi mono>{cat?.instagram}</Bidi></>} · מדורגים <Bidi mono>{cat?.rated ?? 0}</Bidi>
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <div role="group" aria-label="סינון לפי פלטפורמה" className="inline-flex gap-1 rounded-lg bg-ink-950 p-1 shadow-hair">
            {FILTERS.map(([id, label]) => (
              <button key={id} type="button" aria-pressed={filter === id} onClick={() => setFilter(id)}
                      className={`h-7 rounded-md px-3 text-[13px] ${filter === id ? "bg-brand-500 text-white" : "text-slate-400 hover:text-slate-100"}`}>{id === "all" ? label : <Bidi>{label}</Bidi>}</button>
            ))}
          </div>
          <label className="flex items-center gap-2 text-[13px] text-slate-400">מיון
            <select aria-label="מיון" value={sort} onChange={(e) => setSort(e.target.value as Sort)} className="px-2 py-1 text-[13px]">
              <option value="date">תאריך</option><option value="views">צפיות</option><option value="rating">דירוג</option>
            </select>
          </label>
          <span className="flex-1" />
          {intel.running && <span role="status" data-testid="learning-progress" className="text-[12px] text-slate-300">{intel.text}</span>}
          <Button variant="ghost" disabled={intel.running || (cat?.total ?? 0) === 0} onClick={() => void intelligence.refreshMetrics()}>רענן מדדים לכל הסרטונים</Button>
          <Button variant="ghost" aria-pressed={showChart} onClick={() => setShowChart((v) => !v)}>{showChart ? "הסתר גרף" : "הצג גרף"}</Button>
          <Button variant="ghost" onClick={() => void intelligence.openFolder()}>פתח תיקיית מאגר</Button>
          <Button variant="ghost" disabled={intel.running || (cat?.total ?? 0) === 0} onClick={() => setConfirmReset(true)}>אפס דירוגי <Bidi>AI</Bidi></Button>
          <Button glow disabled={intel.running || (cat?.total ?? 0) === 0 || (cat?.rated ?? 0) >= (cat?.total ?? 0) || allRated || nothingToRate} title={nothingToRate ? `${waiting} סרטונים חדשים (פחות מ-7 ימים) ידורגו כשיתבגרו` : undefined} data-testid="ai-rate" onClick={() => void learning.aiRate()}>דרג ונתח עם <Bidi>AI</Bidi></Button>
        </div>
        {confirmReset && (
          <ConfirmDialog testId="reset-confirm" title="אפס דירוגי AI" confirmLabel="כן, אפס" onCancel={() => { setConfirmReset(false); setAlsoEditor(false); }}
            onConfirm={() => { void learning.resetAi(alsoEditor); setConfirmReset(false); setAlsoEditor(false); }}
            erase={<p>כל דירוגי ההסברים של ה-<Bidi>AI</Bidi>{alsoEditor ? ", וגם דירוגי והערות העורך" : ""}.</p>}
            keep={<p>המדדים, הכותרות, הצפיות, הקישורים והתמלולים{alsoEditor ? "" : ", ודירוגי העורך"}; מפתחות ה-API, התקרות ויומן ההוצאות.</p>}>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={alsoEditor} onChange={(e) => setAlsoEditor(e.target.checked)} />למחוק גם דירוגי והערות עורך</label>
          </ConfirmDialog>
        )}
      </header>

      {showChart && cat && items.length > 0 && <PerformanceChart rows={items} />}
      {budgetHit && <ErrorBanner testId="learning-budget" code="E_BUDGET_CAP_REACHED" message={lastError?.code === "E_BUDGET_CAP_REACHED" ? lastError.he_message : intel.error!.he_message} />}
      {showIntelErr && intel.error && (
        <ErrorBanner testId="learning-error" code={intel.error.code} message={intel.error.he_message} technical={intel.error.technical}
                     onRetry={() => void learning.aiRate()}>
          {["E_API_DAILY_QUOTA", "E_API_AUTH", "E_API_KEY_MISSING", "E_API_RATE_LIMIT", "E_BUDGET_CAP_REACHED"].includes(intel.error.code) && (
            <Button variant="ghost" onClick={() => { actions.dismissIntelError(); nav.go("settings"); }}>הגדרות מפתח API</Button>
          )}
          <Button variant="ghost" onClick={() => actions.dismissIntelError()}>סגור</Button>
        </ErrorBanner>
      )}
      {!cat ? <Loading label="טוען את מאגר הלמידה"><div className="h-24" /></Loading>
        : sorted.length === 0 ? <Card className="text-[13px] text-slate-400">אין עדיין סרטונים במאגר. סנכרנו פלייליסטים במסך ההגדרות (למידת סגנון).</Card>
        : <ul data-testid="learning-list" className="space-y-2.5">{sorted.map((r) => <VideoRow key={`${r.platform}:${r.id}`} r={r} />)}</ul>}
      <TranscriptModal />
    </div>
  );
}
