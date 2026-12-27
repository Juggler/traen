import { describe, expect, test } from "vitest";
import {
  activityFigures, commitmentLine, daysIll, gridDays, gridFocus, gridMondays, gridMonth, gridRange, gridSteps, loadLine,
  phaseShort, holdsThisWeek, tileFigures, weekColumn,
} from "./gridView.js";
import { GRID_TODAY, TILE, gridPayload } from "./fixtures/grid.js";

const grid = gridPayload();
const byIso = Object.fromEntries(grid.weeks.map((w) => [w.iso_week, w]));
const tile = (id) => {
  const w = grid.weeks.find((x) => x.sessions.some((s) => s.id === id));
  return tileFigures(w.sessions.find((s) => s.id === id), w.session_loads[id]);
};

describe("the window", () => {
  test("the focus is the address's week, any day in it, else this week; the rows one before it and two after", () => {
    expect(gridFocus(null, GRID_TODAY)).toBe("2026-12-07");
    expect(gridFocus("2026-12-17", GRID_TODAY)).toBe("2026-12-14");
    expect(gridMondays("2026-12-07")).toEqual(["2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21"]);
    expect(gridMondays("2026-12-28")).toEqual(["2026-12-21", "2026-12-28", "2027-01-04", "2027-01-11"]);
  });

  test("the heading is the top row's month, by its Thursday, and the rows' days and week numbers", () => {
    expect(gridMonth("2026-11-30")).toBe("December 2026");
    expect(gridMonth("2026-11-23")).toBe("November 2026");
    expect(gridMonth("2026-12-28")).toBe("December 2026");  // Thu 31 Dec
    expect(gridRange(gridMondays("2026-12-07"))).toBe("30 Nov – 27 Dec · weeks 49 to 52");
    expect(gridRange(gridMondays("2027-01-04"))).toBe("28 Dec – 24 Jan · weeks 53 to 3");
  });

  test("a step goes where the plan has a week beyond the rows, else it has nowhere to go", () => {
    const plan = { available_weeks: grid.available_weeks, role_weeks: grid.role_weeks, today: GRID_TODAY };
    // The plan runs W49 to W52: the rows hold all of it.
    expect(gridSteps("2026-12-07", plan)).toEqual({ earlier: null, later: null });
    // A week stored past the rows, and one before them.
    expect(gridSteps("2026-12-07", { ...plan, available_weeks: [...plan.available_weeks, "2027-W05"] }))
      .toEqual({ earlier: null, later: "2027-01-04" });
    expect(gridSteps("2026-12-07", { ...plan, role_weeks: ["2026-W40", ...plan.role_weeks] }))
      .toEqual({ earlier: "2026-11-09", later: null });
    // This week is always a way back, as on the phone, even where the plan stores nothing near it.
    expect(gridSteps("2027-03-01", { available_weeks: [], role_weeks: [], today: GRID_TODAY }))
      .toEqual({ earlier: "2027-02-01", later: null });
    expect(gridSteps("2026-12-07", { today: GRID_TODAY })).toEqual({ earlier: null, later: null });
  });

  test("whether this week is a row: This week shows only when it is not", () => {
    expect(holdsThisWeek("2026-12-07", GRID_TODAY)).toBe(true);
    expect(holdsThisWeek("2026-12-14", GRID_TODAY)).toBe(true);  // this week is the row before the focus
    expect(holdsThisWeek("2027-01-04", GRID_TODAY)).toBe(false);
    expect(holdsThisWeek("2026-11-23", GRID_TODAY)).toBe(true);  // the last row
    expect(holdsThisWeek("2026-11-16", GRID_TODAY)).toBe(false);
  });
});

describe("a day", () => {
  test("its number, the month on a month's first, today said, in words for a screen reader", () => {
    const days = gridDays(byIso["2026-W49"], GRID_TODAY);
    expect(days.map((d) => d.date)).toEqual(["30", "1 Dec", "2", "3", "4", "5", "6"]);
    expect(days[1].words).toBe("Tuesday 1 Dec");
    const now = gridDays(byIso["2026-W50"], GRID_TODAY)[2];
    expect([now.isToday, now.words]).toEqual([true, "Today, Wednesday 9 Dec"]);
    // The phone's order in a day: sessions, then activities, then commitments.
    const tue = gridDays(byIso["2026-W50"], GRID_TODAY)[1];
    expect([tue.sessions.length, tue.unplanned.length, tue.commitments.length]).toEqual([1, 1, 0]);
  });
});

describe("a tile's figures", () => {
  test("done: the time it took and the activity's TSS, the done word and mark", () => {
    expect(tile(TILE.easy)).toEqual({ lines: [["42 min"], ["38 TSS"]], state: { mark: "done", label: "Done" },
                                      done: true, missed: false });
    // A done swim says no distance: the grid carries none covered, and the plan's is not a result.
    expect(tile(TILE.swim).lines).toEqual([["58 min"], ["58 TSS", "Key"]]);
    // A manual tick has no activity's load: no TSS, never a zero.
    expect(tile(TILE.strength).lines).toEqual([["45 min"]]);
  });

  test("partial and modified: the time it took, then the plan's time, so the gap reads", () => {
    expect(tile(TILE.partial)).toMatchObject({ lines: [["48 min"], ["Plan 1:00 h"], ["61 TSS", "Key"]],
                                               state: { mark: "partial", label: "Partial" } });
    expect(tile(TILE.modified)).toMatchObject({ lines: [["1:45 h"], ["Plan 2:30 h"], ["96 TSS", "Key"]],
                                                state: { mark: "modified", label: "Modified" } });
    // A partial session that took its planned time has no plan line.
    const same = { ...byIso["2026-W49"].sessions[2], actual_duration_min: 60 };
    expect(tileFigures(same, { done: 61 }).lines).toEqual([["1:00 h"], ["61 TSS", "Key"]]);
    const lifted = { sport: "strength", status: "partial", duration_min: 30,
                     execution: { strength: { required_set_count: 8, required_logged_count: 5 } } };
    expect(tileFigures(lifted, { done: 18 }).lines).toEqual([["30 min"], ["5 of 8 sets", "18 TSS"]]);
  });

  test("missed: the plan's figures and its planned TSS where the payload has one, the word and mark", () => {
    expect(tile(TILE.missed)).toMatchObject({ lines: [["1:30 h"], ["≈ 75 TSS"]], missed: true,
                                              state: { mark: "missed", label: "Missed" } });
    expect(tile(TILE.missedPast).lines).toEqual([["1:30 h"]]);
  });

  test("planned and today's: the plan's time and distance, ≈ on an estimate, the planned TSS, and no state", () => {
    expect(tile(TILE.today)).toEqual({ lines: [["1:15 h", "≈ 36 km"], ["≈ 82 TSS", "Key"]], state: null,
                                       done: false, missed: false });
    expect(tile("s_grid000205").lines).toEqual([["1:00 h", "3,000 m"], ["≈ 55 TSS"]]);
    expect(tile(TILE.planned)).toMatchObject({ lines: [["45 min"], ["≈ 30 TSS"]], state: null });
    // A session with no minutes and no load: what it has, and nothing invented.
    expect(tileFigures({ status: "planned", distance_label: "2 km" }).lines).toEqual([["2 km"]]);
  });

  test("an activity no session claimed: its time, distance and TSS, Unplanned or Standing", () => {
    expect(activityFigures(byIso["2026-W49"].unplanned[0]))
      .toEqual({ title: "Recovery spin", lines: [["30 min", "12 km"], ["18 TSS"]], word: "Unplanned" });
    expect(activityFigures(byIso["2026-W50"].unplanned[0]))
      .toEqual({ title: "Bike commute", lines: [["50 min", "22 km"], ["24 TSS"]], word: "Standing" });
    expect(activityFigures({ sport: "run", duration_min: 0, title: null }))
      .toEqual({ title: "Unplanned run", lines: [], word: "Unplanned" });
  });

  test("an expected commitment: how many and how long each, then Standing", () => {
    expect(commitmentLine(byIso["2026-W51"].commitments[1])).toBe("2 × 25 min · Standing");
    expect(commitmentLine(byIso["2026-W51"].commitments[0])).toBe("25 min · Standing");
    expect(commitmentLine({ count: 1, duration_min: 0, distance_label: "11 km" })).toBe("11 km · Standing");
  });
});

describe("days ill", () => {
  test("a day in a band is ill, said in its words, and the band's first day in the row carries the lane's word", () => {
    const days = gridDays(byIso["2026-W49"], GRID_TODAY);
    expect(days.map((d) => [d.iso, d.ill, d.illFirst])).toEqual([
      ["2026-11-30", false, false], ["2026-12-01", false, false], ["2026-12-02", false, false],
      ["2026-12-03", true, true], ["2026-12-04", true, false], ["2026-12-05", false, false],
      ["2026-12-06", false, false],
    ]);
    expect(days[3].words).toBe("Thursday 3 Dec, ill");
    expect(gridDays(byIso["2026-W50"], GRID_TODAY).some((d) => d.ill)).toBe(false);
  });

  test("the count is each band first to last, both included, and one day is singular", () => {
    expect(daysIll([{ first: "2026-12-03", last: "2026-12-04" }, { first: "2026-12-06", last: "2026-12-06" }])).toBe(3);
    expect(daysIll([])).toBe(0);
    // A band over the change to summer time still counts its days whole.
    expect(daysIll([{ first: "2027-03-27", last: "2027-03-29" }])).toBe(3);
    expect(weekColumn({ ...byIso["2026-W50"], ill: [{ first: "2026-12-08", last: "2026-12-08" }] }, GRID_TODAY,
                      grid.bands).ill).toBe("1 day ill");
  });
});

describe("the week's column", () => {
  test("last week: its name, role and phase, the count, Trained and Planned, the TSS done, the load at Sunday", () => {
    expect(weekColumn(byIso["2026-W49"], GRID_TODAY, grid.bands)).toEqual({
      title: "Last week", role: "Hold", phase: "Base 2, 2 of 5",
      count: "3 of 6 done",
      standing: "",
      ill: "2 days ill",
      times: [{ value: "5:28", unit: "h", label: "Trained" }, { value: "8:15", unit: "h", label: "Planned" }],
      tss: "301 TSS",
      load: { ctl: "61", atl: "47", tsb: "+14", words: "Load below average", swatch: "var(--tsb-below)",
              when: "Sunday", projected: false },
      intent: "Keep the volume; two quality days.",
    });
  });

  test("this week: Trained so far beside Planned, the TSS done of the TSS planned, the standing time, the load today", () => {
    const column = weekColumn(byIso["2026-W50"], GRID_TODAY, grid.bands);
    expect(column).toMatchObject({
      title: "This week", role: "Step", phase: "Base 2, 3 of 5",
      times: [{ value: "1:41", unit: "h", label: "Trained" }, { value: "11:20", unit: "h", label: "Planned" }],
      tss: "72 of ≈ 531 TSS",
      count: "1 of 7 done", standing: "2:30 h standing",
    });
    expect(column.load).toMatchObject({ tsb: "+8", words: "Load below average", when: "today" });
  });

  test("next week: Planned leads, its TSS after ≈, the sessions counted, the load projected in grey", () => {
    const column = weekColumn(byIso["2026-W51"], GRID_TODAY, grid.bands);
    expect(column).toMatchObject({
      title: "Next week", times: [{ value: "11:30", unit: "h", label: "Planned" }], tss: "≈ 623 TSS",
      count: "4 sessions", standing: "1:15 h standing",
    });
    // With no standing time expected, the items the row says Standing on are counted instead.
    expect(weekColumn({ ...byIso["2026-W51"], commitment_minutes: {} }, GRID_TODAY, grid.bands).standing)
      .toBe("2 standing");
    expect(column.load).toEqual({ ctl: "64", atl: "75", tsb: "−11", words: null, swatch: null,
                                  when: "projected, as planned", projected: true });
  });

  test("a week of its role alone: the hours it aims for, no TSS, no count and no load", () => {
    expect(weekColumn(byIso["2026-W52"], GRID_TODAY, grid.bands)).toEqual({
      title: "Week 52", role: "Unload", phase: "Base 2, 5 of 5",
      times: [{ value: "5–6", unit: "h", label: "Aimed for" }], tss: "",
      count: "", standing: "", ill: "", load: null, intent: "Absorb the block before Build 1.",
    });
  });

  test("a week begun with no plan sets the hours its role aims for beside Trained", () => {
    const unplanned = { ...byIso["2026-W50"], figures: { ...byIso["2026-W50"].figures, planned_minutes: null, planned_tss: null },
                        role: { ...byIso["2026-W52"].role } };
    expect(weekColumn(unplanned, GRID_TODAY, grid.bands)).toMatchObject({
      times: [{ value: "1:41", unit: "h", label: "Trained" }, { value: "5–6", unit: "h", label: "Aimed for" }],
      tss: "72 TSS",
    });
  });

  test("a week begun with nothing done yet trains 0 min and 0 TSS, never a blank", () => {
    const fresh = { ...byIso["2026-W50"], figures: { ...byIso["2026-W50"].figures, trained_minutes: 0, trained_tss: 0 } };
    const column = weekColumn(fresh, GRID_TODAY, grid.bands);
    expect(column.times[0]).toEqual({ value: "0", unit: "min", label: "Trained" });
    expect(column.tss).toBe("0 of ≈ 531 TSS");
  });
});

describe("TSB's words", () => {
  test("never a swatch without its band's words", () => {
    const load = { on: "2026-12-06", ctl: 40, atl: 80, tsb: -40, band: "far_above", projected: false };
    expect(loadLine(load, "past", grid.bands)).toMatchObject(
      { tsb: "−40", words: "Load far above average", swatch: "var(--tsb-far-above)" });
    // A band the payload does not name: no words, so no swatch either.
    expect(loadLine({ ...load, band: "unknown" }, "past", grid.bands)).toMatchObject({ words: null, swatch: null });
    expect(loadLine(load, "past", [])).toMatchObject({ words: null, swatch: null });
    // A value the history does not have yet reads as a dash.
    expect(loadLine({ ...load, ctl: null }, "past", grid.bands).ctl).toBe("–");
    expect(loadLine(null, "past", grid.bands)).toBeNull();
  });

  test("the phase as the column says it", () => {
    expect(phaseShort({ phase_title: "Base 2", phase_week: 2, phase_weeks: 5 })).toBe("Base 2, 2 of 5");
    expect(phaseShort({ phase_title: "Base 2" })).toBe("Base 2");
    expect(phaseShort(null)).toBe("");
  });
});
