import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import BestEfforts from "./BestEfforts.svelte";

// The card's plot as /api/stats serves it (traen/pages/dashboard/progress.py), invented speeds.
const run = {
  kind: "best_curve", sport: "run", unit: "m/s",
  curves: [{
    period: "recent", label: "Last 12 weeks", start: "2026-07-07", end: "2026-09-29",
    points: [{ anchor: "5km", x: 5000, value: 4, date: "2026-09-21", activity_key: null }],
  }],
  estimate: [
    { anchor: "5km", x: 5000, value: 5, low: 4, high: 6.25 },
    { anchor: "21.1km", x: 21097.5, value: 4, low: 3.5, high: 4.5 },
  ],
};

let app;
let target;
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  document.body.innerHTML = '<div id="card"></div>';
  target = document.querySelector("#card");
  app = mount(BestEfforts, { target, props: { data: run } });
  flushSync();
});
afterEach(() => {
  unmount(app);
  vi.restoreAllMocks();
});

function readout(mark) {
  target.querySelector(mark).parentElement.dispatchEvent(new MouseEvent("pointerenter"));
  flushSync();
  return target.querySelector(".tip").textContent.replace(/\s+/g, " ");
}

it("reads a run's estimate as a pace and a time, the fastest first", () => {
  expect(readout(".pt.recent")).toMatch(/3:20 \/km, 2:40 to 4:10.*16:40, 13:20 to 20:50/);
});

it("gives the estimate a readout of its own where no recorded effort stands", () => {
  expect(readout(".pt.alone")).toMatch(/21\.1 km · Estimated now.*4:10 \/km, 3:42 to 4:46.*1:27:54, 1:18:08 to 1:40:28/);
});

it("holds a recorded point's link again after a tap on the estimate's own dot", () => {
  const link = target.querySelector(".pt.recent").parentElement;
  const tap = (mark) => {
    mark.dispatchEvent(Object.assign(new MouseEvent("pointerdown", { bubbles: true }), { pointerType: "touch" }));
    mark.dispatchEvent(new MouseEvent("pointerenter"));
    const click = new MouseEvent("click", { bubbles: true, cancelable: true, detail: 1 });
    mark.dispatchEvent(click);
    flushSync();
    return click.defaultPrevented;
  };
  expect(tap(link)).toBe(true);
  tap(target.querySelector(".pt.alone").parentElement);
  expect(tap(link)).toBe(true);
  expect(tap(link)).toBe(false);
});
