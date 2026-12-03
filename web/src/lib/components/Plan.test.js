import { describe, expect, test } from "vitest";
import { render } from "svelte/server";
import Plan from "./Plan.svelte";
import BottomNav from "./BottomNav.svelte";
import SideNav from "./SideNav.svelte";
import { parseAppHash } from "../routes.js";
import { emptyPlan as empty, fullPlan } from "../fixtures/plan.js";
import { bare } from "../testing.js";

const text = (html) => bare(html).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("the Plan screen (P3-SPEC PR B)", () => {
  test("every section, in the owner's order", () => {
    const html = text(render(Plan, { props: { plan: fullPlan(), waiting: 1 } }).body);
    const order = ["Due and open", "Season", "Weeks of Base 2", "In force", "Gates", "Open hypotheses", "Changes"]
      .map((h) => html.indexOf(h));
    expect(order.every((at) => at >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });

  test("a due line says its state in words, never by colour alone, and never as a chip", () => {
    const body = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    const html = text(body);
    for (const words of ["Gate: Base 2 exit 5 days overdue", "Injury check 1 day overdue",
      "Review: No downhill run repeats Today", "Check: Two swims a week hold CSS. In 14 days"]) expect(html).toContain(words);
    // DESIGN.md: chips only to choose, never to state (the design audit of 2026-12-03 counted about 25).
    expect(body).not.toMatch(/class="tag[ "]/);
    // What is due is the athlete's Claude's to settle: said in the quiet ink, never as an alarm.
    expect(body).not.toMatch(/\bwarn\b/);
  });

  // A change says New or Withdrawn as a word in its line, its space kept (a template's {#if} drops
  // the space at its start: the first capture read "Other source· Added").
  test("a change says Added in its line, not a chip", () => {
    const body = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    const whens = [...body.matchAll(/<span class="when[^"]*">([^<]*)<\/span>/g)].map((m) => m[1]);
    expect(whens.some((w) => w.endsWith(" · Added"))).toBe(true);
    expect(whens.every((w) => !/\S· /.test(w))).toBe(true);
    expect(text(body)).not.toMatch(/\bNew\b/);
  });

  // The plan's gaps are the athlete's Claude's to fill, and the weeks below say which have no role:
  // one line says how many, and Show lists them (the audit found four gap rows opening the screen).
  test("the plan's gaps fold into one line", () => {
    const html = text(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toContain("3 gaps in the plan Show");
    expect(html).not.toContain("has no role yet");
    expect(html).not.toContain("Gap");
  });

  test("the check-ins that wait come first, from the inbox count, with a way to Today", () => {
    const one = bare(render(Plan, { props: { plan: fullPlan(), waiting: 1 } }).body);
    expect(text(one)).toContain("Due and open 1 check-in waits on you Today ›");
    expect(one).toMatch(/<button[^>]*class="go[^"]*"[^>]*>Today/);
    expect(text(render(Plan, { props: { plan: fullPlan(), waiting: 2 } }).body)).toContain("2 check-ins wait on you");
    expect(text(render(Plan, { props: { plan: fullPlan(), waiting: 0 } }).body)).not.toContain("wait on you");
  });

  test("the current phase is marked by its word as well as its colour", () => {
    const html = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toMatch(/class="state now[^"]*">Now</);
    expect(html).toContain('aria-label="Season from Nov 2026 to Jun 2027: 2 phases, 2 goals; today in Base 2."');
    expect(text(html)).toContain("Raise the aerobic floor on the bike.");
    // The goals are their own list under a visible name, not phases out of date order (round 30).
    expect(html).toMatch(/<h3 class="subh[^"]*" id="plan-goals-h">Goals<\/h3>\s*<ul class="rows goals-list[^"]*" aria-labelledby="plan-goals-h"/);
  });

  // A week is named as the Calendar names it, its days beside the name: a 56 px column of "W49" over
  // its days broke "30 Nov – 6 Dec" over three lines on a phone (the design audit of 2026-12-03).
  test("each week is a named button to its Calendar week, with its role, hours and drafts", () => {
    const html = bare(render(Plan, { props: { plan: fullPlan() } }).body);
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

  test("a rule says who set it, its sports, what lifts it and its review", () => {
    const html = text(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toContain("No downhill run repeats Restriction Set by Clinician Sports Run Lifts when Two weeks");
    expect(html).toContain("Review Wed 25 Nov");
    expect(html).toContain("Set by Your Claude Sports All sports Phase Base 2");
    expect(html).toContain("Review Standing");
  });

  test("a gate's measures as written and today, in a table with headers", () => {
    const html = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toMatch(/<th scope="col"[^>]*>When written<\/th>/);
    expect(text(html)).toContain("CSS 1:22 /100 m 1:21 /100 m");
    expect(text(html)).toContain("Longest session, bike 2:05 h –");
    expect(text(html)).toContain("When written: Thu 12 Nov.");
  });

  // How late a check is, Due and open says once; a gate and a hypothesis say their check day alike,
  // passed or not (the critic of 2026-12-03 read "4 days overdue" and "Check was Sun 29 Nov" as two facts).
  test("a gate and a hypothesis say their check day alike, passed or not", () => {
    const html = text(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toContain("Two swims a week hold CSS. Check Sun 15 Nov");
    expect(html).toContain("The lower saddle helps. Check Sat 12 Dec");
    expect(html).not.toContain("Check was");
    expect(html).not.toMatch(/Open · /);
  });

  // A change folds to its day, item, reason in two lines and the fields it changed: production's ten
  // changes ran 6,300 px on a phone (2026-12-03). Opened, it says each before and after (the browser test).
  test("ten changes show, the rest behind All changes; each names the fields it changed", () => {
    const html = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    expect((html.match(/class="chg/g) ?? []).length).toBe(10);
    expect(html).toMatch(/aria-expanded="false"[^>]*>All changes \(12\)/);
    expect(text(html)).toContain("Week 40 Reason 0. Changed: role, starts");
    expect(text(html)).not.toContain("Before:");
    expect(html).toMatch(/<button[^>]*class="head[^"]*"[^>]*aria-expanded="false"[^>]*aria-controls="plan-change-0"/);
    expect(html).toMatch(/<p class="body[^"]*\bclamp\b[^"]*">Reason 0\.<\/p>/);
    // A change with nothing more to say than its row is no control, and its reason is never cut: the
    // critic found a cut reason with nothing to tap at 320 px.
    expect(html).not.toContain('aria-controls="plan-change-1"');
    expect(html).toMatch(/<p class="body[^"]*">Reason 1\.<\/p>/);
    expect(html).not.toMatch(/<p class="body[^"]*\bclamp\b[^"]*">Reason 1\./);
  });

  test("the gates with a check day show, at least three, and the rest fold behind All gates", () => {
    const plan = fullPlan();
    const undated = (n) => ({ ...plan.gates[0], id: `i_u${n}`, title: `Standing ${n}`, due_on: null });
    plan.gates.push(undated(1), undated(2), undated(3));
    const html = text(render(Plan, { props: { plan } }).body);
    expect(html).toContain("Standing 2");
    expect(html).not.toContain("Standing 3");
    expect(html).toContain("All gates (4)");
    plan.gates.splice(1, 0, { ...plan.gates[0], id: "i_g9", title: "Dated", due_on: "2026-12-20" },
                      { ...plan.gates[0], id: "i_g8", title: "Dated too", due_on: "2026-12-27" });
    const more = text(render(Plan, { props: { plan } }).body);
    expect(more).toContain("Dated too");
    expect(more).not.toContain("Standing 1");
    expect(more).toContain("All gates (6)");
  });

  test("a due line with its item below is a control that goes to it", () => {
    const html = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toMatch(/<button type="button" class="jump[^"]*">\s*<span class="ititle[^"]*">Gate: Base 2 exit<\/span>/);
    expect(html).toMatch(/<button type="button" class="jump[^"]*">\s*<span class="ititle[^"]*">Review: No downhill run repeats/);
    // An injury check has no item on this screen: a line, not a control.
    expect(html).not.toMatch(/class="jump[^"]*">\s*<span class="ititle[^"]*">Injury check/);
    expect(html).toMatch(/<li[^>]*id="item-i_g"/);
  });

  test("a gate due above is open; any other folds to its title, check day and check", () => {
    const plan = fullPlan();
    plan.gates.push({ ...plan.gates[0], id: "i_g2", title: "Build 1 exit", due_on: null, check: "FTP 280 W." });
    const html = bare(render(Plan, { props: { plan } }).body);
    expect(html).toMatch(/aria-expanded="true" aria-controls="gate-i_g"/);
    expect(html).toMatch(/aria-expanded="false" aria-controls="gate-i_g2"/);
    expect(text(html)).toContain("Build 1 exit No check date About Base 2 FTP 280 W.");
    expect((text(html).match(/If it passes/g) ?? []).length).toBe(1);
  });

  test("empty sections are left out", () => {
    const plan = { ...fullPlan(), due: [], gates: [], hypotheses: [], changes: [] };
    const html = text(render(Plan, { props: { plan } }).body);
    for (const h of ["Due and open", "Gates", "Open hypotheses", "Changes"]) expect(html).not.toContain(h);
    expect(html).toContain("In force");
  });

  test("no plan at all is said once", () => {
    const html = text(render(Plan, { props: { plan: empty() } }).body);
    expect(html).toContain("No plan above the sessions yet");
    expect(html).not.toContain("Due and open");
  });

  test("the plan's words are text, never markup", () => {
    const plan = fullPlan();
    plan.rules[0].title = "<img src=x onerror=alert(1)>";
    const html = render(Plan, { props: { plan } }).body;
    expect(html).not.toContain("<img src=x");
    expect(html).toContain("&lt;img src=x");
  });

  test("an unreadable item is counted, not hidden", () => {
    const html = text(render(Plan, { props: { plan: { ...fullPlan(), unreadable: 2 } } }).body);
    expect(html).toContain("2 items could not be read and are left out.");
  });
});

describe("the Plan tab", () => {
  test("shows between Calendar and Stats only with a plan", () => {
    const without = text(render(BottomNav, { props: { active: "today", onselect: () => {} } }).body);
    expect(without).not.toContain("Plan");
    const withPlan = text(render(BottomNav, { props: { active: "plan", onselect: () => {}, withPlan: true } }).body);
    expect(withPlan.indexOf("Calendar")).toBeLessThan(withPlan.indexOf("Plan"));
    expect(withPlan.indexOf("Plan")).toBeLessThan(withPlan.indexOf("Stats"));
    expect(bare(render(BottomNav, { props: { active: "plan", onselect: () => {}, withPlan: true } }).body))
      .toMatch(/aria-label="Plan" aria-current="page"/);
    const side = text(render(SideNav, { props: { active: "today", onselect: () => {}, withPlan: true } }).body);
    expect(side.indexOf("Calendar")).toBeLessThan(side.indexOf("Plan"));
    expect(text(render(SideNav, { props: { active: "today", onselect: () => {} } }).body)).not.toContain("Plan");
  });

  test("#/plan is a route of its own", () => {
    expect(parseAppHash("#/plan")).toEqual({ kind: "mode", mode: "plan" });
  });
});
