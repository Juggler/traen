import { describe, expect, it } from "vitest";
import { bandsOf, estimateBefore, runsOf } from "./estimates.js";
import { plotAt } from "./window.js";

// The two AI cards' plots as /api/stats serves them (traen/pages/dashboard/ai_estimates.py), invented numbers.
const curve = {
  kind: "ai_curve", sport: "bike", unit: "W", start: "2024-12-30", end: "2026-12-22",
  days: ["2026-06-01", "2026-06-08", "2026-12-14", "2026-12-21"], agents: [3, 1, 3, 3],
  lines: [{ anchor: "20min", shown: true, medians: [250, 252, 260, 262], lows: [245, 252, 255, 258], highs: [255, 252, 266, 268] }],
  efforts: [{ date: "2026-05-02", size: "20 min", value: 255, anchor: "20min" }, { date: "2026-12-16", size: "30 min", value: 250, anchor: null }],
};
const zones = {
  kind: "ai_zones", sport: "bike", unit: "W", start: "2024-12-30", end: "2026-12-27",
  weeks: ["2026-06-01", "2026-09-14", "2026-10-12", "2026-12-21"],
  limits: [[140, 141, 142, 143], [190, 191, 192, 193], [225, 226, 227, 228], [262, 263, 264, 265]],
  tested: [{ date: "2024-12-30", value: 240, status: "authoritative" }, { date: "2026-08-03", value: 250, status: "authoritative" }],
};

describe("the AI curve", () => {
  it("keeps the estimates and the all-out efforts of the range", () => {
    const drawn = plotAt(curve, { key: "3m", start: "2026-09-28" });
    expect(drawn.start).toBe("2026-09-28");
    expect(drawn.lines[0].points).toEqual([
      { date: "2026-12-14", value: 260, low: 255, high: 266, agents: 3 }, { date: "2026-12-21", value: 262, low: 258, high: 268, agents: 3 },
    ]);
    expect(drawn.efforts.map((e) => [e.date, e.held])).toEqual([["2026-12-16", null]]);
    expect(plotAt(curve).lines[0].points).toHaveLength(4);
  });

  it("joins no estimates more than six weeks apart", () => {
    const { points } = plotAt(curve).lines[0];
    expect(runsOf(points).map((run) => run.map((p) => p.date))).toEqual([["2026-06-01", "2026-06-08"], ["2026-12-14", "2026-12-21"]]);
    expect(runsOf([{ date: "2026-06-01" }, { date: "2026-07-13" }])).toHaveLength(1); // six weeks to the day
    expect(runsOf([])).toEqual([]);
  });

  it("has no band at a week of one agent, nor on the way to it", () => {
    const week = (date, agents) => ({ date, agents });
    const points = [week("2026-06-01", 3), week("2026-06-08", 1), week("2026-06-15", 3), week("2026-06-22", 2), week("2026-12-14", 3)];
    expect(bandsOf(points).map((band) => band.map((p) => p.date))).toEqual([["2026-06-01"], ["2026-06-15", "2026-06-22"], ["2026-12-14"]]);
    expect(bandsOf([week("2026-06-08", 1)])).toEqual([]);
  });

  it("holds an effort against the estimate before it, one from before the range too", () => {
    const efforts = [{ date: "2026-12-16", size: "20 min", value: 262, anchor: "20min" }];
    expect(plotAt({ ...curve, efforts }, { key: "3m", start: "2026-12-15" }).efforts[0].held.date).toBe("2026-12-14");
  });

  it("compares an effort with the estimate from before it, never one that had seen it", () => {
    const { points } = plotAt(curve).lines[0];
    expect(estimateBefore(points, "2026-12-21").date).toBe("2026-12-14");
    expect(estimateBefore(points, "2026-12-14")).toBeNull(); // the newest before it had gone stale
    expect(estimateBefore(points, "2026-05-02")).toBeNull();
  });
});

describe("the AI zones", () => {
  const spans = (plot) => plot.columns.map((c) => [c.week, c.from, c.to]);

  it("hold a week's estimate to the next, and to its own week where none follows in six", () => {
    expect(spans(plotAt(zones))).toEqual([
      ["2026-06-01", "2026-06-01", "2026-06-08"], ["2026-09-14", "2026-09-14", "2026-10-12"],
      ["2026-10-12", "2026-10-12", "2026-10-19"], ["2026-12-21", "2026-12-21", "2026-12-28"],
    ]);
    expect(plotAt(zones).columns[3].limits).toEqual([143, 193, 228, 265]);
  });

  it("start at the range's own start, with the threshold in use then", () => {
    const drawn = plotAt(zones, { key: "3m", start: "2026-09-28" });
    expect(spans(drawn)[0]).toEqual(["2026-09-14", "2026-09-28", "2026-10-12"]);
    expect(drawn.tested).toEqual([{ date: "2026-09-28", value: 250, status: "authoritative" }]);
  });
});
