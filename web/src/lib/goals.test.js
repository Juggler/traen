import { afterEach, describe, expect, it, vi } from "vitest";
import { BLANK, GOAL_KINDS, addGoal, changeGoal, changeWord, formOf, goalBody, secondsOf, timeFields, undoGoalChange,
  withRacesBefore } from "./goals.js";
import { fullProfile } from "./fixtures/profile.js";
import { json } from "./testing.js";

const today = "2026-11-25";
const [race, , pulls] = fullProfile().goals;
const time = (h, min, s) => ({ h, min, s });

describe("a goal's target time in its three fields", () => {
  it("is read out in hours, minutes and seconds, and back to the same seconds", () => {
    for (const [seconds, fields] of [[18600, time("5", "10", "0")], [2645, time("", "44", "5")], [3600, time("1", "0", "0")],
      [null, time("", "", "")]]) {
      expect(timeFields(seconds)).toEqual(fields);
      expect(secondsOf(fields)).toBe(seconds);
    }
  });

  it("takes 90 minutes as they are written, and nothing or zeros as no target time", () => {
    expect(secondsOf(time("", "90", ""))).toBe(5400);
    expect(secondsOf(time("0", " ", "0"))).toBeNull();
  });

  it("is no time with a decimal, a sign or letters, nor past the 30 days the plan takes", () => {
    for (const fields of [time("1.5", "", ""), time("", "-5", ""), time("5h", "", ""), time("721", "", "")]) {
      expect(secondsOf(fields)).toBeUndefined();
    }
    expect(secondsOf(time("720", "", ""))).toBe(2_592_000);
  });
});

describe("what a goal's form sends", () => {
  it("states a new race whole, and nothing of a race for another kind", () => {
    const filled = { ...BLANK, title: " Harbour 10 km ", on: "2027-06-20", priority: "B", time: time("", "44", "") };
    expect(goalBody(filled, { today }).body).toEqual({ goal_type: "event", title: "Harbour 10 km", on: "2027-06-20",
      priority: "B", target_time_s: 2640, target: null });
    // The day and the letter typed before the kind was changed are no part of a habit.
    expect(goalBody({ ...filled, goal_type: "habit", target: "Three days a week." }, { today }).body)
      .toEqual({ goal_type: "habit", title: "Harbour 10 km", target: "Three days a week." });
  });

  it("states of a goal that stands only what now says something else", () => {
    const form = formOf(race);
    expect(goalBody(form, { goal: race, today }).body).toEqual({});
    expect(goalBody({ ...form, time: time("5", "", ""), target: "" }, { goal: race, today }).body)
      .toEqual({ target_time_s: 18000, target: null });
    expect(goalBody({ ...formOf(pulls), title: "Twelve pull-ups" }, { goal: pulls, today }).body)
      .toEqual({ title: "Twelve pull-ups" });
  });

  it("names the first field to put right, in the form's order, and says what to do", () => {
    const filled = { ...BLANK, title: "Harbour 10 km", on: "2027-06-20", priority: "B" };
    for (const [change, field, error] of [
      [{ title: "  ", on: "" }, "title", "Give the goal a name."],
      [{ on: "" }, "on", "Choose the day of the race."],
      [{ on: "2727-06-20" }, "on", "Choose the day of the race."],
      [{ on: "2026-11-24" }, "on", "That day has passed. Choose today or a later day."],
      [{ priority: null }, "priority", "Choose a priority: A, B or C."],
      [{ time: time("", "4x", "") }, "time", "Write the target time in whole hours, minutes and seconds, 720 hours at most."],
    ]) {
      expect(goalBody({ ...filled, ...change }, { today })).toEqual({ field, error });
    }
    expect(goalBody({ ...filled, on: today }, { today }).body.on).toBe(today); // a race today is still ahead
  });

  it("lets a race whose day has passed have its name put right, but not be set to another past day", () => {
    const raced = { ...race, on: "2026-11-20" };
    expect(goalBody({ ...formOf(raced), title: "Half-distance" }, { goal: raced, today }).body).toEqual({ title: "Half-distance" });
    expect(goalBody({ ...formOf(raced), on: "2026-11-21" }, { goal: raced, today }).field).toBe("on");
  });
});

describe("the goals as the card lists them", () => {
  it("puts each race under the A race it leads to, and leaves one whose A race is not shown on its own", () => {
    const g = (id, leads_to = null) => ({ id, leads_to });
    const shown = withRacesBefore([g("spring"), g("sprint", "spring"), g("relay", "spring"), g("autumn"), g("late", "gone"), g("habit")]);
    expect(shown.map(({ goal, before }) => [goal.id, before.map((b) => b.id)]))
      .toEqual([["spring", ["sprint", "relay"]], ["autumn", []], ["late", []], ["habit", []]]);
  });

  it("says what the last change was", () => {
    expect([{ added: true, was: [] }, { added: false, was: [{ label: "Day", text: null }] }, { added: false, was: [] }].map(changeWord))
      .toEqual(["Added", "Changed", "Brought back"]);
  });

  it("offers every kind of goal the plan knows, a race first", () => {
    expect(GOAL_KINDS.map((k) => k.id)).toEqual(["event", "performance", "skill", "habit", "maintenance"]);
    expect(BLANK.goal_type).toBe(GOAL_KINDS[0].id);
  });
});

describe("a goal's writes", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("name the revision the page shows, and are sent again when the server is busy", async () => {
    const busy = json({ code: "BUSY", detail: "Another change is still being saved." }, 503);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(busy).mockImplementation(async () => json({ goals: [] })));
    await changeGoal(race, { dropped: true });
    await undoGoalChange(race);
    await addGoal({ goal_type: "skill", title: "Swim breaststroke", target: null });
    const sent = fetch.mock.calls.map(([url, init]) => [init.method, url, JSON.parse(init.body)]);
    expect(sent).toEqual([
      ["PATCH", "/api/goals/i_a", { revision: 3, dropped: true }],
      ["PATCH", "/api/goals/i_a", { revision: 3, dropped: true }],
      ["POST", "/api/goals/i_a/undo", { revision: 3 }],
      ["POST", "/api/goals", { goal_type: "skill", title: "Swim breaststroke", target: null }],
    ]);
  });
});
