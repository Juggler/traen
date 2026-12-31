import { describe, expect, it, test } from "vitest";
import {
  countAside, doneMinutes, emptyWeek, hoursAimed, nextPlannedWeek, outsideLines, phasePlace, quietDay, quietLine,
  calendarPlan, roleLine, rowAmount, rowDistance, rowTarget, setsDone, verdictWords, weekDays, weekFigures, weekList, weekTitle,
} from "./weekView.js";

const week = (start, sessions = [], extra = {}) => ({
  iso_week: "x", start_date: start, end_date: start, sessions, unplanned: [], commitments: [], ...extra,
});

describe("emptyWeek", () => {
  test("names its ISO week from its Monday, week 53 included", () => {
    expect(emptyWeek("2026-12-28")).toMatchObject({ iso_week: "2026-W53", start_date: "2026-12-28", end_date: "2027-01-03" });
  });
});

describe("weekList", () => {
  test("fills the gaps between stored weeks, and this week, with empty weeks", () => {
    const list = weekList([week("2026-10-12"), week("2026-09-28")], "2026-10-05");
    expect(list.map((w) => w.start_date)).toEqual(["2026-09-28", "2026-10-05", "2026-10-12"]);
    expect(list[1].empty).toBe(true);
    expect(list[1].sessions).toEqual([]);
    expect(list[0].empty).toBeUndefined();
  });

  test("this week is in the list even when the plan only stores later weeks", () => {
    const list = weekList([week("2026-10-26")], "2026-10-07");
    expect(list.map((w) => w.start_date)).toEqual(["2026-10-05", "2026-10-12", "2026-10-19", "2026-10-26"]);
  });

  test("no weeks and no date is no list", () => {
    expect(weekList([], null)).toEqual([]);
  });
});

describe("weekTitle", () => {
  test("names the weeks around today, and the rest by number", () => {
    expect(weekTitle(week("2026-10-05"), "2026-10-07")).toBe("This week");
    expect(weekTitle(week("2026-10-12"), "2026-10-07")).toBe("Next week");
    expect(weekTitle(week("2026-09-28"), "2026-10-07")).toBe("Last week");
    expect(weekTitle(week("2026-10-19"), "2026-10-07")).toBe("Week 43");
  });
});

describe("weekDays", () => {
  test("seven days from Monday, each with its sessions, activities and commitments, today marked", () => {
    const w = {
      ...week("2026-09-28", [{ id: "a", date: "2026-09-29" }, { id: "b", date: "2026-09-29" }]),
      unplanned: [{ date: "2026-10-01" }], commitments: [{ date: "2026-10-02", label: "Bike commute" }],
    };
    const days = weekDays(w, "2026-10-01");
    expect(days.map((d) => d.dow)).toEqual(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]);
    expect(days[1].sessions.map((s) => s.id)).toEqual(["a", "b"]);
    expect(days[0].rest).toBe(true);
    expect(days[3]).toMatchObject({ isToday: true, rest: false, num: 1, month: "Oct", weekday: "Thursday" });
    expect(days[4].commitments).toHaveLength(1);
    expect(days[6].iso).toBe("2026-10-04");
  });
});

// Where the plan of a day falls outside what the athlete said they can do when (`DayOutside`): facts, in plain words.
describe("what a planned day runs into", () => {
  const said = (day) => outsideLines({ counted_min: null, time_min: null, stretch: null, not_planned: null, closed: null, ...day });

  test("is how far it is over the day's time, and whose time that is where it is not the usual week's", () => {
    expect(said({ counted_min: 70, time_min: 50 })).toEqual(["20 min over your 50 min"]);
    expect(said({ counted_min: 315, time_min: 240 })).toEqual(["1:15 h over your 4 h"]);
    expect(said({ counted_min: 60, time_min: 45, stretch: "Cabin week" })).toEqual(["15 min over the 45 min of Cabin week"]);
  });

  test("is all of it on a day with no time", () => {
    expect(said({ counted_min: 40, time_min: 0 })).toEqual(["40 min on a day with no time"]);
    expect(said({ counted_min: 40, time_min: 0, stretch: "Moving house" })).toEqual(["40 min on a day with no time: Moving house"]);
  });

  test("names the fixed sessions it counts though the plan has none", () => {
    expect(said({ counted_min: 105, time_min: 50, not_planned: [{ title: "Rowing club", minutes: 45 }] }))
      .toEqual(["55 min over your 50 min, with Rowing club"]);
  });

  test("says what can't be done that day, beside the time or alone", () => {
    expect(said({ closed: ["swim"] })).toEqual(["No swimming this day"]);
    expect(said({ counted_min: 60, time_min: 45, stretch: "Cabin week", closed: ["bike", "swim"] }))
      .toEqual(["15 min over the 45 min of Cabin week", "No cycling or swimming this day"]);
  });

  test("stands on its own day of the week, and a week read before it was sent has none", () => {
    const w = week("2026-09-28", [{ id: "a", date: "2026-10-01" }],
                   { outside_own_week: [{ date: "2026-10-01", counted_min: 70, time_min: 50 }] });
    expect(weekDays(w, "2026-10-01").map((d) => d.outside)).toEqual([[], [], [], ["20 min over your 50 min"], [], [], []]);
    expect(weekDays(week("2026-09-28"), "2026-10-01").flatMap((d) => d.outside)).toEqual([]);
  });
});

describe("weekFigures", () => {
  const sessions = [
    { id: "a", date: "2026-09-29", sport: "bike", title: "Sweet-spot intervals", duration_min: 60, status: "completed", key: true },
    { id: "b", date: "2026-09-30", sport: "run", title: "Easy run", duration_min: 45, status: "partial" },
    { id: "c", date: "2026-10-01", sport: "run", title: "Strides", duration_min: 30, status: "missed" },
    { id: "d", date: "2026-10-02", sport: "swim", title: "Technique swim", duration_min: null, status: "modified" },
    { id: "e", date: "2026-10-03", sport: "yoga", title: "Yoga", duration_min: 20, status: "planned" },
  ];
  const w = { ...week("2026-09-28", sessions), end_date: "2026-10-04" };

  test("planned from the sessions' own minutes, the untimed said apart, counts beside", () => {
    expect(weekFigures(w)).toMatchObject({
      planned: { value: "2:35", unit: "h" }, done: { value: "1:45", unit: "h" }, untimed: 1, sessions: 5, completed: 1,
      partial: 1, modified: 1, missed: 1, key: 1,
    });
  });

  test("the count's aside names what it leaves out, in the rows' words", () => {
    expect(countAside(weekFigures(w))).toBe("1\u00a0modified, 1\u00a0partial, 1\u00a0missed");
    expect(countAside(weekFigures({ sessions: [{ status: "completed" }] }))).toBe("");
  });

  test("done counts the training the strip draws as done: sessions done and unplanned activities", () => {
    const wk = { sessions: [{ status: "completed", duration_min: 45 }, { status: "missed", duration_min: 30 }],
                 unplanned: [{ date: "2026-09-25", duration_min: 50 }] };
    expect(weekFigures(wk).done).toEqual({ value: "1:35", unit: "h" });
  });

  test("a row says a session's distance and target before it, and the distance it covered after", () => {
    const steps = [{ kind: "work", intent: "work", name: "Steady", measure: "30 min",
                     profile: { duration_s: 1800, intensity: 0.5 },
                     intensity_target: { relative: "50% FTP", is_relative: false, value: "125", unit: "W" } }];
    const planned = { status: "planned", estimated_distance_label: "32 km", structure: { kind: "endurance", steps } };
    expect(rowTarget(planned)).toBe("125 W");
    expect(rowDistance(planned)).toBe("≈ 32 km");
    expect(rowDistance({ ...planned, estimated_distance_label: null })).toBeNull();
    // Done, the plan's target is not the result: the row says what was covered, or nothing.
    const done = { ...planned, status: "completed" };
    expect(rowTarget(done)).toBeNull();
    expect(rowDistance(done)).toBeNull();
    const covered = { metric: "distance", label: "Distance", planned_label: "32 km", actual_label: "33.4 km" };
    expect(rowDistance({ ...done, execution: { deltas: [covered] } })).toBe("33.4 km");
  });

  test("done is the time the done sessions took, else their plan when nothing was recorded", () => {
    // The recorded minutes the execution compares with the plan, as the server sends them (DeltaView.actual).
    const took = (status, planned, actual) => ({ status, duration_min: planned,
      execution: { deltas: [{ metric: "duration", actual_label: `${actual} min`, actual }] } });
    expect(doneMinutes(took("modified", 50, 75))).toBe(75);
    expect(doneMinutes(took("partial", 75, 50))).toBe(50);
    expect(doneMinutes({ status: "modified", duration_min: 50,
                         execution: { deltas: [{ metric: "duration", actual_label: "1 h 15 min", actual: 75 }] } })).toBe(75);
    expect(doneMinutes({ status: "partial", duration_min: 75, actual_duration_min: 50 })).toBe(50);
    expect(doneMinutes({ status: "completed", duration_min: 45 })).toBe(45);
    expect(doneMinutes(took("planned", 50, 75))).toBeNull();
    const week39 = { sessions: [took("modified", 50, 75), took("partial", 75, 50), took("completed", 45, 47)] };
    expect(weekFigures(week39)).toMatchObject({ planned: { value: "2:50", unit: "h" }, done: { value: "2:52", unit: "h" } });
  });

  test("the time by sport, in the rollup's order, a sport without minutes named without a time", () => {
    expect(weekFigures(w).bySport.map((s) => [s.label, s.time])).toEqual([
      ["Swim", null], ["Bike", "1:00 h"], ["Run", "1:15 h"], ["Session", "20 min"],
    ]);
  });

  test("one source for a session's minutes: the server's duration, never re-timed from its steps", () => {
    // A swim written by distance for an athlete without a CSS carries the coach's estimate; its
    // steps have no time. The week counts the estimate, as Today and Session do.
    const swim = { date: "2026-10-01", duration_min: 60, status: "planned",
                   structure: { kind: "endurance", steps: [{ kind: "work", measure: "2,000 m", profile: { duration_s: null } }] } };
    expect(weekFigures({ sessions: [swim] })).toMatchObject({ planned: { value: "1:00", unit: "h" }, untimed: 0 });
    expect(rowAmount(swim)).toBe("1:00 h");
  });

  test("the planned time and the split by sport count the week's standing commitments, as Stats does (D220)", () => {
    // A run of 45 min; a bike commute expected for 1:15 h over the week, of which only Thursday's
    // 25 min is still a row (the rows start today; the minutes count from Monday).
    const run = { date: "2026-10-06", sport: "run", duration_min: 45, status: "planned" };
    const rows = [
      { date: "2026-10-08", label: "Bike commute", sport: "bike", count: 1, duration_min: 25, load_basis: "device" },
    ];
    const commuting = { commitments: rows, commitment_minutes: { bike: 75 } };
    const figures = weekFigures({ ...week("2026-10-05", [run]), ...commuting });
    expect(figures.planned).toEqual({ value: "2:00", unit: "h" });
    expect(figures.bySport.map((s) => [s.label, s.time])).toEqual([["Bike", "1:15 h"], ["Run", "45 min"]]);
    // A commitment is not a session: the count and the untimed sessions are the plan's alone.
    expect(figures).toMatchObject({ sessions: 1, completed: 0, untimed: 0 });
    // A week of commitments alone has a planned time too, and a past week's rows are none.
    expect(weekFigures({ ...week("2026-10-05"), ...commuting }).planned).toEqual({ value: "1:15", unit: "h" });
    expect(weekFigures({ ...week("2026-09-28"), commitment_minutes: { bike: 75 } }).planned)
      .toEqual({ value: "1:15", unit: "h" });
  });

  test("an empty week, and a week with only untimed sessions", () => {
    const empty = { ...week("2026-10-05"), end_date: "2026-10-11" };
    expect(weekFigures(empty)).toMatchObject({ planned: null, sessions: 0, completed: 0 });
    const untimed = { ...empty, sessions: [{ date: "2026-10-06", title: "Swim", status: "planned" }] };
    expect(weekFigures(untimed)).toMatchObject({ planned: null, untimed: 1, sessions: 1, completed: 0 });
  });
});

describe("a row's words", () => {
  test("the adherence verdict in words, only once the session is done", () => {
    expect(verdictWords({ status: "completed", execution: { adherence_verdict: "mostly" } })).toBe("Mostly as planned");
    expect(verdictWords({ status: "completed", execution: { adherence_verdict: null } })).toBeNull();
    expect(verdictWords({ status: "planned", execution: { adherence_verdict: "off_plan" } })).toBeNull();
  });

  test("the amount is the time, or the distance when there is no time", () => {
    expect(rowAmount({ duration_min: 90 })).toBe("1:30 h");
    expect(rowAmount({ duration_min: null, distance_label: "2.1 km" })).toBe("2.1 km");
    expect(rowAmount({})).toBe("");
  });
});

describe("a strength session done in part", () => {
  const session = (status) => ({ sport: "strength", status, execution: { judged_sets: [5, 8] } });
  it("says how many of the sets its status is read from were done", () => {
    expect(setsDone(session("partial"))).toBe("5 of 8 sets");
  });
  it("says nothing of one done whole, or of another sport", () => {
    expect(setsDone(session("completed"))).toBeNull();
    expect(setsDone({ sport: "run", status: "partial", execution: { judged_sets: null } })).toBeNull();
  });
});

describe("nextPlannedWeek", () => {
  test("the next week with sessions in it", () => {
    const list = [week("2026-09-28"), week("2026-10-05"), week("2026-10-12", [{ id: "a" }])];
    expect(nextPlannedWeek(list, list[0]).start_date).toBe("2026-10-12");
    expect(nextPlannedWeek(list, list[2])).toBeNull();
  });
});

describe("rowTarget", () => {
  const ride = (target) => ({ structure: { kind: "endurance", steps: [
    { kind: "work", intent: "warmup", name: "Warm-up", measure: "10 min", profile: { duration_s: 600, intensity: 0.6 },
      intensity_target: { relative: "60% FTP", is_relative: false, value: "150", unit: "W" } },
    { kind: "group", name: "Main set", count: 3, children: [
      { kind: "work", intent: "work", name: "Work", measure: "10 min", intensity_target: target,
        profile: { duration_s: 600, intensity: 0.98 } },
      { kind: "work", intent: "recovery", name: "Recovery", measure: "5 min", profile: { duration_s: 300, intensity: 0.52 },
        intensity_target: { relative: "52% FTP", is_relative: false, value: "130", unit: "W" } },
    ] },
  ] } });

  test("the main set's target, absolute with its unit, else relative", () => {
    expect(rowTarget(ride({ relative: "98% FTP", is_relative: false, value: "245", unit: "W" }))).toBe("245 W");
    expect(rowTarget(ride({ relative: "98% FTP", is_relative: true, value: null, unit: null }))).toBe("98% FTP");
  });

  test("no target for a session without an endurance structure", () => {
    expect(rowTarget({ structure: { kind: "strength", blocks: [] } })).toBeNull();
    expect(rowTarget({})).toBeNull();
  });
});

describe("a week's role from the plan (package 3)", () => {
  const role = { role: "hold", intent: "travel Thursday to Sunday", hours_min: 7, hours_max: 8,
                 phase_title: "Base 2", phase_week: 2, phase_weeks: 5 };

  test("the hours aimed for: a range with an en dash, whole hours bare, the rest as h:mm", () => {
    expect(hoursAimed(role)).toEqual({ value: "7–8", unit: "h" });
    expect(hoursAimed({ ...role, hours_min: 8, hours_max: 9.5 })).toEqual({ value: "8–9:30", unit: "h" });
    expect(hoursAimed({ ...role, hours_min: 6, hours_max: 6 })).toEqual({ value: "6", unit: "h" });
    expect(hoursAimed({ ...role, hours_min: null, hours_max: null })).toBeNull();
  });

  test("the role card's line names the hours and the phase as far as the role does", () => {
    expect(roleLine(role)).toBe("Aimed for 7–8 h · Base 2, week 2 of 5");
    expect(roleLine({ ...role, hours_min: null, hours_max: null })).toBe("Base 2, week 2 of 5");
    expect(phasePlace({ ...role, phase_week: null })).toBe("Base 2");
    expect(roleLine({ ...role, hours_min: null, hours_max: null, phase_title: null })).toBe("");
  });

  test("a quiet day: rest day with sessions, unwritten week with a role, else nothing this week", () => {
    const next = { date: "2027-01-04" };
    expect(quietDay(week("2026-11-16", [{ id: "s" }]), { next }).title).toBe("Rest day");
    expect(quietDay(week("2026-11-16", [{ id: "s" }]), { daily: true }).line).toBe("Only your daily work is planned today.");
    expect(quietDay(week("2026-12-21", [], { role }), { next })).toEqual(
      { title: "Nothing planned today", line: "This week's sessions are not written yet." });
    expect(quietDay(week("2026-12-21"), { next })).toEqual(
      { title: "Nothing planned this week", line: "Your plan picks up on Mon 4 Jan." });
    expect(quietDay(null).title).toBe("Nothing planned this week");
  });
});

describe("the Calendar's line under an empty week", () => {
  const role = { role: "taper", intent: "fresh legs" };
  test("a role's week is unwritten, yet or for good once past; else nothing planned", () => {
    const w = { start_date: "2026-11-09", end_date: "2026-11-15", sessions: [] };
    expect(quietLine({ ...w, role }, "2026-11-12")).toBe("No sessions are written for this week yet.");
    expect(quietLine({ ...w, role }, "2026-11-16")).toBe("No sessions were written for this week.");
    expect(quietLine(w, "2026-11-16")).toBe("Nothing is planned for this week.");
  });
});

describe("the Calendar's week slots", () => {
  it("keeps distant navigation and the next-week doorway without loading those sessions", () => {
    const data = { today: "2026-10-19", available_weeks: ["2026-W40", "2026-W47"], weeks: [] };
    const plan = calendarPlan(data, "2026-10-19");
    const weeks = weekList(plan.weeks, data.today);
    const current = weeks.find((week) => week.start_date === "2026-10-19");
    expect(nextPlannedWeek(weeks, current)?.start_date).toBe("2026-11-16");
    expect(weeks[0].start_date).toBe("2026-09-28");
    expect(weeks.every((week) => week.sessions.length === 0)).toBe(true);
  });

  it("reaches a week that holds only its role, past the last stored week", () => {
    const role = { role: "taper", intent: "fresh legs", hours_min: null, hours_max: null,
                   phase_title: null, phase_week: null, phase_weeks: null };
    // This week loaded: the role-only week is a slot to step to, and the empty week's way onward.
    const here = { today: "2026-10-19", available_weeks: ["2026-W43"], role_weeks: ["2026-W43", "2026-W46"],
                   weeks: [] };
    const weeks = weekList(calendarPlan(here, null).weeks, here.today);
    expect(weeks.at(-1).start_date).toBe("2026-11-09");
    const current = weeks.find((week) => week.start_date === "2026-10-19");
    expect(nextPlannedWeek(weeks, current)?.start_date).toBe("2026-11-09");
    // That week loaded: it arrives bare, with its role.
    const bare = { iso_week: "2026-W46", start_date: "2026-11-09", end_date: "2026-11-15", notes: null, role,
                   sessions: [], unplanned: [], commitments: [] };
    const there = weekList(calendarPlan({ ...here, weeks: [bare] }, "2026-11-09").weeks, here.today);
    expect(there.at(-1)).toMatchObject({ start_date: "2026-11-09", role: { role: "taper" } });
  });
});
