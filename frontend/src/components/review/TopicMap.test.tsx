import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { TopicMap, toggleTopic, topicIncluded, type Topic } from "./TopicMap";

const topic = (id: string, over: Partial<Topic> = {}): Topic => ({
  id, start: 0, end: 600, topic: `נושא ${id}`, value_score: 7, is_sponsor: false, cut_priority: 5, dropped: false, drop_reason: "", w_start: 0, w_end: 10, keep_ids: [], gap_ids: [], ...over,
});
const kept = topic("B01", { keep_ids: ["K01", "K02"], gap_ids: ["G01"] });
const dropped = topic("B02", { dropped: true, drop_reason: "חוזר על נושא קודם", gap_ids: ["G02"] });
const ad = topic("B03", { is_sponsor: true, keep_ids: ["K03"] });
const none = { dropKeeps: new Set<string>(), restoreGaps: new Set<string>() };

describe("topic map", () => {
  it("dropping a kept topic drops its keeps, and a second click brings back exactly the same cut", () => {
    const off = toggleTopic(kept, none);
    expect([...off.dropKeeps]).toEqual(["K01", "K02"]);
    expect(topicIncluded(kept, off)).toBe(false);
    const on = toggleTopic(kept, off);
    expect(on.dropKeeps.size).toBe(0);
    expect(on.restoreGaps.size).toBe(0);                       // the small cut inside the topic (G01) stays cut
  });
  it("a dropped topic comes back through its removed stretch", () => {
    const on = toggleTopic(dropped, none);
    expect([...on.restoreGaps]).toEqual(["G02"]);
    expect(toggleTopic(dropped, on).restoreGaps.size).toBe(0);
  });
  it("a sponsor cannot be dropped, but one unticked in the segment list can be restored", () => {
    expect(toggleTopic(ad, none)).toBe(none);
    expect(toggleTopic(ad, { ...none, dropKeeps: new Set(["K03"]) }).dropKeeps.size).toBe(0);
  });
  it("what was cut inside a kept topic is listed and can be put back alone", () => {
    const onChange = vi.fn();
    const gaps = [{ id: "G01", start_sec: 5, end_sec: 20, reason: "dry_small_talk" }, { id: "G02", start_sec: 600, end_sec: 900 }];
    const { rerender } = render(<TopicMap topics={[kept, dropped]} picks={none} gaps={gaps} warnings={[]} notes={[]} onChange={onChange} onPlay={vi.fn()} />);
    expect(screen.getByTestId("cuts-B01").textContent).toContain("סמול טוק");
    expect(screen.queryByTestId("cuts-B02")).toBeNull();                       // a dropped topic comes back as a whole
    fireEvent.click(screen.getByRole("button", { name: "החזרת G01" }));
    const picks = onChange.mock.calls[0]![0];
    expect([...picks.restoreGaps]).toEqual(["G01"]);
    rerender(<TopicMap topics={[kept, dropped]} picks={picks} gaps={gaps} warnings={[]} notes={[]} onChange={onChange} onPlay={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "ביטול החזרת G01" }));
    expect(onChange.mock.calls[1]![0].restoreGaps.size).toBe(0);
  });
  it("shows the drop reason, the warning and the notes, and restores in one click", () => {
    const onChange = vi.fn();
    render(<TopicMap topics={[kept, dropped, ad]} picks={none} warnings={["W_EPISODE_OVER_TARGET", "W_OTHER"]} notes={[{ where: "episode", at_sec: 65, note_he: "חסר הקשר" }]} onChange={onChange} onPlay={vi.fn()} />);
    expect(screen.getByTestId("topic-B02").textContent).toContain("חוזר על נושא קודם");
    expect(screen.getByTestId("topic-B02").dataset["included"]).toBe("false");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(screen.getByTestId("seam-notes").textContent).toContain("01:05");
    expect(screen.queryByRole("button", { name: "הסרת נושא B03" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "החזרת נושא B02" }));
    expect([...onChange.mock.calls[0]![0].restoreGaps]).toEqual(["G02"]);
  });
});
