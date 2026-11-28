import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import StreamChart from "./StreamChart.svelte";

// The speed channel is m/s (traen/pages/dashboard/activity_detail.py). Synthetic numbers:
// a run between 6:40 and 5:00 /km, a swim between 2:00 and 1:20 /100m, a ride between 18 and 36 km/h.
const draw = (sport, speed) => render(StreamChart, { props: { channels: { speed }, sport } });
const header = (html) => html.match(/class="pval[^"]*"[^>]*>\s*([^<]*?)\s*<\/text>/)[1];
const yLabels = (html) => [...html.matchAll(/class="yl[^"]*"[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]);

describe("the Charts tab's pace and speed panel", () => {
  it("a run's peak and axis read as a pace per km, at round paces", () => {
    const html = draw("run", [2.5, 3.0, 1000 / 300]).body;
    expect(header(html)).toBe("5:00 /km peak");
    expect(yLabels(html)).toEqual(["5:00", "6:00"]);
  });

  it("a swim's pace is per 100 m, never per km, at round paces", () => {
    const html = draw("swim", [100 / 120, 1.0, 100 / 80]).body;
    expect(header(html)).toBe("1:20 /100 m peak");
    expect(html).not.toContain("/km");
    expect(yLabels(html)).toEqual(["1:30", "1:45", "2:00"]);
  });

  it("a run whose pace lands between round ones still gets round ticks", () => {
    const html = draw("run", [1000 / 344, 1000 / 291]).body;
    expect(yLabels(html)).toEqual(["5:00", "5:30"]);
  });

  it("a ride's peak and axis read in km/h", () => {
    const html = draw("bike", [5, 8, 10]).body;
    expect(header(html)).toBe("36 km/h peak");
    const labels = yLabels(html).map(Number);
    expect(labels.length).toBeGreaterThan(0);
    for (const kmh of labels) expect(kmh).toBeGreaterThanOrEqual(18);
  });

  it("a stopped bin (0 m/s) has no pace, so it gets no axis label", () => {
    const html = draw("run", [0, 2.5, 1000 / 300]).body;
    const labels = yLabels(html);
    expect(labels.length).toBeGreaterThan(0);
    for (const label of labels) expect(label).toMatch(/^\d+:\d\d$/);
  });

  it("a finger on the chart still scrolls the page: only horizontal scrubbing is taken", () => {
    const css = draw("run", [2.5, 3.0]).head;
    expect(css).toMatch(/touch-action:\s*pan-y/);
    expect(css).not.toMatch(/touch-action:\s*none/);
  });
});
