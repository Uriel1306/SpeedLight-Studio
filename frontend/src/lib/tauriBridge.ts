// The single typed seam between the React app and the Tauri shell (src-tauri/src/commands.rs). Command names and
// argument names here MUST match the Rust `#[tauri::command]` signatures (Tauri maps camelCase <-> snake_case).
// Outside Tauri (`vite dev`, component tests, CI before `cargo` exists) a dev bridge answers instead, so the whole UI
// builds and runs without the native shell. API keys only ever flow through `setApiKey` / the one-shot `apiKey` args.
import type { Bridge, EngineStatus } from "../engine";

export type Provider = "gemini" | "anthropic";
export interface KeyStatus { gemini: boolean; anthropic: boolean }

/** Every native command the UI may call, with its argument and result types. */
export interface NativeCommands {
  engine_send: { args: { line: string }; result: void };
  engine_restart: { args: undefined; result: void };
  engine_status: { args: undefined; result: unknown };
  set_api_key: { args: { provider: Provider; key: string }; result: void };
  delete_api_key: { args: { provider: Provider }; result: void };
  api_key_status: { args: undefined; result: KeyStatus };
  list_models: { args: { requestId: string; provider: Provider; forceRefresh: boolean; apiKey: string | null; projectDir: string | null }; result: void };
  test_model: { args: { requestId: string; provider: Provider; modelId: string; apiKey: string | null; projectDir: string | null }; result: void };
  pick_folder: { args: undefined; result: string | null };
  set_workspace: { args: { path: string }; result: void };
  watch_project: { args: { projectDir: string }; result: void };
  reveal: { args: { path: string }; result: void };
}
export type NativeName = keyof NativeCommands;

export const NATIVE_COMMAND_NAMES: readonly NativeName[] = [
  "engine_send", "engine_restart", "engine_status", "set_api_key", "delete_api_key", "api_key_status",
  "list_models", "test_model", "pick_folder", "set_workspace", "watch_project", "reveal",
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
  };
}

/** Browser/dev fallback: no engine behind it. Commands are accepted and dropped; key state lives in memory only. */
export function createDevBridge(): Bridge {
  const handlers = new Set<(line: string) => void>();
  const keys: KeyStatus = { gemini: false, anthropic: false };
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
        case "api_key_status": return { ...keys } as T;
        case "set_api_key": keys[(args?.["provider"] as Provider) ?? "gemini"] = true; return undefined as T;
        case "delete_api_key": keys[(args?.["provider"] as Provider) ?? "gemini"] = false; return undefined as T;
        case "pick_folder": return null as T;
        default: return undefined as T;
      }
    },
    fileUrl: async (path) => path,
  };
}

export async function createBridge(): Promise<Bridge> {
  return isTauri() ? createTauriBridge() : createDevBridge();
}

/** Typed call helper over any bridge. */
export function native(bridge: Bridge) {
  return <K extends NativeName>(cmd: K, ...args: NativeCommands[K]["args"] extends undefined ? [] : [NativeCommands[K]["args"]]): Promise<NativeCommands[K]["result"]> =>
    bridge.invoke(cmd, args[0] as Record<string, unknown> | undefined);
}
