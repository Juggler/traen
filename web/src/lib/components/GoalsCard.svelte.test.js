import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import GoalsCard from "./GoalsCard.svelte";
import { fullProfile, newProfile } from "../fixtures/profile.js";
import { interactions } from "../interactions.svelte.js";
import { json } from "../testing.js";

let app;
let page; // the card's props: a new `page.profile` is the page read again
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("offline"))));
});
afterEach(() => {
  if (app) unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

function show(profile) {
  const props = $state({ profile });
  page = props;
  app = mount(GoalsCard, { target: document.querySelector("#page"), props });
  flushSync();
  return document.querySelector("section.card");
}
const words = (el) => el.textContent.replace(/\s+/g, " ").trim();
const all = (el, selector) => [...el.querySelectorAll(selector)];
const rows = (card) => all(card, "button.goal").map(words);
const row = (card, title) => all(card, "button.goal").find((b) => b.querySelector(".gtitle").textContent === title);
const button = (card, label) => all(card, "button").find((b) => words(b) === label);
const field = (card, label) => all(card, "label").find((l) => words(l).startsWith(label))?.control;
const press = (el) => { el.click(); flushSync(); };
function type(input, value) {
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  flushSync();
}
/** What a write answers: every goal as it then stands. */
const goalsNow = ({ goals, dropped, goals_unreadable, thresholds_note }) => ({ goals, dropped, goals_unreadable, thresholds_note });
const answer = (data, status) => fetch.mockImplementationOnce(async () => json(data, status));
const sent = () => fetch.mock.calls.map(([url, init]) => [init.method, url, JSON.parse(init.body)]);
/** Until the write pressed is answered and what it changed is drawn. */
const settled = (check) => vi.waitFor(() => { flushSync(); check(); });

describe("the Profile's goals", () => {
  it("say the name, how far off the day is, and the target, or what the goal is for where none was stated", () => {
    const card = show(fullProfile());
    expect(rows(card)).toEqual([
      "Half-distance triathlon in 28 weeks Sun 13 Jun, A race Target Under 5 h FTP 272 W, was 268 W on 12 Oct",
      "10 km road race in 11 days Sun 6 Dec, B race A pace check for the spring.",
      "Ten pull-ups in one set Performance, review Wed 27 Jan Target From a dead hang, chin over the bar. "
        + "Best logged set, pull up 6 reps since, 4 reps at the start",
      "Train three days a week Habit, review Wed 3 Feb Weeks trained, at least 3 days 5 of 8 weeks on 18 Nov",
    ]);
    // The race the season is built for leads with its weeks; the other races say theirs in the text face.
    expect(all(card, ".goal.lead .gtitle").map((t) => t.textContent)).toEqual(["Half-distance triathlon"]);
  });

  it("have the races that lead to an A race under it", () => {
    const card = show(fullProfile());
    expect(all(card, ".goals > li").length).toBe(3);
    const under = row(card, "Half-distance triathlon").closest("li").querySelector("ul");
    expect([under.getAttribute("aria-label"), ...all(under, ".gtitle").map(words)])
      .toEqual(["Races before Half-distance triathlon", "10 km road race"]);
  });

  it("say a target time as the figure, the target's words after it", () => {
    const profile = fullProfile();
    Object.assign(profile.goals[0], { target_time_s: 18_000, measures: [] });
    Object.assign(profile.goals[1], { target_time_s: 2_640 });
    const card = show(profile);
    expect(rows(card)[0]).toMatch(/A race Target 5:00:00 Under 5 h$/);
    expect(rows(card)[1]).toMatch(/B race Target 44:00$/); // what the race is for is said once it is opened
    press(row(card, "10 km road race"));
    expect(words(card.querySelector(".coachs"))).toMatch(/^What it is for A pace check for the spring\./);
  });

  it("say Today on the day, and count nothing down to a day gone by", () => {
    const profile = { ...fullProfile(), today: "2026-12-06" };
    expect(rows(show(profile))[1]).toMatch(/^10 km road race Today Sun 6 Dec/);
    unmount(app);
    expect(rows(show({ ...profile, today: "2026-12-07" }))[1]).toMatch(/^10 km road race Sun 6 Dec/);
  });

  it("read as words, without the coach's sources", () => {
    const profile = fullProfile();
    Object.assign(profile.goals[0], { target: "under 5 h (R19)", measures: [] });
    Object.assign(profile.goals[1], { role: "a pace check (fact i_a1b2)" });
    const [first, second] = rows(show(profile));
    expect([first, second].join(" ")).not.toMatch(/i_a1b2|R19/);
    expect(first).toMatch(/Target Under 5 h$/);
  });

  it("draw two measures of one name (two test results on one goal)", () => {
    const profile = fullProfile();
    const result = { label: "Test result", began: null, then: null, then_note: "not shown here", then_on: null, today: null };
    profile.goals[0].measures = [result, { ...result }];
    expect(rows(show(profile))[0]).toMatch(/(Test result not shown here ?){2}$/);
  });

  it("say when thresholds could not be read, and how many goals are left out", () => {
    const note = "Your thresholds couldn't be read when this page was built.";
    expect(words(show({ ...fullProfile(), thresholds_note: note, goals_unreadable: 1 })))
      .toContain(`${note} 1 goal could not be read and is left out.`);
    unmount(app);
    // A goal that is there but unreadable is not "no goals".
    expect(words(show({ ...newProfile(), goals_unreadable: 2 })))
      .toBe("Goals 2 goals could not be read and are left out. Add a goal");
  });
});

// The athlete's own part of a goal, changed where it is shown (step 2 of the Profile's rework: the owner asked why what
// he told the coach could not be edited in the app). What the coach adds to it is read here and kept in Memory.
describe("a goal's row", () => {
  it("opens its form in place, one goal at a time, with who changed it last and the way to its entry in Memory", () => {
    const card = show(fullProfile());
    const race = row(card, "Half-distance triathlon");
    expect([race.getAttribute("aria-expanded"), all(card, "form").length]).toEqual(["false", 0]);
    press(race);
    const opened = document.getElementById(race.getAttribute("aria-controls"));
    expect(race.getAttribute("aria-expanded")).toBe("true");
    expect([...all(opened, ".touched p"), opened.querySelector(".touched button")].map(words))
      .toEqual(["Changed 18 Nov, Your Claude", "Day was Sat 12 Jun 2027", "Target was not set", "Undo"]);
    expect([field(card, "Name").value, field(card, "Day").value, field(card, "Target, in your own words").value])
      .toEqual(["Half-distance triathlon", "2027-06-13", "under 5 h"]);
    expect(all(opened, '[aria-pressed="true"]').map(words)).toEqual(["A"]);
    expect(opened.querySelector("a").getAttribute("href")).toBe("#/profile/memory/i_a");

    press(row(card, "Ten pull-ups in one set"));
    expect([race.getAttribute("aria-expanded"), all(card, "form").length]).toEqual(["false", 1]);
    // A goal with no race has no day, priority or time to ask for, and one nobody changed has nothing to undo.
    expect(all(card, "form .flabel").map(words)).toEqual(["Name", "Target, in your own words optional"]);
    expect(words(card.querySelector(".touched"))).toBe("Added 12 Oct, Your Claude");
  });

  it("saves what was changed and nothing else, shows the goal as it then stands and goes back to its row", async () => {
    const profile = fullProfile();
    const after = fullProfile();
    Object.assign(after.goals[0], { target_time_s: 17_700, revision: 4 });
    const read = interactions.planVersion;
    const card = show(profile);
    press(row(card, "Half-distance triathlon"));
    const [hours, minutes] = all(card, ".clock input");
    type(hours, "4");
    type(minutes, "55");
    answer(goalsNow(after));
    press(button(card, "Save"));
    await settled(() => expect(document.activeElement).toBe(row(card, "Half-distance triathlon")));
    expect(card.querySelector("form")).toBeNull();
    expect(sent()).toEqual([["PATCH", "/api/goals/i_a", { revision: 3, target_time_s: 17_700 }]]);
    expect(rows(card)[0]).toContain("Target 4:55:00");
    expect(interactions.planVersion).toBe(read + 1); // the other pages show goals too
  });

  it("closes without a word to the server when nothing was changed", async () => {
    const card = show(fullProfile());
    press(row(card, "10 km road race"));
    press(button(card, "Save"));
    await settled(() => expect(document.activeElement).toBe(row(card, "10 km road race")));
    expect(card.querySelector("form")).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("says what is missing at the field itself, and sends nothing", () => {
    const card = show(fullProfile());
    press(row(card, "10 km road race"));
    type(field(card, "Name"), " ");
    press(button(card, "Save"));
    const alert = card.querySelector('[role="alert"]');
    expect([words(alert), alert.closest(".field")]).toEqual(["Give the goal a name.", field(card, "Name").closest(".field")]);
    const name = field(card, "Name");
    expect([name.getAttribute("aria-invalid"), name.getAttribute("aria-describedby"), document.activeElement])
      .toEqual(["true", alert.id, name]);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("keeps what was typed when the goal moved meanwhile, and saves it over the page read again", async () => {
    const moved = "This goal changed while you had it open. Check how it stands now, then try again.";
    const card = show(fullProfile());
    press(row(card, "10 km road race"));
    type(field(card, "Target, in your own words"), "Even splits.");
    answer({ code: "GOAL_CHANGED", detail: moved }, 409);
    const read = interactions.planVersion;
    press(button(card, "Save"));
    await settled(() => expect(words(card.querySelector('[role="alert"]'))).toBe(moved));
    expect(interactions.planVersion).toBe(read + 1);

    const now = fullProfile();
    Object.assign(now.goals[1], { on: "2026-12-13", revision: 2 });
    page.profile = now;
    flushSync();
    expect([field(card, "Day").value, field(card, "Target, in your own words").value]).toEqual(["2026-12-13", "Even splits."]);
    answer(goalsNow(now));
    press(button(card, "Save"));
    await settled(() => expect(card.querySelector("form")).toBeNull());
    expect(sent()[1]).toEqual(["PATCH", "/api/goals/i_b", { revision: 2, target: "Even splits." }]);
  });

  it("takes the last change back, whoever made it", async () => {
    const after = fullProfile();
    Object.assign(after.goals[0], { on: "2027-06-12", target: null, revision: 4 });
    const card = show(fullProfile());
    press(row(card, "Half-distance triathlon"));
    answer(goalsNow(after));
    press(button(card, "Undo"));
    await settled(() => expect(rows(card)[0]).toContain("Sat 12 Jun"));
    expect(sent()).toEqual([["POST", "/api/goals/i_a/undo", { revision: 3 }]]);
    expect(field(card, "Day").value).toBe("2027-06-12"); // the form left open shows the goal as it now is
  });

  it("shows the page's goals again once the page is read again", async () => {
    const after = fullProfile();
    after.goals[1].title = "10 km in the park";
    const card = show(fullProfile());
    press(row(card, "10 km road race"));
    type(field(card, "Name"), "10 km in the park");
    answer(goalsNow(after));
    press(button(card, "Save"));
    await settled(() => expect(row(card, "10 km in the park")).toBeDefined());
    page.profile = fullProfile(); // what the coach changed since
    flushSync();
    expect(row(card, "10 km road race")).toBeDefined();
  });
});

describe("dropping a goal and adding one", () => {
  const relay = { id: "i_relay", title: "Midsummer relay", goal_type: "event", on: "2027-06-18", priority: "C", review_on: null,
                  revision: 2, by: "You", dropped_on: "2026-11-25" };

  it("moves a dropped goal under a fold, opened then, with its way back", async () => {
    const card = show(fullProfile());
    press(row(card, "10 km road race"));
    const without = fullProfile();
    const [gone] = without.goals.splice(1, 1);
    answer(goalsNow({ ...without, dropped: [{ ...relay, id: gone.id, title: gone.title, on: gone.on, priority: "B" }] }));
    press(button(card, "Drop goal"));
    await settled(() => expect(row(card, "10 km road race")).toBeUndefined());
    const fold = button(card, "Dropped goals (1)");
    expect(fold.getAttribute("aria-expanded")).toBe("true");
    expect(words(document.getElementById(fold.getAttribute("aria-controls"))))
      .toBe("10 km road race Sun 6 Dec, B race Dropped 25 Nov, You Bring back");
    const back = card.querySelector('[aria-label="Bring back 10 km road race"]');
    await settled(() => expect(document.activeElement).toBe(back));

    answer(goalsNow(fullProfile()));
    press(back);
    await settled(() => expect(document.activeElement).toBe(row(card, "10 km road race")));
    expect(sent()).toEqual([["PATCH", "/api/goals/i_b", { revision: 1, dropped: true }],
      ["PATCH", "/api/goals/i_b", { revision: 2, dropped: false }]]);
    expect(button(card, "Dropped goals (1)")).toBeUndefined();
  });

  it("offers no drop of a race whose day has passed, which could not come back", () => {
    const card = show({ ...fullProfile(), today: "2026-12-07" });
    press(row(card, "10 km road race"));
    expect([button(card, "Save"), button(card, "Drop goal")].map(Boolean)).toEqual([true, false]);
    press(row(card, "Train three days a week"));
    expect(button(card, "Drop goal")).toBeTruthy();
    unmount(app);
    press(row(show({ ...fullProfile(), today: "2026-12-06" }), "10 km road race"));
    expect(button(document, "Drop goal")).toBeTruthy();
  });

  it("keeps the dropped goals folded until asked for, and says there what cannot be done", async () => {
    const card = show({ ...fullProfile(), dropped: [relay] });
    const fold = button(card, "Dropped goals (1)");
    const list = document.getElementById(fold.getAttribute("aria-controls"));
    expect([fold.getAttribute("aria-expanded"), list.hidden]).toEqual(["false", true]);
    press(fold);
    const passed = "That day has passed, so the goal stays dropped.";
    answer({ code: "GOAL_DAY_PAST", detail: passed }, 422);
    press(button(card, "Bring back"));
    await settled(() => expect(words(list.querySelector('[role="alert"]'))).toBe(passed));
  });

  it("asks what kind of goal, a race unless another is chosen, and then only what that kind has", async () => {
    const card = show(newProfile());
    press(button(card, "Add a goal"));
    await settled(() => expect(document.activeElement).toBe(button(card, "Race")));
    expect(all(card, "form .flabel").map(words)).toEqual(["What kind of goal?", "Name", "Day", "Priority A matters most",
      "Target time optional", "Target, in your own words optional"]);
    press(button(card, "Habit"));
    expect(all(card, "form .flabel").map(words)).toEqual(["What kind of goal?", "Name", "Target, in your own words optional"]);
    type(field(card, "Name"), "Train three days a week");
    const habit = fullProfile().goals[3];
    answer({ ...goalsNow(newProfile()), goals: [habit] });
    press(button(card, "Add goal"));
    await settled(() => expect(document.activeElement).toBe(row(card, "Train three days a week")));
    expect(sent()).toEqual([["POST", "/api/goals", { goal_type: "habit", title: "Train three days a week", target: null }]]);
    expect(button(card, "Add a goal")).toBeDefined();
  });

  it("goes to the goal that already says the same, where nothing was added", async () => {
    const card = show(fullProfile());
    press(button(card, "Add a goal"));
    press(button(card, "Habit"));
    type(field(card, "Name"), "Train three days a week");
    answer(goalsNow(fullProfile()));
    press(button(card, "Add goal"));
    await settled(() => expect(document.activeElement).toBe(row(card, "Train three days a week")));
    expect(card.querySelector("form")).toBeNull();
  });

  it("has no priority chosen for a new race, and asks for one", () => {
    const card = show(newProfile());
    press(button(card, "Add a goal"));
    type(field(card, "Name"), "Harbour 10 km");
    type(field(card, "Day"), "2027-06-20");
    press(button(card, "Add goal"));
    expect(words(card.querySelector('[role="alert"]'))).toBe("Choose a priority: A, B or C.");
    expect(document.activeElement).toBe(button(card, "A"));
    expect(fetch).not.toHaveBeenCalled();
    press(button(card, "Cancel"));
    expect(card.querySelector("form")).toBeNull();
  });

  it("sends one write at a time", async () => {
    let done;
    fetch.mockImplementationOnce(() => new Promise((resolve) => { done = () => resolve(json(goalsNow(fullProfile()))); }));
    const card = show(fullProfile());
    press(row(card, "10 km road race"));
    type(field(card, "Name"), "10 km");
    press(button(card, "Save"));
    press(button(card, "Save"));
    press(button(card, "Drop goal"));
    expect([fetch.mock.calls.length, button(card, "Save").getAttribute("aria-busy")]).toEqual([1, "true"]);
    done();
    await settled(() => expect(card.querySelector("form")).toBeNull());
  });
});
