import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import ActivityCurve from "./ActivityCurve.svelte";

// A run with a power meter stores both kinds of peak (traen/transformers/garmin.py): power at
// standard durations and pace at standard distances. Synthetic numbers.
const POWER = [
  { effort_type: "power", duration_seconds: 5, value: 410 },
  { effort_type: "power", duration_seconds: 60, value: 330 },
  { effort_type: "power", duration_seconds: 1200, value: 260 },
];
const PACE = [
  { effort_type: "pace", distance_meters: 400, value: 80 },
  { effort_type: "pace", distance_meters: 1000, value: 215 },
  { effort_type: "pace", distance_meters: 5000, value: 1180 },
];
const body = (sport, peaks) => render(ActivityCurve, { props: { payload: { sport, peaks } } }).body;

describe("the Curve tab draws one kind of effort, the sport's own", () => {
  it("a run with power and pace peaks draws only its pace curve", () => {
    const html = body("run", [...POWER, ...PACE]);
    expect(html).toContain("Pace curve");
    expect(html).not.toContain("Power curve");
    expect(html).not.toMatch(/\d W</);
    expect(html.match(/<circle/g)).toHaveLength(PACE.length);
  });

  it("a ride draws its power curve", () => {
    const html = body("bike", [...POWER, ...PACE]);
    expect(html).toContain("Power curve");
    expect(html.match(/<circle/g)).toHaveLength(POWER.length);
    expect(html).not.toContain(" m<");
  });

  it("a run with no pace peaks falls back to its power curve", () => {
    const html = body("run", POWER);
    expect(html).toContain("Power curve");
    expect(html.match(/<circle/g)).toHaveLength(POWER.length);
  });

  it("the last point's labels end at the plot edge so they cannot clip", () => {
    const html = body("bike", POWER);
    const ends = html.match(/text-anchor="end"/g) ?? [];
    expect(ends).toHaveLength(2);  // value + axis tick of the last point only
    expect(html.match(/text-anchor="middle"/g)).toHaveLength((POWER.length - 1) * 2);
  });
});
