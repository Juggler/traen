// A plot read back from its columns and cut to a range (window.js): the server builds each plot once
// at the card's longest range, and the chart draws it from where the chosen range starts.
import { describe, expect, it } from "vitest";
import { bandsIn, illnessGroupsOf, intensityWeeksOf, loadDaysOf, plotAt, stepsFrom, trendPointsOf, weeksOf } from "./window.js";

describe("week bars", () => {
  const plot = {
    kind: "week_bars", unit: "TSS", today: "2027-01-06", start: "2026-12-14", current: 3,
    done: [300, 0, 410, 120, null], planned: [320, 280, 400, 450, 380],
  };

  it("read back as weeks: past, current and drafted, each named by its Monday", () => {
    expect(weeksOf(plot)).toEqual([
      { iso_week: "2026-W51", start: "2026-12-14", state: "past", done: 300, planned: 320, href: "#/calendar/2026-12-14" },
      { iso_week: "2026-W52", start: "2026-12-21", state: "past", done: 0, planned: 280, href: "#/calendar/2026-12-21" },
      { iso_week: "2026-W53", start: "2026-12-28", state: "past", done: 410, planned: 400, href: "#/calendar/2026-12-28" },
      { iso_week: "2027-W01", start: "2027-01-04", state: "current", done: 120, planned: 450, href: "#/calendar/2027-01-04" },
      { iso_week: "2027-W02", start: "2027-01-11", state: "drafted", done: null, planned: 380, href: "#/calendar/2027-01-11" },
    ]);
  });

  it("open the session each bar stands for where the plot names them, and nothing for a week with none", () => {
    const sessions = [{ activity_key: "123" }, null, { activity_key: "456" }, { session_id: "s_abc" }, { session_id: "s_def" }];
    expect(weeksOf({ ...plot, sessions }).map((w) => w.href))
      .toEqual(["#/activity/123", null, "#/activity/456", "#/session/s_abc", "#/session/s_def"]);
  });

  it("are cut to the range's first Monday, the plot whole with no range", () => {
    expect(plotAt(plot, { key: "3m", start: "2026-12-28" }).weeks.map((w) => w.start))
      .toEqual(["2026-12-28", "2027-01-04", "2027-01-11"]);
    expect(plotAt(plot, null).weeks).toHaveLength(5);
  });

  it("have no planned outline where the plot has none (a distance)", () => {
    expect(weeksOf({ ...plot, unit: "km", planned: null }).map((w) => w.planned)).toEqual([null, null, null, null, null]);
  });
});

describe("intensity weeks", () => {
  it("read back with the last week the current one, and are cut to the range", () => {
    const plot = {
      kind: "intensity_weeks", unit: "min", today: "2026-10-01", start: "2026-09-14",
      low: [100, 120, 30], moderate: [20, 0, 5], high: [10, 15, 0], unread: [0, 30, 0],
    };
    expect(intensityWeeksOf(plot).map((w) => [w.start, w.state, w.low, w.unread]))
      .toEqual([["2026-09-14", "past", 100, 0], ["2026-09-21", "past", 120, 30], ["2026-09-28", "current", 30, 0]]);
    expect(plotAt(plot, { key: "3m", start: "2026-09-21" }).weeks.map((w) => w.iso_week)).toEqual(["2026-W39", "2026-W40"]);
    expect(intensityWeeksOf(plot).map((w) => w.href)).toEqual(["#/calendar/2026-09-14", "#/calendar/2026-09-21", "#/calendar/2026-09-28"]);
  });
});

describe("the load trajectory", () => {
  const plot = {
    kind: "load_trajectory", start: "2026-09-01", end: "2026-10-10", today: "2026-09-04",
    past: { start: "2026-09-01", ctl: [50, 51, 52, 53], atl: [60, 62, 61, 59], tsb: [-10, -11, -9, -6],
            band: ["near", "above", "near", "near"] },
    ahead: { start: "2026-09-05", ctl: [53.5], atl: [57], tsb: [-3.5] }, labels: {},
  };

  it("reads its columns back as days", () => {
    expect(loadDaysOf(plot.past)[3]).toEqual({ date: "2026-09-04", ctl: 53, atl: 59, tsb: -6, band: "near" });
    expect(loadDaysOf(plot.past)[1].band).toBe("above");
    expect(loadDaysOf(null)).toEqual([]);
  });

  it("draws its history from the range's first day, and its projection whole", () => {
    const drawn = plotAt(plot, { key: "3m", start: "2026-09-03" });
    expect(drawn.start).toBe("2026-09-03");
    expect(drawn.history.map((d) => d.date)).toEqual(["2026-09-03", "2026-09-04"]);
    // A drafted day carries no band (E-S195): the server sends none, and none is made up here.
    expect(drawn.projection).toEqual([{ date: "2026-09-05", ctl: 53.5, atl: 57, tsb: -3.5, band: null }]);
    expect(plotAt(plot, { key: "6m", start: "2026-06-01" }).start).toBe("2026-09-01");
  });
});

describe("a trend", () => {
  const dense = {
    kind: "trend", unit: "ms", start: "2026-09-26", end: "2026-09-29", step: "day", sparse: false,
    values: [60, null, 64, 66], averages: [61, 61, 62, 63], baselines: null, days: null,
    weeks: { start: "2025-09-29", values: [55, null, 58, ...Array(49).fill(60), 62] },
  };

  it("reads a dense series day by day, its average beside it", () => {
    const { points, average, baseline } = trendPointsOf(dense);
    expect(points.map((p) => [p.date, p.value])).toEqual([
      ["2026-09-26", 60], ["2026-09-27", null], ["2026-09-28", 64], ["2026-09-29", 66],
    ]);
    expect(average[3]).toEqual({ date: "2026-09-29", value: 63 });
    expect(baseline).toBeNull();
  });

  it("reads a sparse one at its readings' days", () => {
    const sparse = { ...dense, sparse: true, values: [80.2, 79.8], days: [0, 3], averages: null, weeks: null };
    expect(trendPointsOf(sparse).points).toEqual([{ date: "2026-09-26", value: 80.2 }, { date: "2026-09-29", value: 79.8 }]);
  });

  it("is cut to a range inside its nights", () => {
    const drawn = plotAt(dense, { key: "3m", start: "2026-09-28" });
    expect(drawn.points.map((p) => p.date)).toEqual(["2026-09-28", "2026-09-29"]);
    expect(drawn.average).toHaveLength(2);
    expect(drawn.weekly).toBe(false);
  });

  it("draws the weekly means for a range further back than its nights, from the week holding its start", () => {
    const drawn = plotAt(dense, { key: "1y", start: "2025-10-08" });
    expect(drawn.weekly).toBe(true);
    expect(drawn.points.slice(0, 2)).toEqual([{ date: "2025-10-06", value: null }, { date: "2025-10-13", value: 58 }]);
    expect(drawn.points.at(-1)).toEqual({ date: "2026-09-28", value: 62 });
    expect(drawn.start).toBe("2025-10-06");
    expect(drawn.average).toBeNull();
    expect(drawn.weeklyMeans).toBe(true); // its legend names the line
  });

  it("keeps its nights where it has no weekly means", () => {
    const drawn = plotAt({ ...dense, weeks: null }, { key: "1y", start: "2025-10-08" });
    expect(drawn.weekly).toBe(false);
    expect(drawn.weeklyMeans).toBeUndefined();
    expect(drawn.points).toHaveLength(4);
  });
});

describe("a weekly trend's running week", () => {
  // Efficiency: a whole week with a reading on 2025-11-10, then nothing until this week, still running.
  const weekly = {
    kind: "trend", unit: "W per bpm", start: "2024-10-07", end: "2026-09-28", step: "week", sparse: false,
    values: [...Array(57).fill(null), 1.41, ...Array(45).fill(null), 1.52], days: null, averages: null,
    baselines: null, weeks: null, newest_whole_week: "2025-11-10",
  };

  it("is drawn at a range that holds no whole week with a reading", () => {
    const drawn = plotAt(weekly, { key: "6m", start: "2026-04-06" });
    expect(drawn.points.at(-1)).toEqual({ date: "2026-09-28", value: 1.52 });
  });

  it("is left out at a range that holds one, as its number is", () => {
    for (const range of [{ key: "1y", start: "2025-10-06" }, { key: "2y", start: "2024-10-07" }, null]) {
      const drawn = plotAt(weekly, range);
      expect(drawn.points.at(-1)).toEqual({ date: "2026-09-28", value: null });
      expect(drawn.points.find((p) => p.date === "2025-11-10").value).toBe(1.41);
    }
  });

  it("is drawn wherever it has a value when the server names no whole week", () => {
    const drawn = plotAt({ ...weekly, newest_whole_week: null }, { key: "2y", start: "2024-10-07" });
    expect(drawn.points.at(-1).value).toBe(1.52);
  });
});

describe("threshold steps", () => {
  const steps = [
    { date: "2026-01-05", value: 250, status: "authoritative" },
    { date: "2026-05-04", value: 262, status: "authoritative" },
    { date: "2026-08-03", value: 270, status: "provisional" },
  ];

  it("hold the step in effect at the range's start, from that day", () => {
    expect(stepsFrom(steps, "2026-06-01")).toEqual([
      { date: "2026-06-01", value: 262, status: "authoritative" }, steps[2],
    ]);
    expect(stepsFrom(steps, "2025-12-01")).toEqual(steps);
  });

  it("re-date the plot's start to a later range only", () => {
    const plot = { kind: "threshold_steps", sport: "bike", unit: "W", start: "2025-10-06", end: "2026-10-01", steps };
    expect(plotAt(plot, { key: "3m", start: "2026-07-01" }).start).toBe("2026-07-01");
    expect(plotAt(plot, { key: "1y", start: "2025-10-06" })).toBe(plot);
  });
});

describe("best efforts", () => {
  const plot = {
    kind: "best_curve", sport: "run", unit: "m/s",
    curves: [
      { period: "3m", label: "Last 12 weeks", points: [] },
      { period: "6m", label: "Last 6 months", points: [] },
      { period: "all", label: "All time", points: [] },
    ],
  };

  it("draw the chosen range's curve as the recent one, against all time", () => {
    const drawn = plotAt(plot, { key: "6m", start: "2026-04-06" });
    expect(drawn.curves.map((c) => [c.period, c.label])).toEqual([["recent", "Last 6 months"], ["all", "All time"]]);
  });

  it("draw the first range's curve with no range chosen", () => {
    expect(plotAt(plot, null).curves.map((c) => c.label)).toEqual(["Last 12 weeks", "All time"]);
  });
});

describe("a plot of another kind", () => {
  it("is drawn as it comes", () => {
    const plot = { kind: "year_bars", unit: "h", today: "2026-09-29", years: [] };
    expect(plotAt(plot, { key: "1y", start: "2025-10-01" })).toBe(plot);
  });
});

// A recorded illness on a body chart (D219): a span of days, so it holds at a range of weekly means.
describe("a trend's illness bands", () => {
  const plot = {
    kind: "trend", unit: "ms", start: "2026-09-26", end: "2026-09-29", step: "day", sparse: false,
    values: [60, null, 64, 66], averages: null, baselines: null, days: null,
    weeks: { start: "2025-09-29", values: [55, null, 58, ...Array(49).fill(60), 62] },
    illnesses: [{ first: "2025-10-08", last: "2025-10-10" }, { first: "2026-09-25", last: "2026-09-27" }],
  };

  it("keeps the bands that reach into the range, each cut to it and keeping its own days", () => {
    expect(bandsIn(plot.illnesses, "2026-09-26", "2026-09-29")).toEqual([
      { first: "2026-09-25", last: "2026-09-27", from: "2026-09-26", to: "2026-09-27" },
    ]);
    expect(bandsIn(null, "2026-09-26", "2026-09-29")).toEqual([]);
  });

  it("carries them at the nightly range and at a range of weekly means", () => {
    expect(plotAt(plot, null).illnesses.map((b) => b.first)).toEqual(["2026-09-25"]);
    const weekly = plotAt(plot, { key: "1y", start: "2025-10-08" });
    expect(weekly.weekly).toBe(true);
    expect(weekly.illnesses.map((b) => [b.first, b.from])).toEqual([["2025-10-08", "2025-10-08"], ["2026-09-25", "2026-09-25"]]);
  });
});

describe("the Illness card", () => {
  const plot = {
    kind: "illnesses",
    years: [{ year: 2026, illnesses: 1, days: 7 }, { year: 2025, illnesses: 1, days: 2 }],
    rows: [
      { id: "i_a", first_day: "2026-09-27", last_day: null, ongoing: true, days: 3, site: "chest" },
      { id: "i_b", first_day: "2025-12-30", last_day: "2026-01-03", ongoing: false, days: 5, site: "nose" },
      { id: "i_c", first_day: null, last_day: null, ongoing: false, days: null, site: "flu" },
    ],
  };

  it("groups the rows under their first day's year, the undated last, each opening its first day's week", () => {
    const groups = illnessGroupsOf(plot);
    expect(groups.map((g) => [g.year, g.rows.map((r) => r.id)])).toEqual([[2026, ["i_a"]], [2025, ["i_b"]], [null, ["i_c"]]]);
    expect(groups[0].rows[0].href).toBe("#/calendar/2026-09-21");
    expect(groups[1].rows[0].href).toBe("#/calendar/2025-12-29");
    expect(groups[2].rows[0].href).toBeNull();
    expect(plotAt(plot, null).groups).toEqual(groups);
  });

  it("keeps a year that only an earlier illness reached, with no rows", () => {
    const groups = illnessGroupsOf({ ...plot, years: [{ year: 2026, illnesses: 0, days: 3 }, ...plot.years.slice(1)],
                                      rows: plot.rows.slice(1, 2) });
    expect(groups.map((g) => [g.year, g.rows.length])).toEqual([[2026, 0], [2025, 1]]);
  });
});
