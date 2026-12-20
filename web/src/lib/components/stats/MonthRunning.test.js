import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import MonthRunning from "./MonthRunning.svelte";

// The Coach cost card's plot as /api/snapshot serves it (traen/app/coach_cost.py): the month's total at the end
// of each day, None after today. Invented amounts.
const december = {
  kind: "month_running", unit: "USD", month: "2026-12-01", today: "2026-12-20",
  values: [...Array(19).fill(0.75), 5.12, ...Array(11).fill(null)],
};

let app;
let target;
beforeEach(() => {
  // jsdom lays nothing out: the plot's frame measures 400 x 300, and the hit area starts at 0.
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  document.body.innerHTML = '<div id="card"></div>';
  target = document.querySelector("#card");
});
afterEach(() => {
  if (app) unmount(app);
  app = null;
  vi.restoreAllMocks();
});

function draw(data) {
  app = mount(MonthRunning, { target, props: { data } });
  flushSync();
}

it("stops at today, its total the one highlight, with a today line", () => {
  draw(december);
  expect(target.querySelectorAll(".end-dot")).toHaveLength(1);
  expect(target.querySelectorAll(".today")).toHaveLength(1);
  expect([...target.querySelectorAll(".xtick")].map((t) => t.textContent)).toContain("Today");
  expect([...target.querySelectorAll(".ytick")].map((t) => t.textContent)).toContain("$0");
});

it("reads a day's spend and the month's total to it, and nothing after today", () => {
  draw(december);
  const at = (day) => {
    // The days span 34 to 388 px; the hit area starts at 0, so a day's x is offset by the left pad.
    target.querySelector(".hit").dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX: (day / 31) * 354 }));
    flushSync();
    return target.querySelector(".tip")?.textContent ?? null;
  };
  const twentieth = at(20);
  expect(twentieth).toContain("Sun 20 Dec");
  expect(twentieth).toContain("$4.37");
  expect(twentieth).toContain("$5.12");
  expect(at(28)).toContain("Sun 20 Dec"); // past today the readout holds today's
});

it("an ended month runs to its last day, with no today line", () => {
  draw({ ...december, month: "2026-11-01", today: null, values: Array(30).fill(3.75) });
  expect(target.querySelectorAll(".today")).toHaveLength(0);
  expect([...target.querySelectorAll(".xtick")].map((t) => t.textContent)).toContain("1 Nov");
  expect(target.querySelectorAll(".end-dot")).toHaveLength(1);
});
