import { useState } from "react";

import { StudioSpinner } from "../components/hub/ProjectCard";
import { Badge, Bidi, Button, Card, Progress } from "../components/common/ui";
import { codeText, formatBytes, formatDuration, OUTPUT_HE, STAGE_HE } from "../i18n/he";
import { actions, nav, useApp } from "../stores/app";
import { autoFixText, driftText, privacyBadge, stageBadge } from "../stores/xray";
import { STAGES } from "../types/protocol";

export function Processing() {
  const { job, choices, hardware, currentDir, projects, engine, modelDownload } = useApp();
  const [open, setOpen] = useState(false);
  const privacy = privacyBadge(choices);
  const name = projects.find((p) => p.dir === currentDir)?.display_name ?? "";
  const running = job.status === "running" || job.status === "starting";
  const active = STAGES.find((s) => job.stages[s].status === "running");
  const eta = active ? job.stages[active].etaSec : null;
  const drift = driftText(job.driftSec);
  const finished = STAGES.filter((s) => job.stages[s].status === "done" || job.stages[s].status === "cached").length;
  const overall = Math.min(100, ((finished + (active ? job.stages[active].percent / 100 : 0)) / STAGES.length) * 100);
  return (
    <div className="mx-auto max-w-4xl space-y-5 p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-[22px] font-semibold">מעבד: <Bidi>{name}</Bidi></h1>
        <div className="flex items-center gap-2">
          <Badge tone={privacy.tone} testId="privacy-badge" title="מה יוצא מהמחשב הזה">🔒 {privacy.text}</Badge>
          <Button variant="ghost" onClick={() => nav.go("hub")}>{running ? "חזור לפרויקטים (המשך ברקע)" : "חזור לפרויקטים"}</Button>
        </div>
      </header>

      {running && (
        <section data-testid="processing-hero" className="surface flex flex-col items-center gap-4 px-6 py-8 text-center">
          <StudioSpinner size={64} />
          <div className="text-[15px] font-medium text-slate-100">{active ? STAGE_HE[active] : "מתחיל…"}</div>
          <div className="w-full max-w-md space-y-1.5">
            <Progress percent={overall} />
            <div className="flex justify-between text-[11px] text-slate-500">
              <span>שלב <Bidi mono>{Math.min(finished + 1, STAGES.length)}/{STAGES.length}</Bidi></span>
              <span>{eta !== null ? <>זמן משוער שנותר: <Bidi mono>{formatDuration(eta)}</Bidi></> : "\u00a0"}</span>
            </div>
          </div>
          {job.thought && (
            <p data-testid="live-thought" role="status" aria-live="off" className="pulse-soft line-clamp-2 max-w-lg text-[13px] text-slate-500">{job.thought}</p>
          )}
          <Button variant="ghost" onClick={() => void actions.cancel()}>ביטול</Button>
        </section>
      )}

      {engine.health === "down" && (
        <Card className="space-y-2 border-red-700" data-testid="crash-card">
          <p className="font-semibold text-red-300">המנוע נעצר{engine.reason ? ` (${engine.reason})` : ""}. ההתקדמות נשמרה, ואפשר להמשיך מהנקודה שבה נעצר.</p>
          <div className="flex gap-2">
            <Button onClick={() => void actions.restartEngine().then((ok) => (ok ? actions.resume() : undefined))}>הפעלה מחדש והמשך</Button>
            {engine.logPath && <Bidi mono>{engine.logPath}</Bidi>}
          </div>
        </Card>
      )}

      <Card className="space-y-3">
        <ol className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
          {STAGES.map((s) => {
            const v = job.stages[s];
            const b = stageBadge(v);
            return (
              <li key={s} data-testid={`stage-${s}`} className="space-y-1">
                <div className="flex items-center justify-between">
                  <span className={v.status === "pending" ? "text-slate-500" : "text-slate-200"}>{STAGE_HE[s]}</span>
                  <Badge tone={b.tone}>{b.text}</Badge>
                </div>
                {v.status === "running" && <Progress percent={v.percent} />}
              </li>
            );
          })}
        </ol>
      </Card>

      <Card>
        <button className="text-sm text-brand-400 hover:underline" aria-expanded={open} onClick={() => setOpen(!open)}>
          מה קורה מאחורה {open ? "▴" : "▾"}
        </button>
        {open && (
          <dl data-testid="xray-drawer" className="mt-3 grid grid-cols-[auto,1fr] gap-x-6 gap-y-1 text-sm">
            <dt className="text-slate-400">רמת זיכרון</dt><dd><Bidi>{job.memoryTier ?? hardware?.memory_tier ?? "—"}</Bidi></dd>
            <dt className="text-slate-400">זיכרון פנוי</dt><dd><Bidi mono>{hardware ? `${hardware.ram_free_gb.toFixed(1)} GB` : "—"}</Bidi></dd>
            <dt className="text-slate-400">זיכרון המנוע</dt><dd><Bidi mono>{job.rssMb !== null ? formatBytes(job.rssMb * 1024 * 1024) : "—"}</Bidi></dd>
            {job.autoModel && <><dt className="text-slate-400">מודל AI חינמי פעיל</dt><dd><Bidi mono>{job.autoModel}</Bidi></dd></>}
            <dt className="text-slate-400">תיקונים אוטומטיים</dt>
            <dd>
              {job.autoFixes.length === 0 && !drift ? "אין" : (
                <ul className="list-disc ps-5">
                  {[...new Set(job.autoFixes)].map((c) => <li key={c}>{autoFixText(c)}</li>)}
                  {drift && <li>{drift}</li>}
                </ul>
              )}
            </dd>
          </dl>
        )}
      </Card>

      {job.warnings.length > 0 && (
        <Card className="space-y-1" data-testid="warnings">
          {job.warnings.map((w, i) => <p key={i} className="text-sm text-yellow-200">⚠ {codeText(w.code)}</p>)}
        </Card>
      )}

      {job.status === "failed" && job.error && (
        <Card className="space-y-2 border-red-700" data-testid="error-card">
          <p className="font-semibold text-red-300">{job.error.he_message}</p>
          <p className="text-xs text-slate-400"><Bidi mono>{job.error.code}</Bidi>{job.error.stage ? ` · ${STAGE_HE[job.error.stage] ?? job.error.stage}` : ""}</p>
          <div className="flex gap-2">
            {job.error.code === "E_MODEL_MISSING" && <Button onClick={() => void actions.downloadModel()}>הורדת מודל התמלול</Button>}
            {job.error.retryable && <Button onClick={() => void actions.resume()}>נסו שוב / המשך</Button>}
            <Button variant="ghost" onClick={() => nav.go("setup")}>חזרה להגדרות</Button>
          </div>
        </Card>
      )}
      {modelDownload && (
        <Card className="space-y-2" data-testid="model-download">
          <p className="text-sm">{modelDownload.finished ? "המודל הורד ואומת. אפשר להמשיך." : <>מוריד מודל תמלול… <Bidi mono>{modelDownload.file}</Bidi></>}</p>
          <Progress percent={modelDownload.total ? (100 * modelDownload.done) / modelDownload.total : 0} />
          <p className="text-xs text-slate-400"><Bidi mono>{formatBytes(modelDownload.done)} / {formatBytes(modelDownload.total)}</Bidi></p>
          {!modelDownload.finished && <Button variant="ghost" onClick={() => void actions.cancel()}>ביטול ההורדה</Button>}
        </Card>
      )}
      {job.status === "cancelled" && (
        <Card className="space-y-2"><p>העיבוד בוטל. ההתקדמות נשמרה.</p>
          <div className="flex gap-2"><Button onClick={() => void actions.resume()}>המשך</Button><Button variant="ghost" onClick={() => nav.go("setup")}>חזרה להגדרות</Button></div></Card>
      )}
      {job.status === "done" && (
        <Card className="space-y-3" data-testid="done-card">
          <p className="font-semibold text-green-300">הושלם{job.durationSec !== null && <> תוך <Bidi mono>{formatDuration(job.durationSec)}</Bidi></>}</p>
          <ul className="grid gap-1 text-sm md:grid-cols-2">
            {job.outputs.filter((o) => o.kind !== "transcript").map((o) => <li key={o.path + o.kind}>{OUTPUT_HE[o.kind.split(":")[0] ?? ""] ?? o.kind}</li>)}
          </ul>
          <Button onClick={() => { if (currentDir) void actions.metrics(currentDir); nav.go("review"); }}>פתיחה לבדיקה</Button>
        </Card>
      )}
    </div>
  );
}
