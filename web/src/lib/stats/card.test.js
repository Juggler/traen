// What a Stats card takes from its payload: the card shape, the option its chips choose, which chips
// can choose from there, the range it shows and what the option says at that range. No card has a
// photo (WP24); the browser suite holds that on the screen (test_screen_floor.py).
import { describe, expect, it } from "vitest";
import {
  cardViews, chipLines, chipRows, chosenOption, chosenRange, drawable, isCard, optionText, rememberChoice,
  rememberedChoice,
} from "./card.js";

const OPTIONS = [
  { key: "bike", chips: {}, value: "1.36", unit: "W per bpm", caption: "Week of 9 Mar", takeaway: "One.", plot: { kind: "trend" } },
  { key: "run", chips: {}, value: "1.17", unit: "m per beat", caption: "Week of 9 Mar", takeaway: "Two.", plot: { kind: "trend" } },
];

// Weekly volume's shape: a sport row and a measure row, Km only for a sport that records a distance.
const SPORTS = [["all", "All"], ["run", "Run"], ["bike", "Bike"], ["swim", "Swim"], ["strength", "Strength"]];
const MEASURES = [["tss", "TSS"], ["hours", "Hours"], ["km", "Km"]];
const VOLUME = {
  rows: [
    { key: "sport", label: "Sport", chips: SPORTS.map(([key, label]) => ({ key, label })) },
    { key: "measure", label: "Measure", chips: MEASURES.map(([key, label]) => ({ key, label })) },
  ],
  ranges: [{ key: "3m", start: "2026-07-06" }, { key: "6m", start: "2026-04-06" }, { key: "1y", start: "2025-10-06" }],
  default_range: "6m",
  options: MEASURES.flatMap(([measure]) => SPORTS
    .filter(([sport]) => measure !== "km" || ["run", "bike", "swim"].includes(sport))
    .map(([sport]) => ({
      key: `${measure}.${sport}`, chips: { sport, measure }, value: "1", unit: "u", caption: "c",
      takeaway: `${measure} ${sport} at 6m.`, plot: { kind: "week_bars" },
      by_range: { "3m": { value: "1", unit: "u", caption: "c", takeaway: `${measure} ${sport} at 3m.` } },
    }))),
};

const disabled = (rows, row) => rows.find((r) => r.key === row).chips.filter((c) => c.disabled).map((c) => c.id);

describe("the card shape", () => {
  it("is a list of at least one option", () => {
    expect(isCard({ options: OPTIONS })).toBe(true);
    expect(isCard({ options: [] })).toBe(false);
    expect(isCard({ takeaway: "An old view.", data: { kind: "line" } })).toBe(false);
    expect(isCard(null)).toBe(false);
  });

  it("names a snapshot's cards, and none of a snapshot of the old shape", () => {
    expect([...cardViews({ views: { "perf.efficiency": { options: OPTIONS }, "well.hrv": { data: {} } } })])
      .toEqual(["perf.efficiency"]);
    expect(cardViews({ views: { "season.map": { takeaway: "Old.", coverage: "", data: { kind: "season_map" } } } }).size).toBe(0);
    expect(cardViews(null).size).toBe(0);
    expect(cardViews({}).size).toBe(0);
  });

  it("draws a snapshot of cards, and treats one of the old shape as not loaded", () => {
    expect(drawable({ views: { "perf.efficiency": { options: OPTIONS } } })).toBe(true);
    expect(drawable({ views: {} })).toBe(true);
    expect(drawable({ views: { "load.weekly": { takeaway: "Old.", coverage: "", data: { kind: "weekly_load" } } } })).toBe(false);
    expect(drawable(null)).toBe(false);
  });
});

describe("the chosen option", () => {
  it("is the first, the one the card opens on, until a chip chooses another", () => {
    expect(chosenOption(VOLUME, {}).key).toBe("tss.all");
    expect(chosenOption(VOLUME, null).key).toBe("tss.all");
    expect(chosenOption(VOLUME, { sport: "swim", measure: "km" }).key).toBe("km.swim");
    expect(chosenOption({ options: OPTIONS }, {}).key).toBe("bike");
  });

  it("keeps the first rows of picks that name no option, then the first option", () => {
    // A refresh that took Km for Strength away (it never had one) keeps Strength.
    expect(chosenOption(VOLUME, { sport: "strength", measure: "km" }).key).toBe("tss.strength");
    // A sport the card no longer has: the card opens as it would.
    expect(chosenOption(VOLUME, { sport: "rowing", measure: "hours" }).key).toBe("tss.all");
  });
});

describe("the chip rows", () => {
  it("are the view's rows, each with the option's chip chosen", () => {
    const rows = chipRows(VOLUME, chosenOption(VOLUME, { sport: "run", measure: "hours" }));
    expect(rows.map((r) => [r.key, r.label, r.value])).toEqual([["sport", "Sport", "run"], ["measure", "Measure", "hours"]]);
    expect(rows[0].chips.map((c) => c.label)).toEqual(["All", "Run", "Bike", "Swim", "Strength"]);
  });

  it("disable All and Strength under Km, and Km under All and Strength, in place", () => {
    const km = chipRows(VOLUME, chosenOption(VOLUME, { sport: "bike", measure: "km" }));
    expect(disabled(km, "sport")).toEqual(["all", "strength"]);
    expect(disabled(km, "measure")).toEqual([]);
    expect(km[0].chips).toHaveLength(5);
    expect(km[0].chips.find((c) => c.id === "all").reason).toBe("Not with Km");
    const strength = chipRows(VOLUME, chosenOption(VOLUME, { sport: "strength", measure: "tss" }));
    expect(disabled(strength, "measure")).toEqual(["km"]);
    expect(strength[1].chips.find((c) => c.id === "km").reason).toBe("Not with Strength");
    const all = chipRows(VOLUME, chosenOption(VOLUME, {}));
    expect(disabled(all, "measure")).toEqual(["km"]);
    expect(disabled(all, "sport")).toEqual([]);
  });

  it("are none for a view with none", () => {
    expect(chipRows({ options: OPTIONS }, OPTIONS[0])).toEqual([]);
  });
});

describe("the chips beside the title", () => {
  const keys = (lines) => lines.map((line) => line.map((row) => row.key));
  it("put a first row of two on a line of its own, the second beside the ranges", () => {
    expect(keys(chipLines(VOLUME.rows, true))).toEqual([["sport"], ["measure"]]);
    expect(keys(chipLines(VOLUME.rows, false))).toEqual([["sport"], ["measure"]]);
  });

  it("keep one row on one line with the ranges, and give ranges alone a line", () => {
    expect(keys(chipLines(VOLUME.rows.slice(0, 1), true))).toEqual([["sport"]]);
    expect(keys(chipLines([], true))).toEqual([[]]);
  });

  it("are no line at all with neither chips nor ranges", () => {
    expect(chipLines([], false)).toEqual([]);
  });
});

describe("the range", () => {
  it("is the one chosen while the card offers it, else the one it opens on", () => {
    expect(chosenRange(VOLUME, null).key).toBe("6m");
    expect(chosenRange(VOLUME, "3m")).toEqual({ key: "3m", start: "2026-07-06" });
    // A range the data no longer reaches after a refresh.
    expect(chosenRange(VOLUME, "2y").key).toBe("6m");
  });

  it("is none on a card with no range row", () => {
    expect(chosenRange({ options: OPTIONS }, "3m")).toBeNull();
  });

  it("chooses what the option says, its own words at the range it opens on", () => {
    const option = chosenOption(VOLUME, { sport: "run", measure: "km" });
    expect(optionText(option, chosenRange(VOLUME, "3m")).takeaway).toBe("km run at 3m.");
    expect(optionText(option, chosenRange(VOLUME, "6m")).takeaway).toBe("km run at 6m.");
    expect(optionText(option, chosenRange(VOLUME, "1y")).takeaway).toBe("km run at 6m.");
    expect(optionText(OPTIONS[0], null)).toBe(OPTIONS[0]);
  });
});

describe("the remembered choice", () => {
  it("is empty until a card chooses, and each card keeps its own picks and range", () => {
    expect(rememberedChoice("test.one")).toEqual({ picks: {}, range: null });
    rememberChoice("test.one", { picks: { sport: "run", measure: "km" }, range: "3m" });
    rememberChoice("test.two", { picks: { sport: "bike" }, range: null });
    expect(rememberedChoice("test.one")).toEqual({ picks: { sport: "run", measure: "km" }, range: "3m" });
    expect(rememberedChoice("test.two")).toEqual({ picks: { sport: "bike" }, range: null });
  });

  it("is a copy: changing the choice after keeps what was remembered", () => {
    const choice = { picks: { sport: "swim" }, range: "1y" };
    rememberChoice("test.three", choice);
    choice.picks.sport = "run";
    expect(rememberedChoice("test.three").picks.sport).toBe("swim");
  });
});
