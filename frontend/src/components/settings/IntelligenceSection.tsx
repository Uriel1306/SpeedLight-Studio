import { useEffect, useState } from "react";

import { actions, intelligence, useApp } from "../../stores/app";
import { ErrorBanner } from "../common/ErrorBanner";
import { Badge, Bidi, Button, Card } from "../common/ui";

const TABS = [
  { id: "youtube_style_guide", label: "מדריך סגנון יוטיוב" },
  { id: "tiktok_shorts_insights", label: "תובנות שורטס מטיקטוק" },
  { id: "editor_thinking_playbook", label: "מדריך חשיבה לעורך" },
  { id: "catalog", label: "סרטונים שנסרקו" },
] as const;

interface Src { url: string; platform: "youtube" | "tiktok"; last_count: number; seen: number }
interface Item { id: string; platform: "youtube" | "tiktok"; title: string; url: string; preview: string }

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("he-IL", { dateStyle: "short", timeStyle: "short" }) : "טרם סונכרן");

/** Settings: the learned channel style. Playlists -> incremental sync -> three read-only guides + the scraped items. */
export function IntelligenceSection() {
  const { intel } = useApp();
  const [url, setUrl] = useState("");
  const [tab, setTab] = useState<(typeof TABS)[number]["id"] | null>(null);
  useEffect(() => { void intelligence.status(); }, []);
  const st = intel.status;
  const sources = (st?.sources ?? []) as unknown as Src[];
  const urls = sources.map((s) => s.url);
  const items = (intel.file && intel.file.name === "catalog" ? intel.file.items : []) as unknown as Item[];
  const open = (id: (typeof TABS)[number]["id"]) => { setTab(id); void intelligence.read(id); };
  const ready = (id: string) => id === "catalog" ? (st?.youtube_items ?? 0) + (st?.tiktok_items ?? 0) > 0 : !!st?.files.some((f) => (f as unknown as { name: string; exists: boolean }).name === id && (f as unknown as { exists: boolean }).exists);
  const anyReady = TABS.some((t) => ready(t.id));
  useEffect(() => { if (tab === null && anyReady) open("youtube_style_guide"); }, [anyReady]);       // eslint-disable-line react-hooks/exhaustive-deps
  const add = () => { if (url.trim()) { void intelligence.save([...urls, url.trim()]); setUrl(""); } };
  const file = intel.file && intel.file.name === tab ? intel.file : null;

  return (
    <Card className="space-y-4" data-testid="intelligence">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">למידת סגנון מהפלייליסטים (<Bidi>YouTube</Bidi> + <Bidi>TikTok</Bidi>)</h2>
        <span data-testid="intel-summary" className="text-[12px] text-slate-400">
          <Bidi>YouTube</Bidi>: <Bidi mono>{st?.youtube_items ?? 0}</Bidi> · <Bidi>TikTok</Bidi>: <Bidi mono>{st?.tiktok_items ?? 0}</Bidi> · סונכרן לאחרונה: {when(st?.synced_at ?? null)}
        </span>
      </div>

      <ul className="space-y-1.5">
        {sources.map((s) => (
          <li key={s.url} className="flex items-center gap-2 rounded-md bg-ink-950 px-2.5 py-1.5 text-[12px] shadow-hair">
            <Badge tone={s.platform === "youtube" ? "info" : "warn"}>{s.platform === "youtube" ? <Bidi>YouTube</Bidi> : <Bidi>TikTok</Bidi>}</Badge>
            <span dir="ltr" className="min-w-0 flex-1 truncate font-mono text-slate-300" title={s.url}>{decodeURIComponent(s.url)}</span>
            <span className="text-slate-500"><Bidi mono>{s.seen}</Bidi>/<Bidi mono>{s.last_count}</Bidi></span>
            <Button variant="ghost" aria-label="הסר פלייליסט" disabled={intel.running} onClick={() => void intelligence.save(urls.filter((u) => u !== s.url))}>✕</Button>
          </li>
        ))}
      </ul>
      <div className="flex gap-2">
        <input aria-label="כתובת פלייליסט" dir="ltr" placeholder="הדביקו כתובת פלייליסט" value={url} onChange={(e) => setUrl(e.target.value)} onKeyDown={(e) => e.key === "Enter" && add()} className="min-w-0 flex-1 px-2 py-1.5 text-[13px]" />
        <Button variant="ghost" disabled={!url.trim() || intel.running} onClick={add}>הוסף פלייליסט</Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button glow disabled={intel.running || urls.length === 0} onClick={() => void intelligence.sync(false)}>בדוק וסנכרן סרטונים חדשים</Button>
        <Button variant="ghost" disabled={intel.running} onClick={() => void intelligence.sync(true)}>רענן תובנות</Button>
        <Button variant="ghost" disabled={intel.running || (st?.youtube_items ?? 0) + (st?.tiktok_items ?? 0) === 0} onClick={() => void intelligence.refreshMetrics()}>רענן מדדים לכל הסרטונים</Button>
        <Button variant="ghost" onClick={() => void intelligence.openFolder()} title={st?.dir || undefined}>פתח תיקיית תובנות</Button>
        {intel.running && <Button variant="ghost" onClick={() => void actions.cancel()}>ביטול</Button>}
        <span role="status" data-testid="intel-progress" className="text-[12px] text-slate-300">
          {intel.running ? (intel.text || "בודק פלייליסטים...") : intel.done ? intel.done.he_message : ""}
        </span>
      </div>
      {intel.done && intel.done.warnings.includes("E_BUDGET_CAP_REACHED") && !intel.running && <ErrorBanner testId="intel-budget" code="E_BUDGET_CAP_REACHED" message="הגעת לתקרת התקציב שהגדרת. ניתן להגדיל או לאפס בכרטיס תקרת התקציב למעלה." />}
      {intel.done && intel.done.warnings.some((w) => w !== "E_BUDGET_CAP_REACHED") && !intel.running && <p role="alert" className="text-[12px] text-yellow-200">⚠ חלק מהשלבים דולגו: ייתכן שחסר מפתח <Bidi>Gemini</Bidi> או שה-AI נכשל. הסרטונים שנסרקו נשמרו.</p>}

      <div role="tablist" aria-label="קבצי הלמידה" className="flex flex-wrap gap-1">
        {TABS.map((t) => (
          <button key={t.id} role="tab" type="button" aria-selected={tab === t.id} onClick={() => open(t.id)}
                  className={`inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-[12px] ${tab === t.id ? "bg-ink-750 text-slate-100 shadow-hair" : "text-slate-400 hover:text-slate-200"}`}>{t.label}{ready(t.id) && <span aria-hidden="true" title="מוכן" data-testid={`ready-${t.id}`} className="h-1.5 w-1.5 rounded-full bg-ok" />}</button>
        ))}
      </div>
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
                <Badge tone={i.platform === "youtube" ? "info" : "warn"}>{i.platform === "youtube" ? <Bidi>YouTube</Bidi> : <Bidi>TikTok</Bidi>}</Badge>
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
