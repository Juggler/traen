import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import { emptyPlan } from "./fixtures/plan.js";
import { json, navigate } from "./testing.js";

// A screen whose code loads when it first opens reads its own page before the dashboard state, as it
// did when it was in the opening chunk: the "Plan updated" push opens #/plan cold. Each screen's code
// takes 200 ms here (a slow network). Invented payloads.
vi.mock("./components/PlanPage.svelte", async (original) => { await new Promise((r) => setTimeout(r, 200)); return original(); });
vi.mock("./components/activity/ActivityIndex.svelte", async (original) => { await new Promise((r) => setTimeout(r, 200)); return original(); });
const profileCode = vi.hoisted(() => ({ landed: false }));
vi.mock("./components/profileScreens.js", async (original) => {
  await new Promise((r) => setTimeout(r, 200));
  profileCode.landed = true;
  return original();
});

const { default: App } = await import("../App.svelte");
const { signedOut, auth } = await import("./auth.svelte.js");
const { refresh, refreshNow } = await import("./refresh.svelte.js");

const identity = { email: "athlete@example.test" };
const PAGES = {
  "/me": identity,
  "/api/today": { identity, generated_at: "2026-10-19T09:00:00Z", plan: null, readiness: null },
  "/api/plan": emptyPlan(),
  "/api/state": { comments: {}, due_questions: [], timers: {} },
  "/api/snapshot": { generated_at: "2026-10-19T09:00:00Z", views: {}, profile: {} },
};
let app;
let target;
let log;
let answer;
const reads = () => log.filter((u) => u.startsWith("/api/") && u !== "/api/seen");
beforeEach(() => {
  log = [];
  answer = (url) => json(PAGES[url] ?? { activities: [], weeks: [], items: [] });
  document.body.innerHTML = '<div id="app"></div>';
  target = document.querySelector("#app");
  history.replaceState(null, "", "#/today");
  signedOut();
  auth.checked = false;
  vi.stubGlobal("requestIdleCallback", vi.fn(() => 1));
  vi.stubGlobal("fetch", vi.fn((url) => { log.push(url.split("?")[0]); return Promise.resolve(answer(url.split("?")[0])); }));
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("a screen whose code loads on first open", () => {
  it("reads its own page before the state on a cold open of #/plan", async () => {
    history.replaceState(null, "", "#/plan");
    app = mount(App, { target });
    await vi.waitFor(() => expect(reads()).toContain("/api/state"), { timeout: 2000 });
    expect(reads()).toEqual(["/api/plan", "/api/state"]);
  });

  it("reports its own read to a refresh asked while its code downloads", async () => {
    answer = (url) => (url === "/api/activities" ? json({ detail: "boom" }, 500) : json(PAGES[url] ?? {}));
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("No plan yet"));
    navigate("activities");
    const before = refresh.lastAt - 1;
    refresh.lastAt = before;
    await refreshNow();
    // The list's read failed, so the refresh did not finish: its time stays the one before it.
    expect(reads()).toContain("/api/activities");
    expect(refresh.lastAt).toBe(before);
  });

  it("marks the Profile's first content only once its code has rendered it", async () => {
    const measure = vi.fn();
    vi.stubGlobal("performance", { now: () => Date.now(), mark: vi.fn(), measure });
    const firstContent = () => measure.mock.calls.filter(([name]) => name === "traen:profile:navigation-to-first-content");
    history.replaceState(null, "", "#/profile");
    app = mount(App, { target });
    await vi.waitFor(() => expect(reads()).toContain("/api/snapshot"));
    await new Promise((r) => setTimeout(r, 50));
    expect(profileCode.landed).toBe(false);
    expect(firstContent()).toEqual([]);
    await vi.waitFor(() => expect(firstContent()).toHaveLength(1), { timeout: 2000 });
    expect(profileCode.landed).toBe(true);
  });
});

describe("a wide Today's read of Stats' snapshot", () => {
  // A window wide enough for Today's Stats cards (desk.js), with a plan to show them beside.
  const wide = () => vi.stubGlobal("matchMedia", vi.fn((query) => ({
    matches: query.includes("min-width"), media: query, addEventListener() {}, removeEventListener() {},
  })));
  const week = { iso_week: "2026-W43", start_date: "2026-10-19", end_date: "2026-10-25", notes: null, role: null,
                 commitments: [], unplanned: [], sessions: [], rollup: { session_count: 0, key_count: 0 } };
  const today = { identity, generated_at: "2026-10-19T09:00:00Z", readiness: null, has_plan: false,
                  plan: { today: "2026-10-19", current_week: "2026-W43", available_weeks: ["2026-W43"], weeks: [week] } };

  it("that failed is read again when Stats opens, not shown as Stats' own error", async () => {
    // The review of D284: the failed read was kept as settled, and Stats showed its error with no read.
    wide();
    let failing = true;
    answer = (url) => (url === "/api/today" ? json(today)
      : url === "/api/snapshot" && failing ? json({ detail: "down" }, 503) : json(PAGES[url] ?? { activities: [] }));
    const snapshots = () => reads().filter((u) => u === "/api/snapshot").length;
    app = mount(App, { target });
    // The read and its one retry (api.js) both fail; then Today leaves its charts out.
    await vi.waitFor(() => expect(snapshots()).toBe(2), { timeout: 4000 });
    await vi.waitFor(() => expect(target.querySelector(".page.desk")).toBeTruthy());
    await new Promise((r) => setTimeout(r, 50));
    failing = false;
    refresh.lastAt = Date.now();  // a refresh just ran, so opening Stats asks none
    navigate("stats");
    await vi.waitFor(() => expect(snapshots()).toBe(3), { timeout: 2000 });
    await vi.waitFor(() => expect(target.textContent).not.toContain("Try again"));
  });
});
