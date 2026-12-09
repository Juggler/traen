import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Illnesses from "./Illnesses.svelte";
import Trend from "./Trend.svelte";
import { plotAt } from "../../stats/window.js";

// Stats' Illness card and the bands behind a body chart (traen/pages/dashboard/illness.py, D220), on
// made-up illnesses: the list's years, rows and links, and a band named in words, never by its tint alone.
const illnesses = {
  kind: "illnesses",
  years: [{ year: 2026, illnesses: 2, days: 11 }, { year: 2025, illnesses: 1, days: 2 }],
  rows: [
    { id: "i_open", first_day: "2026-09-27", last_day: null, ongoing: true, days: 3, site: "chest" },
    { id: "i_once", first_day: "2026-03-02", last_day: "2026-03-02", ongoing: false, days: 1, site: "stomach" },
    { id: "i_turn", first_day: "2025-12-30", last_day: "2026-01-03", ongoing: false, days: 5, site: "nose and throat" },
    { id: "i_said", first_day: null, last_day: null, ongoing: false, days: null, site: "flu" },
  ],
};

let app;
let target;
beforeEach(() => {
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

// An element's words as a reader hears them: its pieces of text, a space between each.
function text(el) {
  const parts = [];
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) parts.push(walk.currentNode.textContent);
  return parts.join(" ").replace(/\s+/g, " ").trim();
}

it("lists each year with its illnesses and days ill, then its illnesses, each opening its Calendar week", () => {
  app = mount(Illnesses, { target, props: { data: plotAt(illnesses) } });
  flushSync();
  expect([...target.querySelectorAll(".year")].map(text)).toEqual([
    "2026 2 illnesses · 11 days ill", "2025 1 illness · 2 days ill", "Date not stated",
  ]);
  const rows = [...target.querySelectorAll("li")];
  expect(rows.map(text)).toEqual([
    "27 Sep – ongoing Chest 3 days", "2 Mar Stomach 1 day", "30 Dec – 3 Jan Nose and throat 5 days", "Flu",
  ]);
  expect(rows.map((r) => r.querySelector("a")?.getAttribute("href") ?? null)).toEqual([
    "#/calendar/2026-09-21", "#/calendar/2026-03-02", "#/calendar/2025-12-29", null,
  ]);
  // Days ill, never time lost or a burden (E-S199).
  expect(text(target)).not.toMatch(/time lost|burden/i);
});

const trend = {
  kind: "trend", unit: "ms", start: "2026-09-01", end: "2026-09-29", step: "day", sparse: false,
  values: Array.from({ length: 29 }, (_, i) => 50 + (i % 4)), averages: null, baselines: null, days: null,
  illnesses: [{ first: "2026-09-08", last: "2026-09-11" }],
};

it("draws an illness as a band behind the readings, named Ill in the key with its days for a screen reader", () => {
  app = mount(Trend, { target, props: { data: plotAt(trend) } });
  flushSync();
  const band = target.querySelector("rect.ill");
  expect(band).not.toBeNull();
  // Behind every mark: the band comes before the grid and the line.
  expect(band.compareDocumentPosition(target.querySelector("path.bold")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(Number(band.getAttribute("width"))).toBeGreaterThan(40); // four days of 28 over 356 px, and a half each side
  expect(target.querySelector(".illkey").textContent).toBe("Ill: 8–11 Sep");
});

it("names the year of a band from another year than the axis end's, today's", () => {
  const long = { ...trend, start: "2025-09-01", values: Array.from({ length: 394 }, (_, i) => 50 + (i % 4)),
                 illnesses: [{ first: "2025-12-08", last: "2025-12-11" }, { first: "2026-09-08", last: "2026-09-11" }] };
  app = mount(Trend, { target, props: { data: plotAt(long) } });
  flushSync();
  expect(target.querySelector(".illkey").textContent).toBe("Ill: 8–11 Dec 2025, 8–11 Sep");
});

it("names the illness in the readout of a night inside it", () => {
  app = mount(Trend, { target, props: { data: plotAt(trend) } });
  flushSync();
  // 9 September: day 8 of 28 over 36 to 392 px.
  target.querySelector(".hit").dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX: (8 / 28) * 356 }));
  flushSync();
  expect([...target.querySelectorAll(".tip .r")].map(text)).toEqual(["Reading 50 ms", "Ill 8–11 Sep"]);
});

it("has no key and no band with no illness in the range", () => {
  app = mount(Trend, { target, props: { data: plotAt({ ...trend, illnesses: [{ first: "2026-08-01", last: "2026-08-03" }] }) } });
  flushSync();
  expect(target.querySelector("rect.ill")).toBeNull();
  expect(target.querySelector(".illkey")).toBeNull();
});
