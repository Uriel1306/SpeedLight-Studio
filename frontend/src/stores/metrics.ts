// The 4-number strip of the Review header (KISS-4), as pure text so it can be tested without rendering.
import { formatClock, formatDuration } from "../i18n/he";
import type { EpisodeMetrics } from "../types/protocol";

export interface MetricStrip {
  timeSaved: string;
  counts: string;
  health: string;
  runTime: string;
}

export function metricStrip(m: EpisodeMetrics): MetricStrip {
  const pct = m.raw_duration_sec > 0 ? Math.round((100 * (m.raw_duration_sec - m.clean_duration_sec)) / m.raw_duration_sec) : 0;
  const cachedStages = Object.entries(m.stages).filter(([, v]) => v.cached).map(([k]) => k);
  const note = cachedStages.includes("transcribe") ? " (תמלול מהקאש)" : cachedStages.length > 0 ? ` (${cachedStages.length} שלבים מהקאש)` : "";
  return {
    timeSaved: `${formatClock(m.raw_duration_sec)} ← ${formatClock(m.clean_duration_sec)} (${pct > 0 ? `-${pct}` : pct < 0 ? `+${-pct}` : "0"}%)`,       // never "--1%": a longer result shows +
    counts: `${m.cut_count} חיתוכים • ${m.shorts_count} שורטס`,
    health: `🟢 ${m.confidence.green} 🟡 ${m.confidence.yellow} 🔴 ${m.confidence.red}`,
    runTime: `${formatDuration(m.run_sec)}${note}`,
  };
}
