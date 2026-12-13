import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Heatmap from "./Heatmap.svelte";

// The Consistency card's plot as /api/stats serves it (traen/pages/dashboard/consistency.py, D282): a
// day per cell, its kind beside its load. Synthetic days, two weeks of them.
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
