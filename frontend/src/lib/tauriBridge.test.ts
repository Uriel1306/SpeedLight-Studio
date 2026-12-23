import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { createDevBridge, isTauri, NATIVE_COMMAND_NAMES, native } from "./tauriBridge";

const rust = readFileSync(resolve(__dirname, "../../src-tauri/src/lib.rs"), "utf-8");
const cmds = readFileSync(resolve(__dirname, "../../src-tauri/src/commands.rs"), "utf-8");

describe("tauriBridge contract with src-tauri", () => {
  it("lists exactly the commands the Rust shell registers", () => {
    const block = /generate_handler!\[([\s\S]*?)\]/.exec(rust)![1]!;
    const registered = [...block.matchAll(/commands::(\w+)/g)].map((m) => m[1]!).sort();
    expect([...NATIVE_COMMAND_NAMES].sort()).toEqual(registered);
  });
  it("every argument name the UI sends exists on the Rust side (camelCase of the snake_case parameter)", () => {
    for (const a of ["requestId", "forceRefresh", "apiKey", "projectDir", "modelId"]) {
      const snake = a.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`);
      expect(cmds).toContain(snake);
    }
  });
});

describe("set_gemini_keys parity (Rust shell + dev-server)", () => {
  const secrets = readFileSync(resolve(__dirname, "../../src-tauri/src/secrets.rs"), "utf-8");
  const sidecar = readFileSync(resolve(__dirname, "../../src-tauri/src/sidecar.rs"), "utf-8");
  const dev = readFileSync(resolve(__dirname, "../../../backend/podcast_engine/devserver.py"), "utf-8");
  it("is a registered Rust command taking `entries`, and the dev-server handles the same command", () => {
    expect(NATIVE_COMMAND_NAMES).toContain("set_gemini_keys");
    expect(cmds).toMatch(/pub fn set_gemini_keys\(entries: Vec<secrets::GeminiInput>/);
    expect(dev).toContain('cmd == "set_gemini_keys"');
    expect(dev).toContain('args.get("entries")');
  });
  it("both sides share the same Hebrew empty-key error and the id/tier/label/key entry shape", () => {
    const msg = "מפתח Gemini ריק: מלאו את המפתח או הסירו את השורה";
    expect(secrets).toContain(msg);
    expect(dev).toContain(msg);
    for (const f of ["id", "tier", "label", "key"]) expect(secrets).toMatch(new RegExp(`pub ${f}: `));
  });
  it("forwards the merged gemini_keys in Init and SetApiKeys through the one shared builder", () => {
    expect(secrets).toContain('msg["gemini_keys"]');
    expect(sidecar).toMatch(/keys\.apply\(&mut init\)/);
    expect(cmds).toMatch(/keys\.apply\(&mut msg\)/);
  });
  it("api_key_status exposes masked metadata only", () => {
    expect(secrets).toMatch(/pub struct GeminiKeyMeta \{[^}]*last4/);
    expect(secrets.match(/pub struct GeminiKeyMeta \{[^}]*\}/)![0]).not.toMatch(/\bkey\b/);
    expect(cmds).toContain("gemini_keys: Vec<secrets::GeminiKeyMeta>");
  });
});

describe("dev bridge (no Tauri)", () => {
  it("merges set_gemini_keys by id: keeps an omitted key, deletes removed rows, refuses a new row without a key, status is masked", async () => {
    const call = native(createDevBridge());
    await call("set_gemini_keys", { entries: [{ id: "a", tier: "free", label: "א", key: "SECRET-1111" }, { id: "b", tier: "paid", label: "ב", key: "SECRET-2222" }] });
    await call("set_gemini_keys", { entries: [{ id: "a", tier: "paid", label: "א" }] });         // `b` removed, `a` keeps its key
    const st = await call("api_key_status");
    expect(st.gemini_keys).toEqual([{ id: "a", tier: "paid", label: "א", last4: "1111", cap_ils: null }]);
    expect(JSON.stringify(st)).not.toContain("SECRET");
    await expect(call("set_gemini_keys", { entries: [{ id: "n", tier: "free", label: "" }] })).rejects.toThrow("מפתח Gemini ריק");
    expect((await call("api_key_status")).gemini_keys).toHaveLength(1);                           // a refused save changes nothing
  });

  it("is selected outside the shell and keeps key state in memory only", async () => {
    expect(isTauri()).toBe(false);
    const call = native(createDevBridge());
    expect(await call("api_key_status")).toEqual({ gemini: false, anthropic: false });
    await call("set_api_key", { provider: "gemini", key: "k" });
    expect(await call("api_key_status")).toEqual({ gemini: true, anthropic: false });
    await call("delete_api_key", { provider: "gemini" });
    expect((await call("api_key_status")).gemini).toBe(false);
    expect(await call("pick_folder")).toBeNull();
  });
  it("greets with a hello event", async () => {
    const lines: string[] = [];
    await createDevBridge().onEvent((l) => lines.push(l));
    await Promise.resolve();
    expect(JSON.parse(lines[0]!).type).toBe("hello");
  });
});

describe("http dev bridge (loopback only)", () => {
  it("refuses any non-127.0.0.1 base and builds Range-able media urls", async () => {
    const { createHttpBridge } = await import("./tauriBridge");
    expect(() => createHttpBridge("http://0.0.0.0:8765")).toThrow();
    expect(() => createHttpBridge("http://example.com:8765")).toThrow();
    expect(() => createHttpBridge("http://localhost:8765")).toThrow();
    expect(await createHttpBridge("http://127.0.0.1:8765").fileUrl("C:/ws/פרק/v.mp4")).toBe("http://127.0.0.1:8765/media?path=" + encodeURIComponent("C:/ws/פרק/v.mp4"));
  });
  it("posts commands and invokes to the dev server", async () => {
    const { createHttpBridge } = await import("./tauriBridge");
    const calls: { url: string; body: unknown }[] = [];
    const orig = globalThis.fetch;
    globalThis.fetch = (async (url: string, init: RequestInit) => {
      calls.push({ url, body: JSON.parse(init.body as string) });
      return new Response(JSON.stringify({ ok: true, result: { gemini: true } }), { status: 200 });
    }) as typeof fetch;
    try {
      const b = createHttpBridge();
      await b.send(JSON.stringify({ type: "ping", id: "1" }));
      expect(await b.invoke("api_key_status")).toEqual({ gemini: true });
    } finally {
      globalThis.fetch = orig;
    }
    expect(calls.map((c) => c.url)).toEqual(["http://127.0.0.1:8765/send", "http://127.0.0.1:8765/invoke"]);
  });
});
