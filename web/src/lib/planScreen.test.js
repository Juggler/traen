import { describe, expect, test } from "vitest";
import { dueState, dueText, goalLine, goalWhen, hasLine, measureLine, measureParts, seasonGlance, timeline, timelineLabel,
         untilParts, weekFacts } from "./planScreen.js";
import { shortDate } from "./dates.js";

describe("the Plan screen's words", () => {
  test("a stamped value with no plain figure is said, not dashed", () => {
    expect(measureLine({ label: "Test result", then: null, then_note: "not shown here", today: null }))
      .toBe("Test result when written: not shown here");
    expect(measureLine({ label: "CSS", then: "1:22 /100 m", today: "1:21 /100 m" }))
      .toBe("CSS when written: 1:22 /100 m, today: 1:21 /100 m");
  });

  test("an ongoing goal's measure says where it began and what came after; its due day is a review", () => {
    expect(measureLine({ label: "Best logged set, pull up", began: "4 reps", then: "6 reps since", today: null }))
      .toBe("Best logged set, pull up: 4 reps at the start, 6 reps since");
    expect(measureLine({ label: "CSS", began: "1:26 /100 m", then: "1:22 /100 m since", today: "1:21 /100 m" }))
      .toBe("CSS: 1:26 /100 m at the start, 1:22 /100 m since, 1:21 /100 m today");
    expect(dueText({ kind: "goal_review", label: "Ten pull-ups" })).toBe("Review: Ten pull-ups");
    expect(dueText({ kind: "goal", label: "Club race" })).toBe("Club race");
  });

  test("a measure on the Profile leads with its newest figure, and says beside it what that is read against", () => {
    const parts = (m) => Object.values(measureParts({ label: "FTP", then: null, then_on: null, today: null, ...m }, shortDate))
      .map((part) => part?.replaceAll("\u00a0", " ") ?? null);
    const stamp = { then: "268 W", then_on: "2026-10-12" };
    expect(parts({ ...stamp, today: "272 W" })).toEqual(["FTP", "272 W", ", was 268 W on 12 Oct"]);
    // Nothing moved since the goal was written, or nothing was stamped then: the figure alone.
    expect(parts({ ...stamp, today: "268 W" })).toEqual(["FTP", "268 W", ""]);
    expect(parts({ today: "272 W", then_note: "not shown here" })).toEqual(["FTP", "272 W", ""]);
    // A measure no pipeline selects today has its stamp's figure, with its day.
    expect(parts({ label: "Weeks trained", then: "5 of 8 weeks", then_on: "2026-11-18" }))
      .toEqual(["Weeks trained", "5 of 8 weeks", " on 18 Nov"]);
    // An ongoing goal's, written again: what came after leads, and where it began stands beside it.
    expect(parts({ label: "Best set", began: "4 reps", then: "6 reps since", then_on: "2026-11-18" }))
      .toEqual(["Best set", "6 reps since", ", 4 reps at the start"]);
    expect(parts({ began: "250 W", then: "268 W since", then_on: "2026-10-12", today: "272 W" }))
      .toEqual(["FTP", "272 W", ", 250 W at the start, 268 W since"]);
    expect(parts({ began: "250 W" })).toEqual(["FTP", "250 W at the start", ""]);
    // Words are never the figure: the newest number leads, and they stand beside it, or alone in the quiet ink.
    expect(parts({ label: "Best set", began: "4 reps", then: "nothing new since", then_on: "2026-11-18" }))
      .toEqual(["Best set", "4 reps at the start", ", nothing new since"]);
    expect(parts({ label: "Weeks trained", then: "no full week", then_on: "2026-11-18" }))
      .toEqual(["Weeks trained", null, " no full week on 18 Nov"]);
    // Held but no plain figure, and not held at all: said in the quiet ink, never a bare label.
    expect(parts({ then_note: "not shown here" })).toEqual(["FTP", null, " not shown here"]);
    expect(parts({})).toEqual(["FTP", null, " no figure yet"]);
  });

  test("a due state counts its days in words", () => {
    expect(dueState({ state: "overdue", days: -1 })).toBe("1 day overdue");
    expect(dueState({ state: "overdue", days: -6 })).toBe("6 days overdue");
    expect(dueState({ state: "today", days: 0 })).toBe("Today");
    expect(dueState({ state: "soon", days: 1 })).toBe("Tomorrow");
    expect(dueState({ state: "soon", days: 8 })).toBe("In 8 days");
  });

  test("a week's facts", () => {
    expect(weekFacts({ hours_min: 8, hours_max: 10, sessions: 1 })).toEqual(["Aimed for 8–10 h", "1 session drafted"]);
    expect(weekFacts({ hours_min: null, hours_max: null, sessions: 0 })).toEqual(["Not drafted yet"]);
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

  test("an ongoing goal has no day, so it stands on no line and is not counted there", () => {
    const habit = { id: "g3", on: null, priority: null, goal_type: "habit", review_on: "2027-01-27" };
    const both = { ...season, goals: [...season.goals, habit] };
    expect(timeline(both, "2026-11-25")).toEqual(timeline(season, "2026-11-25"));
    expect(timelineLabel(both, "2026-11-25")).toBe(timelineLabel(season, "2026-11-25"));
    expect([hasLine(both), hasLine({ phases: [], goals: [habit] }), hasLine(null)]).toEqual([true, false, false]);
    expect([goalWhen(season.goals[0]), goalWhen(habit)]).toEqual(["A · Sun 13 Jun", "Review Wed 27 Jan"]);
    expect([goalLine(season.goals[0]), goalLine(habit)]).toEqual([["Sun 13 Jun", "A race"], ["Habit", "review Wed 27 Jan"]]);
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
  const goal = (id, on, priority) => ({ id, title: id, on, priority });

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

  test("ongoing goals stand apart: never the race it counts down to, at most three", () => {
    const habit = (id) => ({ id, title: id, on: null, priority: null, goal_type: "habit", review_on: "2027-01-27" });
    const season = { starts_on: "2026-12-01", ends_on: "2026-12-31", phases: [], goals: ["a", "b", "c", "d"].map(habit) };
    const alone = seasonGlance(season, "2026-12-13");
    expect([alone.race, alone.goals, alone.ongoing.map((g) => g.id)]).toEqual([null, [], ["a", "b", "c"]]);
    const raced = seasonGlance({ ...season, goals: [goal("Sprint", "2027-05-02", "B"), habit("a")] }, "2026-12-13");
    expect([raced.race.title, raced.goals, raced.ongoing.map((g) => g.id)]).toEqual(["Sprint", [], ["a"]]);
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
