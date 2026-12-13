import { describe, expect, it } from "vitest";
import { KINDS, dayColor, dayRows } from "./Heatmap.svelte";
import { rampShade } from "../../stats/scale.js";

// A day as /api/stats serves it (traen/pages/dashboard/consistency.py, D282). Synthetic days.
const day = (fields) => ({ date: "2026-09-22", value: null, kind: null, undone: 0, ...fields });
const TODAY = "2026-09-29";

describe("a day's fill", () => {
  it("is its kind's own colour, ill or missed or rest, whatever it trained", () => {
    expect(dayColor(day({ kind: "ill", value: 80 }), 100)).toBe(KINDS.ill.tone);
    expect(dayColor(day({ kind: "missed", undone: 1 }), 100)).toBe("var(--missed)");
    expect(dayColor(day({ kind: "rest" }), 100)).toBe("var(--day-rest)");
  });

  it("is a training day's shade on the ramp, by its share of the scale's top", () => {
    expect(dayColor(day({ kind: "training", value: 50 }), 100)).toBe(rampShade(0.5));
    expect(dayColor(day({ kind: "training", value: 250 }), 100)).toBe(rampShade(1));
  });

  it("is the empty well for a day not planned, today's sessions still to do and the padding", () => {
    expect(dayColor(day({}), 100)).toBe("var(--surface-2)");
    expect(dayColor(day({ date: TODAY, kind: "planned", undone: 1 }), 100)).toBe("var(--surface-2)");
    expect(dayColor(null, 100)).toBe("var(--surface-2)");
  });
});

describe("a day's readout", () => {
  it("names its kind in words, never by colour alone", () => {
    expect(dayRows(day({ kind: "missed", undone: 2 }), TODAY)).toEqual([["Missed", "2 sessions"]]);
    expect(dayRows(day({ kind: "rest" }), TODAY)).toEqual([["Rest day", ""]]);
    expect(dayRows(day({}), TODAY)).toEqual([["Not planned", ""]]);
    expect(dayRows(day({ date: TODAY, kind: "planned", undone: 1 }), TODAY)).toEqual([["Planned", "1 session"]]);
  });

  it("gives a day ill its load where it trained, and no miss", () => {
    expect(dayRows(day({ kind: "ill", value: 31.6, undone: 1 }), TODAY)).toEqual([["Ill", ""], ["Daily load", "32 TSS"]]);
    expect(dayRows(day({ kind: "ill", undone: 1 }), TODAY)).toEqual([["Ill", ""]]);
  });

  it("gives a training day what it left undone: missed before today, still planned today", () => {
    expect(dayRows(day({ kind: "training", value: 45 }), TODAY)).toEqual([["Daily load", "45 TSS"]]);
    expect(dayRows(day({ kind: "training", value: 45, undone: 1 }), TODAY))
      .toEqual([["Daily load", "45 TSS"], ["Missed", "1 session"]]);
    expect(dayRows(day({ date: TODAY, kind: "training", value: 45, undone: 1 }), TODAY))
      .toEqual([["Daily load", "45 TSS"], ["Planned", "1 session"]]);
  });
});
