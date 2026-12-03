import { describe, expect, test } from "vitest";
import { checkDay, dueState, fieldValue, measureLine, sportsText, timeline, weekFacts, weekName } from "./planScreen.js";

describe("the Plan screen's words", () => {
  test("a stamped value with no plain figure is said, not dashed", () => {
    expect(measureLine({ label: "Test result", then: null, then_note: "not shown here", today: null }))
      .toBe("Test result when written: not shown here");
    expect(measureLine({ label: "CSS", then: "1:22 /100 m", today: "1:21 /100 m" }))
      .toBe("CSS when written: 1:22 /100 m, today: 1:21 /100 m");
  });

  test("a due state counts its days in words", () => {
    expect(dueState({ state: "overdue", days: -1 })).toBe("1 day overdue");
    expect(dueState({ state: "overdue", days: -6 })).toBe("6 days overdue");
    expect(dueState({ state: "today", days: 0 })).toBe("Today");
    expect(dueState({ state: "soon", days: 1 })).toBe("Tomorrow");
    expect(dueState({ state: "soon", days: 8 })).toBe("In 8 days");
  });

  test("a gate's and a hypothesis's check day read alike, passed or not", () => {
    expect(checkDay("2026-11-28")).toBe("Check Sat 28 Nov");
    expect(checkDay(null)).toBe("No check date");
  });

  test("a week's facts and its name", () => {
    expect(weekFacts({ hours_min: 8, hours_max: 10, sessions: 1 })).toEqual(["Aimed for 8–10 h", "1 session drafted"]);
    expect(weekFacts({ hours_min: null, hours_max: null, sessions: 0 })).toEqual(["Not drafted yet"]);
    const weeks = [{ current: false }, { current: true }, { current: false }, { current: false }];
    expect(weeks.map((w) => weekName(w, weeks))).toEqual(["", "This week", "Next week", ""]);
  });

  test("a rule's sports: all of them, the list as a sentence, or not stated", () => {
    expect(sportsText({ all_sports: true, sports: ["run"] })).toBe("All sports");
    expect(sportsText({ all_sports: false, sports: ["run", "bike"] })).toBe("Run, bike");
    expect(sportsText({ all_sports: false, sports: [] })).toBe("Not stated");
  });

  test("a changed day reads as a day; nothing stated says so", () => {
    expect(fieldValue("2026-11-23")).toBe("Mon 23 Nov");
    expect(fieldValue(null)).toBe("not stated");
    expect(fieldValue("hold")).toBe("hold");
  });
});

describe("the season's line", () => {
  const season = {
    starts_on: "2026-11-16", ends_on: "2027-06-13",
    phases: [{ id: "a", starts_on: "2026-11-16", ends_on: "2026-12-20", current: true },
             { id: "b", starts_on: "2026-12-28", ends_on: "2027-02-14", current: false }],
    goals: [{ id: "g1", on: "2027-06-13", priority: "A" }, { id: "g2", on: "2027-06-06", priority: "B" }],
  };

  test("everything sits inside the line, in date order", () => {
    const line = timeline(season, "2026-11-25");
    expect(line.ticks[0].left).toBe(0);
    const [a, b] = line.phases;
    expect(a.left).toBeGreaterThanOrEqual(0);
    expect(a.left + a.width).toBeLessThanOrEqual(b.left);
    expect(b.left + b.width).toBeLessThanOrEqual(100);
    expect(line.today).toBeGreaterThan(a.left);
    expect(line.today).toBeLessThan(a.left + a.width);
    for (const g of line.goals) expect(g.left).toBeLessThanOrEqual(100);
  });

  test("a long season labels fewer months, so no two touch", () => {
    const long = { ...season, ends_on: "2028-03-31" };
    const ticks = timeline(long, "2026-11-25").ticks;
    expect(ticks.length).toBeLessThanOrEqual(7);
    for (let i = 1; i < ticks.length; i += 1) expect(ticks[i].left - ticks[i - 1].left).toBeGreaterThan(10);
    // Nov 26 to Mar 28, every third month: the first label of each new year carries it.
    expect(ticks.filter((t) => / \d\d$/.test(t.label)).map((t) => t.label)).toEqual(["Feb 27", "Feb 28"]);
  });
});
