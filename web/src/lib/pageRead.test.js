import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import CalendarPage from "./components/CalendarPage.svelte";
import PlanPage from "./components/PlanPage.svelte";
import SessionPage from "./components/SessionPage.svelte";
import { auth } from "./auth.svelte.js";
import { showWeek } from "./weekNav.svelte.js";
import { emptyPlan } from "./fixtures/plan.js";
import { json } from "./testing.js";

// A screen's own read through the one page-read helper (pageRead.svelte.js): a failed read's error
// card goes as the next read starts on the Calendar and the Plan, and stays, saying it is trying
// again, until the next read lands on a session. Invented payloads.
const WEEK = { iso_week: "2026-W43", start_date: "2026-10-19", end_date: "2026-10-25", notes: null, role: null,
               sessions: [], commitments: [], unplanned: [], rollup: { session_count: 0, key_count: 0 } };
const SESSION = { id: "s_open", date: "2026-10-19", sport: "run", title: "Easy run", status: "today",
                  duration_min: 45, structure: { kind: "endurance", steps: [] }, equipment: [] };
const PAGES = {
  "/api/plan/weeks": { today: "2026-10-21", current_week: WEEK.iso_week, available_weeks: [WEEK.iso_week], weeks: [WEEK] },
  "/api/plan": emptyPlan(),
  "/api/plan/sessions/s_open": SESSION,
};
const alert = () => target.querySelector('[role="alert"]');

let app;
let target;
let release;
// The first read fails; each later one waits for `release()`.
const failThenHold = (path) => {
  let calls = 0;
  release = null;
  vi.stubGlobal("fetch", vi.fn(() => {
    calls += 1;
    if (calls === 1) return Promise.resolve(json({ detail: "boom" }, 500));
    return new Promise((resolve) => { release = () => resolve(json(PAGES[path])); });
  }));
};
beforeEach(() => {
  auth.email = "athlete@example.test"; auth.checked = true;
  showWeek(null);
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe.each([
  ["the Calendar", CalendarPage, "/api/plan/weeks"],
  ["the Plan screen", PlanPage, "/api/plan"],
])("%s's read", (_, Page, path) => {
  it("clears its error card as a retry starts, and shows the page when it lands", async () => {
    failThenHold(path);
    app = mount(Page, { target });
    await vi.waitFor(() => expect(alert()).not.toBeNull());
    alert().querySelector("button").click();
    flushSync();
    await vi.waitFor(() => expect(release).toBeTypeOf("function"));
    expect(alert()).toBeNull();
    expect(target.querySelector(".skel")).not.toBeNull();
    release();
    await vi.waitFor(() => expect(target.querySelector(".skel")).toBeNull());
    expect(alert()).toBeNull();
    expect(fetch.mock.calls.every(([url]) => url.startsWith(path))).toBe(true);
  });
});

describe("the Calendar", () => {
  it("does not say another week is the one that failed while it loads", async () => {
    failThenHold("/api/plan/weeks");
    app = mount(CalendarPage, { target });
    await vi.waitFor(() => expect(alert()?.textContent).toContain("Couldn’t load this week"));
    showWeek("2026-10-26");
    flushSync();
    await vi.waitFor(() => expect(release).toBeTypeOf("function"));
    expect(alert()).toBeNull();
    expect(target.querySelector(".skel")).not.toBeNull();
  });
});

describe("a session's read", () => {
  it("keeps its error card and the way back, trying again, until the retry lands", async () => {
    failThenHold("/api/plan/sessions/s_open");
    app = mount(SessionPage, { target, props: { id: "s_open", onback: () => {} } });
    await vi.waitFor(() => expect(alert()).not.toBeNull());
    alert().querySelector("button").click();
    flushSync();
    await vi.waitFor(() => expect(release).toBeTypeOf("function"));
    expect(alert()?.textContent).toContain("Trying again…");
    release();
    await vi.waitFor(() => expect(alert()).toBeNull());
    expect(target.textContent).toContain("Easy run");
  });
});
