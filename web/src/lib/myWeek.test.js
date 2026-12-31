import { afterEach, describe, expect, it, vi } from "vitest";
import {
  BLANK, addEntry, changeEntry, entryParts, formOf, readForm, removeEntry, standing, timeChoices, undoEntryChange, weekBars,
  weekText, whenText,
} from "./myWeek.js";
import { fullWeek } from "./fixtures/profile.js";
import { json } from "./testing.js";

const today = "2026-11-25";
const week = fullWeek();
const [cabin, pool, wedding, job, lake] = week.dates;
const [rowing, track] = week.fixed;
const read = (type, values, was = null) => readForm(type, values, { was, today });

describe("the week's bars", () => {
  it("draw each day as a share of the tallest, its fixed sessions filling it", () => {
    const bars = weekBars({ time: { day_minutes: { mon: 60, tue: 120, wed: 0 } }, fixed: [{ ...rowing, minutes: 90 }] });
    expect(bars.map((d) => [d.label, d.most, d.height, d.taken])).toEqual([
      ["Mon", 60, 0.5, 0], ["Tue", 120, 1, 0.75], ["Wed", 0, 0, 0],
      ["Thu", null, 0, 0], ["Fri", null, 0, 0], ["Sat", null, 0, 0], ["Sun", null, 0, 0]]);
  });

  it("stay inside the card when a day's sessions take more than it holds, and when no day has any time", () => {
    const over = weekBars({ time: { day_minutes: { tue: 30 } }, fixed: [rowing, { ...rowing, minutes: 15 }] });
    expect([over[1].fixed, over[1].height, over[1].taken]).toEqual([60, 0.5, 1]);
    expect(weekBars({ time: { day_minutes: { mon: 0 } }, fixed: [] }).map((d) => d.height)).toEqual(Array(7).fill(0));
  });
});

describe("the week in words", () => {
  it("says a run of days that hold the same once, and leaves out a day not stated", () => {
    expect(weekText({ mon: 60, tue: 60, wed: 60, thu: 60, fri: 60, sat: 240, sun: 240 })).toBe("Mon–Fri 1 h, Sat–Sun 4 h");
    expect(weekText({ mon: 60, wed: 60, thu: 60, fri: 0 })).toBe("Mon 1 h, Wed–Thu 1 h, Fri 0 min");
  });

  it("says when a stretch of days is, from today's side of it", () => {
    expect(week.dates.map((e) => whenText(e, today)))
      .toEqual(["To 29 Nov", "14–18 Dec", "19 Dec", "From 1 Feb", "Some time in May"]);
    expect(whenText(cabin, "2026-11-22")).toBe("23–29 Nov");
    expect(whenText({ ...pool, starts_on: today, ends_on: today }, today)).toBe("25 Nov");
  });

  it("names the year where the day alone could be this year's or the next one's", () => {
    expect(whenText({ starts_on: "2027-11-20", ends_on: "2027-11-24" }, today)).toBe("20–24 Nov 2027");
    expect(whenText({ starts_on: "2027-07-05", ends_on: "2027-07-25" }, today)).toBe("5–25 Jul");
  });

  it("gives the days' narrow column a few words, and says longer ones under the name", () => {
    const long = { ...lake, when: "once the lake has had three warm weeks", minutes: null };
    expect([whenText(long, today), entryParts(long)])
      .toEqual(["No dates yet", ["Once the lake has had three warm weeks", "Time per day not set"]]);
  });

  it("says under a name what the name does not", () => {
    expect([rowing, track, { ...track, title: "Evening run" }].map(entryParts)).toEqual([["With a coach"], ["Run"], []]);
    expect(week.dates.map(entryParts)).toEqual([
      ["At most 45 min a day", "No swimming or cycling"], ["No swimming"], ["No training time"], [], ["No dates yet"]]);
    expect(entryParts({ ...pool, sports_closed: [] })).toEqual(["Time per day not set"]);
  });
});

describe("the times a form offers", () => {
  it("are quarters of an hour, then half hours, with the one the entry says among them", () => {
    const labels = (stated) => timeChoices(stated).map((t) => t.label);
    expect(labels().slice(0, 4)).toEqual(["15 min", "30 min", "45 min", "1 h"]);
    expect(labels().slice(-2)).toEqual(["9:30 h", "10 h"]);
    expect(timeChoices(50).filter((t) => ["45", "50", "60"].includes(t.value)).map((t) => t.label)).toEqual(["45 min", "50 min", "1 h"]);
    expect(timeChoices(50, 60, 50, 100).map((t) => t.value).filter((v) => v % 15)).toEqual(["50", "100"]);
    // Nothing stated, no time and "as usual" are choices of their own.
    for (const said of [null, 0, "usual", 45]) expect(labels(said)).toEqual(labels());
  });
});

describe("what a form sends", () => {
  it("is nothing where it says what the entry already says", () => {
    for (const entry of standing(week)) expect(read(entry.schedule_type, formOf(entry), entry)).toEqual({ same: true });
  });

  it("is the whole entry, with what was touched in it", () => {
    const { time } = week;
    expect(read("time", { ...formOf(time), minutes: { ...formOf(time).minutes, fri: "0", sun: "" }, note: " " }, time).entry)
      .toEqual({ schedule_type: "time", day_minutes: { mon: 50, tue: 50, wed: 90, thu: 50, fri: 0, sat: 240 }, note: null });
    expect(read("fixed", { ...formOf(rowing), title: " Rowing club, late ", weekday: "thu", minutes: "60" }, rowing).entry)
      .toEqual({ schedule_type: "fixed", title: "Rowing club, late", weekday: "thu", sport: "other", minutes: 60, coached: true, note: null });
    expect(read("dates", { ...formOf(cabin), minutes: "usual", sports_closed: ["run", "swim"], note: "Hilly." }, cabin).entry)
      .toEqual({ schedule_type: "dates", title: "Cabin week", starts_on: "2026-11-23", ends_on: "2026-11-29", when: null,
                 minutes: "usual", sports_closed: ["swim", "run"], note: "Hilly." });
  });

  it("keeps only the way of saying when that is chosen, whatever was typed in the others", () => {
    const filled = { ...BLANK.dates, title: "A move", starts_on: "2026-12-01", ends_on: "2026-12-03", when: " after new year " };
    const when = (lies) => { const { starts_on, ends_on, when: said } = read("dates", { ...filled, lies }).entry; return [starts_on, ends_on, said]; };
    expect([when("days"), when("from"), when("words")]).toEqual([
      ["2026-12-01", "2026-12-03", null], ["2026-12-01", null, null], [null, null, "after new year"]]);
    expect(week.dates.map((e) => formOf(e).lies)).toEqual(["days", "days", "days", "from", "words"]);
  });

  it("says nothing of a time nobody chose, on a new trip or a stored one", () => {
    const trip = { ...BLANK.dates, title: "A trip", starts_on: "2026-12-01", ends_on: "2026-12-03" };
    expect(["", "usual"].map((minutes) => read("dates", { ...trip, minutes }).entry.minutes)).toEqual([null, "usual"]);
    expect(read("dates", trip).entry.minutes).toBeNull();
    expect([read("dates", { ...formOf(pool), note: "Until noon." }, pool).entry.minutes,
      read("dates", { ...formOf(pool), minutes: "0" }, pool).entry.minutes]).toEqual([null, 0]);
  });

  it("takes the time per day out of the week when every day is cleared, and asks for one when none was there", () => {
    const cleared = { minutes: { mon: "", tue: "" }, note: "Nothing." };
    expect(read("time", { ...cleared, minutes: Object.fromEntries(Object.keys(week.time.day_minutes).map((d) => [d, ""])) }, week.time))
      .toEqual({ removed: true });
    expect(read("time", cleared)).toEqual({ field: "minutes", error: "Choose the time for at least one day." });
    expect(read("time", { minutes: { mon: "0" }, note: "" }).entry.day_minutes).toEqual({ mon: 0 }); // no time is said, not blank
  });

  it("names the first field to put right, in the form's order, and says what to do", () => {
    const club = { ...BLANK.fixed, title: "Club night", weekday: "tue", sport: "run", minutes: "60" };
    const trip = { ...BLANK.dates, title: "A trip", starts_on: "2026-12-01", ends_on: "2026-12-03" };
    for (const [type, filled, change, field, error] of [
      ["fixed", club, { title: " ", weekday: null }, "title", "Give it a name."],
      ["fixed", club, { weekday: null }, "weekday", "Choose a day."],
      ["fixed", club, { sport: null }, "sport", "Choose a sport."],
      ...["", "an hour", "1.5", "0", "1441"].map((minutes) => ["fixed", club, { minutes }, "minutes",
        "Write how many minutes it lasts, as a whole number."]),
      ["dates", trip, { starts_on: "" }, "starts_on", "Choose the first day."],
      ["dates", trip, { starts_on: "20261-12-01" }, "starts_on", "Choose the first day."],
      ["dates", trip, { ends_on: "" }, "ends_on", "Choose the last day. For one day, choose the same."],
      ["dates", trip, { ends_on: "2026-11-30" }, "ends_on", "The last day comes before the first."],
      ["dates", trip, { starts_on: "2026-11-20", ends_on: "2026-11-24" }, "ends_on", "That day has passed. Choose today or a later day."],
      ["dates", trip, { lies: "words", when: "  " }, "when", "Say roughly when, or choose the days."],
    ]) {
      expect(read(type, { ...filled, ...change })).toEqual({ field, error });
    }
    // A trip under way, and one whose last day is today, are still ahead.
    expect(read("dates", { ...trip, starts_on: "2026-11-20", ends_on: today }).entry.ends_on).toBe(today);
  });
});

describe("the writes of an entry", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("name the entry and the revision that was shown", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(week)));
    const { entry } = read("fixed", { ...formOf(track), minutes: "75" }, track);
    await addEntry(entry);
    await changeEntry(week.time, entry);
    await removeEntry(track);
    await removeEntry(track, false);
    await undoEntryChange(week.time);
    expect(fetch.mock.calls.map(([url, init]) => [init.method, url, JSON.parse(init.body)])).toEqual([
      ["POST", "/api/schedule", entry],
      ["PATCH", "/api/schedule/i_time", { revision: 2, entry }],
      ["PATCH", "/api/schedule/i_track", { revision: 1, removed: true }],
      ["PATCH", "/api/schedule/i_track", { revision: 1, removed: false }],
      ["POST", "/api/schedule/i_time/undo", { revision: 2 }]]);
  });
});
