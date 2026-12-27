import { describe, expect, it } from "vitest";
import {
  dayWithinWeek, heatmapLayout, minRange, monthItems, monthRow, paceTicks, placeLabels, segmentHitsBox, spreadLabels,
  thinLabels, thresholdPieces, totalAxis, trendAxis, weekAxis, weekMonthItems, yearEndLabels,
} from "./layout.js";

// The geometry heatmapLayout promises: cell columns plus labels fit the width,
// and every strip's month row, seven cell rows and the legend fit the height.
function fits({ strips, cols, cell }, width, height) {
  const w = 34 + cols * cell + (cols - 1) * 3;
  const h = 24 + strips * 18 + (strips - 1) * 12 + strips * (7 * cell + 6 * 3);
  return w <= width && h <= height;
}

describe("heatmapLayout", () => {
  it("takes two strips on a wide desktop card and fits it both ways", () => {
    const l = heatmapLayout(53, 620, 330);
    expect(l.strips).toBe(2);
    expect(l.cols).toBe(27);
    expect(fits(l, 620, 330)).toBe(true);
  });

  it("takes more strips on a narrow phone card, with a larger cell than two would give", () => {
    const phone = heatmapLayout(53, 290, 406);
    expect(phone.strips).toBe(3);
    expect(fits(phone, 290, 406)).toBe(true);
    const two = heatmapLayout(53, 290, 406, { maxStrips: 2 });
    expect(phone.cell).toBeGreaterThan(two.cell);
  });

  it("takes one strip on a short, very wide card", () => {
    const l = heatmapLayout(53, 1100, 150);
    expect(l.strips).toBe(1);
    expect(fits(l, 1100, 150)).toBe(true);
  });

  it("caps the cell on a huge card", () => {
    expect(heatmapLayout(53, 4000, 4000).cell).toBe(18);
  });

  it("returns nothing to lay out before the card is measured or without weeks", () => {
    expect(heatmapLayout(53, 0, 300)).toBeNull();
    expect(heatmapLayout(53, 300, 0)).toBeNull();
    expect(heatmapLayout(0, 300, 300)).toBeNull();
  });

  it("never returns a cell below the floor", () => {
    expect(heatmapLayout(53, 60, 60).cell).toBe(4);
  });
});

describe("segmentHitsBox", () => {
  const box = { left: 10, right: 20, top: 10, bottom: 20 };
  it("finds a segment that crosses the box, or starts inside it", () => {
    expect(segmentHitsBox([0, 15], [30, 15], box)).toBe(true); // straight through
    expect(segmentHitsBox([15, 15], [40, 40], box)).toBe(true); // starts inside
    expect(segmentHitsBox([0, 0], [30, 30], box)).toBe(true); // diagonal through
  });
  it("misses a segment that passes by", () => {
    expect(segmentHitsBox([0, 0], [30, 0], box)).toBe(false); // above
    expect(segmentHitsBox([0, 30], [5, 0], box)).toBe(false); // left of it
    expect(segmentHitsBox([22, 0], [22, 30], box)).toBe(false); // right of it
  });
});

describe("placeLabels", () => {
  const cand = (left, top, side) => ({ left, top, width: 30, height: 12, side });
  it("takes the first side that is clear of every line, point and earlier label", () => {
    const placed = placeLabels(
      [{ key: "a", candidates: [cand(0, 0, "above"), cand(0, 40, "below")] }],
      { lines: [[[0, 6], [100, 6]]] }, // a line runs through the "above" box
    );
    expect(placed.map((p) => [p.key, p.side])).toEqual([["a", "below"]]);
  });

  it("keeps a later label off an earlier one, and drops a label with no clear side", () => {
    const placed = placeLabels([
      { key: "first", candidates: [cand(0, 0, "above")] },
      { key: "second", candidates: [cand(10, 4, "above")] }, // would sit on the first
      { key: "third", candidates: [cand(200, 0, "above")] },
    ], { points: [[215, 6, 4]] }); // a marker under the third
    expect(placed.map((p) => p.key)).toEqual(["first"]);
  });

  it("takes a marker as round: a box off its corner is clear, one over its edge is not", () => {
    const point = [[50, 50, 5]];
    // The box's nearest corner (45.5, 45.5 with the pad) is 6.4 px from the centre.
    expect(placeLabels([{ candidates: [cand(14, 32, "above-left")] }], { points: point })).toHaveLength(1);
    expect(placeLabels([{ candidates: [cand(17, 40, "left")] }], { points: point })).toHaveLength(0);
  });

  it("stays inside the bounds", () => {
    const placed = placeLabels([{ key: "a", candidates: [cand(-5, 0, "left"), cand(5, 0, "right")] }],
      { bounds: { left: 0, top: -10, right: 100, bottom: 100 } });
    expect(placed[0].side).toBe("right");
  });
});

describe("paceTicks", () => {
  it("puts ticks on whole paces", () => {
    // 5:47 /km … 2:31 /km as speeds: whole minutes are the step that fits in four ticks.
    const speeds = paceTicks(1000 / 347, 1000 / 151);
    expect(speeds.map((v) => Math.round(1000 / v))).toEqual([300, 240, 180]);
  });

  it("uses a finer step for a narrow range, still at most four ticks", () => {
    const secs = paceTicks(1000 / 340, 1000 / 300).map((v) => Math.round(1000 / v));
    expect(secs).toEqual([330, 315, 300]); // 10 s would be five ticks; 15 s is three
    expect(paceTicks(1000 / 340, 1000 / 300, 5).map((v) => Math.round(1000 / v))).toEqual([340, 330, 320, 310, 300]);
  });

  it("returns nothing for an empty domain", () => {
    expect(paceTicks(0, 1)).toEqual([]);
    expect(paceTicks(3, 3)).toEqual([]);
  });

  it("reads a swim's pace per 100 m, and keeps a span too narrow for a round pace at its two ends", () => {
    const secs = paceTicks(100 / 99, 100 / 95, 3, 100).map((v) => Math.round(100 / v));
    expect(secs).toEqual([98, 96]);
    expect(paceTicks(100 / 96.8, 100 / 96.2, 3, 100)).toEqual([100 / 96.8, 100 / 96.2]);
  });
});

describe("spreadLabels", () => {
  it("pushes an overlapping label below the one above it", () => {
    const out = spreadLabels([{ id: "2025", y: 50 }, { id: "2024", y: 46 }]);
    expect(out.map((o) => [o.id, o.y])).toEqual([["2024", 46], ["2025", 61]]);
  });

  it("leaves labels that already clear each other alone, and does not mutate its input", () => {
    const input = [{ y: 10 }, { y: 40 }];
    expect(spreadLabels(input).map((o) => o.y)).toEqual([10, 40]);
    const tight = [{ y: 10 }, { y: 12 }];
    spreadLabels(tight);
    expect(tight[1].y).toBe(12);
  });

  it("goes back up where the last would pass the bottom", () => {
    const out = spreadLabels([{ y: 20 }, { y: 90 }, { y: 95 }, { y: 100 }], { bottom: 104 });
    expect(out.map((o) => o.y)).toEqual([20, 74, 89, 104]);
  });
});

describe("yearEndLabels", () => {
  // A name's box as Chromium draws it: start- or end-anchored at x, 14 px tall around its baseline, this
  // year's 32 px wide (800 weight), an earlier year's 28.
  const box = (l, width = 32) => {
    const left = l.anchor === "end" ? l.x - width : l.x;
    return { left, right: left + width, top: l.y - 11, bottom: l.y + 3 };
  };
  const meets = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
  const bounds = { left: 34, top: 0, right: 330, bottom: 300 };
  // The phone's Swim chart on 2026-11-19, where the audit found "2025 on 2026": this year's dot at
  // today's week (x 260, y 101), last year's line ending at week 52 (x 290) a little lower (y 124).
  // Lines run through both sides left of the dot and the drafted weeks above-right of it, so the one
  // side clear of every line is below-right, where last year's name stands.
  const lines = [[[200, 88], [256, 88]], [[200, 115], [256, 115]], [[260, 101], [300, 94]]];
  const close = { priors: [{ year: 2025, x: 290, y: 124 }], current: { year: 2026, x: 260, y: 101 }, lines, bounds };

  it("keeps this year's name off last year's when the two lines end close together", () => {
    const { priors, current } = yearEndLabels(close);
    expect(priors.map((p) => [p.year, p.x, p.y])).toEqual([[2025, 294, 128]]);
    expect(current).not.toBeNull();
    expect(meets(box(current), box({ ...priors[0], anchor: "start" }, 28))).toBe(false);
    expect(meets(box(current), { left: 255, right: 265, top: 96, bottom: 106 })).toBe(false); // the dot
  });

  it("names this year above-left of its dot when that side is clear, and the earlier years apart", () => {
    const { priors, current } = yearEndLabels({
      priors: [{ year: 2024, x: 294, y: 60 }, { year: 2025, x: 294, y: 64 }],
      current: { year: 2026, x: 200, y: 150 }, lines: [], bounds,
    });
    expect(priors.map((p) => [p.year, p.y])).toEqual([[2024, 64], [2025, 79]]);
    expect([current.anchor, current.x, current.y]).toEqual(["end", 194, 141]);
  });

  it("has no name for this year without one", () => {
    expect(yearEndLabels({ ...close, current: null }).current).toBeNull();
  });
});

describe("monthRow", () => {
  it("names a month where it changes", () => {
    expect(monthRow(["2026-01-05", "2026-01-12", "2026-01-19", "2026-01-26", "2026-02-02", "2026-02-09"]))
      .toEqual(["Jan", "", "", "", "Feb", ""]);
  });

  it("gives way to a month that starts too close to run on over its columns", () => {
    expect(monthRow(["2026-03-30", "2026-04-06", "2026-04-13", "2026-04-20"])).toEqual(["", "Apr", "", ""]);
    expect(monthRow(["2026-03-23", "2026-03-30", "2026-04-06", "2026-04-13"])).toEqual(["", "", "Apr", ""]);
  });

  it("passes over a week with no day in the calendar", () => {
    expect(monthRow([null, "2026-05-04", "2026-05-11"])).toEqual(["", "May", ""]);
  });
});

describe("thinLabels", () => {
  const bounds = { left: 0, right: 200, gap: 8, charW: 10 };

  it("keeps the labels that fit, the most important first, and returns them left to right", () => {
    const out = thinLabels([{ x: 100, text: "Today" }, { x: 80, text: "Oct" }, { x: 40, text: "Sep" }], bounds);
    expect(out.map((l) => l.text)).toEqual(["Sep", "Today"]);
  });

  it("hugs the edge a label would otherwise cross", () => {
    const out = thinLabels([{ x: 2, text: "May" }, { x: 198, text: "Nov" }], bounds);
    expect(out.map((l) => [l.text, l.anchor, l.x])).toEqual([["May", "start", 0], ["Nov", "end", 200]]);
  });

  // Production's case at 1280 px, 3 December: "Today" hugs the right edge, and the month before it
  // was kept by a width per letter under what the caption sets (it overlapped "Today" by a pixel).
  it("takes a label's width as the caption sets it, so a month never runs into Today", () => {
    const out = thinLabels([{ x: 445, text: "Today", today: true }, { x: 412.2, text: "Nov" }, { x: 380.4, text: "Oct" }],
                           { left: 34, right: 458 });
    expect(out.map((l) => l.text)).toEqual(["Oct", "Today"]);
  });

  it("drops a label wider than the axis", () => {
    expect(thinLabels([{ x: 10, text: "A very long label indeed" }], { left: 0, right: 40, charW: 10 })).toEqual([]);
  });

  it("names a date axis's months, and a year on 1 January", () => {
    const x = (iso) => Number(iso.slice(5, 7));
    expect(monthItems([{ iso: "2026-12-01", month: 11, year: 2026 }, { iso: "2027-01-01", month: 0, year: 2027 }], x))
      .toEqual([{ x: 12, text: "Dec" }, { x: 1, text: "2027" }]);
  });
});

describe("weekMonthItems", () => {
  const center = (i) => i * 10;

  it("names a month at the first week whose Monday falls in it, a year in January", () => {
    expect(weekMonthItems(["2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-28", "2027-01-04"], center))
      .toEqual([{ x: 0, text: "Nov" }, { x: 30, text: "Dec" }, { x: 50, text: "2027" }]);
  });

  it("drops a first month with too few weeks on the axis", () => {
    expect(weekMonthItems(["2026-04-27", "2026-05-04", "2026-05-11"], center)).toEqual([{ x: 10, text: "May" }]);
  });
});

describe("minRange", () => {
  it("widens a small wobble to the least a unit's axis spans, on its own step", () => {
    expect(minRange([47, 49, 48], "bpm")).toEqual({ min: 40, max: 60 });
    expect(minRange([58, 65], "ms")).toEqual({ min: 50, max: 80 });
    expect(minRange([62.2, 62.8], "kg")).toEqual({ min: 59, max: 66 });
    expect(minRange([40, 70], "ms")).toEqual({}); // already wider than 20 ms
    expect(minRange([1.1, 1.0], null)).toEqual({});
    expect(minRange([null], "kg")).toEqual({});
  });
});

describe("trendAxis", () => {
  it("spans the unit's least range and labels whole numbers", () => {
    const axis = trendAxis([47, null, 49], "bpm");
    expect(axis.domain).toEqual([40, 60]);
    expect(axis.ticks.map(axis.tick)).toEqual(["40", "50", "60"]);
  });

  it("gives its labels the decimals its step needs, and a thousands separator", () => {
    const fine = trendAxis([1.23, 1.46], null);
    expect(fine.ticks.map(fine.tick)).toEqual(["1.2", "1.3", "1.4", "1.5"]);
    const score = trendAxis([4128, 5536], null);
    expect(score.ticks.map(score.tick)).toEqual(["4,000", "5,000", "6,000"]);
  });

  it("has nothing to say with no value", () => {
    expect(trendAxis([null], "kg").ticks).toEqual([]);
  });
});

describe("weekAxis", () => {
  it("is plain for load, with a thousands separator", () => {
    const axis = weekAxis("TSS", 1240);
    expect(axis.name).toBe("TSS");
    expect(axis.ticks.map(axis.tick)).toEqual(["0", "500", "1,000", "1,500"]);
    expect(axis.value(276.4)).toBe("276 TSS");
    // A half rounds as the server's sentences round it.
    expect(axis.value(218.5)).toBe("218 TSS");
  });

  it("counts sessions in whole numbers", () => {
    expect(weekAxis("sessions", 2).ticks).toEqual([0, 1, 2]);
    expect(weekAxis("sessions", 13).ticks).toEqual([0, 5, 10, 15]);
    expect(weekAxis("sessions", 0).ticks).toEqual([0, 1]);
  });

  it("writes hours on the axis and a duration in the tooltip", () => {
    const axis = weekAxis("h", 9.6);
    expect(axis.name).toBe("h");
    expect(axis.ticks).toEqual([0, 5, 10]);
    expect(axis.value(6.75)).toBe("6:45 h");
    expect(weekAxis("h", 1.5).ticks).toEqual([0, 0.5, 1, 1.5]);
  });

  it("reads minutes as hours from two of them", () => {
    const long = weekAxis("min", 392);
    expect(long.name).toBe("h");
    expect(long.ticks).toEqual([0, 120, 240, 360, 480]);
    expect(long.ticks.map(long.tick)).toEqual(["0", "2", "4", "6", "8"]);
    expect(long.value(392)).toBe("6:32 h");
    const short = weekAxis("min", 95);
    expect(short.name).toBe("min");
    expect(short.ticks).toEqual([0, 30, 60, 90, 120]);
    expect(short.value(45)).toBe("45 min");
    expect(weekAxis("min", 40).ticks).toEqual([0, 15, 30, 45]);
  });

  it("reads a distance in tenths under 10 km, where a swim's week lives", () => {
    const swim = weekAxis("km", 2.4);
    expect(swim.name).toBe("km");
    expect(swim.ticks).toEqual([0, 1, 2, 3]);
    expect(swim.value(2.45)).toBe("2.5 km");
    expect(weekAxis("km", 0.6).ticks.map(weekAxis("km", 0.6).tick)).toEqual(["0", "0.5", "1"]);
    const ride = weekAxis("km", 412);
    expect(ride.ticks.map(ride.tick)).toEqual(["0", "100", "200", "300", "400", "500"]);
    expect(ride.value(412.4)).toBe("412 km");
  });
});

describe("totalAxis", () => {
  it("says a year's or a month's total as the card's sentence does", () => {
    const hours = totalAxis("h", 412);
    expect(hours.name).toBe("h");
    expect(hours.ticks.map(hours.tick)).toEqual(["0", "100", "200", "300", "400", "500"]);
    expect(hours.value(312.4)).toBe("312 h");
    const load = totalAxis("TSS", 24_800);
    expect(load.ticks.map(load.tick)).toEqual(["0", "10,000", "20,000", "30,000"]);
    expect(load.value(4210)).toBe("4,210 TSS");
    expect(totalAxis("km", 9.2).value(9.24)).toBe("9.2 km");
    expect(totalAxis("km", 0).domain).toEqual([0, 0.5]);
  });
});

describe("dayWithinWeek", () => {
  it("is where a day falls inside its week's bar", () => {
    expect(dayWithinWeek("2026-10-26", "2026-10-26")).toBeCloseTo(0.5 / 7);
    expect(dayWithinWeek("2026-11-01", "2026-10-26")).toBeCloseTo(6.5 / 7);
  });
});

describe("thresholdPieces", () => {
  it("holds each value until the next step, and joins two values with a riser", () => {
    const pieces = thresholdPieces([
      { date: "2026-03-04", value: 265, status: "authoritative" },
      { date: "2026-07-22", value: 248, status: "provisional" },
    ], "2026-11-01");
    expect(pieces).toEqual([
      { from: "2026-03-04", to: "2026-07-22", value: 265, status: "authoritative", riseTo: 248 },
      { from: "2026-07-22", to: "2026-11-01", value: 248, status: "provisional", riseTo: null },
    ]);
  });

  it("breaks the line at a step with no value", () => {
    const pieces = thresholdPieces([
      { date: "2026-03-04", value: null, status: "unsupported" },
      { date: "2026-05-13", value: 1.35, status: "provisional" },
      { date: "2026-09-30", value: null, status: "unsupported" },
    ], "2026-11-01");
    expect(pieces).toEqual([{ from: "2026-05-13", to: "2026-09-30", value: 1.35, status: "provisional", riseTo: null }]);
    expect(thresholdPieces([], "2026-11-01")).toEqual([]);
  });
});
