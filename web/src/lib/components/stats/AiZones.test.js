import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import AiZones from "./AiZones.svelte";
import { plotAt } from "../../stats/window.js";

// The card's plot as /api/stats serves it (traen/pages/dashboard/ai_estimates.py), invented numbers.
const bike = {
  kind: "ai_zones", sport: "bike", unit: "W", start: "2026-10-05", end: "2026-12-27", weeks: ["2026-12-14", "2026-12-21"],
  limits: [[140, 142], [190, 192], [226, 228], [262, 264]],
  tested: [{ date: "2026-10-05", value: 250, status: "authoritative" }, { date: "2026-11-02", value: null, status: "unsupported" }],
};
// Paces as speeds: 5:30, 5:00, 4:40 and 4:20 /km.
const run = {
  ...bike, sport: "run", unit: "m/s", weeks: ["2026-12-21"], tested: [], limits: [330, 300, 280, 260].map((s) => [1000 / s]),
};

let app;
let target;
function open(plot) {
  app = mount(AiZones, { target, props: { data: plotAt(plot) } });
  flushSync();
}
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  document.body.innerHTML = '<div id="card"></div>';
  target = document.querySelector("#card");
});
afterEach(() => {
  unmount(app);
  vi.restoreAllMocks();
});

const number = (mark, name) => Number(mark.getAttribute(name));
const bands = () => [...target.querySelectorAll("[data-zone]")].map((r) => ({
  zone: r.dataset.zone, x: number(r, "x"), top: number(r, "y"), foot: number(r, "y") + number(r, "height"),
}));
function readAt(clientX) {
  target.querySelector(".hit").dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX, clientY: 100 }));
  flushSync();
  return target.querySelector(".tip")?.textContent.replace(/\s+/g, " ");
}

it("stacks the five zones of each week, Z5 on top, each named beside the newest", () => {
  open(bike);
  expect(bands().map((b) => b.zone)).toEqual(["Z1", "Z2", "Z3", "Z4", "Z5", "Z1", "Z2", "Z3", "Z4", "Z5"]);
  const newest = bands().slice(5);
  newest.slice(1).forEach((band, i) => expect(band.foot).toBeCloseTo(newest[i].top - 1, 3));
  const names = [...target.querySelectorAll(".name")].map((t) => [t.textContent, number(t, "y")]);
  names.forEach(([name, y], i) => {
    expect(name).toBe(newest[i].zone);
    expect(y).toBeGreaterThan(newest[i].top);
    expect(y).toBeLessThan(newest[i].foot + 5);
  });
});

it("reads a week's zones with the lower number first, of two paces the faster", () => {
  open(bike);
  expect(readAt(370)).toMatch(/week of 21 Dec.*Z5 ?264 W and up.*Z4 ?228 to 264 W.*Z3 ?192 to 228 W.*Z2 ?142 to 192 W.*Z1 ?under 142 W/);
  unmount(app);
  open(run);
  expect(readAt(370)).toMatch(/Z5 ?4:20 \/km and faster.*Z4 ?4:20 to 4:40 \/km.*Z2 ?5:00 to 5:30 \/km.*Z1 ?slower than 5:30 \/km/);
});

it("ends the tested line where the test lapsed", () => {
  open(bike);
  const [line] = target.querySelectorAll(".tested");
  expect(target.querySelectorAll(".tested")).toHaveLength(1);
  expect(number(line, "x2")).toBeLessThan(bands()[0].x);
  expect(readAt(60)).toMatch(/Tested FTP ?250 W/);
  expect(readAt(250)).toBeUndefined();
});

it("draws no axis over a range with neither an estimate nor a test in it", () => {
  open({ ...bike, weeks: [], limits: [[], [], [], []], tested: [] });
  expect(target.querySelectorAll(".ytick, [data-zone]")).toHaveLength(0);
});
