import { ReadOnlyFileViewer } from "../components/hub/ReadOnlyFileViewer";
import { useState } from "react";

import { EpisodeLength } from "../components/common/EpisodeLength";
import { Badge, Bidi, Button, Card, NumberField, NumberRange, Progress } from "../components/common/ui";
import { ExamplePicker } from "../components/settings/ExamplePicker";
import { ModelPicker } from "../components/settings/ModelPicker";
import { formatBytes } from "../i18n/he";
import { isUrlSource, validateYoutubeVideoUrl } from "../lib/youtube";
import { actions, nav, useApp } from "../stores/app";
import defaults from "../types/generated/decisionDefaults.json";
import { readiness } from "../stores/readiness";

/** One flow, no mode switches: AI auto-edit + Shorts, cloud allowed, a human review before the final export. */
export function Setup() {
  const { currentDir, projects, choices, inheritedFrom, keys, engine, inputCopy } = useApp();
  const [drawer, setDrawer] = useState(false);
  const [typed, setTyped] = useState("");
  const [urlError, setUrlError] = useState<string | null>(null);
  const p = projects.find((x) => x.dir === currentDir) ?? null;
  const light = readiness({ summary: p, choices, keys, engineReady: engine.health === "ready", reportRequired: false, missingAssets: p?.missing_assets ?? [] });
  const videos = p?.inputs.filter((i) => i.kind === "video") ?? [];
  const copying = inputCopy !== null;
  const pct = inputCopy && inputCopy.total > 0 ? Math.min(100, Math.max(0, (inputCopy.copied / inputCopy.total) * 100)) : 0;
  const addTyped = () => {
    const raw = typed.trim().replace(/^"(.*)"$/, "$1");
    if (!raw) return;
    if (isUrlSource(raw)) {
      const check = validateYoutubeVideoUrl(raw);
      if (!check.ok) {
        setUrlError(check.error);
        return;
      }
      setUrlError(null);
      void actions.importVideo(check.url);
      setTyped("");
      return;
    }
    setUrlError(null);
    void actions.importVideo(raw);
    setTyped("");
  };
  const startButton = <Button disabled={!light.ok || copying} onClick={() => void actions.start()}>התחלת עיבוד</Button>;      // rendered twice: header end + bottom bar
  return (
    <div className="mx-auto max-w-4xl space-y-5 p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">הגדרת פרק: <Bidi>{p?.display_name ?? ""}</Bidi></h1>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" onClick={() => nav.go("hub")}>חזרה לפרויקטים</Button>
          {startButton}
        </div>
      </header>
      {inheritedFrom && <p data-testid="inherited" className="rounded-lg bg-blue-900/40 px-3 py-2 text-sm text-blue-200">ההגדרות הועתקו מהפרויקט האחרון: «<Bidi>{inheritedFrom}</Bidi>». אפשר לשנות כל דבר.</p>}
      <p className="text-sm text-slate-400">עריכה אוטומטית עם בינה מלאכותית והפקת שורטס. לפני הייצוא הסופי תתבקשו לבדוק ולאשר את העריכה.</p>

      {p && !p.allow_cloud && (
        <div role="alert" data-testid="offline-banner" className="flex items-center justify-between gap-3 rounded-lg border border-yellow-900 bg-yellow-950 px-3 py-2 text-sm text-yellow-200">
          <span>בפרויקט הזה הוגדר בעבר מצב אופליין מלא, ולכן שום דבר לא נשלח ל-AI. העריכה האוטומטית והשורטס דורשים שליחת טקסט התמלול (בלבד) לספק ה-AI.</span>
          <Button onClick={() => void actions.allowCloud()}>אישור שליחת טקסט ל-AI</Button>
        </div>
      )}

      <Card className="space-y-3">
        <h2 className="font-semibold">וידאו הפרק</h2>
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => { setUrlError(null); void actions.pickVideo(); }} disabled={copying}>בחירת קובץ וידאו מהמחשב</Button>
          <span className="text-[12px] text-slate-500">או הדביקו נתיב / קישור <Bidi>YouTube</Bidi>:</span>
          <input aria-label="נתיב לקובץ וידאו" dir="ltr" value={typed} disabled={copying} onChange={(e) => { setTyped(e.target.value); setUrlError(null); }}
                 onKeyDown={(e) => { if (e.key === "Enter") addTyped(); }} placeholder="נתיב מלא לקובץ או קישור YouTube"
                 className="min-w-60 flex-1 rounded-md border border-ink-700 bg-ink-950 px-2 py-1 font-mono text-[12px]" />
          <Button variant="ghost" onClick={addTyped} disabled={copying || !typed.trim()}>הוספה</Button>
        </div>
        {urlError && <p role="alert" data-testid="setup-url-error" className="text-[12px] text-red-300">{urlError}</p>}
        <p className="text-[12px] text-slate-500">אפשר לבחור קובץ מכל תיקייה או להדביק קישור לסרטון <Bidi>YouTube</Bidi> בודד. הקובץ יישמר בתיקיית input של הפרויקט.</p>
        {inputCopy && (
          <div role="status" aria-live="polite" data-testid="copy-progress" className="space-y-1.5 rounded-lg border border-ink-700 bg-ink-950 p-3 text-sm">
            <div className="flex items-center justify-between gap-2">
              <span>{inputCopy.phase === "download" ? <>מוריד את <Bidi mono>{inputCopy.name || "הסרטון"}</Bidi> מ-<Bidi>YouTube</Bidi>…</> : <>מעתיק את <Bidi mono>{inputCopy.name || "הקובץ"}</Bidi> לתיקיית הפרויקט…</>}</span>
              <Button variant="ghost" onClick={() => void actions.cancel()}>ביטול</Button>
            </div>
            {inputCopy.total > 0 ? (
              <>
                <Progress percent={pct} />
                <p className="text-[12px] text-slate-400"><Bidi mono>{formatBytes(inputCopy.copied)} / {formatBytes(inputCopy.total)}</Bidi> ({Math.round(pct)}%)</p>
              </>
            ) : (
              <p className="text-[12px] text-slate-400">{inputCopy.phase === "download" ? "מתחבר ל-YouTube ומוריד את הווידאו…" : ""}</p>
            )}
          </div>
        )}
        {videos.length === 0 && !copying && <p className="text-sm text-red-300">עדיין לא נבחר וידאו. בחרו קובץ כדי להמשיך.</p>}
        <ul className="space-y-1 text-sm">
          {p?.inputs.filter((f) => f.kind === "video" || f.kind === "audio").map((f) => (
            <li key={f.path} className="flex items-center gap-2">
              <Badge tone={f.kind === "video" ? "info" : "neutral"}>{f.kind === "video" ? "וידאו" : "אודיו"}</Badge>
              <Bidi mono>{f.name}</Bidi>
              {!f.settled && <Badge tone="warn">עדיין מועתק</Badge>}
            </li>
          ))}
        </ul>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">אורך הפרק הסופי</h2>
        <EpisodeLength value={choices.episode} onChange={(episode) => actions.setChoices({ episode })} sourceSec={videos.length === 1 ? videos[0]!.duration_sec ?? null : null} />
      </Card>

      <Card className="space-y-3">
        <label className="flex items-center gap-2 font-semibold">
          <input type="checkbox" checked={choices.shortsOn} onChange={(e) => actions.setChoices({ shortsOn: e.target.checked })} />
          הפקת קליפים קצרים (שורטס)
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
            {p && <ExamplePicker projectDir={p.dir} selected={p.selected_short_example_ids} />}
          </>
        )}
        <div className="border-t border-ink-700 pt-3">
          <button className="text-sm text-brand-400 hover:underline" aria-expanded={drawer} onClick={() => setDrawer(!drawer)}>
            מפתח ומודל AI {drawer ? "▴" : "▾"} {!keys[choices.provider] && <Badge tone="warn">חסר מפתח</Badge>}
          </button>
          {drawer && <div className="mt-3"><ModelPicker /></div>}
        </div>
      </Card>

      <div data-testid="setup-actions" className="sticky bottom-0 flex items-center justify-between gap-4 rounded-lg border border-ink-700 bg-ink-900 p-4">
        <p data-testid="readiness" aria-live="polite" className={light.ok && !copying ? "text-green-300" : "text-red-300"}>{copying ? (inputCopy?.phase === "download" ? "🔴 מוריד את הווידאו מ-YouTube. המתינו לסיום" : "🔴 הקובץ עדיין מועתק. המתינו לסיום") : light.message}</p>
        {startButton}
      </div>
      <ReadOnlyFileViewer />
    </div>
  );
}
