import { describe, it, expect } from "vitest";
import { channelExtent, sampleAt, xAxisValues } from "./streamMath.js";

describe("streamMath", () => {
  it("extent ignores nulls", () => {
    expect(channelExtent([1, null, 5, 3])).toEqual([1, 5]);
    expect(channelExtent([null, null])).toEqual(null);
  });
  it("x axis by time uses stepS; by distance uses the distance channel", () => {
    const ch = { hr: [140, 150, 160], distance: [10, 25, 45] };
    expect(xAxisValues(ch, "time", 5)).toEqual([0, 5, 10]);
    expect(xAxisValues(ch, "distance", 5)).toEqual([10, 25, 45]);
  });
  it("sampleAt returns the nearest bin's values across channels", () => {
    const ch = { hr: [140, 150, 160], power: [200, 210, 220], distance: [10, 25, 45] };
    const s = sampleAt(ch, xAxisValues(ch, "time", 5), 6);   // nearest to t=6 → index 1
    expect(s.index).toBe(1);
    expect(s.values.hr).toBe(150);
    expect(s.values.power).toBe(210);
  });
});
