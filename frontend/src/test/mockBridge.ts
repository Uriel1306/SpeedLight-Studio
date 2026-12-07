import { setBridge, type Bridge, type EngineStatus } from "../engine";
import { bootstrap, resetForTests } from "../stores/app";

export class MockBridge implements Bridge {
  sent: Record<string, unknown>[] = [];
  invoked: { cmd: string; args?: Record<string, unknown> }[] = [];
  handlers: ((line: string) => void)[] = [];
  statusHandlers: ((s: EngineStatus) => void)[] = [];
  natives: Record<string, (args?: Record<string, unknown>) => unknown> = {};

  failSends = false;
  /** Set by a test to simulate a health check; absent = the bridge cannot tell (like most tests). */
  ping?: () => Promise<boolean>;
  send = async (line: string): Promise<void> => {
    if (this.failSends) throw new Error("engine_not_running");
    this.sent.push(JSON.parse(line) as Record<string, unknown>);
  };
  async onEvent(cb: (line: string) => void): Promise<() => void> {
    this.handlers.push(cb);
    return () => { this.handlers = this.handlers.filter((h) => h !== cb); };
  }
  async onStatus(cb: (s: EngineStatus) => void): Promise<() => void> {
    this.statusHandlers.push(cb);
    return () => undefined;
  }
  async invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
    this.invoked.push({ cmd, args });
    return (this.natives[cmd]?.(args) ?? null) as T;
  }
  async fileUrl(path: string): Promise<string> {
    return `asset://localhost/${encodeURIComponent(path)}`;
  }
  emit(e: Record<string, unknown>): void {
    const line = JSON.stringify({ v: 1, id: null, job: null, re: null, ts: null, ...e });
    this.handlers.forEach((h) => h(line));
  }
  status(s: EngineStatus): void {
    this.statusHandlers.forEach((h) => h(s));
  }
  commands(type: string): Record<string, unknown>[] {
    return this.sent.filter((c) => c["type"] === type);
  }
}

export async function setupBridge(): Promise<MockBridge> {
  resetForTests();
  localStorage.clear();
  const b = new MockBridge();
  setBridge(b);
  await bootstrap();
  return b;
}

export const summary = (over: Record<string, unknown> = {}) => ({
  dir: "C:/ws/פרק 81", display_name: "פרק 81", project_id: "P", created_at: null, allow_cloud: true, stage: "ready", stage_percent: null,
  last_error_code: null, inputs: [{ kind: "video", name: "פרק.mp4", path: "input/פרק.mp4", size: 10, mtime: 1, settled: true },
                                  { kind: "report", name: "דוח.docx", path: "input/דוח.docx", size: 10, mtime: 1, settled: true }],
  outputs: [], locked_by: null, total_bytes: 14_200_000_000, cache_bytes: 5_800_000_000, missing_assets: [], ...over,
});
