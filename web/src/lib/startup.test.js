import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import App from "../App.svelte";
import SessionPage from "./components/SessionPage.svelte";
import CalendarPage from "./components/CalendarPage.svelte";
import { acceptIdentity, auth, signedOut } from "./auth.svelte.js";
import { interactions } from "./interactions.svelte.js";
import { showWeek } from "./weekNav.svelte.js";
import { sync } from "./sync.svelte.js";
import { isRunning, refreshNow, setRefreshHandler } from "./refresh.svelte.js";
import { activityStore } from "./activity.svelte.js";
import { json, navigate } from "./testing.js";
import { SNAPSHOT_SCHEMA } from "./schemaReload.js";

// Stats is a lazy screen: the first test in a run to open it waits for its chunk, which a cold CI
// runner's test server transforms on demand in over a second (the default wait); both tests that
// open it first failed so on PR 81 while every later one passed. Waiting longer changes no assertion.
const STATS_CHUNK = { timeout: 5000 };

const identity = { email: "athlete@example.test" };
const full = {
  id: "s_open", date: "2026-10-19", sport: "run", title: "Full session detail", status: "today",
  duration_min: 45, structure: { kind: "endurance", steps: [] }, equipment: [],
};
const snapshot = { generated_at: "2026-10-19T09:00:00Z", views: {}, profile: {} };
const defer = () => { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; };
const requests = (path) => fetch.mock.calls.filter(([url]) => url === path).length;
const timing = (name, route) => performance.measure.mock.calls.find(([entry, options]) =>
  entry === name && (!route || options.detail?.route === route))?.[1];
let app;
let target;

beforeEach(() => {
  vi.setSystemTime(new Date("2026-10-19T09:00:00Z"));
  document.body.innerHTML = '<div id="app"></div>';
  target = document.querySelector("#app");
  history.replaceState(null, "", "#/today");
  signedOut();
  auth.checked = false;
  interactions.planVersion = 0;
  interactions.completions = {};
  activityStore.byKey = {}; activityStore.index = []; activityStore.indexLimit = 0;
  activityStore.error = null; activityStore.loading = false;
  sync.completedAt = null;
  showWeek(null);
  vi.stubGlobal("performance", { now: () => Date.now(), mark: vi.fn(), measure: vi.fn() });
  vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(url === "/me" ? identity :
    url === "/api/today" ? { identity, generated_at: "2026-10-19T09:00:00Z", plan: null, readiness: null } :
    url === "/api/snapshot" ? snapshot :
    url.startsWith("/api/plan/sessions/") ? full : { weeks: [], items: [], activities: [] }))));
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  setRefreshHandler(null);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("mounted startup routes", () => {
  it("opens Today directly and paints a neutral shell while it waits", async () => {
    const gate = defer();
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/today" ? gate.promise : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(["/api/today"]);
    expect(target.textContent).toContain("Traen");
    expect(target.textContent).not.toContain("Sign in with Google");
    expect(performance.mark).not.toHaveBeenCalledWith("traen:today:usable");
    gate.resolve(json({ identity, generated_at: "2026-10-19T09:00:00Z", plan: null, readiness: null }));
    await vi.waitFor(() => expect(target.textContent).toContain("No plan yet"));
    await vi.waitFor(() => expect(performance.mark).toHaveBeenCalledWith("traen:today:usable"));
    expect(fetch.mock.calls.some(([url]) => url === "/me")).toBe(false);
    // The check-ins ride the dashboard state: one read, and no inbox read of their own.
    await vi.waitFor(() => expect(requests("/api/state")).toBe(1));
    expect(requests("/api/inbox")).toBe(0);
    expect(requests("/api/today")).toBe(1);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it.each(["session/s_open", "calendar/2026-10-19"])("opens %s even when Today fails", async (route) => {
    history.replaceState(null, "", `#/${route}`);
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/today"
      ? Promise.resolve(json({ identity, error: "Today failed" }, 500)) : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain(route.startsWith("session") ? "Full session detail" : "Nothing is planned for this week"));
    expect(target.textContent).not.toContain("Today failed");
    expect(requests("/api/today")).toBe(0);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it("retries identity after both Today and its account recovery fail to connect", async () => {
    let online = false;
    const gate = defer();
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => {
      if (!online && ["/api/today", "/me"].includes(url)) return Promise.reject(new TypeError("Failed to fetch"));
      return url === "/api/today" ? gate.promise : fallback(url, options);
    }));
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("Couldn’t load your account"), { timeout: 3000 });
    expect(requests("/api/today")).toBe(2); // one bounded transport retry per request
    expect(requests("/me")).toBe(2);
    online = true;
    [...target.querySelectorAll("button")].find((button) => button.textContent.trim() === "Try again").click();
    await vi.waitFor(() => expect(requests("/api/today")).toBe(3));
    expect(target.textContent).not.toContain("Sign in with Google");
    gate.resolve(json({ identity, generated_at: "2026-10-19T09:00:00Z", plan: null, readiness: null }));
    await vi.waitFor(() => expect(target.textContent).toContain("No plan yet"));
    expect(auth.email).toBe(identity.email);
    expect(requests("/api/today")).toBe(3);
    expect(requests("/me")).toBe(2);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it.each([
    ["session/s_old", "session/s_new", "/api/plan/sessions/s_old", "/api/plan/sessions/s_new", full, { ...full, id: "s_new", title: "Selected session detail" }, "Selected session detail"],
    ["calendar/2026-10-19", "calendar/2026-10-26", "/api/plan/weeks?weeks=2026-W43", "/api/plan/weeks?weeks=2026-W44", { weeks: [] }, {
      today: "2026-10-19", weeks: [{ iso_week: "2026-W44", start_date: "2026-10-26", end_date: "2026-11-01", sessions: [], notes: "Selected week detail" }],
    }, "Selected week detail"],
  ])("waits for the selected primary read after navigating %s to %s", async (from, to, firstPath, secondPath, firstPayload, secondPayload, content) => {
    navigate(from);
    const first = defer();
    const second = defer();
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === firstPath ? first.promise
      : url === secondPath ? second.promise : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(requests(firstPath)).toBe(1));
    navigate(to);
    await vi.waitFor(() => expect(requests(secondPath)).toBe(1));
    first.resolve(json(firstPayload));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(requests("/api/state")).toBe(0);
    second.resolve(json(secondPayload));
    await vi.waitFor(() => expect(target.textContent).toContain(content));
    await vi.waitFor(() => expect(requests("/api/state")).toBe(1));
    expect(requests(secondPath)).toBe(1);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it("does not render a late session response after sign-out", async () => {
    acceptIdentity(identity);
    const gate = defer();
    vi.stubGlobal("fetch", vi.fn(() => gate.promise));
    app = mount(SessionPage, { target, props: { id: "s_open" } });
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    signedOut();
    gate.resolve(json(full));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(target.textContent).not.toContain("Full session detail");
  });

  it("reloads the opened session after completion, preserving its full detail", async () => {
    navigate("session/s_open");
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("Full session detail"));
    const count = () => fetch.mock.calls.filter(([url]) => url === "/api/plan/sessions/s_open").length;
    const before = count();
    interactions.planVersion += 1;
    await vi.waitFor(() => expect(count()).toBe(before + 1));
    await vi.waitFor(() => expect(isRunning()).toBe(false));
    expect(count()).toBe(before + 1);
    expect(target.textContent).toContain("Full session detail");
    expect(fetch.mock.calls.some(([url]) => url === "/api/today")).toBe(false);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it("opens full detail from a summary and re-reads it after a sync refresh", async () => {
    const fallback = fetch;
    const summary = { ...full, title: "Summary hero", structure: undefined, preview: { steps: [] } };
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/today" ? Promise.resolve(json({
      identity, generated_at: "2026-10-19T09:00:00Z", readiness: null,
      plan: { today: "2026-10-19", current_week: "2026-W43", available_weeks: ["2026-W43"], weeks: [{
        iso_week: "2026-W43", start_date: "2026-10-19", end_date: "2026-10-25", sessions: [summary],
        rollup: { session_count: 1, key_count: 0 },
      }] },
    })) : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("Summary hero"));
    await vi.waitFor(() => expect(timing("traen:today:navigation-to-fresh-detail")).toBeDefined());
    const todayNavigation = timing("traen:today:navigation-to-fresh-detail").detail.navigation;
    const open = target.querySelector('button.tile[data-session="s_open"]');
    open.click();
    await vi.waitFor(() => expect(target.textContent).toContain("Full session detail"));
    expect(target.textContent).not.toContain("Summary hero");
    await vi.waitFor(() => expect(timing("traen:session:navigation-to-fresh-detail")).toBeDefined());
    const request = timing("traen:api:request-duration", "/api/plan/sessions/{session_id}");
    const first = timing("traen:session:navigation-to-first-content");
    const fresh = timing("traen:session:navigation-to-fresh-detail");
    expect(request.detail.navigation).toBe(first.detail.navigation);
    expect(request.detail.navigation).toBe(fresh.detail.navigation);
    expect(request.detail.navigation).not.toBe(todayNavigation);
    const count = () => fetch.mock.calls.filter(([url]) => url === "/api/plan/sessions/s_open").length;
    const before = count();
    sync.completedAt = Date.now();
    await vi.waitFor(() => expect(count()).toBe(before + 1));
    await vi.waitFor(() => expect(isRunning()).toBe(false));
    expect(count()).toBe(before + 1);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it("loads a snapshot exactly once when Today navigates to Stats", async () => {
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("No plan yet"));
    expect(requests("/api/snapshot")).toBe(0);
    navigate("stats");
    await vi.waitFor(() => expect(target.querySelector(".stats")).not.toBeNull(), STATS_CHUNK);
    navigate("stats");
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(requests("/api/snapshot")).toBe(1);
    expect(requests("/api/today")).toBe(1);
  });

  it("shares a Stats startup flight and serializes a refresh requested during it", async () => {
    navigate("stats");
    const first = defer();
    const second = defer();
    const fallback = fetch;
    let snapshots = 0;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/snapshot"
      ? (++snapshots === 1 ? first.promise : second.promise) : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(snapshots).toBe(1));
    const refreshing = refreshNow();
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(snapshots).toBe(1);
    first.resolve(json(snapshot));
    await vi.waitFor(() => expect(snapshots).toBe(2));
    // The first payload predates the invalidation and must never be published.
    expect(target.querySelector(".stats")).toBeNull();
    second.resolve(json(snapshot));
    await refreshing;
    await vi.waitFor(() => expect(target.querySelector(".stats")).not.toBeNull(), STATS_CHUNK);
    expect(snapshots).toBe(2);
    expect(requests("/api/today")).toBe(0);
  });

  it("keeps offscreen Stats invalidated until entry and times held content separately from fresh data", async () => {
    navigate("stats");
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.querySelector(".stats")).not.toBeNull());
    navigate("today");
    await vi.waitFor(() => expect(target.textContent).toContain("No plan yet"));
    await refreshNow();
    expect(requests("/api/snapshot")).toBe(1);
    const gate = defer();
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/snapshot" ? gate.promise : fallback(url, options)));
    performance.measure.mockClear();
    navigate("stats");
    await vi.waitFor(() => expect(performance.measure).toHaveBeenCalledWith(
      "traen:stats:navigation-to-first-content", expect.any(Object)));
    expect(performance.measure).not.toHaveBeenCalledWith("traen:stats:navigation-to-fresh-detail", expect.any(Object));
    gate.resolve(json(snapshot));
    await vi.waitFor(() => expect(performance.measure).toHaveBeenCalledWith(
      "traen:stats:navigation-to-fresh-detail", expect.any(Object)));
    expect(requests("/api/snapshot")).toBe(1);
  });

  it("does not start a queued snapshot after leaving Stats for a session", async () => {
    navigate("stats");
    const gate = defer();
    const fallback = fetch;
    let snapshots = 0;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/snapshot"
      ? (++snapshots === 1 ? gate.promise : Promise.resolve(json(snapshot))) : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(snapshots).toBe(1));
    const refreshing = refreshNow();
    navigate("session/s_open");
    await vi.waitFor(() => expect(target.textContent).toContain("Full session detail"));
    gate.resolve(json(snapshot));
    await refreshing;
    expect(snapshots).toBe(1);
    navigate("stats");
    await vi.waitFor(() => expect(target.querySelector(".stats")).not.toBeNull());
    expect(snapshots).toBe(2);
  });

  it("holds Stats' skeleton on a snapshot of the old shape, without a throw, and draws the next one", async () => {
    const errors = [];
    const onError = (event) => errors.push(event.message);
    window.addEventListener("error", onError);
    navigate("stats");
    const old = { ...snapshot, views: { "load.weekly": { takeaway: "Old.", coverage: "", data: { kind: "weekly_load", weeks: [] } } } };
    const fallback = fetch;
    let snapshots = 0;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/snapshot"
      ? Promise.resolve(json(++snapshots === 1 ? old : snapshot)) : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(snapshots).toBe(1));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(target.querySelector(".skel")).not.toBeNull();
    expect(target.querySelector(".stats")).toBeNull();
    await refreshNow();
    await vi.waitFor(() => expect(target.querySelector(".stats")).not.toBeNull());
    window.removeEventListener("error", onError);
    expect(errors).toEqual([]);
  });

  it("reloads the tab once for a snapshot of a newer schema, then draws what it is given", async () => {
    // A tab that kept its bundle through a deploy (WP24): the reload is asked for once, and marked in the
    // tab, so a server ahead of a cached bundle never loops it (`reloadForNewerSchema`). jsdom answers the
    // reload with a "Not implemented: navigation" line and stays on the page.
    const newer = { ...snapshot, schema_version: SNAPSHOT_SCHEMA + 1 };
    const key = `traen:schema-reload:${SNAPSHOT_SCHEMA + 1}`;
    sessionStorage.removeItem(key);
    navigate("stats");
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/snapshot" ? Promise.resolve(json(newer))
      : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(sessionStorage.getItem(key)).toBe("1"));
    expect(target.querySelector(".stats")).toBeNull();
    await refreshNow();
    await vi.waitFor(() => expect(target.querySelector(".stats")).not.toBeNull(), STATS_CHUNK);
    sessionStorage.removeItem(key);
  });

  it("refreshes visible session detail before a slow auxiliary read", async () => {
    navigate("session/s_open");
    app = mount(App, { target });
    await vi.waitFor(() => expect(requests("/api/state")).toBe(1));
    const state = defer();
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/state" ? state.promise
      : url === "/api/plan/sessions/s_open" ? Promise.resolve(json({ ...full, title: "Fresh visible detail" }))
      : fallback(url, options)));
    const refreshing = refreshNow();
    await vi.waitFor(() => expect(target.textContent).toContain("Fresh visible detail"));
    expect(isRunning()).toBe(true);
    expect(fetch.mock.calls.map(([url]) => url).slice(0, 2)).toEqual(["/api/plan/sessions/s_open", "/api/state"]);
    state.resolve(json({}));
    await refreshing;
    expect(requests("/api/plan/sessions/s_open")).toBe(1);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it.each([
    ["session/s_open", "/api/plan/sessions/s_open", full, "Full session detail"],
    ["calendar/2026-10-19", "/api/plan/weeks?weeks=2026-W43", { weeks: [] }, "Nothing is planned for this week"],
    ["activity/a_open", "/api/activity/a_open", { key: "a_open", sport: "run", date: "2026-10-19", linkage: { title: "Full activity detail" } }, "Full activity detail"],
    ["activities", "/api/activities?limit=120", { activities: [] }, "No activities recorded for this sport"],
  ])("serializes a refresh during the initial %s detail read", async (route, path, payload, content) => {
    navigate(route);
    const first = defer();
    const second = defer();
    const fallback = fetch;
    let reads = 0;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === path
      ? (++reads === 1 ? first.promise : second.promise) : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(reads).toBe(1));
    const refreshing = refreshNow();
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(reads).toBe(1);
    first.resolve(json(payload));
    await vi.waitFor(() => expect(reads).toBe(2));
    expect(target.textContent).not.toContain(content);
    second.resolve(json(payload));
    await refreshing;
    await vi.waitFor(() => expect(target.textContent).toContain(content));
    expect(reads).toBe(2);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it("leaves a failed Today read to open independent session detail", async () => {
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/today"
      ? Promise.resolve(json({ identity, error: "Today unavailable" }, 500)) : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("Today unavailable"));
    navigate("session/s_open");
    await vi.waitFor(() => expect(target.textContent).toContain("Full session detail"));
    expect(target.textContent).not.toContain("Today unavailable");
    expect(requests("/api/today")).toBe(1);
    expect(requests("/api/snapshot")).toBe(0);
  });

  it("does not publish a snapshot or queue profile reads after signing out", async () => {
    navigate("profile");
    const gate = defer();
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/snapshot" ? gate.promise : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(requests("/api/snapshot")).toBe(1));
    signedOut();
    gate.resolve(json(snapshot));
    await vi.waitFor(() => expect(target.textContent).toContain("Sign in with Google"));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(requests("/api/snapshot")).toBe(1);
    expect(requests("/api/today")).toBe(0);
    expect(target.querySelector(".stats")).toBeNull();
  });

  it("records first content and fresh session detail with the request correlation id", async () => {
    navigate("session/s_open");
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, options) => url === "/api/plan/sessions/s_open"
      ? Promise.resolve(new Response(JSON.stringify(full), { headers: { "x-request-id": "abcdef123456" } }))
      : fallback(url, options)));
    app = mount(App, { target });
    await vi.waitFor(() => expect(performance.measure).toHaveBeenCalledWith(
      "traen:session:navigation-to-fresh-detail", expect.any(Object)));
    expect(performance.measure).toHaveBeenCalledWith("traen:session:navigation-to-first-content", expect.any(Object));
    expect(performance.measure).toHaveBeenCalledWith("traen:api:request-duration", expect.objectContaining({
      detail: expect.objectContaining({ route: "/api/plan/sessions/{session_id}", request_id: "abcdef123456", status: 200 }),
    }));
    const request = timing("traen:api:request-duration", "/api/plan/sessions/{session_id}");
    expect(request.detail.navigation).toEqual(expect.any(Number));
    expect(request.detail.navigation).toBe(timing("traen:session:navigation-to-first-content").detail.navigation);
    expect(request.detail.navigation).toBe(timing("traen:session:navigation-to-fresh-detail").detail.navigation);
    expect(JSON.stringify(performance.measure.mock.calls)).not.toContain("s_open");
    expect(JSON.stringify(performance.measure.mock.calls)).not.toContain(identity.email);
  });

  it("loads only the newly selected Calendar week and ignores an older late response", async () => {
    acceptIdentity(identity);
    showWeek("2026-10-19");
    const old = defer();
    vi.stubGlobal("fetch", vi.fn((url) => url.includes("W43") ? old.promise : Promise.resolve(json({
      today: "2026-10-19", available_weeks: ["2026-W43", "2026-W44"], weeks: [{
        iso_week: "2026-W44", start_date: "2026-10-26", end_date: "2026-11-01", sessions: [], notes: "Selected week note",
      }],
    }))));
    app = mount(CalendarPage, { target });
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    showWeek("2026-10-26");
    await vi.waitFor(() => expect(target.textContent).toContain("Selected week note"));
    old.resolve(json({ today: "2026-10-19", available_weeks: [], weeks: [] }));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(target.textContent).toContain("Selected week note");
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      "/api/plan/weeks?weeks=2026-W43", "/api/plan/weeks?weeks=2026-W44",
    ]);
  });
});
