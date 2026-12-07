// The only module that knows how commands reach the engine. In the desktop app that is the Tauri relay; in tests and
// in a plain browser (`vite dev`) a bridge can be injected. Events arrive as the engine's raw NDJSON lines.
import type { Command, Event } from "./types/protocol";

export type EngineStatus =
  | { state: "starting"; generation: number }
  | { state: "crashed" | "hello_timeout" | "unresponsive" | "cancel_timeout" | "spawn_failed"; exit_code?: number | null; log_path?: string; reason?: string };

export interface Bridge {
  send(line: string): Promise<void>;
  onEvent(cb: (line: string) => void): Promise<() => void>;
  onStatus(cb: (s: EngineStatus) => void): Promise<() => void>;
  invoke<T = unknown>(cmd: string, args?: Record<string, unknown>): Promise<T>;
  /** A URL the WebView can play for a local file (Tauri asset protocol, scoped to the workspace). */
  fileUrl(path: string): Promise<string>;
  /** Is the engine really reachable right now? (`GET /health` in the browser, `engine_status` in Tauri.) Absent = cannot tell (tests). */
  ping?(): Promise<boolean>;
  /** The dev server's `/health` hardware profile (null while its one-time probe is still running). Absent = the profile only arrives with the heartbeat. */
  hardware?(): Promise<unknown | null>;
}

/** A call that never reached the engine (server down, socket closed), as opposed to an engine-side error reply. */
export class TransportError extends Error {
  constructor(message = "engine unreachable") {
    super(message);
    this.name = "TransportError";
  }
}

let onTransportError: (() => void) | null = null;
/** The store registers here: any transport failure flips the status pill immediately (no waiting for the next poll). */
export function setTransportErrorHandler(fn: (() => void) | null): void {
  onTransportError = fn;
}
export function reportTransportError(): void {
  onTransportError?.();
}

let bridge: Bridge | null = null;
let counter = 0;

export function setBridge(b: Bridge | null): void {
  bridge = b;
}

export function nextId(prefix = "ui"): string {
  counter += 1;
  return `${prefix}-${Date.now().toString(36)}-${counter}`;
}

export async function getBridge(): Promise<Bridge> {
  if (!bridge) bridge = await (await import("./lib/tauriBridge")).createBridge();
  return bridge;
}

/** Send one command (an `id` is added when missing). Resolves with the id used. */
export async function send(cmd: Omit<Command, "id" | "v"> & { id?: string }): Promise<string> {
  const id = cmd.id ?? nextId();
  const line = JSON.stringify({ v: 1, ...cmd, id });
  try {
    await (await getBridge()).send(line);
  } catch (e) {
    if (e instanceof TransportError) reportTransportError();
    throw e;
  }
  return id;
}

export function parseEvent(line: string): Event | null {
  try {
    const v = JSON.parse(line) as unknown;
    if (v && typeof v === "object" && typeof (v as { type?: unknown }).type === "string") return v as Event;
  } catch {
    /* a malformed line is dropped, never thrown into the UI */
  }
  return null;
}

export async function onEvent(cb: (e: Event) => void): Promise<() => void> {
  return (await getBridge()).onEvent((line) => {
    const e = parseEvent(line);
    if (e) cb(e);
  });
}

export async function onStatus(cb: (s: EngineStatus) => void): Promise<() => void> {
  return (await getBridge()).onStatus(cb);
}

export async function invokeNative<T = unknown>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  try {
    return await (await getBridge()).invoke<T>(cmd, args);
  } catch (e) {
    if (e instanceof TransportError) reportTransportError();
    throw e;
  }
}

/** Drop the chosen bridge so the next call probes again (the "התחבר מחדש" button). */
export function resetBridge(): void {
  bridge = null;
}

export async function ping(): Promise<boolean | null> {
  const b = await getBridge();
  return b.ping ? b.ping().catch(() => false) : null;
}

export async function hardwareProfile(): Promise<unknown | null> {
  const b = await getBridge();
  return b.hardware ? b.hardware().catch(() => null) : null;
}

export async function fileUrl(path: string): Promise<string> {
  return (await getBridge()).fileUrl(path);
}
