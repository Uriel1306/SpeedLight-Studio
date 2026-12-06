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

describe("dev bridge (no Tauri)", () => {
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
