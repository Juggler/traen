import { afterEach, describe, expect, it, test } from "vitest";
import Plan from "./Plan.svelte";
import BottomNav from "./BottomNav.svelte";
import SideNav from "./SideNav.svelte";
import { parseAppHash } from "../routes.js";
import { emptyPlan as empty, fullPlan } from "../fixtures/plan.js";
import { bare, markup } from "../testing.js";
import { flushSync, mount, unmount } from "svelte";
import { accountDigest, clearPlanTab, planTab, restorePlanTab, setPlanTab } from "../planTab.svelte.js";
import { acceptIdentity } from "../auth.svelte.js";

const text = (html) => bare(html).replace(/<[^>]+>/g, " ").replace(/&nbsp;/g, " ").replace(/\s+/g, " ");

describe("the Plan screen (P3-SPEC PR B)", () => {
  test("every section, in the owner's order", () => {
    const html = text(markup(Plan, { plan: fullPlan(), waiting: 1 }));
    const order = ["Due and open", "Season", "Weeks of Base 2", "In force", "Open hypotheses", "Changes"]
      .map((h) => html.indexOf(h));
    expect(order.every((at) => at >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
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

  // A change says New or Withdrawn as a word in its line, its space kept (a template's {#if} drops
  // the space at its start: the first capture read "Other source· Added").
  test("a change says Added in its line, not a chip", () => {
    const body = bare(markup(Plan, { plan: fullPlan() }));
    const whens = [...body.matchAll(/<span class="when[^"]*">([^<]*)<\/span>/g)].map((m) => m[1]);
    expect(whens.some((w) => w.endsWith(" · Added"))).toBe(true);
    expect(whens.every((w) => !/\S· /.test(w))).toBe(true);
    expect(text(body)).not.toMatch(/\bNew\b/);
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

  test("a rule says who set it, its sports, what lifts it and its review", () => {
    const html = text(markup(Plan, { plan: fullPlan() }));
    expect(html).toContain("No downhill run repeats Restriction Set by Clinician Sports Run Lifts when Two weeks");
    expect(html).toContain("Review Wed 25 Nov");
    expect(html).toContain("Friday evenings stay free Plan rule Set by You Sports All sports Phase Base 2");
    expect(html).not.toContain("Set by Your Claude");
    expect(html).toContain("Review Standing");
  });

  test("a hypothesis's measures as written and today", () => {
    const html = text(markup(Plan, { plan: fullPlan() }));
    expect(html).toContain("CSS when written: 1:22 /100 m, today: 1:21 /100 m");
    expect(html).toContain("Longest session, bike when written: 2:05 h");
  });

  // How late a check is, Due and open says once; a hypothesis says its check day, passed or not (the
  // critic of 2026-12-03 read "4 days overdue" and "Check was Sun 29 Nov" as two facts).
  test("a hypothesis says its check day, passed or not", () => {
    const html = text(markup(Plan, { plan: fullPlan() }));
    expect(html).toContain("Two swims a week hold CSS. Check Sun 15 Nov");
    expect(html).toContain("The lower saddle helps. Check Sat 12 Dec");
    expect(html).not.toContain("Check was");
    expect(html).not.toMatch(/Open · /);
  });

  // A change folds to its day, item, reason in two lines and the fields it changed: production's ten
  // changes ran 6,300 px on a phone (2026-12-03). Opened, it says each before and after (mounted, below).
  test("ten changes show, the rest behind All changes; each names the fields it changed", () => {
    const html = bare(markup(Plan, { plan: fullPlan() }));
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

  test("a due line with its item below is a control that goes to it", () => {
    const html = bare(markup(Plan, { plan: fullPlan() }));
    expect(html).toMatch(/<button type="button" class="jump[^"]*">\s*<span class="ititle[^"]*">Check: Base 2 exit<\/span>/);
    expect(html).toMatch(/<button type="button" class="jump[^"]*">\s*<span class="ititle[^"]*">Review: No downhill run repeats/);
    // An injury check has no item on this screen: a line, not a control.
    expect(html).not.toMatch(/class="jump[^"]*">\s*<span class="ititle[^"]*">Injury check/);
    expect(html).toMatch(/<li[^>]*id="item-i_g"/);
  });

  test("empty sections are left out", () => {
    const plan = { ...fullPlan(), due: [], hypotheses: [], changes: [] };
    const html = text(markup(Plan, { plan }));
    for (const h of ["Due and open", "Open hypotheses", "Changes"]) expect(html).not.toContain(h);
    expect(html).not.toContain("Gates");
    expect(html).toContain("In force");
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

  it("draws two measures of one name (two test results on one hypothesis)", () => {
    const plan = fullPlan();
    const twice = { label: "Test result", then: null, then_on: null, today: null, today_on: null };
    plan.hypotheses[0].measures = [twice, { ...twice }];
    plan.season.goals[1].measures = [twice, { ...twice }];
    const el = show(plan);
    expect([...el.querySelectorAll("#item-i_g .mline")].map((m) => m.textContent.split(" when")[0]))
      .toEqual(["Test result", "Test result"]);
    expect([...el.querySelectorAll(".goals-list .sub.tnum")].length).toBe(2);
  });

  it("All changes shows the rest, and Fewer changes hides them again", () => {
    const el = show(fullPlan());
    const more = el.querySelector("button.more");
    expect(el.querySelectorAll("li.chg").length).toBe(10);
    more.click();
    flushSync();
    expect(el.querySelectorAll("li.chg").length).toBe(12);
    expect(more.getAttribute("aria-expanded")).toBe("true");
    expect(more.textContent.trim()).toBe("Fewer changes");
    more.click();
    flushSync();
    expect(el.querySelectorAll("li.chg").length).toBe(10);
  });

  it("says when a value is not shown, that thresholds could not be read, and marks a withdrawn item", () => {
    const plan = fullPlan();
    plan.hypotheses[0].measures = [{ label: "Test result", then: null, then_note: "not shown here", then_on: null,
                                     today: null, today_on: null }];
    plan.thresholds_note = "Your thresholds couldn't be read when this page was built.";
    plan.changes[1].withdrawn = true;
    const el = show(plan);
    const hypothesis = el.querySelector("#item-i_g");
    expect(hypothesis.querySelector(".mline").textContent).toBe("Test result when written: not shown here");
    expect(hypothesis.textContent).toContain("Your thresholds couldn't be read");
    expect(el.querySelectorAll("li.chg")[1].textContent).toContain("Withdrawn");
  });

  it("a change opens to each field's before and after, and shuts again", () => {
    const el = show(fullPlan());
    const head = el.querySelector('button.head[aria-controls="plan-change-0"]');
    const region = () => el.querySelector("#plan-change-0");
    expect(region().textContent.replace(/\s+/g, " ")).toContain("Changed: role, starts");
    head.click();
    flushSync();
    expect(head.getAttribute("aria-expanded")).toBe("true");
    const said = region().textContent.replace(/\s+/g, " ");
    expect(said).toContain("Role Before: step After: hold");
    expect(said).toContain("Starts Before: not stated After: Mon 23 Nov");
    expect(region().querySelector(".clamp")).toBeNull();
    head.click();
    flushSync();
    expect(region().textContent).not.toContain("Before:");
  });

  it("a due hypothesis's line lands on the hypothesis below", async () => {
    const plan = fullPlan();
    plan.due = [{ kind: "hypothesis", state: "soon", label: "The lower saddle helps.", item_id: "i_h2",
                  due_on: "2026-12-12", days: 17 }];
    const el = show(plan);
    el.querySelector("button.jump").click();
    await new Promise((r) => setTimeout(r, 0));
    flushSync();
    const hypothesis = el.querySelector("#item-i_h2");
    expect(document.activeElement).toBe(hypothesis);
    expect(hypothesis.querySelector(".kv").textContent).toContain("Would change it");
  });

  it("sets its sections in two stacks, in the phone's order: what is due first, what is in force second", () => {
    const el = show(fullPlan(), { waiting: 1 });
    const stacks = [...el.querySelectorAll(".page > .cols > .col")];
    expect(stacks.map((col) => [...col.querySelectorAll("h2")].map((h) => h.id))).toEqual([
      ["plan-due-h", "plan-season-h", "plan-weeks-h"], ["plan-force-h", "plan-hyp-h", "plan-changes-h"]]);
  });

  it("a plan with nothing in force keeps one stack, and so does an empty one", () => {
    const plan = fullPlan();
    plan.rules = [];
    plan.hypotheses = [];
    plan.changes = [];
    expect(show(plan).querySelectorAll(".page > .cols > .col").length).toBe(1);
    unmount(app);
    target.remove();
    const empty = { ...plan, due: [], season: null, weeks: [] };
    const el = show(empty);
    expect(el.querySelectorAll(".page > .cols > .col").length).toBe(1);
    expect(el.querySelector(".col #plan-empty-h")).not.toBeNull();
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
