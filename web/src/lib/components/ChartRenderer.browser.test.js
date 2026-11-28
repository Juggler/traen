import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import ChartRenderer from "./ChartRenderer.svelte";

// A chart's code taken for the page's reload (preloadRecovery.js) resolves undefined; an import a test
// can mock always resolves a module, so this one comes without its component.
vi.mock("./stats/Bests.svelte", () => ({ default: undefined }));

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="card"></div>';
  target = document.querySelector("#card");
});
afterEach(() => { if (app) unmount(app); app = null; });

describe("a chart whose code resolved empty", () => {
  it("holds its place, with no error and nothing thrown", async () => {
    app = mount(ChartRenderer, { target, props: { plot: { kind: "bests" } } });
    await import("./stats/Bests.svelte");
    await new Promise((settled) => setTimeout(settled, 0));
    flushSync();
    expect(target.querySelector(".loading[aria-busy='true']")).not.toBeNull();
    expect(target.querySelector("[role='alert']")).toBeNull();
  });
});
