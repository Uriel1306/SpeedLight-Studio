// Pure event reducers: engine events in, UI state out. No React, no I/O (unit-tested in reduce.test.ts).
import { codeText, STAGE_HE } from "../i18n/he";
import type { GeminiKeyStatus } from "./geminiKeys";
import { STAGES, type EpisodeMetrics, type Event, type EventOf, type ProjectSummary, type StageName } from "../types/protocol";

export type StageStatus = "pending" | "running" | "done" | "cached" | "failed";
export interface StageView {
  status: StageStatus;
  percent: number;
  chunk: number | null;
  chunks: number | null;
  etaSec: number | null;
}
export type JobStatus = "idle" | "starting" | "running" | "awaiting_review" | "done" | "failed" | "cancelled";

export interface JobView {
  id: string | null;
  status: JobStatus;
  stages: Record<StageName, StageView>;
  memoryTier: string | null;
  freeRamGb: number | null;
  rssMb: number | null;
  warnings: { code: string; args: Record<string, unknown> }[];
  autoFixes: string[];
  error: { code: string; he_message: string; stage: string | null; retryable: boolean; details: Record<string, unknown>; technical: string | null } | null;
  outputs: { kind: string; path: string }[];
  durationSec: number | null;
  review: { keeps: number } | null;
  driftSec: number | null;
  thought: string | null;       // the latest live_thought sentence (grey status line)
  autoModel: string | null;     // the model Free AI (auto) is using right now
  startedAt: number | null;     // wall clock of job_accepted (the live elapsed timer)
  sys: { cpuThreads: number | null; encoder: string | null };
  feed: { at: number; text: string }[];       // the last FEED_MAX engine milestones, newest last (Processing live log)
}

export const FEED_MAX = 5;
const pushFeed = (job: JobView, text: string, at = Date.now()): JobView => {
  const t = text.replace(/\s+/g, " ").trim().slice(0, 140);
  if (!t || job.feed[job.feed.length - 1]?.text === t) return job;
  return { ...job, feed: [...job.feed, { at, text: t }].slice(-FEED_MAX) };
};

export type AutoSetupStep = EventOf<"auto_setup_progress">["steps"][number];

export function defaultAutoSetupSteps(): AutoSetupStep[] {
  return [
    { id: "cleanup", label_he: "ניקוי קבצים זמניים ואיפוס מצב סנכרון", status: "pending", detail_he: "" },
    { id: "model", label_he: "הורדת מודל תמלול", status: "pending", detail_he: "" },
    { id: "sync", label_he: "סנכרון פלייליסטים מ-YouTube ו-TikTok", status: "pending", detail_he: "" },
    { id: "insights", label_he: "הפקת תובנות AI", status: "pending", detail_he: "" },
  ];
}

export interface AutoSetupView {
  re: string | null;
  running: boolean;
  step: AutoSetupStep["id"] | null;
  stepIndex: number;
  text: string;
  doneBytes: number | null;
  totalBytes: number | null;
  doneItems: number | null;
  totalItems: number | null;
  percent: number | null;
  model?: string | null;                                  // live Gemini model during the AI step
  currentTitle?: string | null;                           // sync step: title of the video being synced (cleared on done / error / cancel)
  itemStage?: string | null;                              // live Hebrew sub-stage of the current video / AI step (cleared on done / error / cancel)
  itemPercent?: number | null;                            // 0-100 of the current video (separate from doneItems/totalItems)
  activeModel?: string | null;                            // exact model id used by the running sub-stage
  steps: AutoSetupStep[];
  done: EventOf<"auto_setup_done"> | null;
  error: { code: string; he_message: string; technical: string | null } | null;
}

export type EngineHealth = "starting" | "ready" | "down";
export interface AppData {
  /** `health` is driven by a live connection check (hello / `GET /health` poll / any failed call), never assumed. `mode` = how the UI reaches the engine. */
  engine: { health: EngineHealth; reason: string | null; logPath: string | null; version: string | null; mode: "tauri" | "http" | "mock" | "injected" | null };
  hardware: EventOf<"hardware"> | null;
  gpuPending: boolean;                                    // the one-time probe is still running: the top bar shows "בודק GPU..."
  gpu: EventOf<"heartbeat">["gpu"];                       // the verified GPU / encoder profile (from the heartbeat once probed)
  workspace: { path: string | null; id: string | null; marker: boolean; cloudSync: string | null };
  projects: ProjectSummary[];
  job: JobView;
  metrics: Record<string, EpisodeMetrics | null>;
  models: Record<string, EventOf<"models">["items"]>;
  modelsLoading: Record<string, boolean>;
  modelTest: Record<string, EventOf<"model_test"> | "pending" | null>;
  keys: { gemini: boolean; anthropic: boolean; gemini_keys?: GeminiKeyStatus[] };
  keysLoaded: boolean;                                    // the keychain answered once: until then `keys` says nothing
  lastCleaned: { dir: string; freed: number } | null;
  diag: { path: string; inWorkspace: boolean } | null;                  // the last sanitized log export
  previewCleaned: { freed: number; projects: number } | null;           // the last "clean preview files" result
  modelDownload: { done: number; total: number; file: string; finished: boolean; status?: string } | null;
  startReqId: string | null;                 // the start_job command id: an error answering it fails the job instead of hanging "starting"
  viewer: { path: string; content: string } | null;
  persona: EventOf<"persona"> | null;
  library: { items: Record<string, any>[]; dir: string } | null;      // eslint-disable-line @typescript-eslint/no-explicit-any
  libImport: { running: boolean; text: string; done: EventOf<"short_import_done"> | null };
  budget: EventOf<"budget_status"> | null;
  learning: EventOf<"learning_catalog"> | null;
  transcript: { platform: string; id: string; title: string; data: EventOf<"video_transcript"> | null; error: string | null } | null;      // the open subtitle window
  intel: { re: string | null; status: EventOf<"intelligence_status"> | null; running: boolean; text: string; currentTitle?: string | null; itemStage?: string | null; itemPercent?: number | null; activeModel?: string | null; index?: number; total?: number; done: EventOf<"intelligence_done"> | null; file: EventOf<"intelligence_file"> | null; error: { code: string; he_message: string; technical: string | null } | null; sourcesUnreadable?: boolean };
  autoSetup: AutoSetupView;
  moreShorts: { re: string; dir: string; running: boolean; percent: number; text: string; shorts: Record<string, any>[] | null; rendered: boolean } | null;      // eslint-disable-line @typescript-eslint/no-explicit-any
  inputCopy: { re: string; name: string; copied: number; total: number; phase: "copy" | "download" } | null;      // the raw video being copied/downloaded into <project>/input/
  assets: EventOf<"assets_map"> | null;
  lastError: { code: string; he_message: string; re: string | null } | null;
  review: EventOf<"review_data"> | null;
  preview: { path: string; src_in: number; src_out: number } | null;
  editor: { personaOk: boolean | null; personaErrors: { path?: string; message?: string }[]; saved: string | null };
  rawEvents: number;
  projectsLoaded: boolean;    // the first `projects` list arrived (the launch splash waits for it)
}

const blankStage = (): StageView => ({ status: "pending", percent: 0, chunk: null, chunks: null, etaSec: null });

export function blankJob(): JobView {
  return {
    id: null, status: "idle", stages: Object.fromEntries(STAGES.map((s) => [s, blankStage()])) as Record<StageName, StageView>,
    memoryTier: null, freeRamGb: null, rssMb: null, warnings: [], autoFixes: [], error: null, outputs: [], durationSec: null, review: null, driftSec: null, thought: null, autoModel: null,
    startedAt: null, sys: { cpuThreads: null, encoder: null }, feed: [],
  };
}

export function initialData(): AppData {
  return {
    engine: { health: "starting", reason: null, logPath: null, version: null, mode: null }, hardware: null, gpu: null, gpuPending: false,
    workspace: { path: null, id: null, marker: false, cloudSync: null }, projects: [], job: blankJob(), metrics: {}, models: {}, modelsLoading: {},
    modelTest: {}, keys: { gemini: false, anthropic: false }, keysLoaded: false, lastCleaned: null, diag: null, previewCleaned: null, modelDownload: null, startReqId: null, viewer: null, transcript: null, persona: null, library: null, libImport: { running: false, text: "", done: null }, budget: null, learning: null, intel: { re: null, status: null, running: false, text: "", done: null, file: null, error: null },
    autoSetup: { re: null, running: false, step: null, stepIndex: 0, text: "", doneBytes: null, totalBytes: null, doneItems: null, totalItems: null, percent: null, steps: defaultAutoSetupSteps(), done: null, error: null },
    inputCopy: null, moreShorts: null, assets: null,
    lastError: null, review: null, preview: null, editor: { personaOk: null, personaErrors: [], saved: null }, rawEvents: 0, projectsLoaded: false,
  };
}

/** Warnings that are the engine silently repairing something: shown in the X-Ray drawer, not as alarms. */
export const AUTO_FIX_CODES = new Set(["W_VFR_DETECTED", "W_VFR_CONFORMED", "W_TIER_CHANGED", "W_REVIEW_AUTO_APPROVED", "W_NO_ROOM_TONE"]);

const isStage = (s: string): s is StageName => (STAGES as readonly string[]).includes(s);

function upsertProject(list: ProjectSummary[], p: ProjectSummary): ProjectSummary[] {
  const i = list.findIndex((x) => x.dir === p.dir);
  if (i < 0) return [...list, p];
  const next = list.slice();
  next[i] = p;
  return next;
}

const JOB_SCOPED = new Set<string>(["stage", "progress", "live_thought", "warning", "log", "job_done", "job_cancelled", "artifact"]);

function errorTechnical(e: EventOf<"error">): string | null {
  if (e.technical_detail) return e.technical_detail;
  const det = e.details as Record<string, unknown> | undefined;
  return det && Object.keys(det).length > 0 ? JSON.stringify(det) : null;
}

export function reduce(s: AppData, e: Event): AppData {
  const d = { ...s, rawEvents: s.rawEvents + 1 };
  if (JOB_SCOPED.has(e.type) && "job" in e && e.job && d.job.id && e.job !== d.job.id) return d;      // a late event of an earlier job
  switch (e.type) {
    case "hello":
      // The browser mock greets too, but there is no engine behind it: that is never "connected".
      if (d.engine.mode === "mock") return { ...d, engine: { ...d.engine, health: "down", reason: "no_engine", version: e.engine_version } };
      return { ...d, engine: { ...d.engine, health: "ready", reason: null, version: e.engine_version } };
    case "hardware":
      return { ...d, hardware: e, job: { ...d.job, freeRamGb: e.ram_free_gb } };
    case "workspace_info":
      return {
        ...d,
        workspace: { path: e.path, id: e.workspace_id, marker: e.marker_present, cloudSync: e.cloud_sync ?? null },
        lastError: d.lastError?.code.startsWith("E_WORKSPACE_") ? null : d.lastError,
      };
    case "projects":
      return { ...d, projects: e.items, projectsLoaded: true };
    case "project_meta": {
      const m = e.meta as { project_id?: string; display_name?: string; allow_cloud?: boolean; selected_short_example_ids?: string[] | null };
      return { ...d, projects: d.projects.map((x) => (x.project_id && x.project_id === m.project_id
        ? { ...x, display_name: m.display_name ?? x.display_name, allow_cloud: m.allow_cloud ?? x.allow_cloud, selected_short_example_ids: m.selected_short_example_ids ?? null } : x)) };
    }
    case "project_created":
    case "inputs_selected":
    case "pong":
    case "ack":
    case "heartbeat":
      return e.type === "heartbeat"
        ? { ...d, gpu: e.gpu ?? d.gpu, gpuPending: e.gpu ? false : d.gpuPending, job: { ...d.job, rssMb: e.rss_mb, freeRamGb: e.ram_free_gb ?? d.job.freeRamGb,
                         sys: { cpuThreads: e.cpu_threads ?? d.job.sys.cpuThreads, encoder: e.encoder ?? d.job.sys.encoder } }, rawEvents: s.rawEvents } : d;
    case "project_scan":
      return { ...d, projects: upsertProject(d.projects, e.summary) };
    case "source_durations":                          // only the lengths of the very same files: everything else on screen may be newer than this event
      return { ...d, projects: d.projects.map((p) => (p.dir !== e.project_dir ? p : { ...p, inputs: p.inputs.map((i) => {
        const m = e.inputs.find((x) => x.path === i.path && x.size === i.size && x.mtime === i.mtime);
        return m ? { ...i, duration_sec: m.duration_sec } : i;
      }) })) };
    case "input_copy_progress":
      return { ...d, inputCopy: { re: e.re ?? d.inputCopy?.re ?? "", name: e.name, copied: e.copied_bytes, total: e.total_bytes, phase: e.phase ?? d.inputCopy?.phase ?? "copy" } };
    case "input_copied":
      return { ...d, inputCopy: null, projects: upsertProject(d.projects, e.summary) };
    case "more_shorts_progress":
      return d.moreShorts && e.re === d.moreShorts.re ? { ...d, moreShorts: { ...d.moreShorts, running: true, percent: e.percent, text: e.text_he } } : d;
    case "more_shorts_ready":
      if (!d.moreShorts || e.re !== d.moreShorts.re) return { ...d, projects: upsertProject(d.projects, e.summary) };     // a closed panel / an older request
      return { ...d, projects: upsertProject(d.projects, e.summary),
               moreShorts: { re: d.moreShorts?.re ?? "", dir: e.project_dir, running: false, percent: 100, text: "", shorts: e.shorts, rendered: e.rendered } };
    case "cache_cleaned":
      return { ...d, projects: upsertProject(d.projects, e.summary), lastCleaned: { dir: e.summary.dir, freed: e.freed_bytes } };
    case "project_deleted":
      return { ...d, projects: d.projects.filter((p) => p.dir !== e.project_dir), lastCleaned: null };
    case "diagnostics_exported":
      return { ...d, diag: { path: e.path, inWorkspace: e.in_workspace } };
    case "preview_cache_cleaned":
      return { ...d, previewCleaned: { freed: e.freed_bytes, projects: e.projects } };
    case "episode_metrics":
      return { ...d, metrics: { ...d.metrics, [e.project_dir]: e.metrics as EpisodeMetrics | null } };
    case "models":
      return { ...d, models: { ...d.models, [e.provider]: e.items }, modelsLoading: { ...d.modelsLoading, [e.provider]: false } };
    case "model_test":
      return { ...d, modelTest: { ...d.modelTest, [e.provider]: e } };
    case "text":
      return { ...d, viewer: { path: e.path, content: e.content } };
    case "persona":
      return { ...d, persona: e, editor: { ...d.editor, personaOk: e.errors.length === 0, personaErrors: e.errors as never } };
    case "short_examples":
      return { ...d, library: { items: e.items, dir: e.library_dir } };
    case "short_import_progress":
      return { ...d, libImport: { running: true, text: e.text_he, done: null } };
    case "intelligence_status":
      // An unreadable playlist list arrives as an empty one right after its own error: that is not "no playlists".
      return { ...d, transcript: d.transcript?.data && e.subtitle_lang && d.transcript.data.target_lang !== e.subtitle_lang ? null : d.transcript,      // text of the previous language
        intel: { ...d.intel, sourcesUnreadable: !!e.re && d.lastError?.re === e.re && d.lastError.code === "E_STATE_CORRUPT", status: e, running: e.busy ? d.intel.running : false, re: e.busy ? d.intel.re : null } };
    case "intelligence_progress":
      return { ...d, intel: { ...d.intel, re: e.re ?? d.intel.re, running: true, text: e.text_he, currentTitle: e.current_title ?? null, itemStage: e.item_stage ?? null, itemPercent: e.item_percent ?? null, activeModel: e.active_model ?? null, index: e.index, total: e.total, done: null, error: null },
        budget: e.model && d.budget ? { ...d.budget, active_model: e.model, active_key_tier: e.active_key_tier ?? null, active_key_label: e.active_key_label ?? null } : d.budget };
    case "intelligence_done":
      return { ...d, intel: { ...d.intel, re: null, running: false, text: "", currentTitle: null, itemStage: null, itemPercent: null, activeModel: null, done: e, error: null } };
    case "video_transcript": {
      const t = d.transcript, lang = d.intel.status?.subtitle_lang;
      if (!t || t.platform !== e.platform || t.id !== e.video_id || (lang && lang !== e.target_lang)) return d;      // an answer for a window that is no longer open
      return { ...d, transcript: { ...t, data: e, error: null } };
    }
    case "learning_catalog":
      return { ...d, learning: e };
    case "budget_status":
      return { ...d, budget: e };
    case "intelligence_file":
      return { ...d, intel: { ...d.intel, file: e } };
    case "auto_setup_progress":
      return {
        ...d,
        autoSetup: {
          re: e.re ?? d.autoSetup.re, running: true, step: e.step, stepIndex: e.step_index, text: e.text_he,
          doneBytes: e.done_bytes ?? null, totalBytes: e.total_bytes ?? null,
          doneItems: e.done_items ?? null, totalItems: e.total_items ?? null, percent: e.percent ?? null, currentTitle: e.current_title ?? null, model: e.model ?? null,
          itemStage: e.item_stage ?? null, itemPercent: e.item_percent ?? null, activeModel: e.active_model ?? null,
          steps: e.steps, done: null, error: null,
        },
        budget: e.model && d.budget ? { ...d.budget, active_model: e.model, active_key_tier: e.active_key_tier ?? null, active_key_label: e.active_key_label ?? null } : d.budget,
      };
    case "auto_setup_done":
      return {
        ...d,
        autoSetup: {
          re: null, running: false, step: null, stepIndex: e.steps.length, text: "",
          doneBytes: null, totalBytes: null, doneItems: null, totalItems: null, percent: null, currentTitle: null, itemStage: null, itemPercent: null, activeModel: null,
          steps: e.steps, done: e, error: null,
        },
      };
    case "short_import_done":
      return { ...d, libImport: { running: false, text: "", done: e } };
    case "persona_validation":
      return { ...d, editor: { ...d.editor, personaOk: e.ok, personaErrors: e.errors as never } };
    case "persona_saved":
    case "assets_map_saved":
      return { ...d, editor: { ...d.editor, saved: e.path } };
    case "model_download": {
      const modelDownload = { done: e.done_bytes, total: e.total_bytes, file: e.file, finished: e.finished, status: e.status };
      // The download resolves E_MODEL_MISSING: drop the stale banner (the card then offers "start processing").
      if (e.finished && d.job.status === "failed" && d.job.error?.code === "E_MODEL_MISSING") {
        return { ...d, modelDownload, job: { ...d.job, status: "idle" as JobStatus, error: null } };
      }
      return { ...d, modelDownload };
    }
    case "review_data":
      return { ...d, review: e };
    case "preview_ready":
      return { ...d, preview: { path: e.path, src_in: e.src_in, src_out: e.src_out } };
    case "assets_map":
      return { ...d, assets: e };
    case "job_accepted": {
      const job = blankJob();
      return { ...d, job: { ...job, id: e.job, status: "running", memoryTier: e.memory_tier, freeRamGb: d.job.freeRamGb, startedAt: Date.now(), sys: d.job.sys,
                              warnings: e.warnings.map((w) => ({ code: w.code as string, args: (w.args ?? {}) as Record<string, unknown> })) } };
    }
    case "stage": {
      if (!isStage(e.stage)) return d;
      const cur = d.job.stages[e.stage];
      const status: StageStatus = e.status === "started" ? "running" : e.status === "done" ? "done" : e.status === "skipped_cached" ? "cached" : "failed";
      const percent = status === "done" || status === "cached" ? 100 : status === "running" ? 0 : cur.percent;
      const word = status === "running" ? "התחיל" : status === "done" ? "הסתיים" : status === "cached" ? "נטען מהקאש" : "נכשל";
      const job = pushFeed(d.job, `שלב ${STAGE_HE[e.stage] ?? e.stage} ${word}`);
      return { ...d, job: { ...job, status: job.status === "idle" ? "running" : job.status, stages: { ...job.stages, [e.stage]: { ...cur, status, percent } } } };
    }
    case "progress": {
      if (!isStage(e.stage)) return d;
      const cur = d.job.stages[e.stage];
      const args = e.detail_args as Record<string, unknown>;
      const num = (k: string) => (typeof args[k] === "number" ? (args[k] as number) : null);
      return {
        ...d,
        job: {
          ...d.job, rssMb: e.rss_mb ?? d.job.rssMb, autoModel: e.model ?? d.job.autoModel,
          stages: { ...d.job.stages, [e.stage]: { ...cur, status: cur.status === "pending" ? "running" : cur.status, percent: e.percent, etaSec: e.eta_sec,
                                                   chunk: num("chunk") ?? cur.chunk, chunks: num("chunks") ?? cur.chunks } },
        },
      };
    }
    case "live_thought":
      return { ...d, job: { ...pushFeed(d.job, e.text_he), thought: e.text_he } };
    case "warning":
    case "log": {
      const code = e.code;
      const args = (e.args ?? {}) as Record<string, unknown>;
      const fix = AUTO_FIX_CODES.has(code);
      const job = { ...d.job };
      if (fix) job.autoFixes = [...job.autoFixes, code];
      if (e.type === "warning" && !fix) job.warnings = [...job.warnings, { code, args }];
      if (e.type === "warning" || fix) job.feed = pushFeed(job, `${fix ? "תיקון אוטומטי" : "אזהרה"}: ${codeText(code)}`).feed;
      if (code === "I_AUTO_MODEL" && typeof args["model"] === "string") job.autoModel = args["model"] as string;
      const liveModel = code === "I_AUTO_MODEL" && typeof args["model"] === "string" ? (args["model"] as string) : null;
      if (code === "I_REPORT_DRIFT" && typeof args["drift_sec"] === "number") job.driftSec = args["drift_sec"] as number;
      if (code === "W_TIER_CHANGED" && typeof args["tier"] === "string") job.memoryTier = args["tier"] as string;
      return { ...d, job, budget: liveModel && d.budget ? { ...d.budget, active_model: liveModel, active_key_tier: (args["active_key_tier"] as "free" | "paid" | null | undefined) ?? null, active_key_label: (args["active_key_label"] as string | null | undefined) ?? null } : d.budget };
    }
    case "artifact":
      return d;
    case "job_done":
      return { ...d, job: { ...d.job, status: "done", outputs: e.outputs as { kind: string; path: string }[], durationSec: e.duration_sec } };
    case "job_cancelled":
      return { ...d, job: { ...d.job, status: "cancelled" } };
    case "error": {
      if (e.job && d.job.id && e.job !== d.job.id) return d;                    // a late error of an earlier job
      const technical = errorTechnical(e);
      const err = { code: e.code, he_message: e.he_message, stage: e.stage ?? null, retryable: e.retryable, details: e.details as Record<string, unknown>,
                    technical };
      // A job-scoped error ends the job; a command error (no job) is only a toast.
      if (e.job) {
        const stages = { ...d.job.stages };
        if (e.stage && isStage(e.stage)) stages[e.stage] = { ...stages[e.stage], status: "failed" };
        return { ...d, job: { ...d.job, status: "failed", error: err, stages }, lastError: { code: e.code, he_message: e.he_message, re: e.re } };
      }
      const modelsLoading = { ...d.modelsLoading };
      for (const k of Object.keys(modelsLoading)) modelsLoading[k] = false;
      const modelTest = Object.fromEntries(Object.entries(d.modelTest).map(([k, v]) => [k, v === "pending" ? null : v]));
      const job = d.job.status === "starting" && e.re && e.re === d.startReqId ? { ...d.job, status: "failed" as JobStatus, error: err } : d.job;
      const libImport = d.libImport.running ? { ...d.libImport, running: false, text: "" } : d.libImport;      // a cancelled/failed import never leaves the button disabled
      const inputCopy = d.inputCopy && e.re === d.inputCopy.re ? null : d.inputCopy;
      const moreShorts = d.moreShorts && d.moreShorts.running && e.re === d.moreShorts.re ? { ...d.moreShorts, running: false, text: "" } : d.moreShorts;        // a refused/cancelled copy never leaves the progress bar stuck
      const forIntel = e.re ? d.intel.re === e.re : d.intel.running && !d.intel.re;
      const intel = forIntel
        ? { ...d.intel, re: null, running: false, text: "", currentTitle: null, itemStage: null, itemPercent: null, activeModel: null, error: e.code === "E_CANCELLED" ? null : { code: e.code, he_message: e.he_message, technical } }
        : d.intel;
      const forAutoSetup = e.re ? d.autoSetup.re === e.re : d.autoSetup.running && !d.autoSetup.re;
      const autoSetup: AutoSetupView = forAutoSetup
        ? {
            ...d.autoSetup,
            re: null,
            running: false,
            text: "",
            doneBytes: null,
            totalBytes: null,
            doneItems: null,
            totalItems: null,
            percent: null,
            currentTitle: null,
            itemStage: null, itemPercent: null, activeModel: null,
            steps: d.autoSetup.steps.map((st) => (st.status === "running"
              ? { ...st, status: (e.code === "E_CANCELLED" ? "pending" : "error") as AutoSetupStep["status"], detail_he: e.code === "E_CANCELLED" ? "" : e.he_message }
              : st)),
            error: e.code === "E_CANCELLED" ? null : { code: e.code, he_message: e.he_message, technical },
          }
        : d.autoSetup;
      const clearDownload = d.modelDownload && !d.modelDownload.finished && (forAutoSetup || e.code === "E_MODEL_DOWNLOAD" || e.code === "E_CANCELLED");
      const modelDownload = clearDownload ? null : d.modelDownload;
      return { ...d, job, modelsLoading, modelTest, libImport, intel, autoSetup, modelDownload, inputCopy, moreShorts, lastError: { code: e.code, he_message: e.he_message, re: e.re } };
    }
    default:
      return d;
  }
}

export function engineDown(s: AppData, reason: string, logPath: string | null): AppData {
  const job = s.job.status === "running" || s.job.status === "starting" ? { ...s.job, status: "failed" as JobStatus,
    error: { code: "E_ENGINE_DOWN", he_message: "המנוע נעצר באמצע העיבוד. אפשר להמשיך מהנקודה שבה נעצר.", stage: null, retryable: true, details: { reason }, technical: `engine ${reason}` } } : s.job;
  const modelsLoading = Object.fromEntries(Object.keys(s.modelsLoading).map((k) => [k, false]));
  const modelTest = Object.fromEntries(Object.entries(s.modelTest).map(([k, v]) => [k, v === "pending" ? null : v]));
  const intel = s.intel.running
    ? { ...s.intel, re: null, running: false, text: "", currentTitle: null, itemStage: null, itemPercent: null, activeModel: null, error: { code: "E_ENGINE_DOWN", he_message: "המנוע נעצר באמצע הסנכרון. אפשר לנסות שוב.", technical: `engine ${reason}` } }
    : s.intel;
  const autoSetup: AutoSetupView = s.autoSetup.running
    ? {
        ...s.autoSetup, re: null, running: false, text: "", doneBytes: null, totalBytes: null, doneItems: null, totalItems: null, percent: null, currentTitle: null, itemStage: null, itemPercent: null, activeModel: null,
        steps: s.autoSetup.steps.map((st) => (st.status === "running" ? { ...st, status: "error", detail_he: "המנוע נעצר" } : st)),
        error: { code: "E_ENGINE_DOWN", he_message: "המנוע נעצר באמצע ההגדרה האוטומטית. אפשר לנסות שוב.", technical: `engine ${reason}` },
      }
    : s.autoSetup;
  const libImport = s.libImport.running ? { ...s.libImport, running: false, text: "" } : s.libImport;
  return { ...s, engine: { ...s.engine, health: "down", reason, logPath }, job, modelsLoading, modelTest, modelDownload: null, inputCopy: null, libImport, intel, autoSetup, moreShorts: s.moreShorts && s.moreShorts.running ? { ...s.moreShorts, running: false, text: "" } : s.moreShorts };
}
