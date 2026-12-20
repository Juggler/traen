import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import YearOverYear from "./YearOverYear.svelte";

// The card's plot as /api/stats serves it (traen/pages/dashboard/comparison.py): one value per year,
// at the end of each 7-day slot counted from 1 January. Synthetic totals.
const line = (year, current = false) => ({ year, current, values: Array.from({ length: 53 }, (_, i) => i) });
const data = (year) => ({ unit: "h", slot_today: 30, drafted: [], years: [line(year - 1), line(year, true)] });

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
  vi.unstubAllGlobals();
});

// The readout's title under the pointer at `slot` (the plot spans 34 to 364 px for 52 slots).
function titleAt(year, slot) {
  app = mount(YearOverYear, { target, props: { data: data(year) } });
  flushSync();
  target.querySelector(".hit").dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX: (slot / 52) * 330 }));
  flushSync();
  return target.querySelector(".tip .t").textContent;
}

it("names a slot by its days, never as a week number an ISO week would be confused with", () => {
  expect(titleAt(2026, 0)).toBe("1–7 Jan");
  unmount(app);
  expect(titleAt(2026, 4)).toBe("29 Jan – 4 Feb");
});

it("the year's last slot is its last day or two", () => {
  expect(titleAt(2026, 52)).toBe("31 Dec");
  unmount(app);
  expect(titleAt(2024, 52)).toBe("30–31 Dec");
});

it("writes its y-axis ticks with the thousands separator Year by year uses", () => {
  const km = { year: 2026, current: true, values: Array.from({ length: 53 }, (_, i) => i * 250) };
  app = mount(YearOverYear, { target, props: { data: { unit: "km", slot_today: 52, drafted: [], years: [km] } } });
  flushSync();
  const ticks = [...target.querySelectorAll(".ytick")].map((t) => t.textContent);
  expect(ticks).toContain("10,000");
  expect(ticks).not.toContain("10000");
});

it("reads a CTL line as a level in its own unit, never as a running total", () => {
  const ctl = (year, current = false) => ({ year, current, values: Array.from({ length: 53 }, (_, i) => 40 + i / 10) });
  const plot = { unit: "CTL", slot_today: 52, drafted: [], years: [ctl(2025), ctl(2026, true)] };
  app = mount(YearOverYear, { target, props: { data: plot } });
  flushSync();
  expect(target.querySelector("svg").getAttribute("aria-label")).toBe("CTL through the year, one line per year");
  target.querySelector(".hit").dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX: (10 / 52) * 330 }));
  flushSync();
  const rows = [...target.querySelectorAll(".tip .r")].map((r) => r.textContent);
  expect(rows).toEqual(["202541 CTL", "202641 CTL"]);
});
