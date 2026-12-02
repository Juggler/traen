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

  it("holds its fields while the stored record has not landed", () => {
    sessionReports.byKey = {};
    app = mount(SessionReportCard, { target, props: { activityKey: "a_rec", durationMinutes: 40 } });
    flushSync();
    expect([...target.querySelectorAll(".report button.sbtn, .report textarea")].every((f) => f.disabled)).toBe(true);
  });
});
