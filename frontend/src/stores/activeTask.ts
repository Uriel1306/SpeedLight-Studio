import { STAGE_HE } from "../i18n/he";
import { STAGES } from "../types/protocol";
import type { Store } from "./app";

export interface ActiveTask {
  kind: "job" | "auto_setup" | "intelligence" | "model_download" | "input_copy" | "library_import" | "more_shorts";
  name: string;                 // what is running (project / task name)
  stage: string | null;         // the current human-readable step
  percent: number | null;
  model: string | null;         // the active model, if any
}

/** The one background task the engine is busy with right now (the engine runs one at a time), or null. Derived only from real engine events. */
export function activeTask(s: Pick<Store, "job" | "jobDir" | "projects" | "autoSetup" | "intel" | "modelDownload" | "inputCopy" | "libImport" | "moreShorts">): ActiveTask | null {
  if (s.job.status === "running" || s.job.status === "starting") {
    const running = STAGES.find((st) => s.job.stages[st].status === "running");
    const name = s.projects.find((p) => p.dir === s.jobDir)?.display_name ?? "עיבוד פרק";
    return { kind: "job", name, stage: running ? STAGE_HE[running] ?? running : "מתחיל…", percent: running ? s.job.stages[running].percent : null, model: s.job.autoModel };
  }
  if (s.autoSetup.running) {
    const step = s.autoSetup.steps.find((x) => x.id === s.autoSetup.step);
    return { kind: "auto_setup", name: "הגדרה אוטומטית", stage: step?.label_he ?? (s.autoSetup.text || null), percent: s.autoSetup.itemPercent ?? s.autoSetup.percent, model: s.autoSetup.activeModel ?? s.autoSetup.model ?? null };
  }
  if (s.intel.running) return { kind: "intelligence", name: s.intel.currentTitle || "סנכרון ותובנות AI", stage: s.intel.itemStage ?? (s.intel.text || null), percent: s.intel.itemPercent ?? null, model: s.intel.activeModel ?? null };
  if (s.modelDownload && !s.modelDownload.finished) {
    const d = s.modelDownload;
    return { kind: "model_download", name: "הורדת מודל תמלול", stage: d.status ?? null, percent: d.total > 0 ? Math.min(100, (d.done / d.total) * 100) : null, model: null };
  }
  if (s.inputCopy) return { kind: "input_copy", name: s.inputCopy.name, stage: s.inputCopy.phase === "download" ? "מוריד וידאו" : "מעתיק וידאו", percent: s.inputCopy.total > 0 ? Math.min(100, (s.inputCopy.copied / s.inputCopy.total) * 100) : null, model: null };
  if (s.libImport.running) return { kind: "library_import", name: "ייבוא ספריית שורטס", stage: s.libImport.text || null, percent: null, model: null };
  if (s.moreShorts?.running) return { kind: "more_shorts", name: s.projects.find((p) => p.dir === s.moreShorts?.dir)?.display_name ?? "שורטס נוספים", stage: s.moreShorts.text || null, percent: s.moreShorts.percent, model: null };
  return null;
}
