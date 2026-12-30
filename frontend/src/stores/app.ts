import { create } from "zustand";
import { deriveAutoFree, toPayload, validateRows, type GeminiKeyRow, type GeminiKeyStatus } from "./geminiKeys";

import * as engine from "../engine";
import type { CommandInput, RunSettings } from "../types/protocol";
import { blankJob, defaultAutoSetupSteps, engineDown, initialData, reduce, type AppData } from "./reduce";
import type { GapId } from "./onboarding";
import { loadSession, saveSession } from "./session";
import { DEFAULT_CHOICES, loadChoices, loadPrefs, saveChoices, savePrefs, toRunSettings, withProfile, type SetupChoices, type StorageLike } from "./setup";

export type KeyCheckResult = { ok: true; count: number } | { ok: false; why: string };

/** The choices with the DERIVED free-only flag: no "paid" Gemini key or a ₪0 cap = free-only (no user-facing switch). */
export const resolveChoices = (c: SetupChoices): SetupChoices => {
  const s = useApp.getState();
  return { ...c, autoFree: deriveAutoFree(c.provider, s.keys, s.budget?.cap_ils) };
};

export type Screen = "hub" | "new" | "setup" | "processing" | "review" | "settings" | "learning";

/** "צור והתחל עיבוד": create the project -> copy the raw video into input/ -> select it -> start. Each step answers with an event. */
export interface Launch {
  re: string;
  name: string;
  source: string;
  selected: string[] | null;
  choices: SetupChoices;
  step: "creating" | "copying" | "starting" | "failed";
  dir: string | null;
  selRe: string | null;
  error: string | null;
}

interface UiState {
  screen: Screen;
  currentDir: string | null;
  choices: SetupChoices;
  inheritedFrom: string | null;
  setupLoadedFor: string | null;
  submitting: boolean;
  previewReq: { a: number; b: number } | null;
  jobDir: string | null;
  jobPausedForReview: boolean;
  jobChoices: SetupChoices | null;
  pausedForReview: boolean;     // the run stops after `decide` so a human can review before optimize/export
  launch: Launch | null;
  onboardingSteps: GapId[] | null;      // the first-run pop-up is open with these steps (fixed when it opens: a saved step must not reorder or close it)
  outdatedCut: { dir: string; canAccept: boolean; reason?: string } | null;      // the engine refused to export a reviewed cut whose inputs changed: the editor chooses
}

export type Store = AppData & UiState;

const uiDefaults = (): UiState => ({ screen: "hub", currentDir: null, choices: DEFAULT_CHOICES, inheritedFrom: null, setupLoadedFor: null, submitting: false,
  previewReq: null, jobDir: null, jobPausedForReview: false, jobChoices: null, pausedForReview: false, launch: null, onboardingSteps: null, outdatedCut: null });

export const useApp = create<Store>(() => ({ ...initialData(), ...uiDefaults() }));

const get = () => useApp.getState();
const set = (p: Partial<Store>) => useApp.setState(p);

export function storage(): StorageLike {
  try {
    return window.localStorage;
  } catch {
    const m = new Map<string, string>();
    return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v) };
  }
}

export const nav = {
  go(screen: Screen): void {
    if (screen === "new") {                                                              // a fresh project: the numbers saved in Settings + the last-used AI choices
      const l = get().launch;
      if (l && l.step !== "failed") {
        set({ screen, viewer: null, currentDir: l.dir, choices: l.choices, review: null, preview: null, previewReq: null, inheritedFrom: null, pausedForReview: false });
        return;
      }          // a launch in flight: just look at it again
      set({ screen, viewer: null, currentDir: null, review: null, preview: null, previewReq: null, pausedForReview: false,
            choices: withProfile(loadPrefs(storage()), get().persona), inheritedFrom: null, launch: null });
      return;
    }
    set({ screen, viewer: null, ...(screen === "hub" ? { lastCleaned: null } : {}) });
    if (screen === "hub") saveSession(storage(), { screen, projectDir: null });          // the editor left the project: restart on the project list
    else if (screen !== "processing" && screen !== "learning") saveSession(storage(), { screen });
  },
  /** Back to a run that kept going in the background. */
  watchJob(): void {
    const { jobDir: dir, jobPausedForReview, jobChoices } = get();
    if (!dir) return;
    const p = get().projects.find((x) => x.dir === dir);
    const base = jobChoices ?? loadChoices(storage(), dir).choices;
    const choices = { ...base, allowCloud: p?.allow_cloud ?? base.allowCloud };
    set({ screen: "processing", currentDir: dir, choices, pausedForReview: jobPausedForReview,
          review: null, preview: null, previewReq: null, inheritedFrom: null, viewer: null });
  },
  async open(dir: string): Promise<void> {
    const p = get().projects.find((x) => x.dir === dir);
    set({ currentDir: dir, review: null, preview: null, previewReq: null, modelDownload: null });
    await actions.scan(dir);
    void engine.invokeNative("watch_project", { projectDir: dir }).catch(() => undefined);
    const done = p?.outputs.some((o) => o.kind === "master");
    const awaiting = p?.stage === "awaiting_review";
    const { choices, inheritedFrom } = loadChoices(storage(), dir);
    // The privacy switch lives in project.json (the engine enforces THAT one): never trust a stored or inherited copy.
    const loaded = { ...choices, allowCloud: p?.allow_cloud ?? true };      // project.json is the truth; a stored offline project is never flipped silently (Setup offers an explicit button)
    if (awaiting) {                                   // a run paused after `decide`: back to the review it is waiting for
      set({ screen: "review", choices: loaded, inheritedFrom, pausedForReview: true });
      void engine.send({ type: "get_review", project_dir: dir } as never);
    } else if (done) {
      void actions.metrics(dir);
      set({ screen: "review", choices: loaded, inheritedFrom, pausedForReview: false });
    } else {
      set({ screen: "setup", choices: loaded, inheritedFrom, setupLoadedFor: dir });
    }
    saveSession(storage(), { projectDir: dir, screen: get().screen === "processing" ? "setup" : (get().screen as "setup" | "review") });
  },
};

/** Absolute transcript word indices per keep; the engine ignores entries equal to its own choice and validates the rest. */
export type ReviewEdges = Record<string, { start?: number; end?: number }>;

let lastFromStage: string | undefined;
let acceptedDir: string | null = null;      // the last export run was an accepted outdated cut of this project (its retry must not ask again)
let submittedWhilePaused = false;      // where Review stood when the export was sent: restored if the engine refuses it

/** The sidecar may still be starting when the app boots: retry a refused send every 0.5 s for up to 5 s, silently, before giving up. */
async function sendWithRetry(msg: object, totalMs = 5000): Promise<void> {
  const t0 = Date.now();
  for (;;) {
    try {
      await engine.send(msg as never);
      return;
    } catch (e) {
      if (Date.now() - t0 >= totalMs) throw e;
      await new Promise((r) => setTimeout(r, 500));
    }
  }
}

/** Send a start_job; a dead engine must end the "starting" state instead of leaving it spinning. */
async function sendJob(cmd: Record<string, unknown>): Promise<void> {
  try {
    await engine.send(cmd as never);
  } catch (err) {
    useApp.setState((s) => ({ job: { ...s.job, status: "failed", error: { code: "E_ENGINE_DOWN", he_message: "המנוע אינו זמין. הפעילו אותו מחדש ונסו שוב.", stage: null, retryable: true, details: {}, technical: "engine unreachable (send failed)" } }, lastError: lastErrorOf(err) }) as Partial<Store>);
  }
}

async function sendIntel(cmd: Record<string, unknown>): Promise<void> {
  if (get().intel.running || get().autoSetup.running) return;
  const id = engine.nextId("intel");
  useApp.setState((s) => ({ intel: { ...s.intel, re: id, running: true, text: "מתחיל…", currentTitle: null, itemStage: null, itemPercent: null, activeModel: null, done: null, error: null } }));
  try {
    await engine.send({ ...cmd, id, auto_free: resolveChoices(get().choices).autoFree } as never);
  } catch (e) {
    const err = lastErrorOf(e);
    const transport = e instanceof engine.TransportError;
    useApp.setState((s) => ({
      intel: {
        ...s.intel, re: null, running: false, text: "", currentTitle: null, itemStage: null, itemPercent: null, activeModel: null,
        error: transport
          ? { code: "E_ENGINE_DOWN", he_message: "המנוע אינו זמין. הפעילו אותו מחדש ונסו שוב.", technical: "engine unreachable (send failed)" }
          : { code: err.code, he_message: err.he_message, technical: null },
      },
      ...(transport ? {} : { lastError: err }),
    }));
  }
}

export const learning = {
  get: () => engine.send({ type: "get_learning_catalog" } as never),
  aiRate: () => sendIntel({ type: "rate_catalog_videos" }),
  resetAi: (include_editor_overrides = false) => engine.send({ type: "reset_ai_ratings", include_editor_overrides } as never),
  /** Clears AI ratings + the generated guides (raw metadata, keys, caps and the spend ledger stay); the engine re-emits catalog + intelligence status, the open guide preview is blanked at once. */
  resetInsights: async () => {
    await engine.send({ type: "reset_ai_insights" } as never);
    useApp.setState((s) => ({ intel: { ...s.intel, done: null, file: s.intel.file && s.intel.file.name !== "catalog" ? { ...s.intel.file, text: "", mtime: null } : s.intel.file } }));
  },
  /** Opens the subtitle window; the text itself is asked for only now. */
  openTranscript: async (platform: string, video_id: string, title: string) => {
    const mine = { platform, id: video_id, title, data: null, error: null };
    useApp.setState({ transcript: mine });
    const error = await confirmed({ type: "get_video_transcript", platform, video_id } as never, "video_transcript");
    if (error) useApp.setState((s) => (s.transcript === mine ? { transcript: { ...mine, error } } : s));
  },
  closeTranscript: () => useApp.setState({ transcript: null }),
  rate: (platform: string, video_id: string, f: { editor_rating?: number; editor_note?: string }) => engine.send({ type: "save_catalog_rating", platform, video_id, ...f } as never),
};

export const budget = {
  get: () => engine.send({ type: "get_budget" } as never),
  set: (cap_ils: number | null) => engine.send({ type: "set_budget", cap_ils } as never),
  reset: () => engine.send({ type: "set_budget", cap_ils: useApp.getState().budget?.cap_ils ?? 0, reset: true } as never),
  /** Spend-only reset (all keys, or one fingerprint): caps and saved keys stay; a stale "budget reached" error is dropped once it succeeds. */
  resetSpend: async (key?: string) => {
    await engine.send({ type: "reset_budget_spend", ...(key ? { key } : {}) } as never);
    useApp.setState((s) => ({
      lastError: s.lastError?.code === "E_BUDGET_CAP_REACHED" ? null : s.lastError,
      intel: s.intel.error?.code === "E_BUDGET_CAP_REACHED" ? { ...s.intel, error: null } : s.intel,
    }));
  },
};

export const intelligence = {
  refreshMetrics: () => sendIntel({ type: "sync_playlists", force_refresh_metadata: true }),
  openFolder: () => engine.send({ type: "open_intelligence_folder" } as never),
  status: () => engine.send({ type: "get_intelligence_status" } as never),
  /** Resolves with null once the engine saved the list, or with the reason it was refused (the saved list is then unchanged). */
  save: (urls: string[]) => confirmed({ type: "save_playlist_sources", urls } as never, "intelligence_status"),
  /** The language subtitles are collected and shown in (a sync preference, not part of the profile). */
  setSubtitleLang: (subtitle_lang: "he" | "en") => confirmed({ type: "save_playlist_sources", subtitle_lang } as never, "intelligence_status"),
  sync: (insightsOnly = false) => sendIntel({ type: "sync_playlists", insights_only: insightsOnly }),
  read: (name: string) => engine.send({ type: "read_intelligence_file", name } as never),
  /** Waits for the running sync to end: done, failed, cancelled or the engine went down (the store clears `running` in every one of them). */
  settled: () => new Promise<void>((resolve) => {
    if (!get().intel.running) return resolve();
    const off = useApp.subscribe((s) => { if (!s.intel.running) { off(); resolve(); } });
  }),
};

const BIDI_MARKS = /[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g;

/** Strip invisible BiDi/BOM marks and surrounding Explorer quotes from a user-entered folder path. */
export function cleanWorkspacePath(raw: string): string {
  let s = raw.replace(BIDI_MARKS, "").trim();
  if (s.length >= 2 && s[0] === s[s.length - 1] && (s[0] === '"' || s[0] === "'")) {
    s = s.slice(1, -1).replace(BIDI_MARKS, "").trim();
  }
  return s;
}

const KEY_ERRORS = new Set(["E_API_KEY_MISSING", "E_API_AUTH", "E_API_DAILY_QUOTA", "E_API_RATE_LIMIT"]);
/** A fresh key makes the old key-related errors stale. */
function clearStaleKeyErrors(): void {
  useApp.setState((s) => ({
    lastError: s.lastError && KEY_ERRORS.has(s.lastError.code) ? null : s.lastError,
    intel: s.intel.error && KEY_ERRORS.has(s.intel.error.code) ? { ...s.intel, error: null } : s.intel,
    autoSetup: s.autoSetup.error && KEY_ERRORS.has(s.autoSetup.error.code) ? { ...s.autoSetup, error: null } : s.autoSetup,
  }));
}

export const actions = {
  /** Saves profile fields and waits for the engine: null = saved, otherwise the reason in Hebrew. */
  saveProfile: (fields: Record<string, unknown>) => confirmed({ type: "patch_persona", scope: "app", fields } as never, "persona_saved"),
  send: (c: CommandInput) => engine.send(c as never),

  async connect(path: string): Promise<void> {
    const cleaned = cleanWorkspacePath(path);
    if (!cleaned) return;
    cancelRestoreTimer();
    if (get().lastError?.code.startsWith("E_WORKSPACE_")) set({ lastError: null });
    await sendWithRetry({ type: "workspace_connect", id: engine.nextId("ws"), path: cleaned, create_marker: true });   // set_workspace follows the engine's `workspace_info`
  },
  async pickWorkspace(): Promise<void> {
    const p = await actions.pickNative<string | null>("pick_folder");
    if (p) await actions.connect(p);
  },
  /** A native Explorer dialog. When it cannot open (headless, already open) the editor is told to type the path instead; a dead server is the status pill's job. */
  async pickNative<T>(cmd: "pick_folder" | "pick_videos"): Promise<T | null> {
    try {
      return await engine.invokeNative<T | null>(cmd);
    } catch (e) {
      if (!(e instanceof engine.TransportError)) {
        const busy = (e as { status?: number }).status === 409;
        set({ lastError: { code: "E_INTERNAL", he_message: busy ? "חלון בחירה כבר פתוח. סגרו אותו או בחרו בו." : "לא ניתן לפתוח את חלון הבחירה. אפשר להקליד או להדביק נתיב ידנית.", re: null } });
      }
      return null;
    }
  },
  /** The New Project screen's one button: everything after the click is driven by the engine's answers (see the event handler). */
  async launchProject(p: { name: string; source: string; selected: string[] | null }): Promise<void> {
    const cur = get().launch;
    if ((cur && cur.step !== "failed") || !p.name.trim() || !p.source.trim()) return;
    if (cur?.step === "failed" && cur.dir && get().currentDir === cur.dir) {     // the project already exists (the copy failed / was cancelled): retry the copy only
      const nextName = p.name.trim();
      set({ launch: { ...cur, name: nextName, source: p.source.trim(), selected: p.selected, choices: get().choices, step: "copying", error: null } });
      if (nextName !== cur.name || p.selected !== null || cur.selected !== null) {
        void engine.send({ type: "update_project_meta", project_dir: cur.dir,
                           ...(nextName !== cur.name ? { display_name: nextName } : {}),
                           ...(p.selected !== null || cur.selected !== null ? { selected_short_example_ids: p.selected } : {}) } as never).catch(() => undefined);
      }
      await actions.importVideo(p.source.trim(), cur.dir);
      return;
    }
    const re = engine.nextId("np");
    set({ launch: { re, name: p.name.trim(), source: p.source.trim(), selected: p.selected, choices: get().choices, step: "creating", dir: null, selRe: null, error: null } });
    try {
      await engine.send({ type: "create_project", id: re, display_name: p.name.trim() } as never);
    } catch (e) {
      set({ launch: { ...get().launch!, step: "failed", error: lastErrorOf(e).he_message } });
    }
  },
  async createProject(name: string): Promise<void> {
    await engine.send({ type: "create_project", display_name: name } as never);
    await engine.send({ type: "list_projects" } as never);
  },
  scan: (dir: string) => engine.send({ type: "scan_project", project_dir: dir } as never),
  metrics: (dir: string) => engine.send({ type: "get_episode_metrics", project_dir: dir } as never),

  /** KISS-1: delete the heavy scratch only; the engine keeps transcript.json, metadata and output/. */
  downloadModel: () => engine.send({ type: "download_model" } as never),
  async runAutoSetup(): Promise<void> {
    if (get().autoSetup.running || get().intel.running) return;
    const id = engine.nextId("setup");
    useApp.setState((s) => ({
      autoSetup: {
        ...s.autoSetup,
        re: id,
        running: true,
        step: "cleanup",
        stepIndex: 1,
        text: "מתחיל הגדרה וסנכרון אוטומטי…",
        doneBytes: null,
        totalBytes: null,
        doneItems: null,
        totalItems: null,
        percent: null,
        currentTitle: null,
        itemStage: null, itemPercent: null, activeModel: null,
        steps: defaultAutoSetupSteps().map((st, idx) => (idx === 0 ? { ...st, status: "running" as const } : st)),
        done: null,
        error: null,
      },
    }));
    try {
      await engine.send({ type: "full_auto_setup", id, auto_free: resolveChoices(get().choices).autoFree } as never);
    } catch (e) {
      const err = lastErrorOf(e);
      const transport = e instanceof engine.TransportError;
      const errMsg = transport ? "המנוע אינו זמין. הפעילו אותו מחדש ונסו שוב." : err.he_message;
      useApp.setState((s) => ({
        autoSetup: {
          ...s.autoSetup,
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
          steps: s.autoSetup.steps.map((st) => (st.status === "running" ? { ...st, status: "error" as const, detail_he: errMsg } : st)),
          error: {
            code: transport ? "E_ENGINE_DOWN" : err.code,
            he_message: errMsg,
            technical: transport ? "engine unreachable (send failed)" : null,
          },
        },
        ...(transport ? {} : { lastError: err }),
      }));
    }
  },
  deleteProject: (dir: string) => engine.send({ type: "delete_project", project_dir: dir } as never),
  cleanCache: (dir: string) => engine.send({ type: "clean_project_cache", project_dir: dir } as never),

  setChoices(patch: Partial<SetupChoices>): void {
    const next = { ...get().choices, ...patch };
    set({ choices: next });
    const dir = get().currentDir;
    if (dir) saveChoices(storage(), dir, get().projects.find((p) => p.dir === dir)?.display_name ?? dir, next);
    else savePrefs(storage(), next);                                                     // the model picker in Settings works without a project too
  },
  /** Extra Shorts for a finished episode (no ingest / ASR / master render). `render` false = find them first, the editor approves, then `renderMoreShorts`. */
  async generateMoreShorts(p: { dir: string; count: number; minSec: number; maxSec: number; guidance: string; render: boolean }): Promise<void> {
    if (get().moreShorts?.running) return;
    const id = engine.nextId("ms");
    set({ moreShorts: { re: id, dir: p.dir, running: true, percent: 0, text: "מתחיל…", shorts: null, rendered: false } });
    try {
      await engine.send({ type: "generate_more_shorts", id, project_dir: p.dir, count: p.count, min_sec: p.minSec, max_sec: p.maxSec,
                          ...(p.guidance.trim() ? { guidance: p.guidance.trim() } : {}), render: p.render } as never);
    } catch (e) {
      set({ moreShorts: null });
      if (!(e instanceof engine.TransportError)) set({ lastError: lastErrorOf(e) });
    }
  },
  async renderMoreShorts(dir: string, ids: string[]): Promise<void> {
    const cur = get().moreShorts;
    if (!cur || cur.running) return;
    const id = engine.nextId("ms");
    set({ moreShorts: { ...cur, re: id, running: true, percent: 0, text: "מתחיל…" } });
    try {
      await engine.send({ type: "render_more_shorts", id, project_dir: dir, ids } as never);
    } catch (e) {
      set({ moreShorts: { ...cur, running: false } });
      if (!(e instanceof engine.TransportError)) set({ lastError: lastErrorOf(e) });
    }
  },
  closeMoreShorts(): void {
    if (get().moreShorts?.running) void actions.cancel();      // closing the panel stops the run (it would block the next one with E_BUSY)
    set({ moreShorts: null });
  },
  /** The editor's explicit consent to send transcript text to the AI provider for this project (older projects had the offline switch on). */
  async allowCloud(): Promise<void> {
    const dir = get().currentDir;
    if (!dir) return;
    actions.setChoices({ allowCloud: true });
    await engine.send({ type: "update_project_meta", project_dir: dir, allow_cloud: true } as never);
  },
  /** Setup: a raw video from anywhere on this PC. The engine copies it into <project>/input/ (progress events) and `input_copied` selects it. */
  async importVideo(source: string, projectDir?: string): Promise<void> {
    const dir = projectDir ?? get().currentDir;
    const src = source.trim();
    const failLaunch = (msg: string) => { const l = get().launch; if (l && l.step === "copying") set({ launch: { ...l, step: "failed", error: msg } }); };
    if (!dir || !src) return;
    if (get().inputCopy) { failLaunch("עוד קובץ מועתק כרגע. המתינו לסיום ונסו שוב."); return; }
    const id = engine.nextId("cp");
    const phase = /^[a-zA-Z][a-zA-Z0-9+.-]+:/.test(src) ? "download" : "copy";
    set({ inputCopy: { re: id, name: "", copied: 0, total: 0, phase } });
    try {
      await engine.send({ type: "import_input_video", id, project_dir: dir, source: src } as never);
    } catch (e) {
      set({ inputCopy: null });
      failLaunch(lastErrorOf(e).he_message);
      if (!(e instanceof engine.TransportError)) set({ lastError: lastErrorOf(e) });
    }
  },
  async pickVideo(): Promise<void> {
    const r = await actions.pickNative<string[] | string | null>("pick_videos");
    const first = Array.isArray(r) ? r[0] : r;
    if (first) await actions.importVideo(first);
  },

  async start(settingsOverride?: RunSettings, fromStage?: string, target?: { dir: string; choices: SetupChoices; background?: boolean }): Promise<void> {
    const currentDir = target?.dir ?? get().currentDir;
    const choices = target?.choices ?? get().choices;
    if (!currentDir) return;
    const name = get().projects.find((p) => p.dir === currentDir)?.display_name ?? currentDir;
    saveChoices(storage(), currentDir, name, choices);
    const id = engine.nextId("job");
    const willPause = Boolean(choices.pauseForReview && !fromStage);
    if (target?.background) {
      set({ jobDir: currentDir, jobPausedForReview: willPause, jobChoices: choices, startReqId: id, modelDownload: null });
    } else {
      set({ screen: "processing", currentDir, choices, jobDir: currentDir, jobPausedForReview: willPause, jobChoices: choices,
            startReqId: id, modelDownload: null, pausedForReview: willPause, review: null, preview: null, previewReq: null });
    }
    useApp.setState({ job: { ...blankJob(), status: "starting" } });
    lastFromStage = fromStage;
    await sendJob({ type: "start_job", id, project_dir: currentDir, mode: choices.mode, settings: settingsOverride ?? toRunSettings(resolveChoices(choices)),
                    ...(willPause ? { until_stage: "decide" } : {}), ...(fromStage ? { from_stage: fromStage } : {}) });
  },
  cancel: () => engine.send({ type: "cancel" } as never),
  /** Human edits from Review: engine stores them in review.json, then optimize+export re-run from the saved decisions. */
  async submitReview(dropKeeps: string[], dropShorts: string[], edges: ReviewEdges = {}, shortTitles: Record<string, string> = {},
                     extra: { restore_gaps?: string[]; short_edges?: Record<string, { start?: number; end?: number }>; order_ids?: string[] } = {}): Promise<void> {
    const { currentDir, submitting } = get();
    if (!currentDir || submitting) return;
    set({ submitting: true });
    try {
      // The engine must accept the edits BEFORE the re-run, or the run would silently export without them.
      await request({ type: "submit_review", review: { project_dir: currentDir, drop_keeps: dropKeeps, drop_shorts: dropShorts, edges, short_titles: shortTitles, ...extra } });
    } catch (err) {
      set({ submitting: false, lastError: lastErrorOf(err) });
      return;
    }
    submittedWhilePaused = get().pausedForReview;
    await actions.exportReviewed();
  },
  /** Render the reviewed cut. `acceptOutdated` = the editor's explicit "export it as it is" after E_CUT_OUTDATED. The engine keeps the settings the cut was made with. */
  async exportReviewed(acceptOutdated = false): Promise<void> {
    const { currentDir, choices } = get();
    if (!currentDir) return;
    const id = engine.nextId("job");
    set({ outdatedCut: null, submitting: false, pausedForReview: false, jobDir: currentDir, jobPausedForReview: false, jobChoices: choices,
          startReqId: id, screen: "processing", modelDownload: null });
    useApp.setState({ job: { ...blankJob(), status: "starting" } });
    lastFromStage = "review";
    acceptedDir = acceptOutdated ? currentDir : null;
    await sendJob({ type: "start_job", id, project_dir: currentDir, mode: choices.mode, settings: toRunSettings(resolveChoices(choices)), from_stage: "review",
                    ...(acceptOutdated ? { accept_outdated_cut: true } : {}) });
  },
  async resume(): Promise<void> {
    if (lastFromStage === "decide") return actions.rerunDecide();      // same stop in Review + fresh AI replies. In memory only: after an app restart the retry kind is not known
    if (lastFromStage === "review" && acceptedDir && acceptedDir === get().currentDir) return actions.exportReviewed(true);      // a retry of an export the editor already accepted
    await actions.start(undefined, lastFromStage);
  },

  async view(path: string): Promise<void> {
    await engine.send({ type: "preview_text", path } as never);
  },
  closeViewer: () => set({ viewer: null }),
  reveal: (path: string) => engine.invokeNative("reveal", { path }),

  // ---------------------------------------------------------------- AI keys & live models
  async refreshKeys(): Promise<void> {
    try {
      const st = await engine.invokeNative<{ gemini?: boolean; gemini_free?: boolean; gemini_paid?: boolean; anthropic?: boolean; gemini_keys?: GeminiKeyStatus[] } | null>("api_key_status");
      const list = st?.gemini_keys ?? [];
      set({ keys: { gemini: !!(st?.gemini || st?.gemini_free || st?.gemini_paid || list.length), anthropic: !!st?.anthropic, ...(list.length ? { gemini_keys: list } : {}) }, keysLoaded: true });   // typed keys leave the legacy `gemini` flag false: any saved key counts
    } catch {
      /* keychain unavailable: leave as is. `keysLoaded` stays false: an unread key list must never look like an empty one */
    }
  },
  async saveKey(provider: "anthropic", key: string): Promise<boolean> {
    try {
      await engine.invokeNative("set_api_key", { provider, key });
    } catch {
      set({ lastError: { code: "E_API_KEY_MISSING", he_message: "שמירת המפתח במחזיק המפתחות של Windows נכשלה", re: null } });
      return false;
    }
    clearStaleKeyErrors();
    await actions.refreshKeys();
    return true;
  },
  /** Save the whole Gemini key list. `native set_gemini_keys {entries}`: an entry WITHOUT `key` keeps its saved key (the shell merges by id and
   *  builds `gemini_keys` for `init` / `set_api_keys`). */
  async saveGeminiKeys(rows: GeminiKeyRow[]): Promise<boolean> {
    if (Object.keys(validateRows(rows)).length) return false;
    try {
      await engine.invokeNative("set_gemini_keys", { entries: toPayload(rows) });
    } catch {
      set({ lastError: { code: "E_API_KEY_MISSING", he_message: "שמירת המפתחות נכשלה", re: null } });
      return false;
    }
    clearStaleKeyErrors();
    await actions.refreshKeys();
    return true;
  },
  async deleteKey(provider: "gemini" | "anthropic"): Promise<void> {
    try {
      await engine.invokeNative("delete_api_key", { provider });
    } catch {
      set({ lastError: { code: "E_API_KEY_MISSING", he_message: "מחיקת המפתח נכשלה", re: null } });
    }
    await actions.refreshKeys();
  },
  async listModels(provider: "gemini" | "anthropic", forceRefresh = false, apiKey?: string): Promise<void> {
    set({ modelsLoading: { ...get().modelsLoading, [provider]: true } });
    try {
      await engine.invokeNative("list_models", { requestId: engine.nextId("lm"), provider, forceRefresh, apiKey: apiKey || null, projectDir: get().currentDir });
    } catch {
      set({ modelsLoading: { ...get().modelsLoading, [provider]: false } });
    }
  },
  /** Side-effect-free key check: `list_models` with the typed (unsaved) key, zero generation tokens. Only fixed Hebrew reasons come back, never the engine's raw text or the key. */
  checkGeminiKey(apiKey: string, timeoutMs = 45_000): Promise<KeyCheckResult> {
    const requestId = engine.nextId("kc");
    return new Promise<KeyCheckResult>((resolve) => {
      let settled = false;
      const finish = (r: KeyCheckResult) => { if (settled) return; settled = true; clearTimeout(timer); resolve(r); setTimeout(() => keyChecks.delete(requestId), 60_000); };   // keep swallowing the late price refresh
      const timer = setTimeout(() => finish({ ok: false, why: "הבדיקה לא הסתיימה בזמן" }), timeoutMs);
      keyChecks.set(requestId, finish);
      engine.invokeNative("list_models", { requestId, provider: "gemini", forceRefresh: true, apiKey, projectDir: get().currentDir })
        .catch(() => finish({ ok: false, why: "המנוע לא זמין" }));
    });
  },
  async testModel(provider: "gemini" | "anthropic", modelId: string, apiKey?: string): Promise<void> {
    set({ modelTest: { ...get().modelTest, [provider]: "pending" } });
    try {
      await engine.invokeNative("test_model", { requestId: engine.nextId("tm"), provider, modelId, apiKey: apiKey || null, projectDir: get().currentDir });
    } catch {
      set({ modelTest: { ...get().modelTest, [provider]: null } });
    }
  },
  /** "התחבר מחדש": the desktop shell restarts its sidecar; the browser dev bridge re-probes the local server from scratch. */
  /** The top-bar refresh: reconnect when the engine is down, re-probe, and reload the project list. */
  async refresh(): Promise<void> {
    if (get().engine.health !== "ready") await actions.reconnect();
    await probe();
    void engine.send({ type: "list_projects" } as never).catch(() => undefined);
  },
  openFolder: (path: string) => engine.invokeNative("open_folder", { path }),
  exportDiagnostics: () => engine.send({ type: "export_diagnostics" } as never),
  cleanPreview: (dir?: string) => engine.send({ type: "clean_preview_cache", project_dir: dir ?? null } as never),
  /** Re-run ONLY `decide` on the transcript already on disk (seconds, no re-transcription), then back to Review. */
  async rerunDecide(): Promise<void> {
    const { currentDir, choices } = get();
    if (!currentDir) return;
    const id = engine.nextId("job");
    set({ outdatedCut: null, screen: "processing", jobDir: currentDir, jobPausedForReview: true, jobChoices: choices, startReqId: id,
          modelDownload: null, pausedForReview: true, review: null, preview: null, previewReq: null });
    useApp.setState({ job: { ...blankJob(), status: "starting" } });
    lastFromStage = "decide";
    await sendJob({ type: "start_job", id, project_dir: currentDir, mode: choices.mode, settings: toRunSettings(resolveChoices(choices)), from_stage: "decide", until_stage: "decide", fresh_ai: true });
  },
  async reconnect(): Promise<boolean> {
    if (get().engine.mode === "tauri") return actions.restartEngine();
    set({ engine: { ...get().engine, health: "starting", reason: null } });
    stop?.();
    engine.resetBridge();
    await bootstrap();
    await probe();
    return get().engine.health === "ready";
  },
  async restartEngine(): Promise<boolean> {
    set({ engine: { ...get().engine, health: "starting", reason: null } });
    try {
      await engine.invokeNative("engine_restart");
      return true;
    } catch {
      set({ engine: { ...get().engine, health: "down", reason: "spawn_failed" } });
      return false;
    }
  },
  /** A preview of [a, b] source seconds; only the reply for the LATEST request is shown. */
  preview(a: number, b: number): void {
    const dir = get().currentDir;
    if (!dir) return;
    set({ previewReq: { a, b }, preview: null });                                     // never keep showing the previous clip while the new one is cut
    void engine.send({ type: "preview_request", project_dir: dir, src_in: a, src_out: b } as never);
  },
  dismissOutdatedCut: () => set({ outdatedCut: null }),
  dismissError: () => set({ lastError: null }),
  dismissIntelError: () => useApp.setState((s) => ({ intel: { ...s.intel, error: null }, ...(s.lastError?.code === s.intel.error?.code ? { lastError: null } : {}) })),
};

/** Per-key checks (Settings "בדוק"): their `models` / `error` replies are consumed here and never reach the reducer, so a check cannot repaint the model list or raise a toast. */
const keyChecks = new Map<string, (r: KeyCheckResult) => void>();
const KEY_CHECK_WHY: Record<string, string> = {
  E_API_AUTH: "Google דחתה את המפתח", E_API_KEY_MISSING: "לא הוזן מפתח", E_API_RATE_LIMIT: "המכסה מלאה כרגע", E_API_DAILY_QUOTA: "מכסת היום נוצלה",
  E_API_NETWORK: "אין חיבור לרשת", E_API_OVERLOADED: "שירות Google עמוס כרגע", E_LOCAL_ONLY: "הענן חסום בפרויקט הזה",
};

const waiters = new Map<string, { until?: string; ok: () => void; fail: (e: Error) => void }>();

/** Send a command and wait for its `ack` or its own answer event `until` (resolves), or its `error` / a failed send / no answer in time (rejects).
 *  Every way out clears the timer and the waiter. */
function request(cmd: CommandInput, timeoutMs = 15000, until?: string): Promise<void> {
  const id = engine.nextId("rq");
  return new Promise<void>((resolve, reject) => {
    const end = () => { clearTimeout(timer); waiters.delete(id); };
    const ok = () => { end(); resolve(); };
    const fail = (e: Error) => { end(); reject(e); };
    const timer = setTimeout(() => fail(Object.assign(new Error("timeout"), { code: "E_PROTOCOL", he: "המנוע לא ענה בזמן" })), timeoutMs);
    waiters.set(id, { until, ok, fail });
    engine.send({ ...(cmd as object), id } as never).catch((e: unknown) => fail(e as Error));
  });
}

/** `request` for a form that shows the failure next to its own field: never rejects, and the same error is not repeated as a toast. */
async function confirmed(cmd: CommandInput, until: string): Promise<string | null> {
  try {
    await request(cmd, undefined, until);
    return null;
  } catch (e) {
    const err = e instanceof engine.TransportError ? { code: "E_ENGINE_DOWN", he_message: "המנוע אינו זמין. הפעילו אותו מחדש ונסו שוב." } : lastErrorOf(e);
    if (get().lastError?.code === err.code && get().lastError?.he_message === err.he_message) set({ lastError: null });
    return err.he_message;
  }
}

function lastErrorOf(err: unknown): { code: string; he_message: string; re: string | null } {
  const e = err as { code?: string; he?: string };
  return { code: e.code ?? "E_INTERNAL", he_message: e.he ?? "הפעולה נכשלה", re: null };
}

interface EngineSnapshot { running: boolean; ready: boolean; job_active: boolean; status?: { state: string; reason?: string; log_path?: string } }

const PROBE_MS = 5000;

let probeFails = 0;
const OUTAGE_PROBES = 3;       // a running job is only failed after this many consecutive failed health checks (~15 s), never on one blip

/** The engine cannot be reached right now: the pill flips at once (a transport error never waits for the next poll),
 *  but a running job is left alone: a dropped stream or one slow /health during a heavy job is not a dead engine. */
function downLaunch(s: Store): Partial<Store> {
  return s.launch && s.launch.step !== "failed" ? { launch: { ...s.launch, step: "failed", error: "המנוע אינו זמין. הפעילו אותו מחדש ונסו שוב." } } : {};
}

function markUnreachable(): void {
  if (get().engine.health === "down") return;
  useApp.setState((s) => ({ ...s, ...downLaunch(s), engine: { ...s.engine, health: "down", reason: s.engine.mode === "mock" ? "no_engine" : "unreachable" } }) as Store);
}

/** One honest health check (`GET /health` in the browser, the sidecar status in Tauri). Bridges that cannot tell (tests) are left to events. */
export async function probe(): Promise<void> {
  const ok = await engine.ping();
  if (ok === null) return;
  const h = get().engine;
  if (!ok) {
    if (h.mode === "tauri" && h.health === "starting") return;                          // the sidecar is still booting: not an outage
    markUnreachable();
    if (++probeFails >= OUTAGE_PROBES || h.mode === "mock") {                            // confirmed outage: now the running job is really lost
      useApp.setState((s) => ({ ...engineDown(s, s.engine.mode === "mock" ? "no_engine" : "unreachable", null), ...downLaunch(s) }) as Store);
    }
    return;
  }
  probeFails = 0;
  if (h.health === "down" && h.reason === "unreachable") {                              // the server came back
    useApp.setState((s) => ({ ...s, engine: { ...s.engine, health: "ready", reason: null } }) as Store);
    void actions.refreshKeys();
    void engine.send({ type: "list_projects" } as never).catch(() => undefined);
  }
}

let started = false;
let stop: (() => void) | null = null;
/** Wire the engine bridge into the store once. Returns an unsubscribe function. */
let pendingRestore: { projectDir: string | null } | null = null;
let restoreTried = false;
let restoreTimer: ReturnType<typeof setTimeout> | null = null;
const restoreWsIds = new Set<string>();

function cancelRestoreTimer(): void {
  if (restoreTimer !== null) {
    clearTimeout(restoreTimer);
    restoreTimer = null;
  }
}

/** The GPU probe runs a few seconds after the engine starts: poll `/health` every 1.5 s (max 15 s) until it reports, so the pill never needs a refresh. */
export async function pollGpu(every = 1500, tries = 10): Promise<void> {
  const { bridgeMode } = await import("../lib/tauriBridge");
  if (get().gpu || (bridgeMode() !== "http" && bridgeMode() !== "tauri")) return;
  useApp.setState((s) => ({ ...s, gpuPending: true }) as Store);
  for (let i = 0; i < tries && !get().gpu; i++) {
    const p = await engine.hardwareProfile();                        // Tauri has no /health: the heartbeat delivers it, this just waits
    if (p) { useApp.setState((s) => ({ ...s, gpu: p as Store["gpu"], gpuPending: false }) as Store); return; }
    await new Promise((r) => setTimeout(r, every));
  }
  useApp.setState((s) => ({ ...s, gpuPending: false }) as Store);
}

/** After every (re)start: load the persona + Shorts library so Settings and Setup are filled at once, reconnect the last workspace
 *  (unless the engine already has one: the dev server replays it) and reopen the last project. Once per page load. */
function restoreSession(): void {
  if (restoreTried) return;
  restoreTried = true;
  void engine.send({ type: "get_persona", scope: "app" } as never).catch(() => undefined);
  void engine.send({ type: "list_short_examples" } as never).catch(() => undefined);
  void intelligence.status().catch(() => undefined);
  void budget.get().catch(() => undefined);
  void pollGpu();
  const ses = loadSession(storage());
  const savedWs = ses.workspace ? cleanWorkspacePath(ses.workspace) : "";
  if (ses.workspace && !savedWs) saveSession(storage(), { workspace: null, projectDir: null, screen: null });
  pendingRestore = { projectDir: ses.projectDir };
  void sendWithRetry({ type: "list_projects" }).catch(() => undefined);              // the engine answers an empty list until a workspace is connected
  cancelRestoreTimer();
  restoreTimer = setTimeout(() => {
    restoreTimer = null;
    if (!get().workspace.path && savedWs) {
      const id = engine.nextId("rws");
      restoreWsIds.add(id);
      void sendWithRetry({ type: "workspace_connect", id, path: savedWs, create_marker: true }).catch(() => {
        restoreWsIds.delete(id);
      });
    }
  }, 400);
}

export async function bootstrap(): Promise<() => void> {
  if (started) return () => undefined;
  started = true;
  await engine.getBridge();
  const { bridgeMode } = await import("../lib/tauriBridge");
  useApp.setState((s) => ({ ...s, engine: { ...s.engine, mode: bridgeMode() } }) as Store);
  engine.setTransportErrorHandler(markUnreachable);
  const offE = await engine.onEvent((e) => {
    if (e.re && keyChecks.has(e.re) && (e.type === "models" || e.type === "error")) {          // a per-key check reply: report it, never reduce it
      keyChecks.get(e.re)!(e.type === "models" ? { ok: true, count: e.items.length } : { ok: false, why: KEY_CHECK_WHY[e.code] ?? "שגיאה לא צפויה" });
      return;
    }
    const w = e.re ? waiters.get(e.re) : undefined;
    if (w && (e.type === "ack" || e.type === "error" || e.type === w.until)) {
      if (e.type !== "error") w.ok();
      else w.fail(Object.assign(new Error(e.code), { code: e.code, he: e.he_message }));
    }
    if (e.type === "error" && e.re && restoreWsIds.delete(e.re)) {
      if (!get().workspace.path) {
        pendingRestore = null;
        saveSession(storage(), { workspace: null, projectDir: null, screen: null });
        const cur = get().screen;
        set({ projects: [], projectsLoaded: true, currentDir: null, screen: cur === "settings" || cur === "learning" ? cur : "hub" });
      }
      return;
    }
    const copyRe = get().inputCopy?.re ?? null;                   // read before the reducer clears it
    useApp.setState((s) => {
      // Replies for a project/request the user already left must not repaint the screen.
      if (e.type === "review_data" && e.project_dir !== s.currentDir) return s;
      if (e.type === "preview_ready" && (e.project_dir !== s.currentDir || !s.previewReq || s.previewReq.a !== e.src_in)) return s;
      const next = reduce(s, e) as Store;
      if (e.type === "persona" && !s.persona && s.screen === "new" && !s.launch && !s.currentDir) return { ...next, choices: withProfile(s.choices, e) };     // the profile arrived after the screen opened
      if (e.type === "project_scan" && e.summary.dir === s.currentDir) {
        return { ...next, choices: { ...next.choices, allowCloud: e.summary.allow_cloud } };       // project.json is the truth
      }
      return next;
    });
    if (e.type === "titles_ready" && e.project_dir === get().currentDir) void engine.send({ type: "get_review", project_dir: e.project_dir } as never);
    if (e.type === "workspace_info") {
      const saved = cleanWorkspacePath(loadSession(storage()).workspace ?? "");
      saveSession(storage(), saved === e.path ? { workspace: e.path } : { workspace: e.path, projectDir: null, screen: null });
      void engine.invokeNative("set_workspace", { path: e.path }).catch(() => undefined);         // only a path the engine accepted
      void engine.send({ type: "list_projects" } as never);
    }
    const launch = get().launch;
    if (e.type === "project_created" && launch && launch.step === "creating" && e.re === launch.re) {
      const onNew = get().screen === "new";
      set({ launch: { ...launch, step: "copying", dir: e.dir }, ...(onNew ? { currentDir: e.dir, inheritedFrom: null, setupLoadedFor: e.dir } : {}) });
      saveChoices(storage(), e.dir, launch.name, launch.choices);
      void engine.send({ type: "list_projects" } as never).catch(() => undefined);
      if (launch.selected !== null) void engine.send({ type: "update_project_meta", project_dir: e.dir, selected_short_example_ids: launch.selected } as never).catch(() => undefined);
      void actions.importVideo(launch.source, e.dir);
    }
    if (e.type === "input_copied") {
      const l = get().launch;
      const forLaunch = Boolean(l && l.step === "copying" && l.dir === e.project_dir);
      if (forLaunch || e.project_dir === get().currentDir) {
        const selRe = forLaunch ? engine.nextId("sel") : undefined;
        if (selRe && l) set({ launch: { ...l, step: "starting", selRe } });
        void engine.send({ type: "select_inputs", ...(selRe ? { id: selRe } : {}), project_dir: e.project_dir, video: [e.path] } as never);      // the video the editor just chose is the one that runs
      }
    }
    if (e.type === "inputs_selected" && launch && launch.step === "starting" && e.re === launch.selRe) {
      const here = get().screen;
      const target = launch.dir ? { dir: launch.dir, choices: launch.choices, background: here !== "new" } : undefined;
      set({ launch: null });
      void actions.start(undefined, undefined, target);
    }
    if (e.type === "error" && launch && launch.step !== "failed" && e.re
        && (e.re === launch.re || e.re === launch.selRe || (launch.step === "copying" && e.re === copyRe))) {
      set({ launch: { ...launch, step: "failed", error: e.he_message } });
    }
    if (e.type === "short_examples") {
      void engine.invokeNative("allow_shorts_library", { path: e.library_dir }).catch(() => undefined);     // lets the Tauri player open the saved videos
    }
    if (e.type === "job_cancelled" || (e.type === "error" && e.job)) {                 // the stage changed on disk: reopening must not read the cached "done"
      const dir = get().jobDir;
      if (dir) void Promise.resolve(actions.scan(dir)).catch(() => undefined);
    }
    if (e.type === "error" && e.job && e.code === "E_CUT_OUTDATED" && (!get().job.id || get().job.id === e.job)) {                    // nothing ran: back to Review with the saved edits, and ask
      const dir = get().jobDir;
      if (dir && get().screen === "processing") {
        set({ screen: "review", currentDir: dir, pausedForReview: submittedWhilePaused, lastError: null, outdatedCut: { dir, canAccept: Boolean((e.details as { can_accept?: boolean }).can_accept), reason: (e.details as { reason?: string }).reason } });
        void engine.send({ type: "get_review", project_dir: dir } as never);
      }
    }
    if (e.type === "job_done") {
      const dir = get().jobDir ?? get().currentDir;
      if (dir) {
        void actions.scan(dir);
        void actions.metrics(dir);
        void engine.send({ type: "list_projects" } as never);
      }
      if (get().pausedForReview && dir && get().screen === "processing") {                                     // the run stopped after `decide` on purpose
        useApp.setState((s) => ({ screen: "review", job: { ...s.job, status: "awaiting_review" }, currentDir: dir, ...(s.currentDir !== dir ? { review: null } : {}) }));
        void engine.send({ type: "get_review", project_dir: dir } as never);
      } else if (dir && get().screen === "processing") {                                                        // the editor is watching: straight to the results
        useApp.setState((s) => ({ screen: "review", currentDir: dir, preview: null, previewReq: null, ...(s.currentDir !== dir ? { review: null } : {}) }));
        saveSession(storage(), { projectDir: dir, screen: "review" });
      }
    }
    if (e.type === "projects" && pendingRestore && e.root === cleanWorkspacePath(loadSession(storage()).workspace ?? "")) {     // only the list of the workspace we are restoring
      const dir = pendingRestore.projectDir;
      pendingRestore = null;
      if (dir && get().screen === "hub" && !get().currentDir && e.items.some((p: { dir: string }) => p.dir === dir)) {
        const want = loadSession(storage()).screen;
        void nav.open(dir).then(() => { if (want === "settings") nav.go("settings"); });
      }
    }
    if (e.type === "hello") {
      void actions.refreshKeys();
      restoreSession();
    }
  });
  const offS = await engine.onStatus((st) => {
    if (st.state === "starting") return;
    useApp.setState((s) => ({ ...engineDown(s, st.reason ?? st.state, st.log_path ?? null), ...downLaunch(s) }) as Store);
  });
  // The shell may have started (or failed) the engine before this listener existed: read what was missed.
  void engine.invokeNative<EngineSnapshot | undefined>("engine_status").then((snap) => {
    if (!snap || typeof snap !== "object") return;
    const st = snap.status;
    if (st && st.state !== "starting" && st.state !== "idle") {
      useApp.setState((s) => ({ ...engineDown(s, st.reason ?? st.state, st.log_path ?? null), ...downLaunch(s) }) as Store);
    } else if (snap.ready && get().engine.health !== "ready") {
      useApp.setState((s) => ({ ...s, engine: { ...s.engine, health: "ready", reason: null } }) as Store);
      void actions.refreshKeys();
      restoreSession();
    }
  }).catch(() => undefined);
  void probe();
  const timer = setInterval(() => void probe(), PROBE_MS);
  stop = () => {
    clearInterval(timer);
    cancelRestoreTimer();
    engine.setTransportErrorHandler(null);
    offE();
    offS();
    started = false;
    stop = null;
  };
  return () => stop?.();
}

export function resetForTests(): void {
  started = false;
  restoreTried = false;
  pendingRestore = null;
  cancelRestoreTimer();
  restoreWsIds.clear();
  waiters.clear();
  useApp.setState({ ...initialData(), ...uiDefaults() }, true);
}
