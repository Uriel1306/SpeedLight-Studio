// Per-project Setup choices + "inherit from the most recent project" (KISS-5). Pure helpers over a Storage-like object.
import defaults from "../types/generated/decisionDefaults.json";
import type { RunSettings } from "../types/protocol";

export type Mode = "rough_cut" | "auto";
export interface EpisodeChoice { mode: "range" | "ai_decides"; min_min: number; max_min: number }
export interface SetupChoices {
  mode: Mode;
  allowCloud: boolean;
  shorts: { min_count: number; max_count: number; min_duration_sec: number; max_duration_sec: number; episode_title_ideas_count?: number; short_title_ideas_count?: number };
  episode: EpisodeChoice;     // final length of the full episode
  shortsOn: boolean;
  provider: "gemini" | "anthropic";
  model: string | null;
  pauseForReview: boolean;
  autoFree: boolean;          // Free AI (auto): Gemini Flash / Flash-Lite only, automatic fallback
}

export const DEFAULT_CHOICES: SetupChoices = {
  mode: "auto", allowCloud: true, shortsOn: true,
  shorts: {                                              // every number comes from the engine's persona defaults (backend/scripts/gen_schemas.py)
    min_count: defaults.shorts.min_count, max_count: defaults.shorts.max_count, min_duration_sec: defaults.shorts.min_duration_sec, max_duration_sec: defaults.shorts.max_duration_sec,
    episode_title_ideas_count: defaults.shorts.episode_title_ideas_count, short_title_ideas_count: defaults.shorts.short_title_ideas_count,
  },
  episode: { mode: defaults.episode.mode as EpisodeChoice["mode"], min_min: defaults.episode.min_minutes, max_min: defaults.episode.max_minutes },
  provider: "gemini", model: null, pauseForReview: true, autoFree: true,
};

export interface StorageLike {
  getItem(k: string): string | null;
  setItem(k: string, v: string): void;
}

const LAST = "ps.setup.last";
const key = (dir: string) => `ps.setup.${dir}`;

const PREFS = "ps.prefs";

/** Global last-used choices. A brand-new project takes the AI provider / model and "Shorts on" from here; its numbers come from the saved profile (`withProfile`). */
export function savePrefs(store: StorageLike, c: SetupChoices): void {
  try {
    store.setItem(PREFS, JSON.stringify({ provider: c.provider, model: c.model, autoFree: c.autoFree, shorts: c.shorts, shortsOn: c.shortsOn, episode: c.episode }));
  } catch {
    /* ignore */
  }
}

export function loadPrefs(store: StorageLike): SetupChoices {
  try {
    const v = JSON.parse(store.getItem(PREFS) ?? "null") as Partial<SetupChoices> | null;
    if (!v || typeof v !== "object") return DEFAULT_CHOICES;
    return normalise({ ...DEFAULT_CHOICES, ...v, shorts: { ...DEFAULT_CHOICES.shorts, ...(v.shorts ?? {}) } });
  } catch {
    return DEFAULT_CHOICES;
  }
}

/** The Shorts and episode numbers saved in Settings (the persona) over `c`. Without a readable persona `c` stays as it is. */
export function withProfile(c: SetupChoices, persona: unknown): SetupChoices {
  const p = (persona as { parsed?: { shorts?: Partial<SetupChoices["shorts"]>; episode?: { mode?: EpisodeChoice["mode"]; min_minutes?: number; max_minutes?: number } } | null } | null)?.parsed;
  if (!p) return c;
  const d = DEFAULT_CHOICES, sh = p.shorts ?? {}, ep = p.episode ?? {};
  return {
    ...c,
    shorts: {
      min_count: sh.min_count ?? d.shorts.min_count, max_count: sh.max_count ?? d.shorts.max_count,
      min_duration_sec: sh.min_duration_sec ?? d.shorts.min_duration_sec, max_duration_sec: sh.max_duration_sec ?? d.shorts.max_duration_sec,
      episode_title_ideas_count: sh.episode_title_ideas_count ?? d.shorts.episode_title_ideas_count, short_title_ideas_count: sh.short_title_ideas_count ?? d.shorts.short_title_ideas_count,
    },
    episode: { mode: ep.mode ?? d.episode.mode, min_min: ep.min_minutes ?? d.episode.min_min, max_min: ep.max_minutes ?? d.episode.max_min },
  };
}

function normalise(merged: SetupChoices): SetupChoices {
  if (merged.provider !== "gemini" && merged.provider !== "anthropic") merged.provider = DEFAULT_CHOICES.provider;
  merged.mode = "auto";                                  // one flow (AI auto-edit + Shorts) with a human review before the export: older saved choices are normalised
  merged.pauseForReview = true;
  merged.allowCloud = true;
  merged.episode = { ...DEFAULT_CHOICES.episode, ...(merged.episode ?? {}) };      // choices saved before the episode length existed
  if (typeof merged.model !== "string") merged.model = null;
  if (typeof merged.autoFree !== "boolean") merged.autoFree = DEFAULT_CHOICES.autoFree;      // only an UNSET value takes the default; a saved false stays false
  return merged;
}

export function saveChoices(store: StorageLike, dir: string, name: string, c: SetupChoices, now = Date.now()): void {
  savePrefs(store, c);
  try {
    store.setItem(key(dir), JSON.stringify(c));
    store.setItem(LAST, JSON.stringify({ dir, name, at: now }));
  } catch {
    /* storage full or disabled: the choices still apply to this session, starting a job must not fail because of it */
  }
}

export interface Loaded {
  choices: SetupChoices;
  inheritedFrom: string | null;
}

/** Own saved choices win; otherwise the most recent OTHER project's choices; otherwise the defaults. */
export function loadChoices(store: StorageLike, dir: string): Loaded {
  const parse = (raw: string | null): SetupChoices | null => {
    if (!raw) return null;
    try {
      const v = JSON.parse(raw) as Partial<SetupChoices>;
      if (!v || typeof v !== "object") return null;
      return normalise({ ...DEFAULT_CHOICES, ...v, shorts: { ...DEFAULT_CHOICES.shorts, ...(v.shorts ?? {}) } });
    } catch {
      return null;
    }
  };
  const own = parse(store.getItem(key(dir)));
  if (own) return { choices: own, inheritedFrom: null };
  try {
    const last = JSON.parse(store.getItem(LAST) ?? "null") as { dir: string; name: string } | null;
    if (last && last.dir !== dir) {
      const inherited = parse(store.getItem(key(last.dir)));
      if (inherited) return { choices: inherited, inheritedFrom: last.name };
    }
  } catch {
    /* corrupt pointer: defaults */
  }
  return { choices: loadPrefs(store), inheritedFrom: null };
}

/** The `settings` object of `start_job`. The privacy switch itself lives in project.json, so it is NOT sent here. */
export function toRunSettings(c: SetupChoices): RunSettings {
  const s: RunSettings = {};
  if (c.mode === "auto") {
    s.shorts = c.shortsOn ? c.shorts : { ...c.shorts, min_count: 0, max_count: 0 };
    s.episode = c.episode;
    s.llm = c.autoFree ? { provider: "gemini", model: null } : { provider: c.provider, model: c.model };
    s.auto_free = c.autoFree;               // the provider is ALWAYS sent: a null model means "that provider's default", never "the persona's provider"
  }
  s.outputs = ["master", "srt_full", "transcript_txt", "xmeml", "fcpxml", "otio", "edl_markers", "report", ...(c.mode === "auto" && c.shortsOn ? ["shorts"] : [])];
  return s;
}

/** What the bottom status bar says about the AI: nothing leaves the machine when offline, the free auto-fallback, or the chosen model. */
export function aiModeLabel(c: SetupChoices): { kind: "offline" | "free" | "model"; text: string } {
  if (c.mode === "rough_cut" || !c.allowCloud) return { kind: "offline", text: "אופליין" };
  if (c.autoFree) return { kind: "free", text: "AI חינמי אוטומטי" };
  return { kind: "model", text: c.model ?? (c.provider === "gemini" ? "gemini" : "claude") };
}
