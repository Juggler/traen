import { describe, expect, test } from "vitest";
import { render } from "svelte/server";
import BoutTable from "./BoutTable.svelte";
import ActivityIntervals from "./ActivityIntervals.svelte";
import LapTable from "./LapTable.svelte";
import ActivityLaps from "./ActivityLaps.svelte";
import ActivityOverview from "./ActivityOverview.svelte";
import ActivityResult from "./ActivityResult.svelte";
import ActivityRow from "./ActivityRow.svelte";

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
