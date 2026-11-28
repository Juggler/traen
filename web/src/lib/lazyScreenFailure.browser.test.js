import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import { emptyPlan } from "./fixtures/plan.js";
import { json, navigate } from "./testing.js";

// A screen whose code loads when it first opens (App.svelte's `lazy`) and cannot load it: a deploy
// replaced the chunk after the recovery reload, or the network dropped. The screen shows the error
// card, whose "Try again" reloads the page, never a blank body. Invented payloads.
const { chunkFailed } = vi.hoisted(() => ({
  chunkFailed: () => { throw new TypeError("Failed to fetch dynamically imported module"); },
}));
vi.mock("./components/PlanPage.svelte", chunkFailed);
vi.mock("./components/profileScreens.js", chunkFailed);
vi.mock("./components/activity/ActivityIndex.svelte", chunkFailed);
vi.mock("./components/activity/ActivityDetail.svelte", chunkFailed);
vi.mock("./components/Stats.svelte", chunkFailed);
const reloads = vi.hoisted(() => ({ count: 0 }));
vi.mock("./preloadRecovery.js", async (original) => ({
  ...(await original()), reloadWhenOnline: () => { reloads.count += 1; },
}));

const { default: App } = await import("../App.svelte");
const { signedOut, auth } = await import("./auth.svelte.js");

const identity = { email: "athlete@example.test" };
const PAGES = {
  "/api/snapshot": { generated_at: "2026-10-19T09:00:00Z", views: {}, profile: {} },
  "/me": identity,
  "/api/today": { identity, generated_at: "2026-10-19T09:00:00Z", plan: null, readiness: null },
  "/api/plan": emptyPlan(),
};

let app;
let target;
let unhandled;
const onUnhandled = (reason) => { unhandled.push(String(reason)); };
beforeEach(() => {
  unhandled = [];
  reloads.count = 0;
  document.body.innerHTML = '<div id="app"></div>';
  target = document.querySelector("#app");
  history.replaceState(null, "", "#/today");
  signedOut();
  auth.checked = false;
  vi.stubGlobal("requestIdleCallback", vi.fn(() => 1));
  vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(
    PAGES[url] ?? { activities: [], weeks: [], items: [] }))));
  process.on("unhandledRejection", onUnhandled);
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
  process.off("unhandledRejection", onUnhandled);
});

describe("a screen whose code cannot load", () => {
  it.each(["plan", "profile", "activities", "activity/1001", "stats"])("#/%s shows the error card, and its retry reloads", async (route) => {
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("No plan yet"));
    navigate(route);
    await vi.waitFor(() => expect(target.querySelector('[role="alert"]')?.textContent).toContain("Couldn’t load this screen"));
    expect(target.querySelector('[role="alert"]').textContent).toContain("Check your connection and try again.");
    target.querySelector('[role="alert"] button').click();
    await vi.waitFor(() => expect(target.querySelector('[role="alert"] button').textContent).toContain("Trying again…"));
    expect(reloads.count).toBe(1);
    expect(unhandled).toEqual([]);
  });

  it("shows the card on a cold open of the screen too", async () => {
    history.replaceState(null, "", "#/plan");
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.querySelector('[role="alert"]')?.textContent).toContain("Couldn’t load this screen"));
    expect(unhandled).toEqual([]);
  });
});
