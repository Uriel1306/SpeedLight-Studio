import { useState } from "react";

import { codeText, formatBytes, OUTPUT_HE, STAGE_HE } from "../../i18n/he";
import { actions, nav, useApp } from "../../stores/app";
import type { ProjectSummary } from "../../types/protocol";
import { STAGES } from "../../types/protocol";
import { inProject, Thumb } from "../common/Thumb";
import { Badge, Bidi, Button, ConfirmDialog, Progress } from "../common/ui";
import { MoreShortsPanel } from "./MoreShortsPanel";
import type { PlayTarget } from "./OutputPlayer";

const STAGE_TEXT: Record<string, { text: string; tone: "neutral" | "ok" | "warn" | "bad" | "info" }> = {
  awaiting_input: { text: "ממתין לקבצים", tone: "neutral" }, ready: { text: "מוכן להרצה", tone: "info" }, running: { text: "בעיבוד", tone: "info" },
  awaiting_review: { text: "ממתין לבדיקה", tone: "warn" }, done: { text: "הושלם", tone: "ok" }, failed: { text: "נכשל", tone: "bad" },
  adoptable: { text: "תיקייה קיימת (אפשר לאמץ)", tone: "neutral" },
  ingest: { text: "בעיבוד", tone: "info" }, transcribe: { text: "בעיבוד", tone: "info" }, decide: { text: "בעיבוד", tone: "info" },
  optimize: { text: "בעיבוד", tone: "info" }, export: { text: "בעיבוד", tone: "info" }, transcribed: { text: "תומלל", tone: "info" },
};

const RUNNING = new Set(["ingest", "transcribe", "decide", "optimize", "export"]);

/** Home media card: real thumbnail, title, status, quick actions. A run of THIS app on the project shows live on the card. */
export function ProjectCard({ p, onPlay }: { p: ProjectSummary; onPlay?: (t: PlayTarget) => void }) {
  const { job, jobDir } = useApp();
  const [confirm, setConfirm] = useState(false);
  const [more, setMore] = useState(false);
  const [del, setDel] = useState(false);
  const bg = jobDir === p.dir && (job.status === "running" || job.status === "starting");
  const st = bg ? { text: "בעיבוד", tone: "info" as const } : STAGE_TEXT[p.stage] ?? { text: p.stage, tone: "neutral" as const };
  const rationale = p.outputs.find((o) => o.kind === "shorts_rationale");
  const sheet = p.outputs.find((o) => o.kind === "edit_sheet");
  const hasMaster = p.outputs.some((o) => o.kind === "master");
  const shorts = p.shorts_count;
  const canMore = hasMaster && !p.locked_by && !RUNNING.has(p.stage) && !bg;
  const cleanable = p.cache_bytes > 0 && !p.locked_by && !RUNNING.has(p.stage) && !bg;
  const resultsReady = hasMaster || p.stage === "awaiting_review";
  const active = STAGES.find((s) => job.stages[s].status === "running");
  return (
    <article data-testid="project-card" className="media-card lift group flex flex-col overflow-hidden">
      <button type="button" className="block text-start" aria-label={`פתיחת ${p.display_name}`} onClick={() => (bg ? nav.watchJob() : void nav.open(p.dir))}>
        <Thumb path={p.thumbnail_path ? inProject(p.dir, p.thumbnail_path) : null} alt={p.display_name} className="rounded-t-xl">
          <div className="absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-black/70 to-transparent" />
          <span className="absolute start-2 top-2"><Badge tone={st.tone}>{st.text}</Badge></span>
          {shorts > 0 && <span className="absolute bottom-2 end-2 rounded bg-black/70 px-1.5 py-px text-[11px] text-slate-200"><Bidi>{shorts}</Bidi> שורטס</span>}
          {bg && (
            <div data-testid="bg-running" className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-ink-950/75 p-4 text-center backdrop-blur-[1px]">
              <StudioSpinner size={34} />
              <span className="pulse-soft text-[13px] font-medium text-slate-100">מעבד ברקע...</span>
              {active && <span className="text-[11px] text-slate-400">{STAGE_HE[active]}</span>}
            </div>
          )}
        </Thumb>
      </button>
      <div className="flex flex-1 flex-col gap-3 p-4">
        <div className="flex items-start justify-between gap-2">
          <h3 className="line-clamp-2 text-[15px] font-semibold"><Bidi>{p.display_name}</Bidi></h3>
          <Button variant="quiet" className="!px-2 !py-1 text-[12px] text-red-300" aria-label={`מחיקת ${p.display_name}`} disabled={bg || RUNNING.has(p.stage) || Boolean(p.locked_by)}
                  title={bg || RUNNING.has(p.stage) ? "אי אפשר למחוק פרויקט בזמן עיבוד" : "מחיקת הפרויקט"} onClick={() => setDel(true)}>🗑 מחק</Button>
        </div>
        {bg ? (
          <div className="space-y-2">
            {active && <Progress percent={job.stages[active].percent} />}
            {job.thought && <p data-testid="card-thought" className="line-clamp-2 text-[12px] text-slate-500">{job.thought}</p>}
            <Button onClick={() => nav.watchJob()}>חזור למסך העיבוד</Button>
          </div>
        ) : (
          <>
            {RUNNING.has(p.stage) && p.stage_percent !== null && <Progress percent={p.stage_percent} />}
            {p.last_error_code && <p className="text-[12px] text-red-300">{codeText(p.last_error_code)}</p>}
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => void nav.open(p.dir)}>{resultsReady ? "פתח תוצאות" : "פתיחה"}</Button>
              {canMore && <Button variant="ghost" onClick={() => setMore(true)}>הפק שורטס נוספים</Button>}
            </div>
            <div className="flex flex-wrap gap-1">
              {onPlay && p.outputs.filter((o) => o.kind === "master").slice(0, 1).map((o) => {
                const srt = p.outputs.find((x) => x.kind === "srt_full");
                return <Button key={o.path} variant="quiet" className="!px-2 !py-1 text-[12px]" aria-label={`נגן ${OUTPUT_HE[o.kind] ?? o.name}`}
                               onClick={() => onPlay({ path: inProject(p.dir, o.path), label: `${OUTPUT_HE[o.kind] ?? o.name}`, srtPath: srt ? inProject(p.dir, srt.path) : undefined })}>▶ נגן פודקאסט</Button>;
              })}
              {rationale && <Button variant="quiet" className="!px-2 !py-1 text-[12px]" onClick={() => void actions.view(inProject(p.dir, rationale.path))}>נימוקי הקליפים</Button>}
              {sheet
                ? <Button variant="quiet" className="!px-2 !py-1 text-[12px]" onClick={() => void actions.view(inProject(p.dir, sheet.path))}>דוח עריכה (להיכנס/לצאת)</Button>
                : <Button variant="quiet" disabled title="הדוח נוצר אחרי הייצוא הסופי של הפרויקט" className="!px-2 !py-1 text-[12px]">דוח עריכה (להיכנס/לצאת) · אחרי ייצוא</Button>}
            </div>
          </>
        )}
        {del && (
          <ConfirmDialog testId="delete-project" title={`למחוק את «${p.display_name}»?`} confirmLabel="מחק פרויקט"
                         erase={<p>הפרויקט <Bidi>{p.display_name}</Bidi> וכל הקבצים שלו במחשב יימחקו לצמיתות — תיקיית הפרויקט: הווידאו שהועתק, התמלול, התוצרים והשורטס (<Bidi mono>{formatBytes(p.total_bytes)}</Bidi>). אי אפשר לשחזר.</p>}
                         keep={<p>קובץ הווידאו המקורי שנבחר מחוץ לתיקיית העבודה, ושאר הפרויקטים.</p>}
                         onConfirm={() => { setDel(false); void actions.deleteProject(p.dir); }} onCancel={() => setDel(false)} />
        )}
        {more && <MoreShortsPanel p={p} onClose={() => setMore(false)} />}
        <footer data-testid="storage-footer" className="mt-auto flex flex-wrap items-center gap-2 border-t border-white/[0.05] pt-2.5 text-[11px] text-slate-500">
          <Bidi mono>{formatBytes(p.total_bytes)}</Bidi>
          <span aria-hidden="true">•</span>
          {confirm ? (
            <span className="flex flex-wrap items-center gap-2">
              <span>למחוק קבצי ביניים? התמלול והתוצרים נשארים.</span>
              <Button variant="danger" className="!px-2 !py-1" onClick={() => { setConfirm(false); void actions.cleanCache(p.dir); }}>כן, נקה</Button>
              <Button variant="ghost" className="!px-2 !py-1" onClick={() => setConfirm(false)}>ביטול</Button>
            </span>
          ) : (
            <button className="text-slate-400 underline-offset-2 hover:text-brand-400 hover:underline disabled:cursor-not-allowed disabled:text-slate-600 disabled:no-underline"
                    disabled={!cleanable} onClick={() => setConfirm(true)}>
              נקה קובצי ביניים (<Bidi mono>{formatBytes(p.cache_bytes)}</Bidi>)
            </button>
          )}
        </footer>
      </div>
    </article>
  );
}

/** The studio's own loader: an orbiting playhead around the emblem (pure SVG + CSS, static under reduced motion). */
export function StudioSpinner({ size = 48 }: { size?: number }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 48 48">
      <circle cx="24" cy="24" r="20" fill="none" stroke="#262D3A" strokeWidth="2" />
      <g className="studio-ring"><path d="M24 4 A20 20 0 0 1 44 24" fill="none" stroke="#5B9BFF" strokeWidth="2.5" strokeLinecap="round" /></g>
      <path d="M20 17 L31 24 L20 31 Z" fill="#E6F0FF" />
    </svg>
  );
}
