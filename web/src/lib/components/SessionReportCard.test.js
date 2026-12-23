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
