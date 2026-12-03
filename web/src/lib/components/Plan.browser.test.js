import { afterEach, describe, expect, it } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Plan from "./Plan.svelte";
import { fullPlan } from "../fixtures/plan.js";
import { accountDigest, clearPlanTab, planTab, restorePlanTab, setPlanTab } from "../planTab.svelte.js";
import { acceptIdentity } from "../auth.svelte.js";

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

describe("the Plan screen, mounted", () => {
  it("draws two measures of one name (two test results on one gate)", () => {
    const plan = fullPlan();
    const twice = { label: "Test result", then: null, then_on: null, today: null, today_on: null };
    plan.gates[0].measures = [twice, { ...twice }];
    plan.hypotheses[0].measures = [twice, { ...twice }];
    plan.season.goals[1].measures = [twice, { ...twice }];
    const el = show(plan);
    expect([...el.querySelectorAll(".meas tbody th")].map((th) => th.textContent)).toEqual(["Test result", "Test result"]);
    expect(el.querySelectorAll(".mline").length).toBe(2);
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
    plan.gates[0].measures = [{ label: "Test result", then: null, then_note: "not shown here", then_on: null,
                                today: null, today_on: null }];
    plan.thresholds_note = "Your thresholds couldn't be read when this page was built.";
    plan.changes[1].withdrawn = true;
    const el = show(plan);
    expect(el.querySelector(".meas tbody td").textContent).toBe("not shown here");
    expect(el.querySelector(".meas .cap").textContent).toContain("Your thresholds couldn't be read");
    expect(el.querySelectorAll("li.chg")[1].textContent).toContain("Withdrawn");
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
