import { describe, expect, it } from "vitest";
import { doneFigures, doneWhen, doneWhere, doneZones, effortTable, lapTable, plannedLine, resultParts, showsRecording, targetText } from "./recordingView.js";
import { figureGroups } from "./recordingFigures.js";

// A recording's words and rows, from invented payloads (traen/schemas/activity_detail.py).
const figures = (rec) => doneFigures(rec).map((f) => [f.caption, `${f.value}${f.unit ? ` ${f.unit}` : ""}`]);
const effort = (id, over = {}) => ({ id, kind: "effort", start_s: 600, end_s: 840, duration_s: 240, distance_m: 1000,
  avg_power: null, avg_hr: 165, avg_speed_ms: 1000 / 240, rest_s: null, outcome: "on_target",
  target: { set_id: "set:1", duration_s: null, distance_m: 1000, channel: "speed", value: 4.0, low: null, high: null }, ...over });
const around = (kind) => ({ id: kind, kind, start_s: 0, end_s: 600, duration_s: 600, distance_m: 1500, avg_power: null, avg_hr: 130,
  avg_speed_ms: 2.5, rest_s: null, outcome: null, target: null });

describe("the card's figures", () => {
  it("a ride leads with its power, a run with its pace, and an estimated load says so", () => {
    expect(figures({ sport: "bike", duration_min: 90, headline: { duration_s: 5400, distance_km: 45, avg_power: 180, avg_hr: 135, load_score: 80, elevation_gain_m: 420 } }))
      .toEqual([["Duration", "1:30 h"], ["Distance", "45 km"], ["Avg power", "180 W"], ["Avg HR", "135 bpm"], ["Load", "80"], ["Climbing", "420 m"]]);
    expect(figures({ sport: "run", duration_min: 40, estimated_load: true, headline: { duration_s: 2400, distance_km: 8, load_score: 45, elevation_gain_m: 4 } }))
      .toEqual([["Duration", "40 min"], ["Distance", "8 km"], ["Avg pace", "5:00 /km"], ["Load, estimated", "45"]]);
    expect(figures({ sport: "bike", duration_min: 60, headline: { duration_s: 3600, distance_km: 27 } }))
      .toContainEqual(["Avg speed", "27 km/h"]);
  });

  // A swim's pace is the stored one alone (traen/analytics/swim_pace.py): 2 000 m over 40 logged minutes is
  // 2:00/100 m with the wall rest in, a pace the query leaves blank.
  it("shows a swim's stored pace or none", () => {
    const swim = (over) => figures({ sport: "swim", duration_min: 40, headline: { duration_s: 2400, distance_km: 2, ...over } });
    expect(swim({})).toEqual([["Duration", "40 min"], ["Distance", "2,000 m"]]);
    expect(swim({ avg_pace: "1:40" })).toContainEqual(["Avg pace", "1:40 /100 m"]);
  });

  it("says where and in what weather, and the plan in one line", () => {
    expect(doneWhere({ headline: { location_name: "Lakeside" }, weather: { temp_c: 12, description: "Light rain" } }))
      .toEqual(["Lakeside", "12 °C, light rain"]);
    expect(doneWhere({ headline: {}, weather: null })).toEqual([]);
    expect(plannedLine({ duration_min: 45, execution: { deltas: [
      { metric: "duration", planned: 45, planned_label: "45 min" }, { metric: "distance", planned: 8, planned_label: "8 km" },
      { metric: "load", planned: null, planned_label: null }] } })).toBe("Planned 45 min, 8 km");
  });

  // The strap measured part of the run and the rest was discarded: the average is of its own minutes and says so.
  it("says how much of a run its strap measured, and never shows part of it as the run's", () => {
    const run = (strap_hr, over = {}) => ({ sport: "run", duration_min: 61, headline: { duration_s: 3660, strap_hr, ...over } });
    const part = run({ measured_s: 1680, timer_s: 3660, avg: 141, max: 152 });
    expect(figures(part)).toContainEqual(["Avg HR, 28 min", "141 bpm"]);
    expect(doneWhere(part)).toEqual(["Heart rate from 28 of 61 min"]);
    const most = run({ measured_s: 2940, timer_s: 3660, avg: 141, max: 152 }, { avg_hr: 141, max_hr: 152 });
    expect(figures(most)).toContainEqual(["Avg HR", "141 bpm"]);
    expect(doneWhere(most)).toEqual(["Heart rate from 49 of 61 min"]);
    expect(doneWhere({ ...most, weather: { temp_c: 4 } })[1]).toBe("heart rate from 49 of 61 min");
    expect(doneWhere(run({ measured_s: 3650, timer_s: 3660, avg: 141, max: 152 }, { avg_hr: 141 }))).toEqual([]);
    expect(doneWhere(run({ measured_s: 0, timer_s: 3660, avg: null, max: null }))).toEqual(["No heart rate the strap measured well"]);
    const seconds = run({ measured_s: 12, timer_s: 3660, avg: 141, max: 152 });
    expect(doneWhere(seconds)).toEqual(["No heart rate the strap measured well"]);
    expect(figures(seconds).flat().join()).not.toMatch(/HR/);
    const max = (rec) => figureGroups(rec).flatMap((g) => g.stats).find((i) => i.label === "Max HR");
    expect(max(part)).toMatchObject({ value: 152, sub: "strap, over 28 min" });
    expect(max(most)).toMatchObject({ value: 152, sub: "strap" });
  });

  // The card joined the plan's day to the recording's clock: a session done a day late read as done on
  // its planned day, at a time nothing was recorded.
  it("dates a session by its recording, and names the planned day where that was another", () => {
    const recording = { date: "2026-10-04", start: "07:05" };
    expect(doneWhen(recording)).toBe("Sun 4 Oct, 07:05");
    expect(doneWhen({ date: "2026-10-04", start: null })).toBe("Sun 4 Oct");
    expect(plannedLine({ date: "2026-10-03", duration_min: 45, recording })).toBe("Planned Sat 3 Oct, 45 min");
    expect(plannedLine({ date: "2026-10-04", duration_min: 45, recording })).toBe("Planned 45 min");
  });
});

describe("the efforts", () => {
  it("says what the plan asked once, over the set, and numbers its efforts for the chart", () => {
    const table = effortTable([around("before"), effort("a"), effort("b", { outcome: "under", avg_speed_ms: 3.6 }), around("after")], "run");
    expect(table.sets.map((s) => [s.head, s.rows.map((r) => r.label)]))
      .toEqual([[null, ["Before"]], ["2 × 1 km at 4:10 /km", ["1", "2"]], [null, ["After"]]]);
    expect(table.output).toBe("/km");
    expect(table.sets[1].rows.map((r) => [r.time, r.output, r.word])).toEqual([["4:00", "4:00", null], ["4:00", "4:38", "Under"]]);
    expect(table.labels).toEqual({ a: "1", b: "2" });
  });

  it("a rep not done keeps its place, one too many stays in its set, and what comes undone has no figures", () => {
    const missed = effort("missing:1", { start_s: null, end_s: null, duration_s: null, distance_m: null, avg_hr: null, avg_speed_ms: null, outcome: "missed" });
    const extra = effort("x", { outcome: "extra", target: null });
    const [set] = effortTable([effort("a"), missed, extra], "run").sets;
    expect(set.head).toBe("2 × 1 km at 4:10 /km");
    expect(set.rows.map((r) => [r.word, r.done])).toEqual([[null, true], ["Not done", false], ["Extra", true]]);
    expect(set.rows.some((r) => r.asked)).toBe(false);
  });

  // The set's targets were dropped with its heading, so a ladder never said what it had asked.
  it("a set whose efforts were asked different things says each one's on its row", () => {
    const asked = (id, over) => effort(id, { target: { ...effort(id).target, ...over } });
    const rows = (...efforts) => effortTable(efforts, "run").sets.map((s) => [s.head, s.rows.map((r) => r.asked)]);
    expect(rows(effort("a"), asked("b", { distance_m: 2000, value: 3.8 }), effort("x", { outcome: "extra", target: null })))
      .toEqual([[null, ["1 km at 4:10 /km", "2 km at 4:23 /km", null]]]);
    // A step the plan gave no length to says its target, one held by feel its length.
    expect(rows(asked("a", { distance_m: null }), asked("b", { channel: null, value: null }))).toEqual([[null, ["4:10 /km", "1 km"]]]);
  });

  it("two sets of the plan are two sets here", () => {
    const second = { target: { ...effort("c").target, set_id: "set:2", distance_m: 400, value: 5 } };
    expect(effortTable([effort("a"), effort("b"), effort("c", second)], "run").sets.map((s) => s.head))
      .toEqual(["2 × 1 km at 4:10 /km", "400 m at 3:20 /km"]);
  });

  it("a ride's output is its power, its speed without a meter; a recording without efforts has no table", () => {
    const ride = (avg_power) => effortTable([effort("a", { avg_power, target: null, avg_speed_ms: 10 })], "bike");
    expect([ride(250).output, ride(250).sets[0].rows[0].output]).toEqual(["W", "250"]);
    expect([ride(null).output, ride(null).sets[0].rows[0].output]).toEqual(["km/h", "36"]);
    expect(effortTable([around("before")], "run")).toBe(null);
    expect(effortTable([], "run")).toBe(null);
  });

  it("laps list a swim's metres and a run's kilometres", () => {
    expect(lapTable([{ duration_s: 80, distance_m: 50 }], "swim").sets[0].rows[0].distance).toBe("50 m");
    expect(lapTable([{ duration_s: 300, distance_m: 1000 }], "run").sets[0].rows[0]).toMatchObject({ distance: "1 km", output: "5:00" });
    expect(lapTable([], "run")).toBe(null);
  });

  it("writes a target as the plan does: a pace band from its fast end, a floor of nothing as no floor", () => {
    expect(targetText({ channel: "speed", value: null, low: 1000 / 346, high: 1000 / 307 }, "run")).toBe("5:07–5:46 /km");
    expect(targetText({ channel: "power", value: null, low: 138, high: 188 }, "bike")).toBe("138–188 W");
    expect(targetText({ channel: "hr", value: null, low: 0, high: 143 }, "run")).toBe("under 143 bpm");
    expect(targetText(null, "run")).toBe(null);
  });
});

describe("the result", () => {
  it("says how closely the plan was followed and how the efforts landed", () => {
    const session = { status: "completed", execution: { adherence_verdict: "mostly", sets: [] } };
    expect(resultParts(session, [effort("a"), effort("b", { outcome: "under" }), effort("x", { outcome: "extra" })]))
      .toEqual(["Mostly as planned", "1 on target, 1 under"]);
    expect(resultParts(null, [])).toEqual([]);
  });

  // A run of the planned length read as Done, with ten of its minutes in the zone it was planned in and only the
  // chart at the foot of the page to say so (the phone review of 2026-12-27).
  it("says how long a steady session was in its zone", () => {
    const zone = (name, planned_min, actual_min) => ({ sport: "run", metric: "heart_rate", zone: name, planned_min, actual_min });
    const run = (...zones) => resultParts({ status: "completed", execution: { zones, sets: [] } }, []);
    expect(run(zone("Z1", 60, 12.4), zone("Z2", null, 47))).toEqual(["In Z1 for 12 of the 60 min planned"]);
    expect(run(zone("Z1", 60, 63), zone("Z2", null, 2))).toEqual(["In Z1 for the 60 min planned"]);
    expect(run(zone("Z1", 30, 30), zone("Z3", 30, 20))).toEqual([]);  // no zone it was mostly planned in
    expect(run(zone("Z2", 60, null))).toEqual([]);
    // A power ride recorded without a meter has its minutes in heart rate alone: no claim of none in its zone.
    expect(run({ ...zone("Z2", 60, null), metric: "power" }, zone("Z2", null, 38))).toEqual([]);
    expect(resultParts({ status: "completed", execution: { zones: [zone("Z4", 40, 12), zone("Z1", 10, 30)], sets: [] } }, [effort("a")]))
      .toEqual(["1 on target"]);  // its efforts say it
  });

  it("the recording is the screen of a done session, never of a strength log or one to do", () => {
    const done = { status: "completed", recording: {}, structure: { kind: "endurance" } };
    expect(showsRecording(done)).toBe(true);
    expect(showsRecording({ ...done, structure: { kind: "strength" } })).toBe(false);
    expect(showsRecording({ ...done, status: "today" })).toBe(false);
    expect(showsRecording({ ...done, recording: null })).toBe(false);
  });
});

describe("every other figure", () => {
  const labels = (rec, session) => figureGroups(rec, session).map((g) => [g.title, g.stats.map((s) => s.label)]);

  it("leaves out what the card says and what was not recorded, and a group with nothing in it", () => {
    expect(labels({ sport: "bike", headline: { duration_s: 3600, distance_km: 32.4, max_speed_ms: 15, avg_hr: 140, max_hr: 171, elevation_loss_m: 3 } }))
      .toEqual([[null, ["Max speed", "Max HR"]]]);
  });

  // The sensor by name; its validity caveat is written for the athlete's Claude (DESIGN.md; the critic of
  // 2026-12-02 read "do not attribute a high-intensity reading" on the screen).
  it("names the heart rate's sensor, never the caveat written for their Claude", () => {
    const rec = { sport: "run", headline: { max_hr: 170, hr_provenance: { source: "wrist_optical", statement: "Do not attribute it." } } };
    expect(figureGroups(rec)[0].stats).toEqual([{ label: "Max HR", value: 170, unit: " bpm", sub: "from the wrist" }]);
    expect(JSON.stringify(figureGroups(rec))).not.toContain("attribute");
  });

  it("captions the decoupling with the basis served beside it, and with none when there is none", () => {
    const of = (basis) => figureGroups({ sport: "bike", headline: { hr_pace_decoupling: 5.2 }, session_intent: basis && { decoupling_basis: basis } })[0].stats[0];
    expect(of("power_hr")).toMatchObject({ value: "5.2", sub: "power per heartbeat" });
    expect(of("speed_hr").sub).toBe("speed per heartbeat");
    expect(of(null).sub).toBe(null);
  });

  it("scores the plan only where the card's planned line does not already answer it", () => {
    const rec = { sport: "run", headline: {} };
    const scored = (...names) => labels(rec, { execution: { score: 90, components: names.map((name) => ({ name, value: 90, weight: 1 })) } });
    expect(scored("duration")).toEqual([]);
    expect(scored("intensity")).toEqual([["Against the plan", ["Execution score"]]]);
    expect(scored("duration", "intensity")).toEqual([["Against the plan", ["Execution score", "Duration on plan", "Intensity on plan"]]]);
  });

  it("the done minutes in zone lead with the system the sport is steered by", () => {
    const zones = { power: { Z2: 40 }, hr: { Z1: 40 } };
    expect(doneZones({ sport: "bike", zones }).map((r) => r[0].metric)).toEqual(["power", "heart_rate"]);
    expect(doneZones({ sport: "run", zones }).map((r) => r[0].metric)).toEqual(["heart_rate"]);
    expect(doneZones({ sport: "run", zones: { hr: { Z1: 0 } } })).toEqual([]);
  });
});
