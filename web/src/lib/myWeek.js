// The athlete's own week on the Profile (components/MyWeekCard.svelte): what its rows say, what its forms ask and send,
// and the writes of an entry (traen/app/schedule_api.py). Pure but for the requests, so vitest reads it without a
// component.
//
// An entry (`WeekEntry`, traen/schemas/dashboard.py) is their time per day, a session tied to a weekday, or a stretch of
// days. It is the athlete's whole, so a form sends it whole. A form is the entry as the page has it with what the athlete
// has touched laid over it, as a goal's is (goals.js).
import { writeJson } from "./api.js";
import { DOW_LONG, DOW_STRIP, dayNumber, spanLabel } from "./dates.js";
import { timeText } from "./durations.js";
import { SPORT_LABEL, capitalised, noneOf } from "./words.js";

/** The weekdays, Monday first, by the code an entry keeps one under. */
export const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
  .map((id, i) => ({ id, label: DOW_STRIP[i], name: DOW_LONG[i] }));

/** The sports, in the order the week's figures list them. */
export const SPORTS = ["swim", "bike", "run", "strength", "other"]
  .map((id) => ({ id, label: id === "other" ? "Other" : SPORT_LABEL[id] }));

/** How a stretch of days says when it is; `name` is what a screen reader hears where the label is cut short. */
export const LIES = [
  { id: "days", label: "Dates" },
  { id: "from", label: "From a day", name: "From a day on" },
  { id: "words", label: "Roughly", name: "Roughly, in your own words" },
];

// ── the words ───────────────────────────────────────────────────────────────

// The times a form offers: every quarter of an hour up to 4 h, then every half hour up to 10 h.
const TIMES = [...Array.from({ length: 16 }, (_, i) => 15 * (i + 1)), ...Array.from({ length: 12 }, (_, i) => 270 + 30 * i)];

/** The times to choose from, as a select's options, each the form holds (`stated`) among them whatever it is. */
export const timeChoices = (...stated) => [...new Set([...TIMES, ...stated.map(Number).filter((minutes) => minutes > 0)])]
  .sort((a, b) => a - b).map((minutes) => ({ value: String(minutes), label: timeText(minutes) }));

/**
 * The week as seven bars: the most each day holds (`most`, null for a day not stated) and what its fixed sessions take
 * (`fixed`), in minutes, and both as shares of the tallest (`height`, `taken`).
 */
export function weekBars(week) {
  const said = week.time?.day_minutes ?? {};
  const days = WEEKDAYS.map((day) => ({
    ...day, most: said[day.id] ?? null,
    fixed: week.fixed.filter((e) => e.weekday === day.id).reduce((sum, e) => sum + e.minutes, 0),
  }));
  const tallest = Math.max(1, ...days.map((d) => Math.max(d.most ?? 0, d.fixed)));
  return days.map((d) => ({ ...d, height: (d.most ?? 0) / tallest, taken: d.fixed / tallest }));
}

/** A week's time in words, a run of days that hold the same said once: "Mon–Fri 2 h, Sat–Sun 3 h". */
export function weekText(said) {
  const runs = [];
  WEEKDAYS.forEach((day, i) => {
    if (said[day.id] == null) return;
    const run = runs.at(-1);
    if (run && run.last === i - 1 && run.minutes === said[day.id]) Object.assign(run, { last: i, to: day.label });
    else runs.push({ from: day.label, to: null, last: i, minutes: said[day.id] });
  });
  return runs.map((run) => `${run.to ? `${run.from}–${run.to}` : run.from} ${timeText(run.minutes)}`).join(", ");
}

const NO_DATES = "No dates yet";
const SHORT_WHEN = 24; // characters: what still reads well in the narrow column the days stand in
const A_YEAR_AHEAD = 330; // days: from here on a day's name could be this year's or the next one's
/** When a stretch of days is: "19–28 Dec", "To 3 Jan" once it has begun, "From 1 Feb" where it has no last day, or
 *  the athlete's own words while no day is set, where they are few (`entryParts` says the longer ones). A year is
 *  named only where the day alone could be misread. */
export function whenText({ starts_on: from, ends_on: to, when }, today) {
  if (!from) return when.length > SHORT_WHEN ? NO_DATES : capitalised(when);
  const last = to ?? from;
  const near = Math.abs(dayNumber(last) - dayNumber(today)) < A_YEAR_AHEAD;
  const span = (first) => spanLabel(first, last, near ? null : today);
  if (!to) return `From ${span(from)}`;
  return from <= today && from !== to ? `To ${span(to)}` : span(from);
}

/**
 * What a row says under its name, part by part. Of a fixed session: its sport, where the name does not say it, and
 * that a coach is there. Of a stretch of days: that it has no dates yet, its time per day where that is not the usual,
 * and what can't be done then.
 */
export function entryParts(entry) {
  if (entry.schedule_type === "fixed") {
    const sport = entry.sport === "other" ? null : SPORT_LABEL[entry.sport];
    const said = !sport || entry.title.toLowerCase().includes(sport.toLowerCase());
    return [said ? null : sport, entry.coached ? "With a coach" : null].filter(Boolean);
  }
  const { minutes, sports_closed: closed, when } = entry;
  const undated = entry.starts_on ? null : when.length > SHORT_WHEN ? capitalised(when) : NO_DATES;
  const time = minutes === 0 ? "No training time" : typeof minutes === "number" ? `At most ${timeText(minutes)} a day`
    : minutes == null && !closed.length ? "Time per day not set" : null;
  return [undated, time, closed.length ? noneOf(closed) : null]
    .filter(Boolean);
}

/** The entries that stand, in the order the card shows them. */
export const standing = (week) => [...(week.time ? [week.time] : []), ...week.fixed, ...week.dates];

// ── the forms ───────────────────────────────────────────────────────────────

/** An empty form of each type of entry. A stretch of days starts with its time not set: that it is as usual is theirs to
 *  say, and a form that assumed it would store a word they never gave (science/evidence.md, E-S309). */
export const BLANK = {
  time: { minutes: {}, note: "" },
  fixed: { title: "", weekday: null, sport: null, minutes: "", coached: false, note: "" },
  dates: { title: "", lies: "days", starts_on: "", ends_on: "", when: "", minutes: "", sports_closed: [], note: "" },
};

const texts = (entry, ...names) => Object.fromEntries(names.map((name) => [name, entry[name] ?? ""]));

/** An entry as its form shows it: every time a select's value, "" for one not stated. */
export function formOf(entry) {
  if (entry.schedule_type === "time") {
    const minutes = Object.fromEntries(Object.entries(entry.day_minutes).map(([day, m]) => [day, String(m)]));
    return { minutes, ...texts(entry, "note") };
  }
  const minutes = entry.minutes == null ? "" : String(entry.minutes);
  if (entry.schedule_type === "fixed") {
    return { ...texts(entry, "title", "note"), weekday: entry.weekday, sport: entry.sport, minutes, coached: entry.coached };
  }
  return { ...texts(entry, "title", "starts_on", "ends_on", "when", "note"), minutes, sports_closed: entry.sports_closed,
           lies: !entry.starts_on ? "words" : entry.ends_on ? "days" : "from" };
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const LAST_DAY = "2200-12-31"; // the plan's (traen/schemas/plan_items.py, DAY_LAST): a year mistyped, no day of theirs
const isDay = (value) => ISO_DAY.test(value) && value <= LAST_DAY;
const A_DAY_MIN = 1440;

/** The first thing to put right in a form and what to do, `{ field, error }`, or null. */
function faultIn(type, values, today) {
  if (type === "time") return null;
  if (!values.title.trim()) return { field: "title", error: "Give it a name." };
  if (type === "fixed") {
    if (!values.weekday) return { field: "weekday", error: "Choose a day." };
    if (!values.sport) return { field: "sport", error: "Choose a sport." };
    const minutes = String(values.minutes).trim();
    return /^\d+$/.test(minutes) && minutes >= 1 && minutes <= A_DAY_MIN ? null
      : { field: "minutes", error: "Write how many minutes it lasts, as a whole number." };
  }
  if (values.lies === "words") {
    return values.when.trim() ? null : { field: "when", error: "Say roughly when, or choose the days." };
  }
  if (!isDay(values.starts_on)) return { field: "starts_on", error: "Choose the first day." };
  if (values.lies === "from") return null;
  if (!isDay(values.ends_on)) return { field: "ends_on", error: "Choose the last day. For one day, choose the same." };
  if (values.ends_on < values.starts_on) return { field: "ends_on", error: "The last day comes before the first." };
  return values.ends_on < today ? { field: "ends_on", error: "That day has passed. Choose today or a later day." } : null;
}

/** A form's fields as the API takes an entry (traen/schemas/schedule_edits.py, `ScheduleEntry`). */
function entryOf(type, values) {
  const note = values.note.trim() || null;
  if (type === "time") {
    const said = WEEKDAYS.filter(({ id }) => values.minutes[id]).map(({ id }) => [id, Number(values.minutes[id])]);
    return { schedule_type: type, day_minutes: Object.fromEntries(said), note };
  }
  const title = values.title.trim();
  if (type === "fixed") {
    const { weekday, sport, coached } = values;
    return { schedule_type: type, title, weekday, sport, minutes: Number(values.minutes), coached, note };
  }
  const minutes = values.minutes === "" ? null : values.minutes === "usual" ? "usual" : Number(values.minutes);
  return {
    schedule_type: type, title, starts_on: values.lies === "words" ? null : values.starts_on,
    ends_on: values.lies === "days" ? values.ends_on : null, when: values.lies === "words" ? values.when.trim() : null,
    minutes, sports_closed: SPORTS.map((s) => s.id).filter((id) => values.sports_closed.includes(id)), note,
  };
}

/**
 * What a form sends: `{ entry }`, `{ same: true }` where it says what the entry (`was`) already says, `{ removed: true }`
 * where its time per day was cleared, or `{ field, error }`, the first thing to put right.
 */
export function readForm(type, values, { was = null, today }) {
  const fault = faultIn(type, values, today);
  if (fault) return fault;
  const entry = entryOf(type, values);
  if (type === "time" && !Object.keys(entry.day_minutes).length) {
    return was ? { removed: true } : { field: "minutes", error: "Choose the time for at least one day." };
  }
  const same = was && JSON.stringify(entry) === JSON.stringify(entryOf(type, formOf(was)));
  return same ? { same: true } : { entry };
}

// ── the writes ──────────────────────────────────────────────────────────────
// Each answers with the week as it then stands (`MyWeek`), and each is safe to send again: an entry that already says the
// same is not added twice, and a change already made is answered as it is (traen/coach/items/schedule_edit.py).

/** Add an entry: `readForm`'s. */
export const addEntry = (entry) => writeJson("/api/schedule", "POST", entry);

const change = (was, body) => writeJson(`/api/schedule/${was.id}`, "PATCH", { revision: was.revision, ...body });
/** Have an entry of the page (`was`) read as `entry` from now on. */
export const changeEntry = (was, entry) => change(was, { entry });
/** Take an entry out of the week, or bring it back (`removed` false). */
export const removeEntry = (was, removed = true) => change(was, { removed });

/** Take an entry's last change back, whoever made it. */
export const undoEntryChange = (was) => writeJson(`/api/schedule/${was.id}/undo`, "POST", { revision: was.revision });
