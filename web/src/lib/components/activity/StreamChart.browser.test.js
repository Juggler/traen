import { afterEach, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import StreamChart from "./StreamChart.svelte";

// Pointer events carry touch too: the chart listens to them alone, so a touch is read once.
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
