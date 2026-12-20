import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import { emptyPlan } from "./fixtures/plan.js";
import { json, navigate } from "./testing.js";

// The screens nothing of Today needs (the Coach, the Plan, the Profile, the Activities list, one activity
// and Stats) load the first time they open, or once the first screen is up and the browser is idle, so
// the app opens on Today without their code (App.svelte's `lazy`). Each mock below records when its
// screen's module is first evaluated. Invented payloads.
const loaded = vi.hoisted(() => []);
vi.mock("./components/PlanPage.svelte", async (original) => { loaded.push("plan"); return original(); });
vi.mock("./components/Profile.svelte", async (original) => { loaded.push("profile"); return original(); });
vi.mock("./components/activity/ActivityIndex.svelte", async (original) => { loaded.push("activities"); return original(); });
vi.mock("./components/activity/ActivityDetail.svelte", async (original) => { loaded.push("activity"); return original(); });
vi.mock("./components/Stats.svelte", async (original) => { loaded.push("stats"); return original(); });
vi.mock("./components/coach/Coach.svelte", async (original) => { loaded.push("coach"); return original(); });

const { default: App } = await import("../App.svelte");
const { signedOut, auth } = await import("./auth.svelte.js");
// The same six screens, mocked afresh for the idle test's fresh module graph.
const SCREENS = {
  plan: "./components/PlanPage.svelte", profile: "./components/Profile.svelte",
  activities: "./components/activity/ActivityIndex.svelte", activity: "./components/activity/ActivityDetail.svelte",
  stats: "./components/Stats.svelte", coach: "./components/coach/Coach.svelte",
};

const identity = { email: "athlete@example.test" };
const ACTIVITY = { key: "1001", sport: "run", title: "Easy run", date: "2026-10-18", duration_min: 40,
                   distance_km: 8.1, load_score: 42, estimated_load: false };
const PAGES = {
  "/me": identity,
  "/api/today": { identity, generated_at: "2026-10-19T09:00:00Z", plan: null, readiness: null },
  "/api/snapshot": { generated_at: "2026-10-19T09:00:00Z", views: {}, profile: {} },
  "/api/plan": emptyPlan(),
  "/api/coach": { messages: [], has_more: false, turn: null },
};

let app;
let target;
let idle;
beforeEach(() => {
  idle = [];
  vi.stubGlobal("requestIdleCallback", vi.fn((run) => idle.push(run)));
  vi.setSystemTime(new Date("2026-10-19T09:00:00Z"));
  document.body.innerHTML = '<div id="app"></div>';
  target = document.querySelector("#app");
  history.replaceState(null, "", "#/today");
  signedOut();
  auth.checked = false;
  // An activity's own page answers 404 here: the test asks only that its screen's code loaded.
  vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(
    url.startsWith("/api/activity/") ? json({ detail: "Not found" }, 404)
      : json(PAGES[url] ?? { activities: [ACTIVITY], weeks: [], items: [] }))));
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the screens Today does not show", () => {
  it("are not loaded to open Today", async () => {
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("No plan yet"));
    expect(loaded).toEqual([]);
  });

  it("each load the first time it opens, and then show", async () => {
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("No plan yet"));
    navigate("coach");
    await vi.waitFor(() => expect(target.textContent).toContain("Ask about your training"));
    expect(loaded).toContain("coach");
    navigate("plan");
    await vi.waitFor(() => expect(loaded).toContain("plan"));
    navigate("profile");
    await vi.waitFor(() => expect(loaded).toContain("profile"));
    navigate("activities");
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(1));
    expect(loaded).not.toContain("activity");
    navigate("activity/1001");
    await vi.waitFor(() => expect(loaded).toContain("activity"));
  });

  it("load once Today is up and the browser is idle, and clear the recovery reload's mark", async () => {
    // From a fresh module graph (the app, its Svelte runtime and freshly mocked screens): the
    // screens the tests above opened would otherwise stay loaded, and pass this for the preload.
    // The screen the test above opened last may still be importing: a reset under that import left
    // its module in the fresh graph, unmocked, so its load here recorded nothing.
    await vi.dynamicImportSettled();
    vi.resetModules();
    loaded.length = 0;
    for (const [name, path] of Object.entries(SCREENS)) {
      vi.doMock(path, async (original) => { loaded.push(name); return original(); });
    }
    const [{ default: FreshApp }, svelte] = await Promise.all([import("../App.svelte"), import("svelte")]);
    sessionStorage.setItem("traen:preload-reload", "1");
    const fresh = svelte.mount(FreshApp, { target });
    try {
      await vi.waitFor(() => expect(idle).toHaveLength(1));
      expect(loaded).toEqual([]);
      idle[0]();
      await vi.waitFor(() => expect(sessionStorage.getItem("traen:preload-reload")).toBeNull());
      expect([...loaded].sort()).toEqual(["activities", "activity", "coach", "plan", "profile", "stats"]);
    } finally {
      await svelte.unmount(fresh);
    }
  });
});
