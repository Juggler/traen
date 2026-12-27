import { describe, it, expect } from "vitest";
import { buildRibbon, ribbonChapters, ribbonIndexOfView } from "./ribbon.js";
import { CATEGORIES, DEFAULT_VIEW, VIEWS } from "../views.js";

describe("buildRibbon", () => {
  it("orders the cards by chapter, with no chapter slots between them", () => {
    const ribbon = buildRibbon(new Set(["well.weight", "load.weekly", "tbl.bests"]));
    expect(ribbon.map((v) => [v.id, v.cat, v.title])).toEqual([
      ["load.weekly", "Training", "Weekly volume"],
      ["tbl.bests", "Progress", "Personal bests"],
      ["well.weight", "Body", "Weight"],
    ]);
  });

  it("skips a snapshot view the registry does not know", () => {
    expect(buildRibbon(new Set(["season.map", "load.weekly"])).map((v) => v.id)).toEqual(["load.weekly"]);
  });

  it("returns an empty ribbon when nothing is built", () => {
    expect(buildRibbon(new Set())).toEqual([]);
  });

  it("uses a flat visible sequence when a custom order is supplied", () => {
    const ribbon = buildRibbon(
      new Set(["tbl.bests", "load.weekly", "well.hrv"]),
      { order: ["well.hrv", "load.weekly", "season.map", "tbl.bests"], hidden: new Set(["load.weekly"]) },
    );
    expect(ribbon.map((v) => v.id)).toEqual(["well.hrv", "tbl.bests"]);
  });
});

describe("ribbonChapters", () => {
  const ribbon = buildRibbon(new Set(["well.hrv", "vol.year_by_year", "load.weekly", "vol.longest"]));

  it("groups the cards under the chapters that have one, in order", () => {
    expect(ribbonChapters(ribbon).map((c) => [c.cat, c.views.map((v) => v.id)])).toEqual([
      ["Training", ["load.weekly", "vol.longest"]],
      ["Body", ["well.hrv"]],
      ["Years", ["vol.year_by_year"]],
    ]);
  });

  it("is one section with no name for the athlete's own order", () => {
    const custom = buildRibbon(new Set(["well.hrv", "load.weekly"]), { order: ["well.hrv", "load.weekly"] });
    expect(ribbonChapters(custom, true)).toEqual([{ cat: null, views: custom }]);
    expect(ribbonChapters([], true)).toEqual([]);
  });
});

describe("the registry", () => {
  it("is the 24 approved cards, each in a known chapter, once (Illness joined Body, D221; Coach cost, D304; Strength, D317; the AI estimates, D318)", () => {
    const ids = VIEWS.map((v) => v.id);
    expect(ids).toEqual([
      "load.weekly", "load.trajectory", "plan.completion", "int.weekly", "vol.longest", "cons.heatmap",
      "perf.threshold_history", "perf.best_efforts", "perf.ai_curve", "perf.ai_zones",
      "perf.efficiency", "perf.aerobic", "tbl.bests", "tbl.strength",
      "well.hrv", "well.rhr", "well.sleep", "well.weight", "well.illness",
      "vol.year_over_year", "load.ctl_year_over_year", "vol.year_by_year", "vol.months_by_year",
      "coach.cost",
    ]);
    expect(new Set(ids).size).toBe(ids.length);
    expect(CATEGORIES).toEqual(["Training", "Progress", "Body", "Years", "Coach"]);
    expect(VIEWS.every((v) => CATEGORIES.includes(v.cat))).toBe(true);
  });

  it("holds the years in their own chapter (WP24), and the coach's cost alone after them, the last", () => {
    expect(VIEWS.at(-1)).toEqual({ id: "coach.cost", cat: "Coach", title: "Coach cost" });
    expect(VIEWS.filter((v) => v.cat === "Years").map((v) => v.title)).toEqual(["Year over year", "CTL year over year", "Year by year", "Months by year"]);
  });

  it("lands on the weekly volume, the id Weekly load had", () => {
    expect(DEFAULT_VIEW).toBe("load.weekly");
    expect(VIEWS.some((v) => v.id === DEFAULT_VIEW)).toBe(true);
  });
});

describe("ribbonIndexOfView", () => {
  it("finds a card's place, or -1", () => {
    const ribbon = buildRibbon(new Set(["tbl.bests", "load.weekly"]));
    expect(ribbonIndexOfView(ribbon, "tbl.bests")).toBe(1);
    expect(ribbonIndexOfView(ribbon, "nope")).toBe(-1);
  });
});
