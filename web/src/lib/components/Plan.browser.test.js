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

  it("a folded gate opens to what follows it and its measures; an open one shuts", () => {
    const plan = fullPlan();
    plan.gates.push({ ...plan.gates[0], id: "i_g2", title: "Build 1 exit", due_on: null });
    const el = show(plan);
    const [due, later] = [...el.querySelectorAll("li.gate button.head")];
    expect(el.querySelector("#gate-i_g2 .kv")).toBeNull();
    later.click();
    flushSync();
    expect(later.getAttribute("aria-expanded")).toBe("true");
    expect(el.querySelector("#gate-i_g2 .kv").textContent).toContain("If it passes");
    expect(el.querySelector("#gate-i_g2 .meas")).not.toBeNull();
    due.click();
    flushSync();
    expect(due.getAttribute("aria-expanded")).toBe("false");
    expect(el.querySelector("#gate-i_g .kv")).toBeNull();
  });

  it("a due gate's line brings out a folded gate, opens it and lands on it", async () => {
    const plan = fullPlan();
    const undated = (n) => ({ ...plan.gates[0], id: `i_u${n}`, title: `Standing ${n}`, due_on: null });
    plan.gates = [undated(1), undated(2), undated(3), undated(4)];
    plan.due = [{ kind: "gate", state: "soon", label: "Standing 4", item_id: "i_u4", due_on: "2026-12-01", days: 6 }];
    const el = show(plan);
    expect(el.querySelector("#item-i_u4")).toBeNull();
    el.querySelector("button.jump").click();
    await new Promise((r) => setTimeout(r, 0));
    flushSync();
    const gate = el.querySelector("#item-i_u4");
    expect(gate).not.toBeNull();
    expect(document.activeElement).toBe(gate);
    expect(gate.querySelector("button.head").getAttribute("aria-expanded")).toBe("true");
    expect(gate.querySelector(".kv").textContent).toContain("If it passes");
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
