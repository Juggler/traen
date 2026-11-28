import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Today from "./Today.svelte";
import { interactions } from "../interactions.svelte.js";
import { resetShoeWrites, shoeWrites } from "../shoes.svelte.js";
import { grey, planned, soft } from "../fixtures/shoes.js";
import { json } from "../testing.js";

// Today's week states, mounted (plan-store package 3): the present ISO week as itself, its role
// and intent from the plan, and the quiet day's words. Invented payloads in TodayPlan's shape.

const run = (id, date, extra = {}) => ({
  id, date, weekday: "mon", sport: "run", title: "Easy run with strides", purpose: "aerobic floor",
  status: "planned", duration_min: 50, preview: { steps: [] }, ...extra,
});
const week = (iso, start, end, extra = {}) => ({
  iso_week: iso, start_date: start, end_date: end, notes: null, role: null, sessions: [],
  commitments: [], unplanned: [], rollup: { session_count: (extra.sessions ?? []).length, key_count: 0 }, ...extra,
});
const role = { role: "unload", intent: "easy and short, family first", hours_min: 5, hours_max: 6,
               phase_title: null, phase_week: null, phase_weeks: null };

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activities: [] }))));
  vi.stubGlobal("requestAnimationFrame", (cb) => setTimeout(cb, 0));
  resetShoeWrites();
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

const show = (plan) => {
  app = mount(Today, { target, props: { plan } });
  flushSync();
  return target;
};
const title = () => target.querySelector(".rest-title")?.textContent.trim();
const line = () => target.querySelector(".rest-line")?.textContent.trim();
const figures = () => [...target.querySelectorAll(".totals .cap")].map((c) => c.textContent.trim());
const button = (label) => [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === label);

describe("Today on the present week", () => {
  it("a week with a role and no sessions: nothing planned today, its role, intent and hours aimed for", () => {
    show({ today: "2026-12-21", current_week: "2026-W52", available_weeks: [], next_session: null,
           weeks: [week("2026-W52", "2026-12-21", "2026-12-27", { role })] });
    expect([title(), line()]).toEqual(["Nothing planned today", "This week's sessions are not written yet."]);
    expect(target.querySelector(".role-tag").textContent).toBe("Week role: Unload");
    expect(target.querySelector(".intent p").textContent).toBe("Easy and short, family first.");
    expect(figures()).toEqual(["No planned time", "Sessions", "Hours aimed for"]);
    expect(target.querySelector(".totals").textContent).toContain("5–6");
    expect(target.textContent).not.toContain("No plan yet");
  });

  it("a week with nothing: nothing planned this week, where the plan picks up, and the next session", () => {
    const next = run("s_next000001", "2027-01-04");
    show({ today: "2026-12-21", current_week: "2026-W52", available_weeks: ["2027-W01"], next_session: next,
           weeks: [week("2026-W52", "2026-12-21", "2026-12-27")] });
    expect([title(), line()]).toEqual(["Nothing planned this week", "Your plan picks up on Mon 4 Jan."]);
    expect(target.querySelector(".next-what").textContent).toBe("Easy run with strides");
    expect(button("Open next session")).toBeTruthy();
    expect(target.querySelector(".role-tag")).toBeNull();
    expect(target.querySelector(".intent")).toBeNull();
  });

  it("shows the server's week, never a later one the payload also carries", () => {
    const later = week("2027-W01", "2027-01-04", "2027-01-10", { sessions: [run("s_later00001", "2027-01-04")] });
    show({ today: "2026-12-21", current_week: "2026-W52", available_weeks: ["2027-W01"], next_session: null,
           weeks: [later] });
    expect(title()).toBe("Nothing planned this week");
    expect(target.querySelector("#week-h")).toBeNull();
  });

  it("a week with sessions on other days stays a rest day, with its role beside This week and its next session", () => {
    const step = { ...role, role: "step", intent: "More bike time; run unchanged.", hours_min: 8, hours_max: 9.5,
                   phase_title: "Base 2", phase_week: 2, phase_weeks: 5 };
    show({ today: "2026-11-21", current_week: "2026-W47", available_weeks: ["2026-W47"], next_session: null,
           weeks: [week("2026-W47", "2026-11-16", "2026-11-22", { role: step,
                                                                    sessions: [run("s_sun0000001", "2026-11-22")] })] });
    expect([title(), line()]).toEqual(["Rest day", "Nothing is planned today."]);
    expect(target.querySelector("h2#rest-h").textContent).toBe("Rest day"); // the card's heading
    expect(target.querySelector(".role-tag").textContent).toBe("Week role: Step");
    expect(target.querySelector(".intent p").textContent).toBe("More bike time; run unchanged.");
    expect(figures()).not.toContain("Hours aimed for");
    // The next session is the week's own next one: what, how long and when, one tap away; no hero card.
    expect(target.querySelector(".next-what").textContent).toBe("Easy run with strides");
    expect([...target.querySelectorAll(".next-when .nv, .next-when .unit")].map((el) => el.textContent))
      .toEqual(["50", "min"]);
    expect(target.querySelector(".next-date").textContent).toBe("Sun 22 Nov");
    expect(button("Open next session")).toBeTruthy();
    expect(target.querySelector(".hero")).toBeNull();
  });

  it("no plan yet only without a plan, and no in-app coach", () => {
    show(null);
    expect(title()).toBe("No plan yet");
    expect(target.querySelector(".rest-line.empty").textContent).toBe("No training weeks are planned yet.");
    expect(target.textContent).not.toContain("Ask your coach");
  });
});

describe("the daily work's tick", () => {
  it("that did not land is taken back and says so in its row", async () => {
    interactions.completions = {};
    interactions.writeErrors = {};
    const mobility = run("s_mob0000001", "2026-11-21", { title: "Hip mobility", duration_min: 10 });
    show({ today: "2026-11-21", current_week: "2026-W47", available_weeks: ["2026-W47"], next_session: null,
           weeks: [week("2026-W47", "2026-11-16", "2026-11-22", { sessions: [mobility] })] });
    fetch.mockImplementation(async (url) => (String(url).includes("/completion")
      ? json({ detail: "boom" }, 500) : json({ activities: [] })));
    target.querySelector(".mcheck").click();
    await vi.waitFor(() => expect(target.querySelector(".mrow .merror")?.textContent)
      .toBe("Couldn’t mark it completed. Try again."));
    expect(interactions.completions).toEqual({});
  });
});

describe("a run's shoe line", () => {
  it("gives way to the payload once it carried this tab's choice, so a later change elsewhere shows", async () => {
    const day = (shoe) => ({ today: "2026-11-21", current_week: "2026-W47", available_weeks: ["2026-W47"], next_session: null,
      weeks: [week("2026-W47", "2026-11-16", "2026-11-22", { sessions: [run("s_easy100042", "2026-11-21", {
        shoe: planned({ shoe, chosen_by: "athlete", rule_line: null, warning: null }) })] })] });
    shoeWrites.sessions = { s_easy100042: { shoe_id: "b" } }; // chosen on the session page
    show(day(grey)); // the payload carries it
    expect(target.querySelector(".tsub").textContent).toBe("Shoe: Grey pair");
    await unmount(app);
    show(day(soft)); // changed on the phone
    expect(target.querySelector(".tsub").textContent).toBe("Shoe: Soft pair");
  });
});
