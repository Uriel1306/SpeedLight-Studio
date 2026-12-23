import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it, vi } from "vitest";

import { actions, useApp } from "../../stores/app";
import { GeminiKeysEditor } from "./GeminiKeysEditor";

const setKeys = (tier: "free" | "paid") => act(async () => {
  useApp.setState((s) => ({ ...s, keys: { gemini: true, anthropic: false, gemini_keys: [{ id: "a", tier, label: "", last4: "1111", cap_ils: tier === "free" ? 0 : null }] } as never }));
});

describe("GeminiKeysEditor cap input", () => {
  it("a free row shows a disabled 0; switching to paid enables it and rejects a negative cap inline", async () => {
    render(<GeminiKeysEditor />);
    await setKeys("free");
    const cap = screen.getByLabelText("תקרת ₪ למפתח") as HTMLInputElement;
    expect(cap.value).toBe("0");
    expect(cap.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("סוג מפתח"), { target: { value: "paid" } });
    const paid = screen.getByLabelText("תקרת ₪ למפתח") as HTMLInputElement;
    expect(paid.disabled).toBe(false);
    expect(paid.placeholder).toBe("מקסימום ₪");
    fireEvent.change(paid, { target: { value: "40" } });
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.change(paid, { target: { value: "-3" } });
    expect(screen.getByRole("alert").textContent).toContain("מספר חיובי");
    fireEvent.change(screen.getByLabelText("סוג מפתח"), { target: { value: "free" } });
    expect((screen.getByLabelText("תקרת ₪ למפתח") as HTMLInputElement).value).toBe("0");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("check button: disabled until a key is typed, shows בודק... then ✓ תקין with a count, or ✗ with a fixed reason; never saves", async () => {
    render(<GeminiKeysEditor />);
    await setKeys("paid");
    const btn = screen.getByRole("button", { name: "בדיקת מפתח" }) as HTMLButtonElement;
    expect(btn.disabled).toBe(true);                                   // saved key: raw value is not in the UI
    let done!: (r: { ok: true; count: number } | { ok: false; why: string }) => void;
    const spy = vi.spyOn(actions, "checkGeminiKey").mockImplementation(() => new Promise((res) => { done = res; }));
    const save = vi.spyOn(actions, "saveGeminiKeys");
    fireEvent.change(screen.getByLabelText("מפתח API"), { target: { value: "AIza-secret" } });
    fireEvent.click(btn);
    expect(spy).toHaveBeenCalledWith("AIza-secret");
    expect(screen.getByTestId("key-check").textContent).toBe("בודק...");
    await act(async () => { done({ ok: true, count: 7 }); });
    expect(screen.getByTestId("key-check").textContent).toBe("✓ תקין · 7 מודלים");
    fireEvent.click(btn);
    await act(async () => { done({ ok: false, why: "Google דחתה את המפתח" }); });
    expect(screen.getByTestId("key-check").textContent).toBe("✗ מפתח לא תקין · Google דחתה את המפתח");
    expect(document.body.textContent).not.toContain("AIza-secret");
    expect(save).not.toHaveBeenCalled();
  });
});
