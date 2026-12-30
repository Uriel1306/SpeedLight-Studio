import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { WarnTip } from "./WarnTip";

const rect = (left: number, top: number, width: number, height: number) => ({ left, top, width, height, right: left + width, bottom: top + height, x: left, y: top, toJSON: () => ({}) }) as DOMRect;
afterEach(() => vi.restoreAllMocks());

const mount = () => render(<ul data-testid="list"><li><button type="button"><WarnTip text="אזהרה" testId="tip" /></button></li></ul>);
const open = () => fireEvent.mouseEnter(screen.getByTestId("tip"));

describe("WarnTip", () => {
  it("opens on hover in a click-through layer outside the row, and closes on leave", () => {
    mount();
    expect(screen.queryByRole("tooltip")).toBeNull();
    open();
    const layer = screen.getByTestId("warn-tip-layer");
    expect(layer.parentElement).toBe(document.body);
    expect(layer.className).toContain("pointer-events-none");
    expect(screen.getByRole("tooltip").textContent).toBe("אזהרה");
    fireEvent.mouseLeave(screen.getByTestId("tip"));
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(screen.getByLabelText("אזהרה").getAttribute("title")).toBe("אזהרה");
  });

  it.each([["the list scrolls", () => fireEvent.scroll(screen.getByTestId("list"))], ["the window is resized", () => act(() => { window.dispatchEvent(new Event("resize")); })]])("closes when %s", (_n, move) => {
    mount();
    open();
    move();
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("is placed in percent of the layer and never leaves it", () => {
    let icon = rect(2, 300, 16, 16);
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      if (this.getAttribute("role") === "tooltip") return rect(0, 0, 200, 40);
      return this.getAttribute("data-testid") === "tip" ? icon : rect(0, 0, 1000, 800);
    });
    mount();
    open();
    expect(screen.getByRole("tooltip").style.left).toBe("0.6%");                                  // clamped to the left edge
    expect(parseFloat(screen.getByRole("tooltip").style.top)).toBeCloseTo((254 / 800) * 100);      // above the icon
    fireEvent.mouseLeave(screen.getByTestId("tip"));
    icon = rect(980, 10, 16, 16);
    open();
    expect(parseFloat(screen.getByRole("tooltip").style.left)).toBeCloseTo((794 / 1000) * 100);    // clamped to the right edge
    expect(parseFloat(screen.getByRole("tooltip").style.top)).toBeCloseTo((32 / 800) * 100);       // no room above: below
  });
});
