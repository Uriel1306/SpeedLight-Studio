import { codeText } from "../../i18n/he";
import { useState } from "react";

import { formatBytes, OUTPUT_HE } from "../../i18n/he";
import { actions, nav } from "../../stores/app";
import type { ProjectSummary } from "../../types/protocol";
import { Badge, Bidi, Button, Card, Progress } from "../common/ui";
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

export function ProjectCard({ p, onPlay }: { p: ProjectSummary; onPlay?: (t: PlayTarget) => void }) {
  const [confirm, setConfirm] = useState(false);
  const [more, setMore] = useState(false);
  const st = STAGE_TEXT[p.stage] ?? { text: p.stage, tone: "neutral" as const };
  const rationale = p.outputs.find((o) => o.kind === "shorts_rationale");
  const report = p.outputs.find((o) => o.kind === "report");
  const canMore = p.outputs.some((o) => o.kind === "master") && !p.locked_by && !RUNNING.has(p.stage);
  const cleanable = p.cache_bytes > 0 && !p.locked_by && !RUNNING.has(p.stage);
  return (
    <Card className="flex flex-col gap-3" >
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-lg font-semibold"><Bidi>{p.display_name}</Bidi></h3>
        <Badge tone={st.tone}>{st.text}</Badge>
      </div>
      {RUNNING.has(p.stage) && p.stage_percent !== null && <Progress percent={p.stage_percent} />}
      {p.last_error_code && <p className="text-sm text-red-300">{codeText(p.last_error_code)}</p>}
      <div className="flex flex-wrap gap-1.5 text-xs text-slate-400">
        {p.outputs.length === 0 ? <span>אין תוצרים עדיין</span> : [...new Set(p.outputs.map((o) => o.kind))].map((k) => <Badge key={k}>{OUTPUT_HE[k] ?? k}</Badge>)}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => void nav.open(p.dir)}>{p.stage === "done" ? "פתיחה לבדיקה" : "פתיחה"}</Button>
 {canMore && <Button variant="ghost" onClick={() => setMore(true)}>הפק שורטס נוספים</Button>}
        {rationale && <Button variant="ghost" onClick={() => void actions.view(`${p.dir}/${rationale.path}`.replace(/\\/g, "/"))}>נימוקי הקליפים</Button>}
        {onPlay && p.outputs.filter((o) => o.kind === "master" || o.kind === "short").slice(0, 6).map((o) => {
          const srt = o.kind === "master" ? p.outputs.find((x) => x.kind === "srt_full") : undefined;
          return <Button key={o.path} variant="ghost" aria-label={`נגן ${OUTPUT_HE[o.kind] ?? o.name}`}
                         onClick={() => onPlay({ path: `${p.dir}/${o.path}`.replace(/\\/g, "/"), label: `${OUTPUT_HE[o.kind] ?? o.name}`, srtPath: srt ? `${p.dir}/${srt.path}`.replace(/\\/g, "/") : undefined })}>▶ {o.kind === "master" ? "נגן פודקאסט" : "נגן קליפ"}</Button>;
        })}
        {report && <Button variant="ghost" onClick={() => void actions.view(`${p.dir}/${report.path}`.replace(/\\/g, "/"))}>דוח זמנים</Button>}
      </div>
      {more && <MoreShortsPanel p={p} onClose={() => setMore(false)} />}
      <footer data-testid="storage-footer" className="mt-auto flex flex-wrap items-center gap-2 border-t border-ink-700 pt-2 text-xs text-slate-400">
        <Bidi mono>{formatBytes(p.total_bytes)}</Bidi>
        <span>•</span>
        {confirm ? (
          <span className="flex items-center gap-2">
            <span>למחוק קבצי ביניים? התמלול והתוצרים נשארים.</span>
            <Button variant="danger" className="!px-2 !py-1" onClick={() => { setConfirm(false); void actions.cleanCache(p.dir); }}>כן, נקה</Button>
            <Button variant="ghost" className="!px-2 !py-1" onClick={() => setConfirm(false)}>ביטול</Button>
          </span>
        ) : (
          <button className="text-brand-400 underline-offset-2 hover:underline disabled:cursor-not-allowed disabled:text-slate-600 disabled:no-underline"
                  disabled={!cleanable} onClick={() => setConfirm(true)}>
            נקה קובצי ביניים (<Bidi mono>{formatBytes(p.cache_bytes)}</Bidi>)
          </button>
        )}
      </footer>
    </Card>
  );
}
