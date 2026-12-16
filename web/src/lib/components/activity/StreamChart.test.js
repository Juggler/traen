import { afterEach, describe, expect, it, vi } from "vitest";
import { markup, styles } from "../../testing.js";
import StreamChart from "./StreamChart.svelte";
import { flushSync, mount, unmount } from "svelte";

// The speed channel is m/s (traen/pages/dashboard/activity_detail.py). Synthetic numbers:
// a run between 6:40 and 5:00 /km, a swim between 2:00 and 1:20 /100m, a ride between 18 and 36 km/h.
const draw = (sport, speed) => markup(StreamChart, { channels: { speed }, sport });
const header = (html) => html.match(/class="pval[^"]*"[^>]*>\s*([^<]*?)\s*<\/text>/)[1];
const yLabels = (html) => [...html.matchAll(/class="yl[^"]*"[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]);

describe("the Charts tab's pace and speed panel", () => {
  it("a run's peak and axis read as a pace per km, at round paces", () => {
    const html = draw("run", [2.5, 3.0, 1000 / 300]);
    expect(header(html)).toBe("5:00 /km peak");
    expect(yLabels(html)).toEqual(["5:00", "6:00"]);
  });

  it("a swim's pace is per 100 m, never per km, at round paces", () => {
    const html = draw("swim", [100 / 120, 1.0, 100 / 80]);
    expect(header(html)).toBe("1:20 /100 m peak");
    expect(html).not.toContain("/km");
    expect(yLabels(html)).toEqual(["1:30", "1:45", "2:00"]);
  });

  it("a run whose pace lands between round ones still gets round ticks", () => {
    const html = draw("run", [1000 / 344, 1000 / 291]);
    expect(yLabels(html)).toEqual(["5:00", "5:30"]);
  });

  it("a ride's peak and axis read in km/h", () => {
    const html = draw("bike", [5, 8, 10]);
    expect(header(html)).toBe("36 km/h peak");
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

// Pointer events carry touch too: the chart listens to them alone, so a touch is read once.
describe("the Charts tab's pointer, mounted", () => {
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

  it("a pointer on the chart shows the crosshair", () => {
    const target = chart();
    target.querySelector("svg").dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX: 300 }));
    flushSync();
    expect(target.querySelectorAll(".cross")).toHaveLength(1);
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
