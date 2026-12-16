import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Heatmap, { dayColor, dayRows, KINDS } from "./Heatmap.svelte";
import { rampShade } from "../../stats/scale.js";
import { flushSync, mount, unmount } from "svelte";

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

// The Consistency card's plot as /api/stats serves it (traen/pages/dashboard/consistency.py, D282): a
// day per cell, its kind beside its load. Synthetic days, two weeks of them.
describe("the heatmap's key and readout, mounted", () => {
  const days = (kinds) => kinds.map((kind, i) => ({
    date: `2026-09-${String(i + 14).padStart(2, "0")}`,
    value: kind === "training" ? 40 : null,
    kind,
    undone: kind === "missed" ? 2 : 0,
  }));

  let app;
  let target;
  beforeEach(() => {
    // jsdom lays nothing out: every element measures 600 x 300, the key included.
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(600);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
    document.body.innerHTML = '<div id="card"></div>';
    target = document.querySelector("#card");
  });
  afterEach(() => {
    if (app) unmount(app);
    app = null;
    vi.restoreAllMocks();
  });

  function draw(kinds) {
    app = mount(Heatmap, { target, props: { data: { unit: "load", vmax: 40, cells: days(kinds) } } });
    flushSync();
  }

  const keyWords = () => [...target.querySelectorAll(".legend .key")].map((k) => k.textContent.trim());

  it("keys only the kinds the year holds, in one order, before Today", () => {
    draw(["ill", "training", "missed", "training", null, "rest", "training"]);
    expect(keyWords()).toEqual(["Rest", "Missed", "Ill", "Today"]);
    unmount(app);
    draw(["training", null, "training", null, "training", null, "training"]);
    expect(keyWords()).toEqual(["Today"]);
  });

  it("reads a missed day's sessions in words", () => {
    draw(["training", "missed", "rest", "training", null, "training", "training"]);
    target.querySelector('[data-date="2026-09-15"]').dispatchEvent(new MouseEvent("pointerover", { bubbles: true }));
    flushSync();
    expect(target.querySelector(".tip .t").textContent).toBe("15 Sep");
    expect([...target.querySelectorAll(".tip .r")].map((r) => r.textContent)).toEqual(["Missed2 sessions"]);
  });
});
