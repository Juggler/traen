import { describe, expect, it } from "vitest";
import {
  STATS_PREFS_KEY,
  STATS_SIZES,
  loadStatsPreferences,
  moveStatBy,
  normalizeStatsPreferences,
  reorderStat,
  saveStatsPreferences,
  setStatVisible,
} from "./statsPrefs.js";
import { memoryStorage } from "./testing.js";

const built = new Set(["well.hrv", "vol.longest", "load.weekly"]);

describe("stats preferences", () => {
  it("uses the chapter order until the athlete customizes it", () => {
    const prefs = normalizeStatsPreferences(null, built);
    expect(prefs.customized).toBe(false);
    expect(prefs.order).toEqual(["load.weekly", "vol.longest", "well.hrv"]);
  });

  it("keeps a saved order, drops an id that no longer exists, and appends newly built stats", () => {
    const prefs = normalizeStatsPreferences({
      version: 1,
      order: ["vol.longest", "season.map", "load.weekly", "vol.longest"],
      hidden: ["load.weekly", "season.map"],
    }, built);
    expect(prefs.order).toEqual(["vol.longest", "load.weekly", "well.hrv"]);
    expect(prefs.hidden).toEqual(["load.weekly"]);
  });

  it("keeps an order saved against the 17 cards: Weekly hours drops out, the Years cards join at its end (WP24)", () => {
    const years = new Set(["well.hrv", "load.weekly", "vol.year_over_year", "vol.year_by_year", "vol.months_by_year"]);
    const prefs = normalizeStatsPreferences({
      version: 1, order: ["vol.year_over_year", "well.hrv", "vol.weekly", "load.weekly"], hidden: ["vol.weekly"],
    }, years);
    expect(prefs.order).toEqual(["vol.year_over_year", "well.hrv", "load.weekly", "vol.year_by_year", "vol.months_by_year"]);
    expect(prefs.hidden).toEqual([]);
    expect(prefs.customized).toBe(true);
  });

  it("supports drag targets, keyboard moves, and never hides the final stat", () => {
    expect(reorderStat(["a", "b", "c"], "a", "b")).toEqual(["b", "a", "c"]);
    expect(moveStatBy(["a", "b", "c"], "c", -1)).toEqual(["a", "c", "b"]);
    let prefs = { version: 1, customized: true, order: ["a", "b"], hidden: [] };
    prefs = setStatVisible(prefs, "a", false);
    expect(prefs.hidden).toEqual(["a"]);
    expect(setStatVisible(prefs, "b", false)).toBe(prefs);
  });

  it("round-trips the local preference, and the standard order again is not a custom one", () => {
    const storage = memoryStorage();
    const prefs = {
      version: 1, customized: true, order: ["vol.longest", "load.weekly", "well.hrv"], hidden: ["well.hrv"], size: "small",
    };
    saveStatsPreferences(prefs, storage);
    expect(JSON.parse(storage.getItem(STATS_PREFS_KEY)).hidden).toEqual(["well.hrv"]);
    expect(loadStatsPreferences(built, storage)).toEqual(prefs);
    saveStatsPreferences(normalizeStatsPreferences(null, built), storage);
    expect(loadStatsPreferences(built, storage).customized).toBe(false);
  });

  it("starts fresh from an order chosen against the old reel", () => {
    // The rework replaced 40 cards with 17, so an order or a hidden list chosen before it says
    // nothing about them. The key moved.
    const storage = memoryStorage();
    storage.setItem("traen.stats.preferences.v2", JSON.stringify({
      version: 1, order: ["season.map", "well.hrv", "comp.adherence"], hidden: ["vol.weekly"],
    }));
    expect(STATS_PREFS_KEY).not.toBe("traen.stats.preferences.v2");
    const prefs = loadStatsPreferences(built, storage);
    expect(prefs).toEqual({
      version: 1, customized: false, order: ["load.weekly", "vol.longest", "well.hrv"], hidden: [], size: "small",
    });
  });

  it("recovers from a saved value that is not a preference at all", () => {
    const storage = memoryStorage();
    storage.setItem(STATS_PREFS_KEY, "{not json");
    expect(loadStatsPreferences(built, storage)).toMatchObject({ customized: false, size: "small" });
    storage.setItem(STATS_PREFS_KEY, JSON.stringify({ version: 1, order: "load.weekly" }));
    expect(loadStatsPreferences(built, storage).customized).toBe(false);
    storage.setItem(STATS_PREFS_KEY, "42");
    expect(loadStatsPreferences(built, storage)).toMatchObject({ customized: false, size: "small" });
  });

  it("reads as unkept, never throws, where the browser keeps nothing", () => {
    const refusing = {
      getItem: () => { throw new Error("SecurityError"); },
      setItem: () => { throw new Error("QuotaExceededError"); },
    };
    expect(loadStatsPreferences(built, refusing)).toMatchObject({ customized: false, size: "small" });
    expect(() => saveStatsPreferences({ ...normalizeStatsPreferences(null, built), size: "large" }, refusing))
      .not.toThrow();
  });
});

describe("the wide grid's size (WP24)", () => {
  it("is Small, Medium or Large, smallest first", () => {
    expect(STATS_SIZES.map((s) => [s.id, s.label])).toEqual([["small", "Small"], ["medium", "Medium"], ["large", "Large"]]);
  });

  it("is Small until one is chosen, and an unknown one reads as Small", () => {
    expect(normalizeStatsPreferences(null, built).size).toBe("small");
    expect(normalizeStatsPreferences({ version: 1, order: [], size: "huge" }, built).size).toBe("small");
    expect(normalizeStatsPreferences({ size: 3 }, built).size).toBe("small");
  });

  it("is kept on its own: a size on the standard order leaves the order standard", () => {
    const storage = memoryStorage();
    saveStatsPreferences({ ...normalizeStatsPreferences(null, built), size: "large" }, storage);
    const prefs = loadStatsPreferences(built, storage);
    expect(prefs).toEqual({
      version: 1, customized: false, order: ["load.weekly", "vol.longest", "well.hrv"], hidden: [], size: "large",
    });
  });

  it("is kept beside a custom order, and through a change of it", () => {
    const storage = memoryStorage();
    let prefs = { ...normalizeStatsPreferences(null, built), size: "medium" };
    prefs = setStatVisible(prefs, "well.hrv", false);
    prefs = { ...prefs, order: moveStatBy(prefs.order, "well.hrv", -2) };
    saveStatsPreferences(prefs, storage);
    expect(loadStatsPreferences(built, storage)).toEqual({
      version: 1, customized: true, order: ["well.hrv", "load.weekly", "vol.longest"], hidden: ["well.hrv"], size: "medium",
    });
  });

  it("outlives the standard order chosen again", () => {
    const storage = memoryStorage();
    saveStatsPreferences({ version: 1, customized: true, order: ["well.hrv"], hidden: [], size: "medium" }, storage);
    const kept = loadStatsPreferences(built, storage);
    saveStatsPreferences({ ...normalizeStatsPreferences(null, built), size: kept.size }, storage);
    expect(loadStatsPreferences(built, storage)).toMatchObject({ customized: false, size: "medium" });
  });

  it("is read from an order saved before there were sizes as Small, the order kept", () => {
    const storage = memoryStorage();
    storage.setItem(STATS_PREFS_KEY, JSON.stringify({ version: 1, order: ["well.hrv", "load.weekly"], hidden: [] }));
    expect(loadStatsPreferences(built, storage)).toEqual({
      version: 1, customized: true, order: ["well.hrv", "load.weekly", "vol.longest"], hidden: [], size: "small",
    });
  });
});
