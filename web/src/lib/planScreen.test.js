import { describe, expect, test } from "vitest";
import { checkDay, dueState, fieldValue, measureLine, seasonGlance, sportsText, timeline, untilParts, weekFacts } from "./planScreen.js";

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

  test("a hypothesis's check day, or its absence", () => {
    expect(checkDay("2026-11-28")).toBe("Check Sat 28 Nov");
    expect(checkDay(null)).toBe("No check date");
  });

  test("a week's facts", () => {
    expect(weekFacts({ hours_min: 8, hours_max: 10, sessions: 1 })).toEqual(["Aimed for 8–10 h", "1 session drafted"]);
    expect(weekFacts({ hours_min: null, hours_max: null, sessions: 0 })).toEqual(["Not drafted yet"]);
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
    expect(ticks.length).toBeLessThanOrEqual(5);
    for (let i = 1; i < ticks.length; i += 1) expect(ticks[i].left - ticks[i - 1].left).toBeGreaterThan(10);
    // Nov 26 to Mar 28, every fourth month: the first label of each new year carries it, whole ("Mar 27"
    // read as a day).
    expect(ticks.filter((t) => / \d{4}$/.test(t.label)).map((t) => t.label)).toEqual(["Mar 2027", "Mar 2028"]);
  });
});

describe("the season at a glance (a wide Today's Season card)", () => {
  const phase = (id, starts_on, ends_on, weeks, current = false) => ({ id, title: id, starts_on, ends_on, weeks, current });
  const goal = (id, on, priority) => ({ id, title: id, on, priority, target: "not stated", measures: [] });

  test("how long until a day: days under two weeks, whole weeks after, nothing for a day gone", () => {
    expect(untilParts("2026-12-13", "2026-12-13")).toEqual({ value: "0", unit: "days" });
    expect(untilParts("2026-12-13", "2026-12-14")).toEqual({ value: "1", unit: "day" });
    expect(untilParts("2026-12-13", "2026-12-26")).toEqual({ value: "13", unit: "days" });
    expect(untilParts("2026-12-13", "2026-12-27")).toEqual({ value: "2", unit: "weeks" });
    expect(untilParts("2026-12-13", "2027-06-13")).toEqual({ value: "26", unit: "weeks" });
    expect(untilParts("2026-12-13", "2026-12-12")).toBeNull();
  });

  test("the A race ahead leads, the phase today is in with its week, the next phase, the other goals ahead", () => {
    const season = { starts_on: "2026-10-01", ends_on: "2027-07-31",
      phases: [phase("Base", "2026-11-02", "2026-12-20", 7, true), phase("Camp", "2026-12-21", "2027-01-03", 2),
               phase("Build", "2027-01-04", "2027-02-21", 7)],
      goals: [goal("Autumn test", "2026-11-01", "C"), goal("Sprint", "2027-05-02", "B"), goal("Middle", "2027-06-13", "A"),
              goal("Club race", "2027-07-04", "C")] };
    const glance = seasonGlance(season, "2026-12-13");
    expect(glance.race.title).toBe("Middle");
    expect(glance.race.until).toEqual({ value: "26", unit: "weeks" });
    expect([glance.phase.title, glance.phase.week, glance.phase.weeks]).toEqual(["Base", 6, 7]);
    expect(glance.next.title).toBe("Camp");
    expect(glance.goals.map((g) => g.title)).toEqual(["Sprint", "Club race"]);
  });

  test("with no A race the nearest goal leads; a phase's week never passes its count; no phase, none", () => {
    const season = { starts_on: "2026-10-01", ends_on: "2027-07-31",
      phases: [phase("Base", "2026-11-02", "2026-12-20", 6, true)], goals: [goal("Sprint", "2027-05-02", "B")] };
    const glance = seasonGlance(season, "2026-12-20");
    expect(glance.race.title).toBe("Sprint");
    expect(glance.phase.week).toBe(6);
    expect(glance.next).toBeNull();
    expect(glance.goals).toEqual([]);
    const between = seasonGlance({ ...season, phases: [{ ...season.phases[0], current: false }] }, "2026-10-10");
    expect(between.phase).toBeNull();
    expect(between.next.title).toBe("Base");
  });
});
