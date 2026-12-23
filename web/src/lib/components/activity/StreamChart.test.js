import { afterEach, describe, expect, it, vi } from "vitest";
import { markup, styles } from "../../testing.js";
import StreamChart from "./StreamChart.svelte";
import { flushSync, mount, unmount } from "svelte";

// The speed channel is m/s (traen/pages/dashboard/activity_detail.py). Synthetic numbers:
// a run between 6:40 and 5:00 /km, a swim between 2:00 and 1:20 /100m, a ride between 18 and 36 km/h.
const draw = (sport, speed) => markup(StreamChart, { channels: { speed }, sport });
const unit = (html) => html.match(/class="target[^"]*"[^>]*>([^<]*)</)[1];
// The value axis is drawn right-aligned beside the panel; the time axis is not.
const yLabels = (html) => [...html.matchAll(/class="tick[^"]*" text-anchor="end"[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]);

describe("the recording's pace and speed panel", () => {
  it("a run's axis reads as a pace per km, at round paces", () => {
    const html = draw("run", [2.5, 3.0, 1000 / 300]);
    expect(unit(html)).toBe("/km");
    expect(yLabels(html)).toEqual(["5:00", "6:00"]);
  });

  it("a swim's pace is per 100 m, never per km, at round paces", () => {
    const html = draw("swim", [100 / 120, 1.0, 100 / 80]);
    expect(unit(html)).toBe("/100 m");
    expect(html).not.toContain("/km");
    expect(yLabels(html)).toEqual(["1:30", "1:45", "2:00"]);
  });

  it("a run whose pace lands between round ones still gets round ticks", () => {
    const html = draw("run", [1000 / 344, 1000 / 291]);
    expect(yLabels(html)).toEqual(["5:00", "5:30"]);
  });

  it("a ride's axis reads in km/h", () => {
    const html = draw("bike", [5, 8, 10]);
    expect(unit(html)).toBe("km/h");
    const labels = yLabels(html).map(Number);
    expect(labels.length).toBeGreaterThan(0);
    for (const kmh of labels) expect(kmh).toBeGreaterThanOrEqual(18);
  });

  it("a stopped bin (0 m/s) has no pace, so it gets no axis label", () => {
    const html = draw("run", [0, 2.5, 1000 / 300]);
    const labels = yLabels(html);
    expect(labels.length).toBeGreaterThan(0);
    for (const label of labels) expect(label).toMatch(/^\d+:\d\d$/);
  });

  it("a finger on the chart still scrolls the page: only horizontal scrubbing is taken", () => {
    const css = styles(draw("run", [2.5, 3.0]));
    expect(css).toMatch(/touch-action:\s*pan-y/);
    expect(css).not.toMatch(/touch-action:\s*none/);
  });
});

describe("the plan on the trace", () => {
  const powered = { power: Array(120).fill(200), hr: Array(120).fill(150), speed: Array(120).fill(9) };
  const effort = (id, start_s, target = null) => ({ id, kind: "effort", start_s, end_s: start_s + 120, target });
  const chart = (parts, labels) => markup(StreamChart, { channels: powered, sport: "bike", stepS: 5, parts, labels });
  afterEach(() => vi.restoreAllMocks());
  const count = (html, name) => html.match(new RegExp(`class="${name}[ "]`, "g"))?.length ?? 0;

  it("shades each effort on the output and the heart rate, under its number in the table", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(600);
    const html = chart([effort("a", 60), effort("b", 300)], { a: "1", b: "2" });
    expect(count(html, "effort")).toBe(4);
    expect([...html.matchAll(/class="mark[^"]*"[^>]*>([^<]*)</g)].map((m) => m[1])).toEqual(["1", "2"]);
  });

  it("draws a value as a line and a range as a band, on the channel it was asked in, and names it once", () => {
    const value = { channel: "power", value: 225, low: null, high: null };
    const line = chart([effort("a", 60, value), effort("b", 300, value)], {});
    expect([count(line, "asked"), count(line, "band")]).toEqual([2, 0]);
    expect(line).toContain("target 225 W");
    const band = chart([{ id: "w", kind: "whole", start_s: 0, end_s: 600, target: { channel: "hr", value: null, low: 0, high: 143 } }], {});
    // A zone's floor of nothing is no line.
    expect([count(band, "asked"), count(band, "band"), count(band, "effort")]).toEqual([1, 1, 0]);
    expect(band).toContain("target under 143 bpm");
  });

  it("a rep that was not done has no place on it", () => {
    const html = chart([effort("a", 60), { id: "missing:1", kind: "effort", start_s: null, end_s: null, target: null }], { a: "1" });
    expect(count(html, "effort")).toBe(2);
  });
});

// Pointer events carry touch too: the chart listens to them alone, so a touch is read once.
describe("the recording's pointer, mounted", () => {
  let app;
  afterEach(async () => {
    if (app) await unmount(app);
    app = null;
    document.body.innerHTML = "";
    vi.unstubAllGlobals();
  });

  function chart() {
    document.body.innerHTML = '<div id="page"></div>';
    const target = document.querySelector("#page");
    app = mount(StreamChart, { target, props: { channels: { hr: [120, 130, 140, 150] }, sport: "run" } });
    flushSync();
    return target;
  }

  // It said a peak and an average of its own, from the stored samples: 259 W over a table's 363 W.
  it("says no figure at rest, and what the crosshair stands on once a pointer is on it", () => {
    const target = chart();
    expect(target.querySelector(".read")).toBeNull();
    target.querySelector("svg").dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX: 300 }));
    flushSync();
    expect(target.querySelectorAll(".cross")).toHaveLength(1);
    expect(target.querySelector(".read").textContent).toMatch(/^1[2-5]0 bpm$/);
  });

  it("a touch event alone moves nothing: its pointer event does", () => {
    const target = chart();
    const touch = new Event("touchmove", { bubbles: true });
    Object.defineProperty(touch, "touches", { value: [{ clientX: 300 }] });
    target.querySelector("svg").dispatchEvent(touch);
    flushSync();
    expect(target.querySelectorAll(".cross")).toHaveLength(0);
  });
});
