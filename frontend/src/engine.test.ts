import { beforeEach, describe, expect, it } from "vitest";

import { nextId, parseEvent, send } from "./engine";
import { setupBridge, type MockBridge } from "./test/mockBridge";

let bridge: MockBridge;
beforeEach(async () => { bridge = await setupBridge(); });

describe("engine bridge", () => {
  it("adds the envelope and returns the id", async () => {
    const id = await send({ type: "ping" } as never);
    expect(bridge.sent[0]).toMatchObject({ v: 1, type: "ping", id });
    expect(nextId()).not.toBe(nextId());
  });
  it("drops garbage lines instead of throwing", () => {
    expect(parseEvent("not json")).toBeNull();
    expect(parseEvent("[1]")).toBeNull();
    expect(parseEvent('{"no":"type"}')).toBeNull();
    expect(parseEvent('{"type":"pong"}')).toMatchObject({ type: "pong" });
  });
  it("hebrew paths survive the JSON round trip", async () => {
    await send({ type: "scan_project", project_dir: "C:\\Users\\עוזר\\פרק" } as never);
    expect(bridge.sent[0]!["project_dir"]).toBe("C:\\Users\\עוזר\\פרק");
  });
});
