import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, test, expect } from "vitest";
import { render } from "svelte/server";
import Today from "./Today.svelte";
import { inbox } from "../inbox.svelte.js";
import { planned, soft } from "../fixtures/shoes.js";
import { bare } from "../testing.js";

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
    const body = bare(render(Today, { props: { plan: plan() } }).body);
    expect(body).toMatch(/class="daytitle[^"]*" id="day-h">Mon 28 Sep</);
    // The distance joins the sport's line (the UI review of 2026-12-02).
    expect(body).toMatch(/class="tv[^"]*">1:00<[\s\S]*?class="teye[^"]*">Run · 11 km · Key session</);
    expect(body).toMatch(/class="tv[^"]*">45<[\s\S]*?class="teye[^"]*">Bike</);
  });

  test("the day's head says how much is done and the planned time still to do", () => {
    const p = plan();
    p.weeks[0].sessions[0].status = "completed";
    expect(bare(render(Today, { props: { plan: p } }).body)).toMatch(/class="daycount[^"]*">1 of 2 done · 45 min left</);
    p.weeks[0].sessions[0].status = "today";
    expect(bare(render(Today, { props: { plan: p } }).body)).toMatch(/class="daycount[^"]*">0 of 2 done · 1:45 h left</);
  });

  test("the day's head says nothing is left once every session is done, or done in part", () => {
    const p = plan();
    p.weeks[0].sessions[0].status = "completed";
    p.weeks[0].sessions[1].status = "partial";
    expect(bare(render(Today, { props: { plan: p } }).body)).toMatch(/class="daycount[^"]*">1 of 2 done</);
  });

  test("a done session's card says Done and no distance, and its shoe is not offered", () => {
    const p = plan();
    p.weeks[0].sessions[0] = { ...p.weeks[0].sessions[0], status: "completed",
                               shoe: planned({ warning: null, options: [soft], session_id: "s_hero" }) };
    const body = bare(render(Today, { props: { plan: p } }).body);
    expect(body).toMatch(/class="teye[^"]*">Run · Key session</);
    expect(body).not.toContain('class="tshoe');
  });

  test("every session of the day is the same compact card, opening its session", () => {
    const body = bare(render(Today, { props: { plan: plan() } }).body);
    expect(body.match(/<button type="button" class="tile/g)).toHaveLength(2);
    expect(body).toContain('data-session="s_hero"');
    expect(body).toContain('data-session="s_also"');
    expect(body).not.toContain("Also today");
    expect(body).not.toContain('class="hero');
  });

  test("a finished session's card is in the done surface and says Done", () => {
    const p = plan();
    p.weeks[0].sessions[1].status = "completed";
    const body = bare(render(Today, { props: { plan: p } }).body);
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
    const body = bare(render(Today, { props: { plan: p } }).body);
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
    const body = bare(render(Today, { props: { plan: p } }).body);
    expect(body).toMatch(/1:20<\/span><span class="unit[^"]*">h<\/span>.*?<span class="cap[^"]*">Trained</s);
    const calendar = readFileSync(join(import.meta.dirname, "Calendar.svelte"), "utf8");
    expect(calendar).toMatch(/figures\.done\.unit\} size="normal" caption="Trained"/);
  });

  test("reads in order: the day's sessions in the plan's order, the check-ins, then the week", () => {
    inbox.items = [checkIn("q_knee")];
    const body = bare(render(Today, { props: { plan: plan() } }).body);
    const at = (text) => body.indexOf(text);
    expect(at("VO2max 5x4 min")).toBeLessThan(at("Easy spin"));
    expect(at("Easy spin")).toBeLessThan(at("Left knee pain 0-10?"));
    expect(at("Left knee pain 0-10?")).toBeLessThan(at("This week"));
  });

  test("a session already done says so, and stays on the screen when it is the day's only one", () => {
    const p = plan();
    p.weeks[0].sessions = [{ ...p.weeks[0].sessions[0], status: "completed" }];
    const body = bare(render(Today, { props: { plan: p } }).body);
    expect(body).toContain("VO2max 5x4 min");
    expect(body).toMatch(/class="tick[^"]*" role="img" aria-label="Done"/);
    expect(body).not.toContain('class="daycount');
  });
});

describe("Today's check-ins", () => {
  test("the check-ins sit right under the day's sessions, with no counter above them", () => {
    inbox.items = [checkIn("q_knee")];
    const body = bare(render(Today, { props: { plan: plan() } }).body);
    expect(body).toMatch(/data-inbox-item="q_knee"/);
    expect(body).not.toContain('class="waiting');
    expect(body).not.toContain("coach");
  });
});

describe("Today's other states (m003 UX-007, UX-017)", () => {
  test("before the first plan, the check-ins still show", () => {
    inbox.items = [checkIn("q_knee")];
    const body = bare(render(Today, { props: { plan: { today: "2026-09-28", weeks: [] } } }).body);
    expect(body).toContain("No plan yet");
    expect(body).toMatch(/data-inbox-item="q_knee"[\s\S]*Left knee pain 0-10\?/);
  });

  test("the week says how much is done in words", () => {
    const p = plan();
    p.weeks[0].sessions[1].status = "completed";
    const body = bare(render(Today, { props: { plan: p } }).body);
    expect(body).toContain("1 of 3 done");
  });
});

describe("Today's week card (the UI review of 2026-12-02)", () => {
  const withRole = (role) => {
    const p = plan();
    p.weeks[0].role = { role, intent: "hold the volume while travelling", hours_min: null, hours_max: null };
    return bare(render(Today, { props: { plan: p } }).body);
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
    const body = bare(render(Today, { props: { plan: p } }).body);
    // The shoe follows the duration's line, outside it.
    expect(body).toMatch(/class="teye[^"]*">Run · 11 km · Key session<\/span>\s*<\/span>\s*<span class="tshoe[^"]*">Shoe: Soft pair, not confirmed</);
  });

  test("the next session on a rest day names its shoe in a line", () => {
    const rest = plan({ sessions: [] });
    rest.next_session = { id: "s_test", date: "2026-09-30", title: "Threshold test", duration_min: 50,
                          shoe: shoe({ session_id: "s_test", shoe: null, chosen_by: null, rule_line: null,
                                       prompt: "Pick the shoe you test in." }) };
    expect(bare(render(Today, { props: { plan: rest } }).body)).toContain(">Pick the shoe you test in.<");
  });
});
