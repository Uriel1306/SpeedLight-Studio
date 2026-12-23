// The single typed seam between the React app and the Tauri shell (src-tauri/src/commands.rs). Command names and
// argument names here MUST match the Rust `#[tauri::command]` signatures (Tauri maps camelCase <-> snake_case).
// Outside Tauri (`vite dev`, component tests, CI before `cargo` exists) a dev bridge answers instead, so the whole UI
// builds and runs without the native shell. API keys only ever flow through `setApiKey` / the one-shot `apiKey` args.
import { reportTransportError, TransportError, type Bridge, type EngineStatus } from "../engine";

export type Provider = "gemini" | "anthropic";
export interface KeyStatus { gemini: boolean; anthropic: boolean; gemini_keys?: { id: string; tier: "free" | "paid"; label: string; last4: string; cap_ils?: number | null }[] }

/** Every native command the UI may call, with its argument and result types. */
export interface NativeCommands {
  engine_send: { args: { line: string }; result: void };
  engine_restart: { args: undefined; result: void };
  engine_status: { args: undefined; result: unknown };
  set_api_key: { args: { provider: Provider; key: string }; result: void };
  delete_api_key: { args: { provider: Provider }; result: void };
  set_gemini_keys: { args: { entries: { id: string; tier: "free" | "paid"; label: string; key?: string; cap_ils?: number | null }[] }; result: void };
  api_key_status: { args: undefined; result: KeyStatus };
  list_models: { args: { requestId: string; provider: Provider; forceRefresh: boolean; apiKey: string | null; projectDir: string | null }; result: void };
  test_model: { args: { requestId: string; provider: Provider; modelId: string; apiKey: string | null; projectDir: string | null }; result: void };
  pick_folder: { args: undefined; result: string | null };
  set_workspace: { args: { path: string }; result: void };
  pick_videos: { args: undefined; result: string[] | null };
  allow_shorts_library: { args: { path: string }; result: void };
  watch_project: { args: { projectDir: string }; result: void };
  reveal: { args: { path: string }; result: void };
  open_folder: { args: { path: string }; result: void };
}
export type NativeName = keyof NativeCommands;

export const NATIVE_COMMAND_NAMES: readonly NativeName[] = [
  "engine_send", "engine_restart", "engine_status", "set_api_key", "delete_api_key", "set_gemini_keys", "api_key_status",
  "list_models", "test_model", "pick_folder", "pick_videos", "set_workspace", "allow_shorts_library", "watch_project", "reveal", "open_folder",
];

export function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export async function createTauriBridge(): Promise<Bridge> {
  const { invoke, convertFileSrc } = await import("@tauri-apps/api/core");
  const { listen } = await import("@tauri-apps/api/event");
  return {
    send: (line) => invoke("engine_send", { line }),
    onEvent: (cb) => listen<string>("engine-event", (e) => cb(e.payload)),
    onStatus: (cb) => listen<EngineStatus>("engine-status", (e) => cb(e.payload)),
    invoke: (cmd, args) => invoke(cmd, args),
    fileUrl: async (path) => convertFileSrc(path),
    ping: async () => {
      const snap = (await invoke("engine_status")) as { ready?: boolean } | undefined;
      return Boolean(snap && snap.ready);
    },
  };
}

/** Browser/dev fallback: no engine behind it. Commands are accepted and dropped; key state lives in memory only. */
export function createDevBridge(): Bridge {
  const handlers = new Set<(line: string) => void>();
  const keys: KeyStatus = { gemini: false, anthropic: false };
  const gem = new Map<string, { tier: "free" | "paid"; label: string; key: string; cap_ils: number | null }>();   // typed Gemini rows; the raw key never leaves this closure
  const hello = JSON.stringify({ v: 1, id: null, job: null, re: null, ts: null, type: "hello", engine_version: "dev", protocol: 1, pid: 0, capabilities: {} });
  return {
    send: async () => undefined,
    onEvent: async (cb) => {
      handlers.add(cb);
      queueMicrotask(() => cb(hello));
      return () => void handlers.delete(cb);
    },
    onStatus: async () => () => undefined,
    invoke: async <T,>(cmd: string, args?: Record<string, unknown>) => {
      switch (cmd) {
        case "api_key_status": return { ...keys, ...(gem.size ? { gemini: true, gemini_keys: [...gem].map(([id, e]) => ({ id, tier: e.tier, label: e.label, last4: e.key.slice(-4), cap_ils: e.cap_ils })) } : {}) } as T;
        case "set_gemini_keys": {                    // same merge-by-id contract as the shell: no `key` keeps the saved one, omitted ids are deleted
          const rows = (args?.["entries"] as { id: string; tier: "free" | "paid"; label: string; key?: string; cap_ils?: number | null }[]) ?? [];
          const next = new Map<string, { tier: "free" | "paid"; label: string; key: string; cap_ils: number | null }>();
          for (const r of rows) {
            const key = r.key?.trim() || gem.get(r.id)?.key;
            if (!key) throw new Error("מפתח Gemini ריק: מלאו את המפתח או הסירו את השורה");
            const cap = r.tier === "free" ? 0 : r.cap_ils ?? null;
            if (cap !== null && (typeof cap !== "number" || !Number.isFinite(cap) || cap < 0)) throw new Error("תקרת ההוצאה של מפתח בתשלום חייבת להיות מספר חיובי (₪) או ריקה");
            next.set(r.id, { tier: r.tier, label: r.label, key, cap_ils: cap });
          }
          gem.clear();
          next.forEach((v, k) => gem.set(k, v));
          return undefined as T;
        }
        case "set_api_key": keys[(args?.["provider"] as Provider) ?? "gemini"] = true; return undefined as T;
        case "delete_api_key": keys[(args?.["provider"] as Provider) ?? "gemini"] = false; return undefined as T;
        case "pick_folder": return null as T;
        default: return undefined as T;
      }
    },
    fileUrl: async (path) => path,
    ping: async () => false,                       // a mock is never "connected": the status pill must not pretend otherwise
  };
}

export type BridgeMode = "tauri" | "http" | "mock" | "injected";
let mode: BridgeMode = "injected";
export const bridgeMode = (): BridgeMode => mode;

/** The loopback dev server (`python -m podcast_engine dev-server`). Only 127.0.0.1 is ever accepted as a base URL. */
export const DEV_BRIDGE_URL = "http://127.0.0.1:8765";
const LOOPBACK = /^http:\/\/127\.0\.0\.1:\d{2,5}$/;

export function createHttpBridge(base: string = DEV_BRIDGE_URL): Bridge {
  if (!LOOPBACK.test(base)) throw new Error("the dev bridge is loopback only");
  const post = async <R = { ok: boolean; result?: unknown }>(path: string, body: unknown): Promise<R> => {
    let r: Response;
    try {
      r = await fetch(base + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    } catch {
      throw new TransportError();                  // the server is not there: not an engine error
    }
    if (!r.ok) throw Object.assign(new Error(`dev-server ${r.status}`), { status: r.status });
    return (await r.json()) as R;
  };
  /** The real Windows Explorer dialogs, opened by the dev-server on this machine (`/native/pick-*`). */
  const pickers: Record<string, () => Promise<unknown>> = {
    pick_folder: async () => (await post<{ path: string | null }>("/native/pick-folder", {})).path ?? null,
    pick_videos: async () => {
      const { paths } = await post<{ paths: string[] }>("/native/pick-files", {});
      return paths.length ? paths : null;
    },
  };
  let stream: EventSource | null = null;
  return {
    send: async (line) => void (await post("/send", JSON.parse(line))),
    onEvent: async (cb) => {
      const es = new EventSource(base + "/events");
      stream = es;
      es.onmessage = (m) => cb(m.data as string);
      es.onerror = () => reportTransportError();     // the stream dropped: the pill turns red now, the next poll or hello turns it green again
      return () => es.close();
    },
    onStatus: async () => () => undefined,
    invoke: async <T,>(cmd: string, args?: Record<string, unknown>) => {
      const pick = pickers[cmd];
      if (pick) return (await pick()) as T;
      return (await post("/invoke", { cmd, args: args ?? {} })).result as T;
    },
    fileUrl: async (path) => `${base}/media?path=${encodeURIComponent(path)}`,
    hardware: async () => {
      const r = await fetch(base + "/health", { signal: AbortSignal.timeout(2500) });
      return r.ok ? ((await r.json()) as { hardware?: unknown }).hardware ?? null : null;
    },
    ping: async () => (await serverUp(base)) && (!stream || stream.readyState !== EventSource.CLOSED),   // green needs a live event stream too
  };
}

async function serverUp(base: string): Promise<boolean> {
  try {
    const r = await fetch(base + "/health", { signal: AbortSignal.timeout(2500) });
    return r.ok;
  } catch {
    return false;
  }
}

/** Desktop: Tauri. Browser (`npm run dev`): the loopback dev server when it answers, else the offline mock. */
export async function createBridge(): Promise<Bridge> {
  if (isTauri()) {
    mode = "tauri";
    return createTauriBridge();
  }
  if (await serverUp(DEV_BRIDGE_URL)) {
    mode = "http";
    return createHttpBridge();
  }
  mode = "mock";
  return createDevBridge();
}

/** Typed call helper over any bridge. */
export function native(bridge: Bridge) {
  return <K extends NativeName>(cmd: K, ...args: NativeCommands[K]["args"] extends undefined ? [] : [NativeCommands[K]["args"]]): Promise<NativeCommands[K]["result"]> =>
    bridge.invoke(cmd, args[0] as Record<string, unknown> | undefined);
}
