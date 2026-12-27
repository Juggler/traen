import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import AiCurve from "./AiCurve.svelte";
import { plotAt } from "../../stats/window.js";

// The card's plot as /api/stats serves it (traen/pages/dashboard/ai_estimates.py), invented watts.
const line = (anchor, shown, median) => ({ anchor, shown, medians: [median - 4, median], lows: [median - 4, median - 6], highs: [median - 4, median + 6] });
const plot = {
  kind: "ai_curve", sport: "bike", unit: "W", start: "2026-10-01", end: "2026-12-22",
  days: ["2026-12-14", "2026-12-21"], agents: [1, 3],
  lines: [line("5min", false, 320), line("20min", true, 270), line("60min", true, 240)],
  efforts: [
    { date: "2026-12-16", size: "20 min", value: 281, anchor: "20min" },
    { date: "2026-12-05", size: "5 min", value: 330, anchor: "5min" },
    { date: "2026-10-20", size: "30 min", value: 251, anchor: null },
    { date: "2026-11-08", size: "30 min", value: 255, anchor: null },
  ],
};

let app;
let target;
const open = () => {
  app = mount(AiCurve, { target, props: { data: plotAt(plot) } });
  flushSync();
};
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  document.body.innerHTML = '<div id="card"></div>';
  target = document.querySelector("#card");
  open();
});
afterEach(() => {
  unmount(app);
  vi.restoreAllMocks();
});

const drawn = () => [...target.querySelectorAll("[data-line]")].map((g) => g.dataset.line);
const button = (name) => [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === name);
const press = (name) => {
  button(name).click();
  flushSync();
};
function readout(mark) {
  const [clientX, clientY] = ["cx", "cy"].map((at) => Number(mark.getAttribute(at)));
  return readAt(clientX, clientY);
}
function readAt(clientX, clientY) {
  target.querySelector(".hit").dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX, clientY }));
  flushSync();
  return target.querySelector(".tip").textContent.replace(/\s+/g, " ");
}

it("turns lines on and off with their all-out efforts, keeps the choice, and never empties the chart", () => {
  expect(drawn()).toEqual(["20min", "60min"]);
  expect(target.querySelectorAll(".effort")).toHaveLength(1);
  press("5 min");
  expect(drawn()).toEqual(["5min", "20min", "60min"]);
  expect(target.querySelectorAll(".effort")).toHaveLength(2);
  unmount(app); // a range pressed: the card mounts its chart anew
  open();
  expect(drawn()).toEqual(["5min", "20min", "60min"]);
  for (const name of ["5 min", "60 min", "20 min"]) press(name);
  expect(drawn()).toEqual(["20min"]);
  expect(button("20 min").getAttribute("aria-pressed")).toBe("true");
  press("60 min");
});

it("sets an effort beside the estimate from before it, and names the newest between two lines", () => {
  expect(readout(target.querySelector(".effort"))).toMatch(/20 min all out.*281 W.*AI, 20 min.*266 W/);
  expect(target.querySelector(".between").textContent).toBe("Not drawn, between two lines: 30 min all out at 255 W, 8 Nov 2026, and 1 more");
  expect(button("5 min").getAttribute("aria-label")).toBe("5 min, with an all-out effort");
});

it("reads a week with how far its agents stand apart", () => {
  expect(readAt(345, 100)).toMatch(/21 Dec · 3 agents.*20 min.*270 W, 264 to 276.*60 min.*240 W/);
  expect(readAt(300, 299)).toMatch(/14 Dec · 1 agent.*20 min.*266 W.*60 min.*236 W$/);
});

it("draws a dot for nothing but what was done, and no band where one agent looked alone", () => {
  expect(target.querySelectorAll("svg[role=img] circle")).toHaveLength(1);
  const [band] = target.querySelectorAll('[data-line="20min"] .band');
  expect(band.getAttribute("d").match(/,/g)).toHaveLength(4); // the newest week alone: a short box
});
