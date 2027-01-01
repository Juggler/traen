import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import App from "../App.svelte";
import { auth, signedOut } from "./auth.svelte.js";
import { interactions, sessionReports } from "./interactions.svelte.js";
import { activityStore } from "./activity.svelte.js";
import { isRunning, refreshNow, setRefreshHandler } from "./refresh.svelte.js";
import { showWeek } from "./weekNav.svelte.js";
import { sync } from "./sync.svelte.js";
import { fullEntries, newProfile } from "./fixtures/profile.js";
import { all, button, field, json, navigate, press, type, words } from "./testing.js";

// What the dashboard shows after a refresh is what the server holds then, judged on the athlete's
// own day. Invented payloads in the shapes of traen/schemas/dashboard.py and traen/app/rest.py.
const identity = { email: "athlete@example.test" };
const WEEK = { iso_week: "2026-W43", start_date: "2026-10-19", end_date: "2026-10-25", notes: null, role: null,
               commitments: [], unplanned: [] };
const summary = (id, date, status, minutes = 50) => ({
  id, date, weekday: "wed", sport: "run", title: `Run ${id}`, purpose: "aerobic floor", status,
  duration_min: minutes, preview: { steps: [] },
});
const todayPage = (today, sessions) => ({
  identity, generated_at: "2026-10-21T09:00:00Z", readiness: null, has_plan: false,
  plan: { today, current_week: WEEK.iso_week, available_weeks: [WEEK.iso_week], next_session: null,
          weeks: [{ ...WEEK, sessions, rollup: { session_count: sessions.length, key_count: 0 } }] },
});
const detail = (id, date, status, extra = {}) => ({
  id, date, weekday: "wed", sport: "run", title: `Session ${id}`, purpose: "aerobic floor", status,
  duration_min: 45, structure: { kind: "endurance", steps: [] }, equipment: [], execution: null, ...extra,
});
const logged = { executed: true, provenance: "manual_logged", no_device_data: true, components: [], deltas: [] };
const row = (key, title) => ({ key, sport: "run", title, date: "2026-10-20", duration_min: 40, distance_km: 8,
                               load_score: 40, estimated_load: false });

let server;
let app;
let target;
const requests = (path) => fetch.mock.calls.filter(([url, init]) => url === path && (init?.method ?? "GET") === "GET").length;
const settled = () => vi.waitFor(() => expect(isRunning()).toBe(false));

function answer(url, init = {}) {
  if (url === "/me") return identity;
  if (url === "/api/today") return server.today();
  if (url === "/api/state") return server.state;
  if (url.startsWith("/api/plan/sessions/")) return server.session();
  if (url.startsWith("/api/activities?limit=")) return { activities: server.activities };
  if (url === "/api/activity/a_rep") return { key: "a_rep", sport: "run", date: "2026-10-20", linkage: { title: "Morning run" } };
  if (url === "/api/activities/a_rep/report") {
    if (init.method === "PUT") server.report = { ...server.report, ...JSON.parse(init.body) };
    return { report: server.report };
  }
  if (url.endsWith("/completion")) {
    server.done = JSON.parse(init.body).completed;
    return { session_id: "s1", completed: server.done, activity: {} };
  }
  return { comments: {}, due_questions: [], timers: {} };
}

beforeEach(() => {
  document.body.innerHTML = '<div id="app"></div>';
  target = document.querySelector("#app");
  history.replaceState(null, "", "#/today");
  signedOut();
  auth.checked = false;
  interactions.planVersion = 0;
  interactions.completions = {};
  activityStore.byKey = {}; activityStore.index = []; activityStore.indexLimit = 0; activityStore.indexError = null;
  sessionReports.byKey = {}; sessionReports.errors = {};
  sync.completedAt = null;
  showWeek(null);
  server = { done: false, activities: [], report: null, today: () => todayPage("2026-10-21", []), session: () => ({}),
             state: { date: "2026-10-21", comments: {}, due_questions: [], timers: {} } };
  vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(json(answer(url, init)))));
  vi.stubGlobal("performance", { now: () => Date.now(), mark: vi.fn(), measure: vi.fn() });
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  setRefreshHandler(null);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("today is the athlete's day, as the page states it", () => {
  // 23:30 on Tue 20 Oct on the browser's clock; the athlete, a zone east, is already on Wed 21 Oct.
  beforeEach(() => { vi.setSystemTime(new Date(2026, 9, 20, 23, 30)); });

  it("Today shows the athlete's day and its sessions, not the browser's", async () => {
    server.today = () => todayPage("2026-10-21", [summary("s_tue", "2026-10-20", "missed"), summary("s_wed", "2026-10-21", "today")]);
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.querySelector(".daytitle")).not.toBeNull());
    expect(target.querySelector(".daytitle").textContent).toBe("Wed 21 Oct");
    expect(target.querySelector('button.tile[data-session="s_wed"]')).not.toBeNull();
    expect(target.querySelector('button.tile[data-session="s_tue"]')).toBeNull();
  });

  it("the Session page judges its session on the day the page states", async () => {
    server.session = () => detail("s_wed", "2026-10-21", "today", { today: "2026-10-21" });
    navigate("session/s_wed");
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("Session s_wed"));
    // Today's session says no state word (DESIGN.md, principle 3: planned says nothing), and it can be
    // marked done: neither missed nor still to come.
    expect([target.querySelector(".hero .badge"), target.querySelector(".hero .state")]).toEqual([null, null]);
    expect([...target.querySelectorAll("button")].some((b) => b.textContent.includes("Mark completed"))).toBe(true);
  });
});

describe("a mark gives way to the server's page once that page holds the write", () => {
  beforeEach(() => { vi.setSystemTime(new Date(2026, 9, 21, 9, 0)); });

  it("Today: ticked here, un-ticked in another tab, a refresh shows it un-ticked", async () => {
    server.today = () => todayPage("2026-10-21", [summary("s1", "2026-10-21", server.done ? "completed" : "today", 10)]);
    app = mount(App, { target });
    const box = () => target.querySelector("button.mcheck");
    await vi.waitFor(() => expect(box()?.getAttribute("aria-checked")).toBe("false"));
    box().click();
    await vi.waitFor(() => expect(requests("/api/today")).toBe(2));
    await settled();
    expect(box().getAttribute("aria-checked")).toBe("true");

    server.done = false;  // the other tab
    await refreshNow();
    expect(requests("/api/today")).toBe(3);
    await vi.waitFor(() => expect(box().getAttribute("aria-checked")).toBe("false"));
  });

  it("Session: marked here, un-marked in another tab, a refresh shows it to do", async () => {
    server.session = () => detail("s1", "2026-10-21", server.done ? "completed" : "today",
                                  { today: "2026-10-21", execution: server.done ? logged : null });
    navigate("session/s1");
    app = mount(App, { target });
    const mark = () => [...target.querySelectorAll("button")].find((b) => b.textContent.includes("Mark completed"));
    await vi.waitFor(() => expect(mark()).toBeDefined());
    mark().click();
    await vi.waitFor(() => expect(requests("/api/plan/sessions/s1")).toBe(2));
    await settled();
    expect(target.querySelector(".hero .state").textContent).toBe("Done");

    server.done = false;  // the other tab
    await refreshNow();
    await vi.waitFor(() => expect(target.querySelector(".hero .state")).toBeNull());
    expect([...target.querySelectorAll("button")].some((b) => b.textContent.includes("Mark completed"))).toBe(true);
    expect(target.textContent).not.toContain("Marked completed");
  });
});

describe("a mark holds on a page still showing its older copy", () => {
  beforeEach(() => { vi.setSystemTime(new Date(2026, 9, 21, 9, 0)); });

  it("marked on the Session page, Today keeps it while its own read is on the way", async () => {
    server.today = () => todayPage("2026-10-21", [summary("s1", "2026-10-21", server.done ? "completed" : "today", 10)]);
    server.session = () => detail("s1", "2026-10-21", server.done ? "completed" : "today",
                                  { today: "2026-10-21", execution: server.done ? logged : null });
    app = mount(App, { target });
    const box = () => target.querySelector("button.mcheck");
    await vi.waitFor(() => expect(box()?.getAttribute("aria-checked")).toBe("false"));
    navigate("session/s1");
    const mark = () => [...target.querySelectorAll("button")].find((b) => b.textContent.includes("Mark completed"));
    await vi.waitFor(() => expect(mark()).toBeDefined());
    mark().click();
    await vi.waitFor(() => expect(requests("/api/plan/sessions/s1")).toBe(2));
    await settled();

    let release;
    const gate = new Promise((resolve) => { release = resolve; });
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, init) => url === "/api/today" ? gate : fallback(url, init)));
    navigate("today");
    await vi.waitFor(() => expect(box()).not.toBeNull());
    expect(box().getAttribute("aria-checked")).toBe("true");
    release(json(server.today()));
    await settled();
    expect(box().getAttribute("aria-checked")).toBe("true");
  });
});

describe("a page read asked for before a change never takes that change back", () => {
  // Three changes in a row on a slow line: the read the first one asked for landed once the second was answered, the
  // card stepped back to the first, and the third was refused as if someone else had changed the entry (a browser test
  // on CI, 2027-01-01). Each read is held here until the test lands it, and what was seen is judged once all have.
  it("a card of the Profile keeps what it was answered until a read asked for later brings it", async () => {
    const entries = (title, revision, more = []) => (
      { standing: [{ ...fullEntries().standing[1], title, revision }, ...more], removed: [], unreadable: 0 });
    const reads = [];
    const from = [];  // the revision each change was made from
    const fallback = fetch;
    vi.stubGlobal("fetch", vi.fn((url, init) => {
      if (url === "/api/snapshot") {
        return new Promise((land) => { reads.push((held) => land(json({ views: {}, profile: { ...newProfile(), entries: held } }))); });
      }
      if (init?.method !== "PATCH") return fallback(url, init);
      const { revision, entry } = JSON.parse(init.body);
      from.push(revision);
      return Promise.resolve(json(entries(entry.title, revision + 1)));
    }));
    const card = () => all(target, "section.card").find((el) => words(el).startsWith("Limits and preferences"));
    const names = () => (card() ? all(card(), ".rows button.row .name").map(words) : []);
    const asked = (n) => vi.waitFor(() => expect(reads).toHaveLength(n), { timeout: 5000 });
    const rename = async (title) => {
      press(card().querySelector(".rows button.row"));
      type(field(card(), "In a few words"), title);
      press(button(card(), "Save"));
      await vi.waitFor(() => expect(names()).toEqual([title]));
    };
    navigate("profile");
    app = mount(App, { target });
    await asked(1);
    reads[0](entries("Nothing hard after 8 pm", 1));
    await vi.waitFor(() => expect(names()).toEqual(["Nothing hard after 8 pm"]));

    await rename("Nothing hard after 9 pm");
    await asked(2);
    await rename("Nothing hard after 7 pm");
    reads[1](entries("Nothing hard after 9 pm", 2));
    await asked(3);
    const stood = names();
    await rename("Nothing hard after 6 pm");
    reads[2](entries("Nothing hard after 7 pm", 3));
    await asked(4);
    reads[3](entries("Nothing hard after 6 pm", 4, [fullEntries().standing[2]]));
    await settled();
    expect(stood).toEqual(["Nothing hard after 7 pm"]);
    expect(from).toEqual([1, 2, 3]);
    expect(names()).toEqual(["Nothing hard after 6 pm", "Long rides by feel"]);  // the last read's own news is taken
  });
});

describe("a refresh re-reads what Today and the activity page hold beside the plan", () => {
  beforeEach(() => { vi.setSystemTime(new Date(2026, 9, 21, 9, 0)); });

  it("Recent activities shows what a sync brought, on Today and after leaving it", async () => {
    server.today = () => todayPage("2026-10-21", [summary("s1", "2026-10-21", "today")]);
    server.activities = [row("a1", "Easy run")];
    app = mount(App, { target });
    const rows = () => target.querySelectorAll(".list .row").length;
    await vi.waitFor(() => expect(rows()).toBe(1));

    server.activities = [row("a2", "Tempo run"), row("a1", "Easy run")];
    await refreshNow();
    await vi.waitFor(() => expect(rows()).toBe(2));

    navigate("calendar");
    await vi.waitFor(() => expect(target.querySelector(".list .row")).toBeNull());
    server.activities = [row("a3", "Long run"), ...server.activities];
    await refreshNow();
    navigate("today");
    await vi.waitFor(() => expect(rows()).toBe(3));
  });

  // The activity a sync matches to a planned session changes which check-ins are asked
  // (traen/interactions/schedule.py). A header sync re-read the plan and left Today's check-ins as
  // they were (an outside review).
  it("a header sync brings the check-in its activity now asks onto Today", async () => {
    server.today = () => todayPage("2026-10-21", [summary("s1", "2026-10-21", "today")]);
    app = mount(App, { target });
    await vi.waitFor(() => expect(requests("/api/state")).toBe(1));
    const card = () => target.querySelector('[data-inbox-item="q_legs"]');
    expect(card()).toBeNull();

    server.today = () => todayPage("2026-10-21", [summary("s1", "2026-10-21", "done")]);
    server.state = { ...server.state, due_questions: [
      { id: "q_legs", kind: "scale_0_10", prompt: "Legs after the run, 0-10?", answer: null, why: null },
    ] };
    sync.completedAt = Date.now();
    await vi.waitFor(() => expect(card()).not.toBeNull());
    await settled();
    expect(requests("/api/state")).toBe(2);
  });

  it("the record the athlete's Claude wrote shows on the activity page after a refresh", async () => {
    navigate("activity/a_rep");
    app = mount(App, { target });
    const notes = () => target.querySelector(".report textarea");
    await vi.waitFor(() => expect(notes()?.disabled).toBe(false));
    expect(notes().value).toBe("");

    server.report = { session_rpe: 6, feel: 4, notes: "Legs heavy after the long ride" };
    await refreshNow();
    await vi.waitFor(() => expect(notes().value).toBe("Legs heavy after the long ride"));
  });

  it("a refresh never overwrites what the athlete is typing", async () => {
    navigate("activity/a_rep");
    app = mount(App, { target });
    const notes = () => target.querySelector(".report textarea");
    await vi.waitFor(() => expect(notes()?.disabled).toBe(false));
    notes().value = "Felt strong";
    notes().dispatchEvent(new Event("input", { bubbles: true }));

    server.report = { session_rpe: 6, feel: 4, notes: "Something else" };
    await refreshNow();
    await vi.waitFor(() => expect(requests("/api/activities/a_rep/report")).toBe(2));
    expect(notes().value).toBe("Felt strong");
  });
});

describe("a page left open across midnight rolls over to the day the server states", () => {
  // The browser's clock reaches midnight before the server's does: the first refetch still
  // brings yesterday's page.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"], now: new Date(2026, 9, 20, 23, 59, 30) });
  });
  const minutes = async (n) => { await vi.advanceTimersByTimeAsync(n * 60_000); await settled(); };

  it("asks again until the page states the new day, then stops", async () => {
    let serverDay = "2026-10-20";
    server.today = () => todayPage(serverDay, [summary("s1", serverDay, "today")]);
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.querySelector(".daytitle")?.textContent).toBe("Tue 20 Oct"));
    await minutes(1);
    expect(requests("/api/today")).toBe(2);
    serverDay = "2026-10-21";
    await minutes(1);
    expect(requests("/api/today")).toBe(3);
    await vi.waitFor(() => expect(target.querySelector(".daytitle").textContent).toBe("Wed 21 Oct"));
    await minutes(30);
    expect(requests("/api/today")).toBe(3);
  });

  it("asks at most three more times per rollover, backing off", async () => {
    server.today = () => todayPage("2026-10-20", [summary("s1", "2026-10-20", "today")]);
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.querySelector(".daytitle")?.textContent).toBe("Tue 20 Oct"));
    await minutes(1);
    expect(requests("/api/today")).toBe(2);
    await minutes(1);
    expect(requests("/api/today")).toBe(3);
    await minutes(1);
    expect(requests("/api/today")).toBe(3);  // the second try waits two minutes
    await minutes(60);
    expect(requests("/api/today")).toBe(5);
  });

  it("a Session page opened directly asks again the same way, and stops once it states the new day", async () => {
    let serverDay = "2026-10-20";
    server.session = () => detail("s1", serverDay, "today", { today: serverDay });
    navigate("session/s1");
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("Session s1"));
    await settled();
    const reads = () => requests("/api/plan/sessions/s1");
    expect(reads()).toBe(1);
    await minutes(1);
    expect(reads()).toBe(2);
    await minutes(1);
    expect(reads()).toBe(3);
    serverDay = "2026-10-21";
    await minutes(2);
    expect(reads()).toBe(4);
    await minutes(30);
    expect(reads()).toBe(4);
  });

  it("a tick a little early still asks: the backoff leaves a margin", async () => {
    server.today = () => todayPage("2026-10-20", [summary("s1", "2026-10-20", "today")]);
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.querySelector(".daytitle")?.textContent).toBe("Tue 20 Oct"));
    await minutes(1);
    expect(requests("/api/today")).toBe(2);
    vi.setSystemTime(Date.now() - 1);  // the clock and its timers a millisecond behind
    await minutes(1);
    expect(requests("/api/today")).toBe(3);
  });
});

