import { afterEach, expect, it } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import ZoneDistributionBars from "./ZoneDistributionBars.svelte";

let app = null;
afterEach(() => {
  if (app) unmount(app);
  app = null;
  document.body.innerHTML = "";
});

// Svelte drops the space at the start of an element's text when it mounts (the redesign's capture
// of 2026-12-03 found it on Profile and Plan): a zone's minutes keep the space before their unit.
it("says a zone's minutes with a space before the unit", () => {
  const target = document.createElement("div");
  document.body.appendChild(target);
  app = mount(ZoneDistributionBars, { target, props: { title: "Our zones", zones: { Z1: 12.5, Z2: 0 } } });
  flushSync();
  expect([...target.querySelectorAll(".min")].map((el) => el.textContent)).toEqual(["12.5 min"]);
});
