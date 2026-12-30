import { afterEach, describe, expect, it, test } from "vitest";
import Plan from "./Plan.svelte";
import BottomNav from "./BottomNav.svelte";
import SideNav from "./SideNav.svelte";
import { parseAppHash } from "../routes.js";
import { emptyPlan as empty, fullPlan, ongoingPlan } from "../fixtures/plan.js";
import { bare, markup } from "../testing.js";
import { flushSync, mount, unmount } from "svelte";
import { accountDigest, clearPlanTab, planTab, restorePlanTab, setPlanTab } from "../planTab.svelte.js";
import { acceptIdentity } from "../auth.svelte.js";

const text = (html) => bare(html).replace(/<[^>]+>/g, " ").replace(/&nbsp;/g, " ").replace(/\s+/g, " ");

describe("the Plan screen (P3-SPEC PR B)", () => {
  test("every section, in the owner's order", () => {
    const html = text(markup(Plan, { plan: fullPlan(), waiting: 1 }));
    const order = ["Due and open", "Season", "Weeks of Base 2", "Rules", "Everything your coach remembers"]
      .map((h) => html.indexOf(h));
    expect(order.every((at) => at >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });

  // The week's intent read its sources aloud ("(R19)", "fact i_…"; the phone review of 2026-12-27).
  test("a week's intent is its words, without the coach's sources: this week's whole, the others' first lines", () => {
    const plan = fullPlan();
    const [past, now] = [plan.weeks[0], plan.weeks.find((w) => w.start_date <= plan.today && w.end_date >= plan.today)];
    past.intent = "more bike time (R19)";
    now.intent = "hold the hours (episode i_a1b2)";
    const body = bare(markup(Plan, { plan }));
    expect(body).toMatch(/<span class="body[^"]* clamp"[^>]*>More bike time\.</);
    expect(body).toMatch(/<span class="body(?![^"]*clamp)[^"]*"[^>]*>Hold the hours\.</);
  });

  test("a due line says its state in words, never by colour alone, and never as a chip", () => {
    const body = bare(markup(Plan, { plan: fullPlan() }));
    const html = text(body);
    for (const words of ["Check: Base 2 exit 5 days overdue", "Injury check 1 day overdue",
      "Review: No downhill run repeats Today", "Check: Two swims a week hold CSS. In 14 days"]) expect(html).toContain(words);
    // DESIGN.md: chips only to choose, never to state (the design audit of 2026-12-03 counted about 25).
    expect(body).not.toMatch(/class="tag[ "]/);
    // What is due is the athlete's Claude's to settle: said in the quiet ink, never as an alarm.
    expect(body).not.toMatch(/\bwarn\b/);
  });

  // The plan's gaps are the athlete's Claude's to fill, and the weeks below say which have no role:
  // one line says how many, and Show lists them (the audit found four gap rows opening the screen).
  test("the plan's gaps fold into one line", () => {
    const html = text(markup(Plan, { plan: fullPlan() }));
    expect(html).toContain("3 gaps in the plan Show");
    expect(html).not.toContain("has no role yet");
    expect(html).not.toContain("Gap");
  });

  test("the check-ins that wait come first, from the inbox count, with a way to Today", () => {
    const one = bare(markup(Plan, { plan: fullPlan(), waiting: 1 }));
    expect(text(one)).toContain("Due and open 1 check-in waits on you Today ›");
    expect(one).toMatch(/<button[^>]*class="go[^"]*"[^>]*>Today/);
    expect(text(markup(Plan, { plan: fullPlan(), waiting: 2 }))).toContain("2 check-ins wait on you");
    expect(text(markup(Plan, { plan: fullPlan(), waiting: 0 }))).not.toContain("wait on you");
  });

  test("the current phase is marked by its word as well as its colour", () => {
    const html = bare(markup(Plan, { plan: fullPlan() }));
    expect(html).toMatch(/class="state now[^"]*">Now</);
    expect(html).toContain('aria-label="Season from Nov 2026 to Jun 2027: 2 phases, 2 goals; today in Base 2."');
    expect(text(html)).toContain("Raise the aerobic floor on the bike.");
    // The goals are their own list under a visible name, not phases out of date order (round 30).
    expect(html).toMatch(/<h3 class="subh[^"]*" id="plan-goals-h">Goals<\/h3>\s*<ul class="rows goals-list[^"]*" aria-labelledby="plan-goals-h"/);
  });

  // A week is named as the Calendar names it, its days beside the name: a 56 px column of "W49" over
  // its days broke "30 Nov – 6 Dec" over three lines on a phone (the design audit of 2026-12-03).
  test("each week is a named button to its Calendar week, with its role, hours and drafts", () => {
    const html = bare(markup(Plan, { plan: fullPlan() }));
    expect(html).toContain('aria-label="This week, 23–29 Nov: Hold. Open it in the Calendar"');
    expect(text(html)).toContain("Last week 16–22 Nov Step More bike time.");
    expect(text(html)).toContain("Next week 30 Nov – 6 Dec Step Long ride to 3:30 h.");
    // The role is a word at the row's end, as every section's state is; never a chip.
    expect(html).toMatch(/<span class="state[^"]*">Hold<\/span>/);
    // Each fact whole, so a narrow line breaks after the dot (the critic read "10 / sessions drafted").
    expect(html).toMatch(/<span class="fact[^"]*">Aimed for 7:30–8 h<\/span>(\u00a0|&nbsp;)· <span class="fact[^"]*">5 sessions drafted</);
    expect(text(html)).toContain("Aimed for 8–9:30 h · Not drafted yet");
    expect(text(html)).toContain("Week 51 14–20 Dec No role Not drafted yet");
    expect(html).not.toMatch(/>W\d\d</);
  });

  // A rule says what it is and what it asks; who set it, why and until when are its entry in Memory.
  test("a rule says its title and its limit, and opens its entry", () => {
    const html = bare(markup(Plan, { plan: fullPlan() }));
    expect(text(html)).toContain("Rules No downhill run repeats Flat or uphill repeats only. Friday evenings stay free");
    expect(html).toMatch(/<a class="to rule[^"]*" href="#\/profile\/memory\/i_r">/);
  });

  test("a goal without a race says its type and its review, with no mark of the season's line", () => {
    const html = text(markup(Plan, { plan: ongoingPlan() }));
    expect(html).toContain("Ten pull-ups in one set Review Wed 27 Jan");
    expect(html).toContain("Performance · Target: From a dead hang, chin over the bar.");
    expect(html).toContain("Best logged set, pull up: 4 reps at the start, 6 reps since");
    expect(html).toContain("Review: Learn to breathe on both sides In 6 days");
    // The line and its sentence are the events' alone, and so are the triangles.
    const body = bare(markup(Plan, { plan: ongoingPlan() }));
    expect(body).toContain("2 phases, 2 goals; today in Base 2.");
    expect(body.match(/class="gmark/g)).toHaveLength(2);
  });

  test("a plan of ongoing goals alone draws no line, and its card is the goals'", () => {
    const plan = ongoingPlan();
    plan.season = { ...plan.season, phases: [], goals: plan.season.goals.filter((g) => !g.on) };
    const body = bare(markup(Plan, { plan }));
    expect(body).toMatch(/<h2 id="plan-season-h"[^>]*>Goals<\/h2>/);
    expect(body).not.toContain('role="img"');
    expect(body).not.toContain("plan-goals-h");
  });

  test("a due line, a phase and a goal each open their entry in Memory; a gap opens none", () => {
    const html = bare(markup(Plan, { plan: fullPlan() }));
    for (const [id, words] of [["i_g", "Check: Base 2 exit"], ["i_r", "Review: No downhill run repeats"],
      ["i_e", "Injury check"], ["i_p1", "Base 2"], ["i_a", ""]]) {
      expect(html).toMatch(new RegExp(`<a class="to[^"]*" href="#/profile/memory/${id}">\\s*<span class="ititle[^"]*">${words}`));
    }
    expect(html).toMatch(/<a class="card to everything[^"]*" href="#\/profile\/memory">/);
    expect(html).not.toMatch(/href="#\/profile\/memory\/(null|undefined)?"/);
  });

  test("empty sections are left out", () => {
    const html = text(markup(Plan, { plan: { ...fullPlan(), due: [], rules: [] } }));
    for (const h of ["Due and open", "Rules"]) expect(html).not.toContain(h);
    expect(html).toContain("Season");
  });

  test("no plan at all is said once", () => {
    const html = text(markup(Plan, { plan: empty() }));
    expect(html).toContain("No plan above the sessions yet");
    expect(html).not.toContain("Due and open");
  });

  test("the plan's words are text, never markup", () => {
    const plan = fullPlan();
    plan.rules[0].title = "<img src=x onerror=alert(1)>";
    const html = markup(Plan, { plan });
    expect(html).not.toContain("<img src=x");
    expect(html).toContain("&lt;img src=x");
  });

  test("an unreadable item is counted, not hidden", () => {
    const html = text(markup(Plan, { plan: { ...fullPlan(), unreadable: 2 } }));
    expect(html).toContain("2 items could not be read and are left out.");
  });
});

describe("the Plan tab", () => {
  test("shows between Calendar and Stats only with a plan", () => {
    const without = text(markup(BottomNav, { active: "today", onselect: () => {} }));
    expect(without).not.toContain("Plan");
    const withPlan = text(markup(BottomNav, { active: "plan", onselect: () => {}, withPlan: true }));
    expect(withPlan.indexOf("Calendar")).toBeLessThan(withPlan.indexOf("Plan"));
    expect(withPlan.indexOf("Plan")).toBeLessThan(withPlan.indexOf("Stats"));
    expect(bare(markup(BottomNav, { active: "plan", onselect: () => {}, withPlan: true })))
      .toMatch(/aria-label="Plan" aria-current="page"/);
    const side = text(markup(SideNav, { active: "today", onselect: () => {}, withPlan: true }));
    expect(side.indexOf("Calendar")).toBeLessThan(side.indexOf("Plan"));
    expect(text(markup(SideNav, { active: "today", onselect: () => {} }))).not.toContain("Plan");
  });

  test("#/plan is a route of its own", () => {
    expect(parseAppHash("#/plan")).toEqual({ kind: "mode", mode: "plan" });
  });
});


describe("the Plan screen, mounted", () => {
  let app = null;
  let target = null;

  function show(plan, props = {}) {
    target = document.createElement("div");
    document.body.appendChild(target);
    app = mount(Plan, { target, props: { plan, ...props } });
    flushSync();
    return target;
  }

  afterEach(() => {
    if (app) unmount(app);
    target?.remove();
    app = null;
    target = null;
  });

  it("draws two measures of one name (two test results on one goal)", () => {
    const plan = fullPlan();
    const twice = { label: "Test result", then: null, then_on: null, today: null, today_on: null };
    plan.season.goals[1].measures = [twice, { ...twice }];
    expect([...show(plan).querySelectorAll(".goals-list .sub.tnum")].length).toBe(2);
  });

  it("says when a value is not shown, and that thresholds could not be read", () => {
    const plan = fullPlan();
    plan.season.goals[1].measures = [{ label: "Test result", then: null, then_note: "not shown here", then_on: null,
                                       today: null, today_on: null }];
    plan.thresholds_note = "Your thresholds couldn't be read when this page was built.";
    const goals = show(plan).querySelector(".goals-list");
    expect(goals.querySelector(".sub.tnum").textContent).toBe("Test result when written: not shown here");
    expect(goals.textContent).toContain("Your thresholds couldn't be read");
  });

  it("sets its sections in two stacks, in the phone's order: what is due and the season, then the rest", () => {
    const el = show(fullPlan(), { waiting: 1 });
    const stacks = [...el.querySelectorAll(".page > .cols > .col")];
    expect(stacks.map((col) => [...col.querySelectorAll("h2")].map((h) => h.id))).toEqual([
      ["plan-due-h", "plan-season-h"], ["plan-weeks-h", "plan-rules-h"]]);
    expect(stacks[1].querySelectorAll(".grp").length).toBe(2);
  });

  it("an empty plan says so, and still leads to Memory", () => {
    const el = show(empty());
    expect(el.querySelector(".col #plan-empty-h")).not.toBeNull();
    expect(el.querySelector("a.everything").getAttribute("href")).toBe("#/profile/memory");
  });

  // Svelte drops the space at the start of an element's text when it mounts: the capture of
  // 2026-12-03 read "Today›" and Profile's "Training zones→".
  it("keeps the space before the way to Today", () => {
    const el = show(fullPlan(), { waiting: 1 });
    expect(el.querySelector("button.go").textContent).toBe("Today ›");
  });

  it("Show lists the plan's gaps under their line, and Hide folds them again", () => {
    const el = show(fullPlan());
    const fold = [...el.querySelectorAll("li.gaps button.go")][0];
    expect(fold.getAttribute("aria-expanded")).toBe("false");
    expect(el.querySelector("#plan-gaps")).toBeNull();
    fold.click();
    flushSync();
    expect(fold.getAttribute("aria-expanded")).toBe("true");
    expect([...el.querySelectorAll("#plan-gaps li")].map((li) => li.textContent)).toEqual([
      "Week 51, 2026 has no role yet", "Half-distance triathlon: no phase covers it", "No phase from Mon 21 Dec to Sun 27 Dec"]);
    fold.click();
    flushSync();
    expect(el.querySelector("#plan-gaps")).toBeNull();
  });

  it("the Plan tab's flag is kept for its own account only", () => {
    setPlanTab(true, "a@example.test");
    restorePlanTab("b@example.test");
    expect(planTab.shown).toBe(false);
    restorePlanTab("a@example.test");
    expect(planTab.shown).toBe(true);
    // The email never reaches storage, only a digest of it.
    expect(localStorage.getItem("traen.planTab")).toBe(accountDigest("a@example.test"));
    expect(JSON.stringify({ ...localStorage })).not.toContain("example.test");
    setPlanTab(false, "a@example.test");
    restorePlanTab("a@example.test");
    expect(planTab.shown).toBe(false);
    setPlanTab(true, "a@example.test");
    clearPlanTab();
    expect(localStorage.getItem("traen.planTab")).toBeNull();
    expect(planTab.shown).toBe(false);
  });

  it("a signed-out identity (no email from /me) removes the stored flag at once", () => {
    setPlanTab(true, "a@example.test");
    acceptIdentity({ email: null });
    expect(localStorage.getItem("traen.planTab")).toBeNull();
    expect(planTab.shown).toBe(false);
  });

  it("a week opens its Monday, and the check-in line opens Today", () => {
    const weeks = [];
    let today = 0;
    const el = show(fullPlan(), { waiting: 1, onweek: (monday) => weeks.push(monday), ontoday: () => { today += 1; } });
    el.querySelector("button.wk").click();
    el.querySelector("button.go").click();
    expect(weeks).toEqual(["2026-11-16"]);
    expect(today).toBe(1);
  });
});
