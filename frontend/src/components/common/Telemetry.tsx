import { useEffect, useState } from "react";

import { STAGE_HE, formatDuration } from "../../i18n/he";
import { aiModeLabel } from "../../stores/setup";
import { resolveChoices, useApp } from "../../stores/app";
import { autoFixText, driftText } from "../../stores/xray";
import { STAGES } from "../../types/protocol";
import { Bidi } from "./ui";

const mmss = (sec: number) => `${String(Math.floor(sec / 60)).padStart(2, "0")}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
const hms = (t: number) => new Date(t).toTimeString().slice(0, 8);

function Row({ k, children }: { k: string; children: React.ReactNode }) {
  return <div className="flex items-baseline justify-between gap-4 py-0.5"><dt className="text-slate-500">{k}</dt><dd className="text-end text-slate-200">{children}</dd></div>;
}

/** "מה קורה מאחורה": three compact blocks fed only by real engine events (progress, heartbeat, stage, live thoughts). */
export function Telemetry() {
  const { job, hardware, choices, persona } = useApp();
  const [now, setNow] = useState(Date.now());
  const running = job.status === "running" || job.status === "starting";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [running]);
  const active = STAGES.find((s) => job.stages[s].status === "running");
  const v = active ? job.stages[active] : null;
  const elapsed = job.startedAt ? Math.max(0, (now - job.startedAt) / 1000) : null;
  const ai = aiModeLabel(resolveChoices(choices));
  const model = job.autoModel ?? (ai.kind === "model" ? ai.text : null);
  const beam = ((persona as { parsed?: { asr?: { beam_size?: number } } } | null)?.parsed?.asr?.beam_size) ?? null;
  const freeGb = job.freeRamGb ?? hardware?.ram_free_gb ?? null;
  const drift = driftText(job.driftSec);
  const fixes = [...new Set(job.autoFixes)];
  return (
    <div data-testid="xray-drawer" className="mt-3 grid gap-3 font-mono text-[12px] tabular-nums lg:grid-cols-3">
      <section data-testid="tele-pipeline" className="surface-2 p-3">
        <h3 className="mb-1.5 font-sans text-[12px] font-semibold text-slate-300">מדדי עיבוד חיים</h3>
        <dl>
          <Row k="שלב פעיל">{active ? STAGE_HE[active] : "—"}</Row>
          <Row k="זמן ריצה"><Bidi mono>{elapsed !== null ? mmss(elapsed) : "—"}</Bidi></Row>
          <Row k="זמן משוער שנותר"><Bidi mono>{v?.etaSec != null ? formatDuration(v.etaSec) : "—"}</Bidi></Row>
          {v && <Row k="התקדמות בשלב"><Bidi mono>{Math.round(v.percent)}%</Bidi></Row>}
          {active === "transcribe" && v?.chunk != null && v.chunks != null && <Row k="חתיכת אודיו"><Bidi mono>{v.chunk}/{v.chunks}</Bidi></Row>}
          {active === "transcribe" && beam !== null && <Row k="הגדרת תמלול"><Bidi mono>beam {beam}</Bidi></Row>}
          {active === "decide" && <Row k="מודל AI פעיל"><Bidi mono>{model ?? ai.text}</Bidi></Row>}
          {active === "decide" && v?.chunk != null && v.chunks != null && <Row k="חלון"><Bidi mono>{v.chunk}/{v.chunks}</Bidi></Row>}
          {model && active !== "decide" && <Row k="מודל AI"><Bidi mono>{model}</Bidi></Row>}
        </dl>
      </section>
      <section data-testid="tele-system" className="surface-2 p-3">
        <h3 className="mb-1.5 font-sans text-[12px] font-semibold text-slate-300">משאבי מערכת</h3>
        <dl>
          <Row k="רמת זיכרון"><Bidi>{job.memoryTier ?? hardware?.memory_tier ?? "—"}</Bidi></Row>
          <Row k="זיכרון פנוי"><Bidi mono>{freeGb !== null ? `${freeGb.toFixed(1)} GB` : "—"}</Bidi></Row>
          <Row k="זיכרון המנוע"><Bidi mono>{job.rssMb !== null ? `${Math.round(job.rssMb)} MB` : "—"}</Bidi></Row>
          <Row k="ליבות מעבד"><Bidi mono>{job.sys.cpuThreads ?? "—"}</Bidi></Row>
          <Row k="מקודד וידאו"><Bidi mono>{job.sys.encoder ?? "—"}</Bidi></Row>
          <Row k="תיקונים אוטומטיים">{fixes.length === 0 && !drift ? "אין" : <span>{[...fixes.map(autoFixText), ...(drift ? [drift] : [])].join(" · ")}</span>}</Row>
        </dl>
      </section>
      <section data-testid="tele-feed" className="surface-2 p-3">
        <h3 className="mb-1.5 font-sans text-[12px] font-semibold text-slate-300">יומן פעולות חי</h3>
        {job.feed.length === 0 ? <p className="font-sans text-slate-500">ממתין לפעולה הראשונה…</p> : (
          <ol aria-live="off" className="space-y-1">
            {job.feed.map((f, i) => (
              <li key={`${f.at}-${i}`} className="flex gap-2 leading-5"><Bidi mono><span className="text-slate-500">{hms(f.at)}</span></Bidi><span className="min-w-0 flex-1 break-words font-sans text-slate-200">{f.text}</span></li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
