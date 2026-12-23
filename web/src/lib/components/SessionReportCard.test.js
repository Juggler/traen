import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import SessionReportCard from "./SessionReportCard.svelte";
import { sessionReports } from "../interactions.svelte.js";

// The post-session record's fields are ReportFields, the strength log's too: what the athlete types
// there is bound to this card's draft and goes out with its save.

let app;
let target;

const type = (element, value) => {
  element.value = value;
  element.dispatchEvent(new Event("input", { bubbles: true }));
  flushSync();
};

beforeEach(() => {
  document.body.innerHTML = '<div id="card"></div>';
  target = document.querySelector("#card");
  // Read, and none stored yet: the form is the athlete's to fill.
  sessionReports.byKey = { a_rec: null };
  sessionReports.watch = {};
  sessionReports.errors = {};
  vi.stubGlobal("fetch", vi.fn(async (url, init) => new Response(JSON.stringify({ report: JSON.parse(init.body) }))));
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("the post-session record", () => {
  it("saves the effort and feel picked and the notes typed", async () => {
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", durationMinutes: 40 } });
    flushSync();
    expect(target.querySelector(".report textarea").disabled).toBe(false);

    const answer = (group, n) => [...target.querySelectorAll(`.report [aria-label^="${group}"] button`)]
      .find((b) => b.textContent.trim() === String(n));
    // Effort 1 to 10 and feel 1 to 5, picked (their size and rows: test_screen_floor.py, the activity page).
    const effort = [...target.querySelectorAll('.report [aria-label^="Effort"] button')];
    expect(effort.map((b) => b.textContent.trim())).toEqual(["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
    answer("Effort", 6).click();
    answer("Feel", 4).click();
    flushSync();
    expect(answer("Effort", 6).getAttribute("aria-pressed")).toBe("true");
    expect(answer("Feel", 1).getAttribute("aria-label")).toBe("1, poor");
    type(target.querySelector(".report textarea"), "Legs heavy");

    await vi.waitFor(() => expect(fetch).toHaveBeenCalled(), { timeout: 3000 });
    const [url, init] = fetch.mock.calls.at(-1);
    expect(url).toBe("/api/activities/a_rec/report");
    expect(JSON.parse(init.body)).toMatchObject({ session_rpe: 6, feel: 4, notes: "Legs heavy" });
    // Tapped again, an answer clears.
    answer("Feel", 4).click();
    flushSync();
    expect(answer("Feel", 4).getAttribute("aria-pressed")).toBe("false");
  });

  const row = (group) => [...target.querySelectorAll(`.report [aria-label="${group}"] button`)];
  const pressedIn = (group) => row(group).filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.textContent.trim());
  const HARDEST = "How hard the hardest part was";
  const MORE = "More minutes you could have held it";
  const tap = (group, text) => { row(group).find((b) => b.textContent.trim() === text).click(); flushSync(); };

  it("asks a ride how hard its hardest part was, and the rest once that is answered", async () => {
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", sport: "bike", durationMinutes: 40 } });
    flushSync();
    // Most rides are easy and need no answer: one line until it is asked for.
    expect(row(HARDEST)).toEqual([]);
    [...target.querySelectorAll("button")].find((b) => b.textContent === "Say how hard the hardest part was").click();
    flushSync();
    expect(row(HARDEST).map((b) => b.textContent.trim())).toEqual(["Normal", "Hard", "Race", "All out"]);
    expect(document.activeElement).toBe(row(HARDEST)[0]);
    expect(row("Did you start it fresh?")).toEqual([]);
    tap(HARDEST, "Hard");
    tap("Did you start it fresh?", "No");
    tap(MORE, "60+");
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled(), { timeout: 3000 });
    expect(JSON.parse(fetch.mock.calls.at(-1)[1].body)).toMatchObject({ effort_label: "hard", fresh: false, minutes_in_reserve: 60 });

    // All out leaves nothing to ask for, and an answer taken back takes the two under it along.
    fetch.mockClear();
    tap(HARDEST, "All out");
    expect(row(MORE)).toEqual([]);
    expect(pressedIn("Did you start it fresh?")).toEqual(["No"]);
    tap(HARDEST, "All out");
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled(), { timeout: 3000 });
    expect(JSON.parse(fetch.mock.calls.at(-1)[1].body)).toMatchObject({ effort_label: null, fresh: null, minutes_in_reserve: null });
  });

  it("reads an answered hardest part as a line, and asks a swim nothing of it", async () => {
    sessionReports.byKey = { a_rec: { effort_label: "all_out", fresh: true } };
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", sport: "run", durationMinutes: 40 } });
    flushSync();
    const line = [...target.querySelectorAll(".answered")].find((l) => l.textContent.includes("Hardest part"));
    expect(line.querySelector("p").textContent).toBe("Hardest part: all out, fresh");
    line.querySelector("button").click();
    flushSync();
    expect(document.activeElement.textContent.trim()).toBe("All out");
    await unmount(app);
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", sport: "swim", durationMinutes: 40 } });
    flushSync();
    expect(target.textContent).not.toMatch(/hardest part/i);
  });

  it("shows an answer their Claude recorded alone, and a note typed beside it leaves it be", async () => {
    sessionReports.byKey = { a_rec: { minutes_in_reserve: 10 } };
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", sport: "run", durationMinutes: 40 } });
    flushSync();
    expect(target.textContent).toContain("Hardest part: 10 more minutes in you");
    type(target.querySelector(".report textarea"), "Windy");
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled(), { timeout: 3000 });
    const body = JSON.parse(fetch.mock.calls.at(-1)[1].body);
    expect(body.notes).toBe("Windy");
    expect(body).not.toHaveProperty("minutes_in_reserve");
  });

  it("saves the last answer whole when the athlete leaves for a page with nothing loaded", async () => {
    // The next page's props: the queue drains after this card is gone, and must read none of them.
    let left = false;
    const props = {
      activityKey: "a_rec",
      get sport() { if (left) throw new Error("the next page has no session"); return "run"; },
      get durationMinutes() { if (left) throw new Error("the next page has no session"); return 90; },
    };
    app = mount(SessionReportCard, { target, props });
    flushSync();
    [...target.querySelectorAll("button")].find((b) => b.textContent === "Say how hard the hardest part was").click();
    flushSync();
    tap(HARDEST, "Race");
    left = true;
    await unmount(app);
    app = null;
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled(), { timeout: 3000 });
    expect(JSON.parse(fetch.mock.calls.at(-1)[1].body)).toMatchObject({ effort_label: "race", carbs_g: null });
  });

  it("shows what the watch answered instead of asking it again", async () => {
    // A run rated on the watch (effort 7, feel 4) with no record of the athlete's own.
    sessionReports.watch = { a_rec: { session_rpe: 7, feel: 4 } };
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", durationMinutes: 40 } });
    flushSync();
    const answer = (group, n) => [...target.querySelectorAll(`.report [aria-label^="${group}"] button`)]
      .find((b) => b.textContent.trim() === String(n));
    const pressed = (group) => [...target.querySelectorAll(`.report [aria-label^="${group}"] button`)]
      .filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.textContent.trim());
    const names = () => [...target.querySelectorAll(".report .name")].map((n) => n.textContent.replace(/\s+/g, " ").trim());

    // Answered already, so it is a line, not two rows of buttons; Change brings them back, the answer in focus.
    expect(target.querySelector(".answered p").textContent).toBe("Effort 7 of 10, feel 4 of 5, from your watch");
    expect(pressed("Effort")).toEqual([]);
    target.querySelector(".answered button").click();
    flushSync();
    expect(document.activeElement).toBe(answer("Effort", 7));

    expect(pressed("Effort")).toEqual(["7"]);
    expect(pressed("Feel")).toEqual(["4"]);
    expect(names()).toEqual(["Effort 1 to 10, from your watch", "Feel from your watch"]);

    // Tapping the watch's own answer records nothing: it already counts.
    answer("Effort", 7).click();
    flushSync();
    expect(pressed("Effort")).toEqual(["7"]);
    await new Promise((r) => setTimeout(r, 900));
    expect(fetch).not.toHaveBeenCalled();

    // Another answer is the athlete's, and the row keeps what the watch said.
    answer("Effort", 5).click();
    flushSync();
    expect(pressed("Effort")).toEqual(["5"]);
    expect(names()[0]).toBe("Effort 1 to 10, your watch said 7");
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled(), { timeout: 3000 });
    // Only their own answer goes out; the watch's feel stays the watch's, never copied into the record.
    expect(JSON.parse(fetch.mock.calls.at(-1)[1].body)).toMatchObject({ session_rpe: 5, feel: null });

    // Tapped again, their answer clears, and the watch's counts once more.
    answer("Effort", 5).click();
    flushSync();
    expect(pressed("Effort")).toEqual(["7"]);
    expect(names()[0]).toBe("Effort 1 to 10, from your watch");
  });

  it("asks only what the watch left out", () => {
    sessionReports.watch = { a_rec: { session_rpe: 3, feel: null } };
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", durationMinutes: 40 } });
    flushSync();
    const pressed = (group) => [...target.querySelectorAll(`.report [aria-label^="${group}"] button`)]
      .filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.textContent.trim());
    expect(pressed("Effort")).toEqual(["3"]);
    expect(pressed("Feel")).toEqual([]);
    expect(target.querySelectorAll(".report .name")[1].textContent.trim()).toBe("Feel");
  });

  it("holds its fields while the stored record has not landed", () => {
    sessionReports.byKey = {};
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", durationMinutes: 40 } });
    flushSync();
    expect([...target.querySelectorAll(".report button.sbtn, .report textarea")].every((f) => f.disabled)).toBe(true);
  });
});
