// What the app remembers between launches (localStorage; the API key is NOT here: it lives in the OS credential manager / the dev server's sealed file).
import type { StorageLike } from "./setup";

export interface Session {
  workspace: string | null;
  projectDir: string | null;
  screen: "hub" | "setup" | "review" | "settings" | null;
}

const KEY = "ps.session";
const SCREENS = new Set(["hub", "setup", "review", "settings"]);

export function loadSession(store: StorageLike): Session {
  try {
    const v = JSON.parse(store.getItem(KEY) ?? "null") as Partial<Session> | null;
    if (!v || typeof v !== "object") throw new Error("empty");
    return {
      workspace: typeof v.workspace === "string" && v.workspace ? v.workspace : null,
      projectDir: typeof v.projectDir === "string" && v.projectDir ? v.projectDir : null,
      screen: typeof v.screen === "string" && SCREENS.has(v.screen) ? (v.screen as Session["screen"]) : null,
    };
  } catch {
    return { workspace: null, projectDir: null, screen: null };
  }
}

export function saveSession(store: StorageLike, patch: Partial<Session>): void {
  try {
    store.setItem(KEY, JSON.stringify({ ...loadSession(store), ...patch }));
  } catch {
    /* storage full or disabled: nothing to remember, nothing to break */
  }
}
