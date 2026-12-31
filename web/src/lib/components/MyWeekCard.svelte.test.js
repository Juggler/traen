import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import MyWeekCard from "./MyWeekCard.svelte";
import { fullProfile, fullWeek, newProfile } from "../fixtures/profile.js";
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

function show(week, profile = fullProfile()) {
  const props = $state({ profile: { ...profile, my_week: week } });
  page = props;
  app = mount(MyWeekCard, { target: document.querySelector("#page"), props });
  flushSync();
  return document.querySelector("section.card");
}
const words = (el) => el.textContent.replace(/\s+/g, " ").trim();
const all = (el, selector) => [...el.querySelectorAll(selector)];
const list = (card, title) => all(card, "ul.rows").find((ul) => {
  const named = ul.getAttribute("aria-labelledby");
  return (named ? words(document.getElementById(named)) : ul.getAttribute("aria-label")) === title;
});
const rows = (card, title) => all(list(card, title), ".row").map(words);
const row = (card, title) => all(card, "button.row").find((b) => words(b.querySelector(".name")).startsWith(title));
const button = (card, label) => all(card, "button").find((b) => (b.getAttribute("aria-label") ?? words(b)) === label);
const field = (card, label) => all(card, "label").find((l) => words(l).startsWith(label))?.control;
const day = (card, name) => card.querySelector(`select[aria-label="${name}"]`);
const press = (el) => { el.click(); flushSync(); };
function type(input, value) {
  input.value = value;
  input.dispatchEvent(new Event(input.matches("select") ? "change" : "input", { bubbles: true }));
  flushSync();
}
const answer = (data, status) => fetch.mockImplementationOnce(async () => json(data, status));
const sent = () => fetch.mock.calls.map(([url, init]) => [init.method, url, JSON.parse(init.body)]);
/** Until the write pressed is answered and what it changed is drawn. */
const settled = (check) => vi.waitFor(() => { flushSync(); check(); });
const alerts = (card) => all(card, '[role="alert"]').map(words);

describe("the athlete's week", () => {
  it("says the most each day holds, the fixed sessions in it, and what lies ahead", () => {
    const card = show(fullWeek());
    expect(all(card, ".bars .sr").map(words)).toEqual([
      "Monday: 50 min", "Tuesday: 50 min, fixed sessions 45 min", "Wednesday: 1:30 h, fixed sessions 1 h", "Thursday: 50 min",
      "Friday: 50 min", "Saturday: 4 h", "Sunday: 4 h"]);
    expect(words(card.querySelector(".note"))).toBe("Longer on a Sunday when nobody needs the car.");
    expect(rows(card, "Fixed sessions")).toEqual([
      "TueTuesday Rowing club, 45 min With a coach", "WedWednesday Track night, 1 h Run Every other week."]);
    expect(rows(card, "Coming up")).toEqual([
      "To 29 Nov Cabin week At most 45 min a day, No swimming or cycling", "14–18 Dec Pool closed No swimming",
      "19 Dec A wedding No training time", "From 1 Feb New job, shorter mornings", "Some time in May Lake warm enough to swim No dates yet"]);
    expect(button(card, "Removed (0)")).toBeUndefined();
  });

  it("leaves a day not stated without a figure, and says no time where there is none", () => {
    const week = fullWeek();
    week.time.day_minutes = { tue: 50, fri: 0 };
    const bars = all(show(week), ".bars li");
    expect(bars.map((li) => words(li.querySelector(".most")))).toEqual(["–", "50 min", "–", "–", "0 min", "–", "–"]);
    expect([bars[0], bars[4]].map((li) => words(li.querySelector(".sr")))).toEqual(["Monday: not set", "Friday: 0 min"]);
    expect(bars.map((li) => li.querySelector(".bar").classList.contains("unset"))).toEqual([true, false, true, true, false, true, true]);
  });

  it("asks for each part of it while there is none", () => {
    const card = show(newProfile().my_week, newProfile());
    expect(all(card, ".hint").map(words)).toEqual([
      "Say how much time each day holds, which sessions are fixed and when you are away. Your coach plans inside it.",
      "A club night or a class that is on the same day every week.", "Trips, holidays, and days a pool or a gym is closed."]);
    expect(card.querySelector(".bars")).toBeNull();
    expect(["Set your time per day", "Add a fixed session", "Add a trip or a closure"].map((label) => !!button(card, label)))
      .toEqual([true, true, true]);
  });

  it("says how many entries it could not read", () => {
    expect(words(show({ ...fullWeek(), unreadable: 1 }))).toContain("1 entry could not be read and is left out.");
    unmount(app);
    expect(words(show({ ...fullWeek(), unreadable: 2 }))).toContain("2 entries could not be read and are left out.");
  });
});

describe("the time per day", () => {
  it("opens in place of its bars with who changed it last and what it was, and goes back to them", async () => {
    const card = show(fullWeek());
    press(button(card, "Edit your time per day"));
    expect(card.querySelector(".bars")).toBeNull();
    expect(all(card, ".touched p").map(words)).toEqual(["Changed 22 Nov, Your Claude", "Time per day was Wed 50 min"]);
    expect(all(card, ".day select").map((s) => s.value)).toEqual(["50", "50", "90", "50", "50", "240", "240"]);
    press(button(card, "Cancel"));
    expect([!!card.querySelector(".bars"), card.querySelector("form")]).toEqual([true, null]);
    await settled(() => expect(document.activeElement).toBe(button(card, "Edit your time per day")));
  });

  it("is sent whole, and the card shows the week as it then stands", async () => {
    const after = fullWeek();
    Object.assign(after.time, { revision: 3, day_minutes: { ...after.time.day_minutes, thu: 0 } });
    const read = interactions.planVersion;
    const card = show(fullWeek());
    press(button(card, "Edit your time per day"));
    type(day(card, "Thursday"), "0");
    answer(after);
    press(button(card, "Save"));
    await settled(() => expect(document.activeElement).toBe(button(card, "Edit your time per day")));
    const { day_minutes, note } = after.time;
    expect(sent()).toEqual([["PATCH", "/api/schedule/i_time", { revision: 2, entry: { schedule_type: "time", day_minutes, note } }]]);
    expect(words(all(card, ".bars li")[3].querySelector(".sr"))).toBe("Thursday: 0 min");
    expect(interactions.planVersion).toBe(read + 1); // the Calendar's days are read against it
  });

  it("gives the working week Monday's time in one tap, and offers it only where a day differs", () => {
    const card = show(newProfile().my_week, newProfile());
    press(button(card, "Set your time per day"));
    expect(button(card, "Use Mon's time Tue–Fri")).toBeUndefined();
    type(day(card, "Monday"), "45");
    type(day(card, "Saturday"), "180");
    press(button(card, "Use Mon's time Tue–Fri"));
    expect(all(card, ".day select").map((s) => s.value)).toEqual(["45", "45", "45", "45", "45", "180", ""]);
    expect(button(card, "Use Mon's time Tue–Fri")).toBeUndefined();
  });

  it("gives the other days a Monday's time that is no quarter of an hour, and shows it there", () => {
    const week = fullWeek();
    week.time.day_minutes = { mon: 50, tue: 60, wed: 60, thu: 60, fri: 60 };
    const card = show(week);
    press(button(card, "Edit your time per day"));
    press(button(card, "Use Mon's time Tue–Fri"));
    expect(all(card, ".day select").map((s) => s.selectedOptions[0]?.textContent))
      .toEqual([...Array(5).fill("50 min"), "Not set", "Not set"]);
  });

  it("wants at least one day, and leaves the week when every day is cleared", async () => {
    let card = show(newProfile().my_week, newProfile());
    press(button(card, "Set your time per day"));
    press(button(card, "Save"));
    expect(alerts(card)).toEqual(["Choose the time for at least one day."]);
    expect(document.activeElement).toBe(day(card, "Monday"));
    expect(fetch).not.toHaveBeenCalled();
    unmount(app);

    const week = fullWeek();
    week.time.day_minutes = { mon: 50 };
    card = show(week);
    press(button(card, "Edit your time per day"));
    type(day(card, "Monday"), "");
    answer({ ...week, time: null, removed: [{ ...week.time, by: "You", removed_on: "2026-11-25" }] });
    press(button(card, "Save"));
    await settled(() => expect(document.activeElement).toBe(button(card, "Bring back Time per day")));
    expect(sent()).toEqual([["PATCH", "/api/schedule/i_time", { revision: 2, removed: true }]]);
    expect(card.querySelector("form")).toBeNull();
    expect(words(list(card, "Removed"))).toBe("Time per day Mon 50 min Removed 25 Nov, You Bring back");
  });
});

describe("a fixed session and a trip", () => {
  it("are added from a form that opens on the name, and the card goes to the new row", async () => {
    const card = show(fullWeek());
    press(button(card, "Add a fixed session"));
    await settled(() => expect(document.activeElement).toBe(field(card, "Name")));
    press(button(card, "Add"));
    expect(alerts(card)).toEqual(["Give it a name."]);
    type(field(card, "Name"), "Yoga class");
    press(button(card, "Add"));
    expect([alerts(card), document.activeElement]).toEqual([["Choose a day."], button(card, "Monday")]);
    press(button(card, "Thursday"));
    press(button(card, "Other"));
    type(field(card, "How long, in minutes"), "45");
    const after = fullWeek();
    after.fixed.push({ ...after.fixed[0], id: "i_yoga", title: "Yoga class", weekday: "thu", coached: false });
    answer(after, 201);
    press(button(card, "Add"));
    await settled(() => expect(document.activeElement).toBe(row(card, "Yoga class")));
    expect(sent()).toEqual([["POST", "/api/schedule", { schedule_type: "fixed", title: "Yoga class", weekday: "thu", sport: "other",
                                                        minutes: 45, coached: false, note: null }]]);
    expect(card.querySelector("form")).toBeNull();
  });

  it("goes to the entry that already says the same, where nothing was added", async () => {
    const card = show(fullWeek());
    press(button(card, "Add a trip or a closure"));
    type(field(card, "Name"), "Cabin week");
    type(field(card, "First day"), "2026-11-23");
    type(field(card, "Last day"), "2026-11-29");
    answer(fullWeek());
    press(button(card, "Add"));
    await settled(() => expect(document.activeElement).toBe(row(card, "Cabin week")));
  });

  it("asks only for the way chosen to say when", () => {
    const card = show(fullWeek());
    press(row(card, "Cabin week"));
    const asked = () => all(card, "form .flabel").map(words);
    expect(asked()).toEqual(["Name", "When", "First day", "Last day", "Training time per day", "Closed or out of reach optional", "Note optional"]);
    expect(all(card, 'form [aria-pressed="true"]').map(words)).toEqual(["Dates", "Swim", "Bike"]);
    press(button(card, "From a day on"));
    expect(asked().slice(2, 4)).toEqual(["First day", "Training time per day"]);
    press(button(card, "Roughly, in your own words"));
    expect(asked().slice(2, 4)).toEqual(["Roughly when", "Training time per day"]);
  });

  it("starts a new stretch's time not set, and offers that and as usual on any", () => {
    const card = show(fullWeek());
    const offered = () => [...field(card, "Training time per day").options].slice(0, 3).map((o) => o.textContent);
    press(row(card, "Cabin week"));
    expect([field(card, "Training time per day").value, offered()]).toEqual(["45", ["Not set", "As usual", "No time"]]);
    press(row(card, "Pool closed"));
    expect([field(card, "Training time per day").value, offered()]).toEqual(["", ["Not set", "As usual", "No time"]]);
    press(button(card, "Add a trip or a closure"));
    expect(field(card, "Training time per day").value).toBe("");
  });

  it("leave the week under a fold, opened then, with their way back", async () => {
    const card = show(fullWeek());
    press(row(card, "Track night"));
    const without = fullWeek();
    const [gone] = without.fixed.splice(1, 1);
    answer({ ...without, removed: [{ ...gone, revision: 2, by: "You", removed_on: "2026-11-25" }] });
    press(button(card, "Remove"));
    const back = () => button(card, "Bring back Track night");
    await settled(() => expect(document.activeElement).toBe(back()));
    expect([card.querySelector("form"), row(card, "Track night")]).toEqual([null, undefined]);
    expect(words(list(card, "Removed"))).toBe("Track night Wed, 1 h Removed 25 Nov, You Bring back");

    answer(fullWeek());
    press(back());
    await settled(() => expect(document.activeElement).toBe(row(card, "Track night")));
    expect(sent()).toEqual([["PATCH", "/api/schedule/i_track", { revision: 1, removed: true }],
      ["PATCH", "/api/schedule/i_track", { revision: 2, removed: false }]]);
  });

  it("say at the way back why one cannot come back", async () => {
    const [pool] = fullWeek().dates.slice(1);
    const card = show({ ...fullWeek(), removed: [{ ...pool, id: "i_gone", title: "Gym closed", by: "Your Claude", removed_on: "2026-11-24" }] });
    press(button(card, "Removed (1)"));
    const past = "Those days have passed, so it stays removed.";
    answer({ code: "SCHEDULE_DAY_PAST", detail: past }, 422);
    press(button(card, "Bring back Gym closed"));
    await settled(() => expect(alerts(list(card, "Removed"))).toEqual([past]));
  });
});

describe("a change made elsewhere meanwhile", () => {
  it("keeps what was typed, and sends it over the page read again", async () => {
    const moved = "This changed while you had it open. Check how it stands now, then try again.";
    const card = show(fullWeek());
    press(row(card, "Rowing club"));
    type(field(card, "How long, in minutes"), "60");
    answer({ code: "SCHEDULE_CHANGED", detail: moved }, 409);
    const read = interactions.planVersion;
    press(button(card, "Save"));
    await settled(() => expect(alerts(card)).toEqual([moved]));
    expect(interactions.planVersion).toBe(read + 1);

    const now = fullWeek();
    Object.assign(now.fixed[0], { weekday: "thu", revision: 2 });
    page.profile = { ...page.profile, my_week: now };
    flushSync();
    expect([all(card, 'form [aria-pressed="true"]').map(words), field(card, "How long, in minutes").value]).toEqual([["Thu", "Other"], "60"]);
    answer(now);
    press(button(card, "Save"));
    await settled(() => expect(card.querySelector("form")).toBeNull());
    expect(sent()[1][2]).toMatchObject({ revision: 2, entry: { weekday: "thu", minutes: 60 } });
  });

  it("shows a day set elsewhere beside the days touched here", () => {
    const card = show(fullWeek());
    press(button(card, "Edit your time per day"));
    type(day(card, "Monday"), "30");
    const now = fullWeek();
    Object.assign(now.time, { revision: 3, day_minutes: { ...now.time.day_minutes, sun: 120 } });
    page.profile = { ...page.profile, my_week: now };
    flushSync();
    expect([day(card, "Monday").value, day(card, "Sunday").value]).toEqual(["30", "120"]);
  });

  it("says that what was open is gone, until something else is opened", () => {
    const card = show(fullWeek());
    press(row(card, "Pool closed"));
    const now = fullWeek();
    now.dates.splice(1, 1);
    page.profile = { ...page.profile, my_week: now };
    flushSync();
    expect([card.querySelector("form"), words(card.querySelector('[role="status"]'))])
      .toEqual([null, "What you had open is no longer in your week."]);
    press(row(card, "Cabin week"));
    expect(card.querySelector('[role="status"]')).toBeNull();
  });

  it("is taken back from the entry's form, which stays open", async () => {
    const after = fullWeek();
    Object.assign(after.time, { revision: 3, day_minutes: { ...after.time.day_minutes, wed: 50 },
                                touched: { by: "You", on: "2026-11-25", added: false, undo: true, was: [{ label: "Time per day", text: "Wed 1:30 h" }] } });
    const card = show(fullWeek());
    press(button(card, "Edit your time per day"));
    answer(after);
    press(button(card, "Undo the last change of your time per day"));
    await settled(() => expect(words(card.querySelector(".touched"))).toBe("Changed 25 Nov, You Time per day was Wed 1:30 h Undo"));
    expect(sent()).toEqual([["POST", "/api/schedule/i_time/undo", { revision: 2 }]]);
    expect(day(card, "Wednesday").value).toBe("50");
  });

  it("which only brought an entry back says so, and what cannot be taken back has no Undo", () => {
    const week = fullWeek();
    week.fixed[0].touched = { by: "Your Claude", on: "2026-11-24", added: false, was: [], undo: true };
    const card = show(week);
    press(row(card, "Rowing club"));
    expect(words(card.querySelector(".touched"))).toBe("Brought back 24 Nov, Your Claude Undo");
    press(row(card, "Track night"));
    expect(words(card.querySelector(".touched"))).toBe("Added 20 Nov, You");
  });
});
