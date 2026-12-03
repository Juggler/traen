import { describe, expect, test } from "vitest";
import { render } from "svelte/server";
import BoutTable from "./BoutTable.svelte";
import ActivityIntervals from "./ActivityIntervals.svelte";
import LapTable from "./LapTable.svelte";
import ActivityLaps from "./ActivityLaps.svelte";
import ActivityOverview from "./ActivityOverview.svelte";
import ActivityResult, { saysMore } from "./ActivityResult.svelte";
import ActivityRow from "./ActivityRow.svelte";
import ActivityIndex, { activityWeeks, OPEN_WEEKS } from "./ActivityIndex.svelte";
import { activityStore } from "../../activity.svelte.js";

// The activity screen's tables, server-rendered: the units and words each cell is written in.
// Synthetic bouts, laps and sets.
const text = (body) => body.replace(/<!--[\s\S]*?-->/g, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const bout = (over = {}) => ({ order: 1, planned_name: "Rep 1", planned_intensity: "4:40–4:50 /km",
                               planned_duration_s: 240, actual_duration_s: 238, outcome: "on_target",
                               actual_avg_speed_ms: 3.5, ...over });

describe("the per-bout table's output", () => {
  test("a run's speed is a pace, as its target is", () => {
    const body = text(render(BoutTable, { props: { bouts: [bout()], sport: "run" } }).body);
    expect(body).toContain("4:46 /km");
    expect(body).not.toContain("km/h");
  });

  test("a swim's speed is a pace per 100 m", () => {
    const body = text(render(BoutTable, { props: { bouts: [bout({ actual_avg_speed_ms: 1 })], sport: "swim" } }).body);
    expect(body).toContain("1:40 /100 m");
  });

  test("a ride's speed stays km/h, and power wins over speed", () => {
    expect(text(render(BoutTable, { props: { bouts: [bout()], sport: "bike" } }).body)).toContain("12.6 km/h");
    const powered = text(render(BoutTable, { props: { bouts: [bout({ actual_avg_power_w: 250 })], sport: "bike" } }).body);
    expect(powered).toContain("250 W");
  });

  test("the intervals tab hands the activity's sport to it", () => {
    const payload = { sport: "run", execution: { bouts: [bout()] }, intervals: null };
    expect(text(render(ActivityIntervals, { props: { payload } }).body)).toContain("4:46 /km");
  });
});

describe("the detected sets", () => {
  test("a heart rate that falls reads with a minus, one that rises with a plus", () => {
    const set = { set_order: 1, aggregates: {}, recoveries: [], bouts: [
      { order: 1, duration_sec: 60, delta_hr: -5 }, { order: 2, duration_sec: 60, delta_hr: 7 },
    ] };
    const body = text(render(ActivityIntervals, { props: { payload: { sport: "run", intervals: { detected: { sets: [set] } } } } }).body);
    expect(body).toContain("−5");
    expect(body).toContain("+7");
    expect(body).not.toContain("+-");
  });

  test("a ride's rep without power reads its speed in km/h, a run's rep its pace", () => {
    const set = { set_order: 1, aggregates: {}, recoveries: [], bouts: [{ order: 1, duration_sec: 60, avg_speed: 10 }] };
    const ride = text(render(ActivityIntervals, { props: { payload: { sport: "bike", intervals: { detected: { sets: [set] } } } } }).body);
    expect(ride).toContain("36 km/h");
    expect(ride).not.toContain("/km");
    const run = text(render(ActivityIntervals, { props: { payload: { sport: "run", intervals: { detected: { sets: [set] } } } } }).body);
    expect(run).toContain("1:40 /km");
  });
});

describe("the splits", () => {
  test("a swim's lengths are in metres", () => {
    const laps = [{ duration_s: 40, distance_m: 25 }, { duration_s: 80, distance_m: 50 }];
    const body = text(render(LapTable, { props: { laps, sport: "swim" } }).body);
    expect(body).toContain("25 m");
    expect(body).toContain("50 m");
    expect(body).not.toContain(" km");
  });

  test("a run's laps stay in km", () => {
    const body = text(render(LapTable, { props: { laps: [{ duration_s: 300, distance_m: 1000 }], sport: "run" } }).body);
    expect(body).toContain("1 km");
  });

  test("a ride's laps read their speed in km/h", () => {
    const body = text(render(LapTable, { props: { laps: [{ duration_s: 100, distance_m: 900 }], sport: "bike" } }).body);
    expect(body).toContain("32.4 km/h");
  });

  test("one lap is counted as one lap", () => {
    const body = text(render(ActivityLaps, { props: { payload: { sport: "run", laps: [{ duration_s: 300, distance_m: 1000 }] } } }).body);
    expect(body).toContain("1 lap");
    expect(body).not.toContain("1 laps");
  });
});

describe("the activity's result", () => {
  // The activity page's execution (traen/pages/dashboard/activity_detail.py): the session's status, its
  // score and parts, and its deltas. It reads as the Session screen's "How it went" (ExecutionSummary).
  const execution = { session_id: "s_1", status: "partial", score: 81.6, adherence_verdict: "not_quite_there",
    components: [{ name: "duration", value: 84, weight: 0.5 }, { name: "intensity", value: 79, weight: 0.5 }],
    deltas: [{ metric: "duration", label: "Duration", planned_label: "60", actual_label: "48", delta_label: "−12" }] };
  const drawn = () => render(ActivityResult, { props: { execution, sport: "run" } });

  test("reads as the Session screen's: its status in words, its score and each part by what it measures", () => {
    const body = text(drawn().body);
    expect(body).toContain("Cut short");
    expect(body).toContain("82 of 100 Execution score");
    expect(body).toContain("Duration on plan 84 of 100");
    expect(body).toContain("Intensity on plan 79 of 100");
    expect(body).not.toContain("duration 84");
    expect(body).not.toMatch(/not.quite.there/);
    expect(body).toContain("Duration 60 48 −12");
  });

  test("says how closely it followed the plan in the Week screen's words, never the raw verdict", () => {
    const followed = { ...execution, status: "completed", adherence_verdict: "mostly" };
    const body = text(render(ActivityResult, { props: { execution: followed, sport: "run" } }).body);
    expect(body).toContain("How it went Mostly as planned");
  });

  test("keeps the rows the plan set: a done figure with nothing planned is on the card already", () => {
    const more = { ...execution, deltas: [...execution.deltas,
      { metric: "distance", label: "Distance", planned_label: null, actual_label: "7.5" },
      { metric: "load", label: "Load", planned_label: null, actual_label: "42" }] };
    const body = text(render(ActivityResult, { props: { execution: more, sport: "run" } }).body);
    expect(body).toContain("Duration 60 48 −12");
    expect(body).not.toContain("Distance");
    expect(body).not.toContain("Load");
  });

  test("draws time in zone only with a planned and a done minute to compare, as the Session screen does", () => {
    const zone = (planned, actual) => ({ sport: "run", metric: "heart_rate", zone: "Z2", planned_min: planned, actual_min: actual });
    const drawn = (zones) => render(ActivityResult, { props: { execution: { ...execution, zones }, sport: "run" } }).body;
    expect(drawn([zone(32, null)])).not.toContain("Time in zone");
    expect(drawn([zone(null, 24)])).not.toContain("Time in zone");
    expect(drawn([zone(32, 30)])).toContain("Time in zone");
  });

  test("leaves out what the card states with its plan, and has nothing more to say when that was all", () => {
    const body = text(render(ActivityResult, { props: { execution, sport: "run", stated: ["duration"] } }).body);
    expect(body).not.toContain("Duration 60 48");
    expect(body).toContain("Cut short");
    const onPlan = { ...execution, status: "completed", adherence_verdict: null, components: [execution.components[0]] };
    expect(saysMore(onPlan, ["duration"])).toBe(false);
    expect(saysMore(onPlan, [])).toBe(true);
    expect(saysMore(execution, ["duration"])).toBe(true);
    expect(saysMore(null)).toBe(false);
  });

  test("a difference is a number in ink, never a status colour: a run 20 % short is not green", () => {
    const { body, head } = drawn();
    expect(body).toMatch(/class="delta[^"]*"[^>]*>−12</);
    expect(head).not.toMatch(/--done/);
  });
});

describe("the numbers, written the app's one way", () => {
  test("a list row's distance is to a tenth of a km, never the payload's float", () => {
    const activity = { key: "a1", sport: "run", title: "Easy run", date: "2026-11-20", duration_min: 52,
                       distance_km: 10.0349, load_score: 40, estimated_load: false };
    const body = text(render(ActivityRow, { props: { activity } }).body);
    expect(body).toContain("10.0 km");
    expect(body).not.toContain("10.0349");
  });

  test("the overview's speeds in km/h, and none of the card's figures said again", () => {
    const ride = text(render(ActivityOverview, { props: { payload: { sport: "bike",
      headline: { duration_s: 3600, distance_km: 32.4, max_speed_ms: 15, avg_hr: 140, max_hr: 171 } } } }).body);
    expect(ride).toContain("Speed Max speed 54 km/h");
    // The card leads with time, distance, the average pace or speed and the average heart rate
    // (ActivityDetail); the overview holds the rest (the design critic of 2026-12-02).
    for (const said of ["Time 1:00:00", "Distance", "Avg speed", "Avg HR"]) expect(ride).not.toContain(said);
    // A group is named for what it holds: no power meter, no "power" in its name.
    expect(ride).toContain("Heart Max HR 171 bpm");
    expect(ride).not.toContain("power");
    const run = text(render(ActivityOverview, { props: { payload: { sport: "run",
      headline: { duration_s: 3000, moving_duration_s: 2950, distance_km: 10, gap_speed_ms: 10 / 3 } } } }).body);
    expect(run).toContain("Time &amp; speed Moving 49:10 GAP grade-adjusted 5:00 /km");
  });

  test("the overview's decoupling is captioned with the basis served beside it", () => {
    const drawn = (sport, basis) => text(render(ActivityOverview, { props: { payload: { sport,
      headline: { hr_pace_decoupling: 5.2 }, session_intent: basis ? { decoupling_basis: basis } : null } } }).body);
    // A spec row: the label and its note, then the value (DESIGN.md, "Spec rows").
    expect(drawn("run", "speed_hr")).toContain("Decoupling speed per heartbeat 5.2 %");
    expect(drawn("bike", "power_hr")).toContain("Decoupling power per heartbeat 5.2 %");
    const older = drawn("bike", null);
    expect(older).toContain("Decoupling 5.2 %");
    expect(older).not.toMatch(/per heartbeat|raw pace/);
  });

  test("the overview's steps have the app's thousands separator", () => {
    const body = text(render(ActivityOverview, { props: { payload: { sport: "run", headline: { steps: 12345 } } } }).body);
    expect(body).toContain("12,345");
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
      const { body } = render(ActivityIndex);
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
