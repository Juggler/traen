import { describe, expect, it } from "vitest";
import { bucketMeans, channelExtent, panelRange, timeTicks } from "./streamMath.js";

describe("streamMath", () => {
  it("extent ignores nulls", () => {
    expect(channelExtent([1, null, 5, 3])).toEqual([1, 5]);
    expect(channelExtent([null, null])).toEqual(null);
  });

  it("means a long series into the points there is room for, and keeps a pause a gap", () => {
    expect(bucketMeans([100, 200, null, null, 300, null], 3)).toEqual([150, null, 300]);
    expect(bucketMeans([100, 200], 3)).toEqual([100, 200]);
  });

  it("a stop does not flatten the pace: the slowest share is drawn on the floor", () => {
    const run = [...Array(96).fill(3), 3.2, 3.2, 0.1, 0.1];
    const [floor] = panelRange(run, { share: 0.04 });
    expect(floor).toBeGreaterThan(2.9);
    expect(panelRange(run)[0]).toBeLessThan(0.2);
  });

  it("a target outside what was done is still on the panel, and power starts at nothing", () => {
    const [lo, hi] = panelRange([180, 200], { targets: [250, null], zero: true });
    expect([lo, hi > 250]).toEqual([0, true]);
    expect(panelRange([null])).toBe(null);
  });

  it("marks the time at round steps, as many as fit, none crowding the end", () => {
    expect(timeTicks(3600, 4)).toEqual([0, 900, 1800, 2700]);
    expect(timeTicks(1500, 5)).toEqual([0, 300, 600, 900, 1200]);
  });
});
