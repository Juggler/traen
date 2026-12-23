import { describe, expect, test } from "vitest";
import { markup } from "../../testing.js";
import EffortTable from "./EffortTable.svelte";
import LapTable from "./LapTable.svelte";
import StatGrid from "./StatGrid.svelte";
import ActivityRow from "./ActivityRow.svelte";
import ActivityIndex, { activityWeeks, OPEN_WEEKS } from "./ActivityIndex.svelte";
import { activityStore } from "../../activity.svelte.js";

// The tables of a recording and of the activities list, drawn: the units and words each cell is written in.
// Synthetic efforts and laps.
const text = (body) => body.replace(/<!--[\s\S]*?-->/g, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("the efforts", () => {
  const row = (label, over = {}) => ({ id: label, label, quiet: false, done: true, time: "4:00", distance: "1 km", output: "4:00",
                                       hr: 165, outcome: "on_target", word: null, ...over });
  const table = (rows, output = "/km") => ({ output, labels: {}, sets: [{ key: "a", head: "3 × 1 km at 4:10 /km", rows }] });

  test("says what was asked once, over the set, and how each landed in a mark or a word, never colour alone", () => {
    const body = markup(EffortTable, { table: table([row("1"), row("2", { outcome: "under", word: "Under" }),
      row("3", { done: false, time: null, outcome: "missed", word: "Not done" })]), label: "Efforts" });
    expect(text(body)).toContain("Time Distance /km bpm");
    expect(text(body)).toContain("3 × 1 km at 4:10 /km");
    expect(body).toMatch(/aria-label="On target"/);
    expect(text(body)).toContain("Under");
    expect(text(body)).toMatch(/3 +Not done/);
  });

  test("a column nothing was recorded for goes", () => {
    const bare = (over) => row("1", { distance: null, output: null, hr: null, outcome: null, ...over });
    expect(text(markup(EffortTable, { table: table([bare()], "/100 m"), label: "Laps" }))).toContain("Part Time 3 ×");
    expect(text(markup(EffortTable, { table: table([bare({ distance: "20 km" })], "W"), label: "Laps", distance: false }))).not.toContain("20 km");
  });
});

describe("the splits", () => {
  test("a swim's lengths are in metres", () => {
    const laps = [{ duration_s: 40, distance_m: 25 }, { duration_s: 80, distance_m: 50 }];
    const body = text(markup(LapTable, { laps, sport: "swim" }));
    expect(body).toContain("25 m");
    expect(body).toContain("50 m");
    expect(body).not.toContain(" km");
  });

  test("a run's laps stay in km", () => {
    const body = text(markup(LapTable, { laps: [{ duration_s: 300, distance_m: 1000 }], sport: "run" }));
    expect(body).toContain("1 km");
  });

  test("a ride's laps read their speed in km/h", () => {
    const body = text(markup(LapTable, { laps: [{ duration_s: 100, distance_m: 900 }], sport: "bike" }));
    expect(body).toContain("32.4 km/h");
  });
});

describe("the numbers, written the app's one way", () => {
  test("a list row's distance is to a tenth of a km, never the payload's float", () => {
    const activity = { key: "a1", sport: "run", title: "Easy run", date: "2026-11-20", duration_min: 52,
                       distance_km: 10.0349, load_score: 40, estimated_load: false };
    const body = text(markup(ActivityRow, { activity }));
    expect(body).toContain("10.0 km");
    expect(body).not.toContain("10.0349");
  });

  test("a figure's name is read before its value, and one with no value is not drawn", () => {
    const body = markup(StatGrid, { title: "Garmin's estimates", stats: [{ label: "Calories", value: 510, unit: " kcal" }, { label: "Sweat", value: null }] });
    expect(text(body)).toContain("Garmin's estimates Calories 510 kcal");
    expect(text(body)).not.toContain("Sweat");
  });
});

describe("the activities list, by training week", () => {
  const row = (key, date, over = {}) => ({ key, sport: "run", title: "Run", date, duration_min: 45,
                                          distance_km: 8, load_score: 40, estimated_load: false, ...over });
  // Wednesday 2 Dec 2026: its week runs Monday 30 Nov to Sunday 6 Dec.
  const today = "2026-12-02";

  test("groups the rows Monday to Sunday, latest first, and names each week", () => {
    const weeks = activityWeeks([row("a", "2026-12-01"), row("b", "2026-11-30"), row("c", "2026-11-29"),
                                 row("d", "2026-11-17"), row("e", "2026-01-02"), row("f", "2025-12-23")], today);
    // A week that ended in a past year carries that year; one that runs into this year needs none.
    expect(weeks.map((w) => w.name)).toEqual(["This week", "Last week", "16–22 Nov", "29 Dec – 4 Jan", "22–28 Dec 2025"]);
    expect(weeks[0].rows.map((a) => a.key)).toEqual(["a", "b"]);
    // A Sunday is the end of its week, not the start of the next.
    expect(weeks[1].rows.map((a) => a.key)).toEqual(["c"]);
  });

  test("totals a week's time and load, and its distance only with one sport shown", () => {
    const held = [row("a", "2026-12-01", { duration_min: 50, distance_km: 2.1, load_score: 35.4, sport: "swim" }),
                  row("b", "2026-11-30", { duration_min: 70, distance_km: 30, load_score: 60, sport: "bike" })];
    expect(activityWeeks(held, today)[0].totals).toBe("2:00 h · 95 load");
    // A week with an estimated load in it totals an estimate, marked as its row is.
    const rough = [held[0], { ...held[1], estimated_load: true }];
    expect(activityWeeks(rough, today)[0].totals).toBe("2:00 h · ≈ 95 load");
    expect(activityWeeks(held.slice(0, 1), today, { sport: "swim" })[0].totals).toBe("50 min · 2.1 km · 35 load");
    // A strength week has no distance or load to total: its time alone.
    const lift = row("c", "2026-12-01", { sport: "strength", distance_km: null, load_score: null, duration_min: 28 });
    expect(activityWeeks([lift], today, { sport: "strength" })[0].totals).toBe("28 min");
  });

  test("shows the latest weeks open and folds the earlier ones under one control", () => {
    const mondays = ["2025-03-31", "2025-03-24", "2025-03-17", "2025-03-10", "2025-03-03", "2025-02-24"];
    activityStore.index = mondays.map((d, i) => row(`k${i}`, d));
    try {
      const body = markup(ActivityIndex);
      const shown = body.split(/class="earlier/)[0];
      expect(shown.match(/<section class="week/g)).toHaveLength(OPEN_WEEKS);
      expect(text(body)).toContain("Show 2 earlier weeks");
      expect(body).toMatch(/aria-expanded="false"/);
      expect(body).toMatch(/<div class="earlier[^"]*" id="[^"]*-earlier" hidden/);
      expect(text(shown)).toContain("31 Mar – 6 Apr 2025 45 min · 40 load");
    } finally {
      activityStore.index = [];
    }
  });
});
