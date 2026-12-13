import { describe, expect, it } from "vitest";
import { dayNumber } from "../dates.js";
import {
  barPath,
  rampShade,
  isoFromDay,
  linear,
  log10,
  monthTicks,
  niceDomain,
  niceStep,
  segments,
  slots,
  ticks,
  time,
} from "./scale.js";

describe("day numbers", () => {
  it("round-trips ISO dates across a DST change", () => {
    const a = dayNumber("2026-10-24");
    const b = dayNumber("2026-10-26"); // the clocks change on the 25th in Europe
    expect(b - a).toBe(2);
    expect(isoFromDay(b)).toBe("2026-10-26");
  });
});

describe("nice numbers", () => {
  it("steps on the nearest of 1, 2 and 5", () => {
    expect(niceStep(100, 4)).toBe(20);
    expect(niceStep(90, 4)).toBe(20);
    expect(niceStep(7, 4)).toBe(2);
    expect(niceStep(45, 5)).toBe(10);
    expect(niceStep(16, 4)).toBe(5);
    expect(niceStep(0.9, 3)).toBeCloseTo(0.2);
  });

  it("widens a domain to whole steps and can pin zero", () => {
    expect(niceDomain(12, 57, { count: 5 })).toEqual([10, 60]);
    expect(niceDomain(12, 57, { count: 5, zero: true })).toEqual([0, 60]);
    expect(niceDomain(-7, 3, { count: 4, zero: true })).toEqual([-8, 4]);
  });

  it("never returns a flat domain", () => {
    const [lo, hi] = niceDomain(5, 5);
    expect(hi).toBeGreaterThan(lo);
    const [z0, z1] = niceDomain(0, 0);
    expect(z1).toBeGreaterThan(z0);
  });

  it("lists the round ticks inside the domain", () => {
    expect(ticks(0, 60, 4)).toEqual([0, 20, 40, 60]);
    expect(ticks(0, 100, 4)).toEqual([0, 20, 40, 60, 80, 100]);
    expect(ticks(-8, 4, 4)).toEqual([-8, -6, -4, -2, 0, 2, 4]);
    // A raw data range, as an activity's stream panel passes it: only the round values inside it.
    expect(ticks(95, 182, 2)).toEqual([100, 150]);
    expect(ticks(6.5, 11.2, 2)).toEqual([8, 10]);
    expect(ticks(150, 150, 2)).toEqual([150]);
    expect(ticks(12.4, 12.4, 2)).toEqual([12.4]); // a channel flat at a value between whole ones
  });
});

describe("scales", () => {
  it("maps linearly and inverts", () => {
    const y = linear([0, 100], [200, 0]);
    expect(y(0)).toBe(200);
    expect(y(50)).toBe(100);
    expect(y.invert(100)).toBe(50);
  });

  it("maps a flat domain to the middle instead of dividing by zero", () => {
    expect(linear([5, 5], [0, 100])(5)).toBe(50);
  });

  it("maps log10 so each decade gets the same width", () => {
    const x = log10([1, 1000], [0, 300]);
    expect(x(1)).toBeCloseTo(0);
    expect(x(10)).toBeCloseTo(100);
    expect(x(100)).toBeCloseTo(200);
    expect(x.invert(200)).toBeCloseTo(100);
  });

  it("maps dates by whole days", () => {
    const x = time(["2026-09-01", "2026-09-11"], [0, 100]);
    expect(x("2026-09-06")).toBe(50);
    expect(x.days(1)).toBe(10);
    expect(x.invert(50)).toBe("2026-09-06");
  });

  it("puts month ticks on the first of each month and thins them to fit", () => {
    const all = monthTicks("2026-09-15", "2027-01-10");
    expect(all.map((t) => t.iso)).toEqual(["2026-10-01", "2026-11-01", "2026-12-01", "2027-01-01"]);
    const x = time(["2026-01-01", "2026-12-31"], [0, 120]); // ~10px a month
    expect(monthTicks("2026-01-01", "2026-12-31", x, 30).length).toBeLessThan(12);
  });

  it("thins a long axis by whole steps of the calendar, January always kept to name its year", () => {
    const x = time(["2024-11-10", "2026-11-08"], [0, 330]); // two years on a phone, ~14px a month
    expect(monthTicks("2024-11-10", "2026-11-08", x, 34).map((t) => t.iso)).toEqual([
      "2025-01-01", "2025-04-01", "2025-07-01", "2025-10-01", "2026-01-01", "2026-04-01", "2026-07-01", "2026-10-01",
    ]);
    const wide = time(["2026-05-10", "2026-11-08"], [0, 330]); // six months: every month has room
    expect(monthTicks("2026-05-10", "2026-11-08", wide, 34)).toHaveLength(6);
  });

  it("slots categories evenly with a gap between bars", () => {
    const s = slots(4, [0, 100], 2);
    expect(s.step).toBe(25);
    expect(s.width).toBe(23);
    expect(s.x(1)).toBe(26);
    expect(s.center(3)).toBe(87.5);
    expect(s.index(60)).toBe(2);
    expect(s.index(1000)).toBe(3);
  });

  it("caps a bar's width and centres it in its slot", () => {
    const s = slots(2, [0, 100], 2, 24);
    expect(s.width).toBe(24);
    expect(s.x(0)).toBe(13);
    expect(s.center(0)).toBe(25);
  });
});

describe("paths", () => {
  it("draws straight segments and breaks at a gap instead of bridging it", () => {
    const { d, isolated } = segments([
      { x: 0, y: 10 }, { x: 10, y: 20 }, { x: 20, y: null }, { x: 30, y: 5 }, { x: 40, y: 6 },
    ]);
    expect(d).toBe("M0.0,10.0L10.0,20.0M30.0,5.0L40.0,6.0");
    expect(d).not.toMatch(/[CQS]/); // never a curve
    expect(isolated).toEqual([]);
  });

  it("reports a point with no neighbour so the chart can draw it as a dot", () => {
    const { d, isolated } = segments([
      { x: 0, y: null }, { x: 10, y: 427 }, { x: 20, y: null }, { x: 30, y: 60 }, { x: 40, y: 70 },
    ]);
    expect(isolated).toEqual([{ x: 10, y: 427 }]);
    expect(d).toBe("M30.0,60.0L40.0,70.0");
  });

  it("rounds only the data end of a bar and anchors it at the baseline", () => {
    const d = barPath(10, 20, 100, 40, 3);
    expect(d.startsWith("M10.0,100.0V43.0")).toBe(true);
    expect(d.endsWith("V100.0Z")).toBe(true);
    expect(barPath(10, 20, 100, 100)).toBe(""); // a zero bar draws nothing
  });
});

describe("the ramp", () => {
  it("mixes the ramp token into the card from 14 % to 90 % of the scale's top, and holds out of range", () => {
    expect(rampShade(0)).toBe("color-mix(in srgb, var(--ramp) 14%, var(--surface))");
    expect(rampShade(0.5)).toBe("color-mix(in srgb, var(--ramp) 52%, var(--surface))");
    expect(rampShade(1)).toBe("color-mix(in srgb, var(--ramp) 90%, var(--surface))");
    expect(rampShade(3)).toBe(rampShade(1));
    expect(rampShade(Number.NaN)).toBe(rampShade(0));
  });
});
