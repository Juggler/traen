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

  test("a due line says its state in words, never by colour alone", () => {
    const html = text(render(Plan, { props: { plan: fullPlan() } }).body);
    for (const words of ["Gate: Base 2 exit 5 days overdue", "Injury check 1 day overdue",
      "Review: No downhill run repeats Today", "Check: Two swims a week hold CSS. In 14 days",
      "Week 51, 2026 has no role yet Gap", "Half-distance triathlon: no phase covers it Gap",
      "No phase from Mon 21 Dec to Sun 27 Dec Gap"]) expect(html).toContain(words);
  });

  test("the check-ins that wait come from the inbox count, with a way to Today", () => {
    const one = bare(render(Plan, { props: { plan: fullPlan(), waiting: 1 } }).body);
    expect(text(one)).toContain("1 check-in waits on you");
    expect(one).toMatch(/<button[^>]*class="go[^"]*"[^>]*>Today/);
    expect(text(render(Plan, { props: { plan: fullPlan(), waiting: 2 } }).body)).toContain("2 check-ins wait on you");
    expect(text(render(Plan, { props: { plan: fullPlan(), waiting: 0 } }).body)).not.toContain("wait on you");
  });

  test("the current phase is marked by its word as well as its colour", () => {
    const html = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toMatch(/class="tag now[^"]*">Now</);
    expect(html).toContain('aria-label="Season from Nov 2026 to Jun 2027: 2 phases, 2 goals; today in Base 2."');
    expect(text(html)).toContain("Raise the aerobic floor on the bike.");
  });

  test("each week is a named button to its Calendar week, with its role, hours and drafts", () => {
    const html = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toContain('aria-label="Week 48, 23–29 Nov, this week: Hold. Open it in the Calendar"');
    expect(text(html)).toContain("Aimed for 7:30–8 h · 5 sessions drafted");
    expect(text(html)).toContain("Aimed for 8–9:30 h · Not drafted yet");
    expect(text(html)).toContain("W51 14–20 Dec No role");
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

  test("a hypothesis past its check day says so in words", () => {
    const html = text(render(Plan, { props: { plan: fullPlan() } }).body);
    expect(html).toContain("Two swims a week hold CSS. Check was Sun 15 Nov");
    expect(html).toContain("The lower saddle helps. Check Sat 12 Dec");
  });

  test("ten changes show; the rest behind All changes; a before is said, not only struck", () => {
    const html = bare(render(Plan, { props: { plan: fullPlan() } }).body);
    expect((html.match(/class="chg/g) ?? []).length).toBe(10);
    expect(html).toMatch(/aria-expanded="false"[^>]*>All changes \(12\)/);
    expect(text(html)).toContain("Role Before: step After: hold");
    expect(text(html)).toContain("Starts Before: not stated After: Mon 23 Nov");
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
