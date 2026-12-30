import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, test, vi } from "vitest";
import Calendar from "./Calendar.svelte";
import Today from "./Today.svelte";
import { inbox } from "../inbox.svelte.js";
import { grey, planned, soft } from "../fixtures/shoes.js";
import { bare, json, markup } from "../testing.js";
import { flushSync, mount, unmount } from "svelte";
import { interactions } from "../interactions.svelte.js";
import { activityStore } from "../activity.svelte.js";
import { resetShoeWrites, shoeWrites } from "../shoes.svelte.js";
import { TODAY_QUERIES } from "../desk.js";
import { liveProps } from "../testing.svelte.js";
import { sessionNav } from "../sessionNav.svelte.js";
import { auth } from "../auth.svelte.js";

function plan({ sessions } = {}) {
  const day = "2026-09-28";
  return {
    today: day,
    current_week: "2026-W40",
    weeks: [{
      iso_week: "2026-W40",
      start_date: day,
      end_date: "2026-10-04",
      rollup: { total_hours: 4, session_count: 2, key_count: 1 },
      sessions: sessions ?? [
        { id: "s_hero", date: day, sport: "run", title: "VO2max 5x4 min", status: "today", duration_min: 60,
          key: true, purpose: "sharpen the top end", difficulty: 7, distance_label: "11 km",
          description: "Run the reps by feel if the wind is up.", structure: { steps: [] } },
        { id: "s_also", date: day, sport: "bike", title: "Easy spin", status: "today", duration_min: 45,
          purpose: "spin the legs", structure: { steps: [] } },
        { id: "s_next", date: "2026-09-29", sport: "swim", title: "Technique swim", status: "planned",
          duration_min: 50, purpose: "drills", structure: { steps: [] } },
      ],
    }],
  };
}

// The day's check-ins as the card holds them (inbox.svelte.js's checkInItems).
const checkIn = (id, over = {}) => ({ id, kind: "scale_0_10", title: "Left knee pain 0-10?", body: null,
                                      answer: null, answered: false, ...over });

afterEach(() => {
  inbox.items = [];
  inbox.error = null;
});

describe("Today's sessions (m003 UX-007, FEAT-008)", () => {
  test("says the day once, each card its duration, sport, distance and whether it is key", () => {
    const body = bare(markup(Today, { plan: plan() }));
    expect(body).toMatch(/class="daytitle[^"]*" id="day-h">Mon 28 Sep</);
    // The distance joins the sport's line (the UI review of 2026-12-02).
    expect(body).toMatch(/class="tv[^"]*">1:00<[\s\S]*?class="teye[^"]*">Run · 11 km · Key session</);
    expect(body).toMatch(/class="tv[^"]*">45<[\s\S]*?class="teye[^"]*">Bike</);
  });

  test("a strength session under way says so, and its card opens the set it is on", () => {
    interactions.timers = { s_hero: { running: true, elapsed_seconds: 300, received_at: Date.now() } };
    const target = document.body.appendChild(document.createElement("div"));
    const p = plan();
    p.weeks[0].sessions[0].sport = "strength";
    const app = mount(Today, { target, props: { plan: p } });
    flushSync();
    const card = target.querySelector('[data-session="s_hero"]');
    expect(card.querySelector(".badge").textContent.trim()).toBe("Under way");
    card.click();
    expect(sessionNav).toMatchObject({ openId: "s_hero", log: true });
    target.querySelector('[data-session="s_also"]').click();
    expect(sessionNav).toMatchObject({ openId: "s_also", log: false });
    unmount(app);
    target.remove();
    interactions.timers = {};
  });

  test("the day's head says how much is done and the planned time still to do", () => {
    const p = plan();
    p.weeks[0].sessions[0].status = "completed";
    expect(bare(markup(Today, { plan: p }))).toMatch(/class="daycount[^"]*">1 of 2 done · 45 min left</);
    p.weeks[0].sessions[0].status = "today";
    expect(bare(markup(Today, { plan: p }))).toMatch(/class="daycount[^"]*">0 of 2 done · 1:45 h left</);
  });

  test("the day's head says nothing is left once every session is done, or done in part", () => {
    const p = plan();
    p.weeks[0].sessions[0].status = "completed";
    p.weeks[0].sessions[1].status = "partial";
    expect(bare(markup(Today, { plan: p }))).toMatch(/class="daycount[^"]*">1 of 2 done</);
  });

  // With the day done a phone still led with it: the next session was two screens away (the phone review of 2026-12-27).
  test("a day that is done shows the next session under it, and a day that is not does not", () => {
    const p = plan();
    const [first, also, next] = p.weeks[0].sessions;
    first.status = also.status = "completed";
    p.upcoming = [next];
    const body = bare(markup(Today, { plan: p }));
    expect(body).toMatch(/id="coming-h">Tomorrow</);
    expect(body.indexOf('data-session="s_next"')).toBeLessThan(body.indexOf('id="week-h"'));
    first.status = "today";
    expect(bare(markup(Today, { plan: p }))).not.toContain('data-session="s_next"');
  });

  test("a done session's card says Done and no distance, and its shoe is not offered", () => {
    const p = plan();
    p.weeks[0].sessions[0] = { ...p.weeks[0].sessions[0], status: "completed",
                               shoe: planned({ warning: null, options: [soft], session_id: "s_hero" }) };
    const body = bare(markup(Today, { plan: p }));
    expect(body).toMatch(/class="teye[^"]*">Run · Key session</);
    expect(body).not.toContain('class="tshoe');
  });

  test("every session of the day is the same compact card, opening its session", () => {
    const body = bare(markup(Today, { plan: plan() }));
    expect(body.match(/<button type="button" class="tile/g)).toHaveLength(2);
    expect(body).toContain('data-session="s_hero"');
    expect(body).toContain('data-session="s_also"');
    expect(body).not.toContain("Also today");
    expect(body).not.toContain('class="hero');
  });

  test("a finished session's card is in the done surface and says Done", () => {
    const p = plan();
    p.weeks[0].sessions[1].status = "completed";
    const body = bare(markup(Today, { plan: p }));
    expect(body.match(/class="tile[^"]* done/g)).toHaveLength(1);
    // Done is the card's surface and a tick named "Done", not a badge that says it twice (12-02).
    expect(body).toMatch(/class="tick[^"]*" role="img" aria-label="Done"/);
    expect(body).not.toContain("donebadge");
    expect(body).toContain("1 of 2 done");
  });

  test("counts the day's done as the week's count does: a session done in part is said on its card", () => {
    const p = plan();
    p.weeks[0].sessions[0].status = "completed";
    p.weeks[0].sessions[1].status = "partial";
    const body = bare(markup(Today, { plan: p }));
    expect(body).toMatch(/class="daycount[^"]*">1 of 2 done</);
    expect(body).toMatch(/class="wcount[^"]*">1 of 3 done</);
    // The week's count is words alone: a bar beside it said it again (the design critics of 2026-12-02).
    const head = body.slice(body.indexOf('class="weekhead'), body.indexOf('class="totals'));
    expect(head).toContain("1 of 3 done");
    expect(head).not.toContain("track");
    expect(body).toContain("Partial");
  });

  // The week's training time counts the unplanned training too, so it is "Trained", never "Done": beside
  // "Planned" a "Done" read as the plan's share done (the design critic of 2026-12-03). The Calendar's
  // week card captions the same figure the same way.
  test("the week's training time is Trained, as on the Calendar", () => {
    const p = plan();
    p.weeks[0].sessions[0] = { ...p.weeks[0].sessions[0], status: "completed" };
    p.weeks[0].unplanned = [{ date: "2026-09-28", sport: "run", duration_min: 20 }];
    const body = bare(markup(Today, { plan: p }));
    expect(body).toMatch(/1:20<\/span><span class="unit[^"]*">h<\/span>.*?<span class="cap[^"]*">Trained</s);
    expect(bare(markup(Calendar, { plan: p }))).toMatch(/1:20<\/span><span class="unit[^"]*">h<\/span>.*?<span class="cap[^"]*">Trained</s);
  });

  test("reads in order: the day's sessions in the plan's order, the check-ins, then the week", () => {
    inbox.items = [checkIn("q_knee")];
    const body = bare(markup(Today, { plan: plan() }));
    const at = (text) => body.indexOf(text);
    expect(at("VO2max 5x4 min")).toBeLessThan(at("Easy spin"));
    expect(at("Easy spin")).toBeLessThan(at("Left knee pain 0-10?"));
    expect(at("Left knee pain 0-10?")).toBeLessThan(at("This week"));
  });

  test("a session already done says so, and stays on the screen when it is the day's only one", () => {
    const p = plan();
    p.weeks[0].sessions = [{ ...p.weeks[0].sessions[0], status: "completed" }];
    const body = bare(markup(Today, { plan: p }));
    expect(body).toContain("VO2max 5x4 min");
    expect(body).toMatch(/class="tick[^"]*" role="img" aria-label="Done"/);
    expect(body).not.toContain('class="daycount');
  });
});

describe("Today's check-ins", () => {
  test("the check-ins sit right under the day's sessions, with no counter above them", () => {
    inbox.items = [checkIn("q_knee")];
    const body = bare(markup(Today, { plan: plan() }));
    expect(body).toMatch(/data-inbox-item="q_knee"/);
    expect(body).not.toContain('class="waiting');
    expect(body).not.toContain("coach");
  });
});

describe("Today's other states (m003 UX-007, UX-017)", () => {
  test("before the first plan, the check-ins still show", () => {
    inbox.items = [checkIn("q_knee")];
    const body = bare(markup(Today, { plan: { today: "2026-09-28", weeks: [] } }));
    expect(body).toContain("No plan yet");
    expect(body).toMatch(/data-inbox-item="q_knee"[\s\S]*Left knee pain 0-10\?/);
  });

  test("the week says how much is done in words", () => {
    const p = plan();
    p.weeks[0].sessions[1].status = "completed";
    const body = bare(markup(Today, { plan: p }));
    expect(body).toContain("1 of 3 done");
  });
});

describe("Today's week card (the UI review of 2026-12-02)", () => {
  const withRole = (role) => {
    const p = plan();
    p.weeks[0].role = { role, intent: "hold the volume while travelling", hours_min: null, hours_max: null };
    return bare(markup(Today, { plan: p }));
  };

  test("names its role as a week, once", () => {
    expect(withRole("hold")).toMatch(/class="role-tag[^"]*"><span class="sr">Week role: <\/span>Hold week</);
    expect(withRole("off")).toMatch(/class="role-tag[^"]*"><span class="sr">Week role: <\/span>Off week</);
    // In words beside the title, not on a chip (DESIGN.md: chips only to choose).
    const css = readFileSync(join(import.meta.dirname, "Today.svelte"), "utf8").match(/\.role-tag \{([^}]*)\}/)[1];
    expect(css).not.toMatch(/background|border-radius/);
  });

  test("reads head, time, days, then the plan's note, with no session or key figure", () => {
    const body = withRole("step");
    const at = (text) => body.indexOf(text);
    expect(at("This week")).toBeLessThan(at(">Planned<"));
    expect(at(">Planned<")).toBeLessThan(at('class="strip'));
    expect(at('class="strip')).toBeLessThan(at("Hold the volume while travelling."));
    expect(body).not.toMatch(/class="cap[^"]*">(Sessions|Key)</);
    // The key sessions are counted once, at the strip's key mark.
    expect(body).toMatch(/<\/span>1 key session<\/span>/);
  });

  test("the note is not a plate, and offers More only once measured longer than two lines", () => {
    const body = withRole("step");
    expect(body).toMatch(/<div class="note[^"]*"><p id="week-note"[^>]*>Hold the volume while travelling\.<\/p>\s*<\/div>/);
    expect(body).not.toContain('class="intent');
  });
});

describe("a planned run's shoe on Today (WP45)", () => {
  const shoe = (over) => planned({ warning: null, options: [soft], ...over });

  test("a run still to do names its shoe on a line of its own, under its distance and sport", () => {
    const p = plan();
    p.weeks[0].sessions[0] = { ...p.weeks[0].sessions[0], shoe: shoe({ session_id: "s_hero" }) };
    const body = bare(markup(Today, { plan: p }));
    // The shoe follows the duration's line, outside it.
    expect(body).toMatch(/class="teye[^"]*">Run · 11 km · Key session<\/span>\s*<\/span>\s*<span class="tshoe[^"]*">Shoe: Soft pair, not confirmed</);
  });

  test("the next session on a rest day names its shoe in a line", () => {
    const rest = plan({ sessions: [] });
    rest.next_session = { id: "s_test", date: "2026-09-30", title: "Threshold test", duration_min: 50,
                          shoe: shoe({ session_id: "s_test", shoe: null, chosen_by: null, rule_line: null,
                                       prompt: "Pick the shoe you test in." }) };
    expect(bare(markup(Today, { plan: rest }))).toContain(">Pick the shoe you test in.<");
  });
});

// Today's week states, mounted (plan-store package 3): the present ISO week as itself, its role
// and intent from the plan, and the quiet day's words. Invented payloads in TodayPlan's shape.
describe("Today, mounted", () => {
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
      expect(target.querySelector(".role-tag").textContent).toBe("Week role: Unload week");
      expect(target.querySelector(".note p").textContent).toBe("Easy and short, family first.");
      expect(figures()).toEqual(["No planned time", "Hours aimed for"]);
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
      expect(target.querySelector(".note")).toBeNull();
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
      expect(target.querySelector(".role-tag").textContent).toBe("Week role: Step week");
      expect(target.querySelector(".note p").textContent).toBe("More bike time; run unchanged.");
      expect(figures()).not.toContain("Hours aimed for");
      // The next session is the week's own next one: what, how long and when, one tap away; no hero card.
      expect(target.querySelector(".next-what").textContent).toBe("Easy run with strides");
      expect([...target.querySelectorAll(".next-when .nv, .next-when .unit")].map((el) => el.textContent))
        .toEqual(["50", "min"]);
      expect(target.querySelector(".next-date").textContent).toBe("Sun 22 Nov");
      expect(button("Open next session")).toBeTruthy();
      expect(target.querySelector(".hero")).toBeNull();
    });

    it("the next session's day and distance read apart, a space each side of the dot", () => {
      // Svelte dropped the space opening an {#if} block's text: "Sat 12 Dec· ≈ 30 km" (2026-12-11).
      const next = run("s_next000001", "2027-01-04", { estimated_distance_label: "30 km" });
      show({ today: "2026-12-21", current_week: "2026-W52", available_weeks: ["2027-W01"], next_session: next,
             weeks: [week("2026-W52", "2026-12-21", "2026-12-27")] });
      expect(target.querySelector(".next-date").textContent).toBe("Mon 4 Jan · ≈ 30 km");
    });

    it("no plan yet only without a plan, and no in-app coach", () => {
      show(null);
      expect(title()).toBe("No plan yet");
      expect(target.querySelector(".rest-line.empty").textContent).toBe("No training weeks are planned yet.");
      expect(target.textContent).not.toContain("Ask your coach");
    });
  });

  describe("the week's note (the UI review of 2026-12-02)", () => {
    // jsdom lays nothing out: the note's clamped box is given the heights a browser would measure.
    const heights = (scroll, client) => {
      vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockImplementation(function () {
        return this.id === "week-note" && !this.classList.contains("open") ? scroll : 0;
      });
      vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(function () {
        return this.id === "week-note" ? client : 0;
      });
    };
    afterEach(() => vi.restoreAllMocks());
    const noted = (intent) => ({ today: "2026-11-21", current_week: "2026-W47", available_weeks: ["2026-W47"],
      next_session: null, weeks: [week("2026-W47", "2026-11-16", "2026-11-22", {
        role: { ...role, role: "hold", intent }, sessions: [run("s_sun0000001", "2026-11-22")] })] });

    it("that fits in two lines draws no More", () => {
      heights(44, 44);
      show(noted("hold the volume"));
      expect(target.querySelector(".note .more")).toBeNull();
    });

    it("that runs longer offers More, which opens it and then says Less", () => {
      heights(110, 44);
      show(noted("a long week note that runs over two lines on a phone"));
      const more = target.querySelector(".note .more");
      expect([more.textContent, more.getAttribute("aria-expanded"), more.getAttribute("aria-controls")])
        .toEqual(["More", "false", "week-note"]);
      more.click();
      flushSync();
      expect([more.textContent, more.getAttribute("aria-expanded")]).toEqual(["Less", "true"]);
      expect(target.querySelector("#week-note").classList.contains("open")).toBe(true);
      more.click();
      flushSync();
      expect([more.textContent, more.getAttribute("aria-expanded")]).toEqual(["More", "false"]);
    });
  });

  describe("Today's recent activities", () => {
    it("lists the five latest, today's among them", async () => {
      const entries = Array.from({ length: 7 }, (_, i) => ({
        key: `70${i}`, sport: "run", title: `Run ${i}`, date: `2026-11-${21 - i}`, duration_min: 40, distance_km: 8,
        load_score: 40, estimated_load: false,
      }));
      fetch.mockImplementation(async () => json({ activities: entries }));
      Object.assign(activityStore, { index: [], indexLimit: 0, indexError: null });
      show({ today: "2026-11-21", current_week: "2026-W47", available_weeks: ["2026-W47"], next_session: null,
             weeks: [week("2026-W47", "2026-11-16", "2026-11-22", { sessions: [run("s_sun0000001", "2026-11-22")] })] });
      await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(5));
      expect(target.querySelector(".list .row .ttl").textContent).toBe("Run 0");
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
      expect(target.querySelector(".tshoe").textContent).toBe("Shoe: Grey pair");
      await unmount(app);
      show(day(soft)); // changed on the phone
      expect(target.querySelector(".tshoe").textContent).toBe("Shoe: Soft pair");
    });
  });

  describe("Today on a desktop (DESIGN.md, Desktop)", () => {
    // A window as wide as `queries` say (desk.js's), as matchMedia answers them; jsdom draws no layout, so where
    // the columns stand and that they are top-aligned is the e2e test's (test_today_screen.py).
    const windowFor = (columns) => vi.stubGlobal("matchMedia", vi.fn((query) => ({
      matches: TODAY_QUERIES.slice(0, columns - 1).includes(query), media: query, addEventListener() {}, removeEventListener() {},
    })));
    const readiness = { as_of: "2026-11-19", read_day: "2026-11-19", summary: "HRV, resting HR and sleep are within your usual range.",
                        metrics: [{ key: "hrv", label: "HRV", value: "60 ms" }] };
    const mobility = run("s_mob0000001", "2026-11-19", { title: "Hip mobility", duration_min: 10 });
    const thursday = () => {
      const sessions = [
        run("s_thu0000001", "2026-11-19", { status: "today", title: "Tempo run" }), mobility,
        run("s_fri0000001", "2026-11-20", { title: "Sweet-spot ride", sport: "bike", duration_min: 90, key: true }),
        run("s_sat0000001", "2026-11-21", { title: "Long run", duration_min: 100 }),
        run("s_sat0000002", "2026-11-21", { title: "Ankle routine", duration_min: 10 }),
      ];
      const upcoming = sessions.filter((x) => x.date > "2026-11-19");
      return { today: "2026-11-19", current_week: "2026-W47", available_weeks: ["2026-W47"], next_session: upcoming[0], upcoming,
               weeks: [week("2026-W47", "2026-11-16", "2026-11-22", { sessions })] };
    };
    // Two recorded activities, so the recent activities' card is drawn.
    const recorded = [1, 2].map((i) => ({ key: `70${i}`, sport: "run", title: `Run ${i}`, date: "2026-11-18",
                                          duration_min: 40, distance_km: 8 }));
    // The Plan's page as `/api/plan` serves it, for the season card a wide Today reads (PlanSeasonView).
    const season = {
      starts_on: "2026-10-01", ends_on: "2027-06-30",
      phases: [
        { id: "i_base", title: "Base", starts_on: "2026-11-02", ends_on: "2026-12-20", weeks: 7, current: true, purpose: null },
        { id: "i_camp", title: "Winter camp", starts_on: "2026-12-21", ends_on: "2027-01-03", weeks: 2, current: false, purpose: null },
      ],
      goals: [
        { id: "i_b", title: "Spring sprint", on: "2027-05-02", priority: "B", target: "not stated", measures: [] },
        { id: "i_a", title: "Summer middle distance", on: "2027-06-13", priority: "A", target: "fast", measures: [] },
      ],
    };
    let planPage;
    beforeEach(() => {
      auth.email = "athlete@example.test"; auth.checked = true;  // the season's read is a signed-in account's
      planPage = { today: "2026-11-19", has_plan: true, season, due: [], weeks: [], rules: [], hypotheses: [], changes: [] };
      fetch.mockImplementation(async (url) => (String(url).includes("/api/plan") ? json(planPage) : json({ activities: recorded })));
      Object.assign(activityStore, { index: [], indexLimit: 0, indexError: null });
    });
    afterEach(() => { inbox.items = []; sessionNav.openId = null; auth.email = null; auth.checked = false; });
    // Stats' cards as the snapshot carries them, each one option with its number and sentence and no plot.
    const card = (value) => ({ options: [{ key: "all", chips: {}, value, unit: null, caption: null, takeaway: `Reads ${value}.`, plot: null }] });
    const CHARTS = ["load.trajectory", "load.weekly", "int.weekly", "vol.longest", "plan.completion", "perf.threshold_history"];
    const snap = { views: Object.fromEntries(CHARTS.map((id, i) => [id, card(String(i))])) };
    const mounted = async (plan, ready = readiness, extra = {}) => {
      app = mount(Today, { target, props: { plan, readiness: ready, hasPlan: true, ...extra } });
      flushSync();
      await vi.waitFor(() => expect(target.querySelectorAll("div.list > .row")).toHaveLength(2));
    };
    // Each column's parts, by what heads them (the day's cards are its list, `days`; a Stats card its title; a
    // place held for a card still to come, `hold`).
    const columns = () => [...target.querySelectorAll(".page > .col")].map((col) => [...col.children].map((el) =>
      el.classList.contains("checkins") ? "check-ins" : el.classList.contains("hold") ? "hold"
      : el.querySelector("h2, h3")?.textContent.trim() ?? el.classList[0]));
    const DAY = ["Thu 19 Nov", "days", "check-ins", "Daily work", "Overnight"];

    it("from 1280 px: the day and Overnight, then the week, coming up and recent", async () => {
      windowFor(2);
      await mounted(thursday(), readiness, { snap });
      expect(columns()).toEqual([DAY, ["This week", "Coming up", "Recent activities"]]);
    });

    it("from 1600 px: the day and Overnight, the week, then what comes next and the season", async () => {
      windowFor(3);
      await mounted(thursday(), readiness, { snap });
      await vi.waitFor(() => expect(columns()).toEqual([DAY, ["This week", "Recent activities"], ["Coming up", "Season"]]));
    });

    it("from 2080 px a fourth column: the load's curve and the weekly volume", async () => {
      windowFor(4);
      await mounted(thursday(), readiness, { snap });
      await vi.waitFor(() => expect(columns()).toEqual([DAY, ["This week", "Recent activities"], ["Coming up", "Season"],
                                                        ["CTL, ATL, TSB", "Weekly volume"]]));
    });

    it("from 2560 px a fifth, the intensity and the long sessions; from 3040 px a sixth, the plan's completion and the thresholds", async () => {
      windowFor(5);
      await mounted(thursday(), readiness, { snap });
      await vi.waitFor(() => expect(columns().slice(3)).toEqual([["CTL, ATL, TSB", "Weekly volume"], ["Intensity", "Long sessions"]]));
      await unmount(app);
      windowFor(6);
      await mounted(thursday(), readiness, { snap });
      await vi.waitFor(() => expect(columns().slice(3)).toEqual([["CTL, ATL, TSB", "Weekly volume"], ["Intensity", "Long sessions"],
                                                                 ["Plan completion", "Thresholds"]]));
    });

    it("a chart here is a glance: no chips, and Open in Stats goes to that card", async () => {
      windowFor(4);
      const chipped = { ...card("7"), rows: [{ key: "sport", label: "Sport" }],
                        options: [{ ...card("7").options[0], chips: { sport: "all" } }] };
      await mounted(thursday(), readiness, { snap: { views: { ...snap.views, "load.weekly": chipped } } });
      await vi.waitFor(() => expect(target.querySelector("[data-view='load.weekly']")).toBeTruthy());
      const weekly = target.querySelector("[data-view='load.weekly']");
      expect(weekly.querySelector("[role=radiogroup], .chips")).toBeNull();
      const open = [...weekly.querySelectorAll("button")].find((b) => b.textContent === "Open in Stats");
      open.click();
      expect(window.location.hash).toBe("#/stats/load.weekly");
      window.location.hash = "";
    });

    it("the season: how long to the A race, the phase today is in and its week, the next phase, the other goals", async () => {
      windowFor(3);
      await mounted(thursday(), readiness, { snap });
      await vi.waitFor(() => expect(target.querySelector("#season-h")).toBeTruthy());
      const card = target.querySelector("[aria-labelledby=season-h]");
      expect([...card.querySelectorAll(".fig .nv, .fig .unit")].map((el) => el.textContent)).toEqual(["29", "weeks"]);
      expect(card.querySelector(".fig .cap").textContent).toContain("to Summer middle distance");
      expect([...card.querySelectorAll(".rows > li")].map((li) => li.textContent.replace(/\s+/g, " ").trim())).toEqual([
        "Base Week 3 of 7", "Winter camp Next · 21 Dec – 3 Jan", "Spring sprint B race · Sun 2 May · 23 weeks"]);
      expect(card.querySelector(".tl").getAttribute("role")).toBe("img");
    });

    it("the season: a goal without a race is listed by its type and review; with nothing else, the card is the goals'", async () => {
      windowFor(3);
      const habit = { id: "i_h", title: "Train three days a week", goal_type: "habit", on: null, priority: null,
                      review_on: "2027-01-27", target: "most weeks", measures: [] };
      planPage.season = { starts_on: "2026-11-19", ends_on: "2026-11-19", phases: [], goals: [habit] };
      await mounted(thursday(), readiness, { snap });
      await vi.waitFor(() => expect(target.querySelector("#season-h")).toBeTruthy());
      const card = target.querySelector("[aria-labelledby=season-h]");
      expect(card.querySelector("#season-h").textContent).toBe("Goals");
      expect([...card.querySelectorAll(".rows > li")].map((li) => li.textContent.replace(/\s+/g, " ").trim())).toEqual([
        "Train three days a week Habit · review Wed 27 Jan"]);
      expect([card.querySelector(".tl"), card.querySelector(".fig")]).toEqual([null, null]);
    });

    it("charts hold their place until Stats' read lands, then draw; a failed read leaves them out", async () => {
      windowFor(4);
      await mounted(thursday());
      await vi.waitFor(() => expect(columns()[3]).toEqual(["hold", "hold"]));
      await unmount(app);
      await mounted(thursday(), readiness, { snapFailed: true });
      await vi.waitFor(() => expect(columns()).toEqual([DAY, ["This week", "Recent activities"], ["Coming up", "Season"]]));
    });

    it("a plan with no season, or no plan items, draws no season card", async () => {
      windowFor(3);
      planPage.season = null;
      await mounted(thursday(), readiness, { snap });
      await vi.waitFor(() => expect(columns()[2]).toEqual(["Coming up"]));
      await unmount(app);
      await mounted(thursday(), readiness, { snap, hasPlan: false });
      await vi.waitFor(() => expect(columns()[2]).toEqual(["Coming up"]));
    });

    it("a season read that failed is asked again on the next refresh, and the card comes back", async () => {
      windowFor(3);
      let fail = true;
      fetch.mockImplementation(async (url) => (String(url).includes("/api/plan")
        ? (fail ? json({ detail: "down" }, 503) : json(planPage)) : json({ activities: recorded })));
      const props = liveProps({ plan: thursday(), readiness, hasPlan: true, snap, refreshVersion: 0 });
      app = mount(Today, { target, props });
      await vi.waitFor(() => expect(columns()[2]).toEqual(["Coming up"]));
      fail = false;
      props.refreshVersion = 1;
      flushSync();
      await vi.waitFor(() => expect(columns()[2]).toEqual(["Coming up", "Season"]));
    });

    it("below 1280 px: the phone's one column, and nothing coming up", async () => {
      await mounted(thursday());
      expect(target.querySelector(".page").classList.contains("desk")).toBe(false);
      expect(columns()).toEqual([["Thu 19 Nov", "days", "check-ins", "This week", "Daily work", "Recent activities", "Overnight"]]);
      expect(target.querySelector("#coming-h")).toBeNull();
    });

    it("coming up lists the sessions after today, their day, time, distance and key, each opening its session", async () => {
      windowFor(3);
      await mounted(thursday(), readiness, { snap });
      const rows = [...target.querySelectorAll("[aria-labelledby=coming-h] .crow")];
      expect(rows.map((r) => r.querySelector(".cttl").textContent))
        .toEqual(["Sweet-spot ride, Bike", "Long run, Run", "Ankle routine, Run"]);
      expect(rows.map((r) => r.querySelector(".cmeta").textContent))
        .toEqual(["Fri 20 Nov · 1:30 h · Key", "Sat 21 Nov · 1:40 h", "Sat 21 Nov · 10 min"]);
      rows[1].click();
      expect(sessionNav.openId).toBe("s_sat0000001");
    });

    it("on the week's last day coming up runs on into the next week", async () => {
      windowFor(2);
      const plan = thursday();
      plan.today = "2026-11-22";
      plan.upcoming = [run("s_mon0000001", "2026-11-23", { title: "Easy run" }), run("s_tue0000001", "2026-11-24", { title: "Intervals" })];
      await mounted(plan, readiness, { snap });
      expect([...target.querySelectorAll("[aria-labelledby=coming-h] .cttl")].map((el) => el.textContent))
        .toEqual(["Easy run, Run", "Intervals, Run"]);
    });

    it("a column left with no card is not drawn: no coming up, season or Stats cards at 2080 px gives two", async () => {
      windowFor(4);
      planPage.season = null;
      const plan = thursday();
      plan.next_session = null;
      plan.upcoming = [];
      plan.weeks[0].sessions = plan.weeks[0].sessions.slice(0, 2);
      await mounted(plan, null, { snapFailed: true });
      expect(target.querySelector("#coming-h")).toBeNull();
      await vi.waitFor(() => expect(columns()).toEqual([["Thu 19 Nov", "days", "check-ins", "Daily work"], ["This week", "Recent activities"]]));
      expect(target.querySelector(".page").style.getPropertyValue("--cols")).toBe("2");
    });

    it("a window resized across the steps moves the cards, never the day's check-ins", async () => {
      // A window whose width the test sets: matchMedia answers from it, and tells its listeners when it changes.
      let width = 3100;
      const listeners = new Set();
      const minOf = (query) => Number(query.match(/min-width: (\d+)px/)[1]);
      vi.stubGlobal("matchMedia", vi.fn((query) => ({
        get matches() { return width >= minOf(query); }, media: query,
        addEventListener: (_, f) => listeners.add(f), removeEventListener: (_, f) => listeners.delete(f),
      })));
      const resize = (w) => { width = w; for (const f of [...listeners]) f(new Event("change")); flushSync(); };
      inbox.items = [{ id: "q_knee", kind: "scale_0_10", title: "Left knee pain 0-10?", body: null, answer: null, answered: false }];
      await mounted(thursday(), readiness, { snap });
      const checkIn = target.querySelector("[data-inbox-item=q_knee]");
      await vi.waitFor(() => expect(columns()).toHaveLength(6));
      resize(2600);
      expect(columns()).toHaveLength(5);
      resize(1700);
      expect(columns()).toHaveLength(3);
      resize(1400);
      expect(columns()).toEqual([DAY, ["This week", "Coming up", "Recent activities"]]);
      resize(1000);
      expect(columns()).toHaveLength(1);
      expect(target.querySelector("#coming-h")).toBeNull();
      expect(target.querySelector("[data-inbox-item=q_knee]")).toBe(checkIn);
    });

    it("before the first plan: the day's column alone, its check-ins under it, as wide as a phone's", () => {
      windowFor(6);
      app = mount(Today, { target, props: { plan: null } });
      flushSync();
      expect(columns()).toEqual([["No plan yet", "check-ins"]]);
      expect(target.querySelector(".page").classList.contains("desk")).toBe(false);
    });
  });
});
