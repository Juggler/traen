// The Calendar's wide-screen grid, its pure logic (the desktop calendar's design, draft 2, D1 to D5):
// from 1360 px the Calendar is four weeks as rows, Monday to Sunday as columns and the week's figures
// in a column at the right, read from `/api/plan/grid` (`CalendarGridPayload`, built by
// `traen/pages/dashboard/grid.py`). The rows are the focus week (`weekNav.start`, the address the
// phone's Calendar keeps too), the week before it and the two after it. Everything a tile or a week's
// column says comes from the payload's structured fields: the week's figures and each session's TSS
// are the server's (Stats' own, one source per question), never summed here.
import { addDays, dayRange, isoWeekNumber, mondayForWeek, mondayOf } from "./dates.js";
import { durationParts, fmtDuration, hoursRange } from "./durations.js";
import { distanceLine } from "./sessionView.js";
import { doneAsPlanned, isExecuted, sessionState } from "./status.js";
import { signed } from "./units.js";
import { doneMinutes, setsDone, weekDays, weekTitle } from "./weekView.js";
import { WEEK_ROLE, asLine, capitalised, count } from "./words.js";

/** Where the grid takes the Calendar's route (D1): at 1280 px a tile would keep ~80 px for its words. */
export const GRID_QUERY = "(min-width: 1360px)";

//: The rows: the focus week second, one before it and two after it, as the server serves them.
const ROWS = 4;
const BEFORE = 1;
//: How far a step moves the focus: a whole grid.
export const STEP_WEEKS = 4;

const MONTH = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
  "November", "December"];

/** The focus week's Monday: the address's week (`weekNav.start`, any day in it), else this week's. */
export function gridFocus(start, today) {
  return mondayOf(start ?? today);
}

/** The grid's four Mondays for a focus Monday, oldest first (`grid.grid_weeks`' rows). */
export function gridMondays(focus) {
  return Array.from({ length: ROWS }, (_, row) => addDays(focus, (row - BEFORE) * 7));
}

/**
 * The two steps, 4 weeks either way: each the focus Monday it moves to, or null where the plan has
 * nothing that way. A step goes where the plan has a week before the first row (or after the last):
 * one it stores (`available_weeks`), one it gives a role (`role_weeks`), or this week, which the phone's
 * Calendar can always step back to too. A step may land on weeks the plan left empty on its way to the
 * next it holds; it never leads past the plan's ends, so its reason ("no earlier weeks") stays true.
 */
export function gridSteps(focus, { available_weeks = [], role_weeks = [], today = null } = {}) {
  const held = [...available_weeks, ...role_weeks].map(mondayForWeek);
  if (today) held.push(mondayOf(today));
  const rows = gridMondays(focus);
  return {
    earlier: held.some((m) => m < rows[0]) ? addDays(focus, -7 * STEP_WEEKS) : null,
    later: held.some((m) => m > rows.at(-1)) ? addDays(focus, 7 * STEP_WEEKS) : null,
  };
}

/** Whether this week is one of the rows: "This week" shows only when it is not. */
export const holdsThisWeek = (focus, today) => gridMondays(focus).includes(mondayOf(today));

/**
 * The grid's heading: the month and year of the top row, read as a calendar reads a week, by its
 * Thursday ("December 2026" for 30 Nov to 6 Dec), so the month named is the one most of the top row is in.
 */
export function gridMonth(firstMonday) {
  const thursday = addDays(firstMonday, 3);
  return `${MONTH[Number(thursday.slice(5, 7)) - 1]} ${thursday.slice(0, 4)}`;
}

/** The line under it: the rows' days and their week numbers, "30 Nov – 27 Dec · weeks 49 to 52". */
export function gridRange(mondays) {
  const first = mondays[0];
  const last = mondays.at(-1);
  return `${dayRange(first, addDays(last, 6))} · weeks ${isoWeekNumber(first)} to ${isoWeekNumber(last)}`;
}

/**
 * A row's seven days (weekView's `weekDays`, the phone's order: sessions, unplanned activities,
 * standing commitments), each with what its cell says: the day's number, or "1 Dec" on a month's
 * first, and, for a screen reader, the day in words, "ill" on a day ill. `ill`: a day in one of the
 * week's bands of days ill (the server's `ill`, D221's rule); `illFirst`: the band's first day in the
 * row, where the lane says "Ill" (the word the body charts' key uses).
 */
export function gridDays(week, today) {
  const bands = week.ill ?? [];
  return weekDays(week, today).map((day) => {
    const band = bands.find((b) => b.first <= day.iso && day.iso <= b.last);
    return {
      ...day,
      date: day.num === 1 ? `${day.num} ${day.month}` : String(day.num),
      words: `${day.isToday ? "Today, " : ""}${day.weekday} ${day.num} ${day.month}${band ? ", ill" : ""}`,
      ill: !!band,
      illFirst: band?.first === day.iso,
    };
  });
}

/** The days a week's bands of days ill hold, each band first to last, both included. */
export function daysIll(bands = []) {
  return bands.reduce((n, b) => n + Math.round((Date.parse(b.last) - Date.parse(b.first)) / 86_400_000) + 1, 0);
}

const tss = (value, approx = false) => (value == null ? null : `${approx ? "≈ " : ""}${Math.round(value)} TSS`);

/**
 * A session's tile (D4), as lines of whole items, each line wrapping between its items and never
 * inside one: its time and distance; on a Partial or Modified tile the plan's time; its TSS and Key.
 * Done (completed, partial, modified): the time it took (`doneMinutes`) and the load of the activity
 * matched to it. Before, and missed: the plan's time and distance ("≈" on an estimate) and the planned
 * TSS ("≈ 82 TSS"), where the forecast has one. The grid's payload carries no distance covered, so a
 * done tile says none rather than the plan's. `state` is the phone's mark and word (status.js), none
 * for a planned or today's session (DESIGN.md principle 3).
 *
 * `load` is the week's `session_loads[session.id]` (`GridSessionLoad`).
 */
export function tileFigures(session, load = null) {
  const done = isExecuted(session?.status);
  const lines = [];
  if (done) {
    const took = doneMinutes(session);
    lines.push([fmtDuration(took)]);
    const differs = took != null && session.duration_min && Math.abs(took - session.duration_min) >= 1;
    if (session.status !== "completed" && differs) lines.push([`Plan ${fmtDuration(session.duration_min)}`]);
    lines.push([setsDone(session), tss(load?.done), session.key ? "Key" : null]);
  } else {
    lines.push([fmtDuration(session?.duration_min), distanceLine(session)]);
    lines.push([tss(load?.planned, true), session?.key ? "Key" : null]);
  }
  const state = sessionState(session);
  return {
    lines: lines.map((line) => line.filter(Boolean)).filter((line) => line.length),
    state: state.mark === "planned" || state.mark === "todo" ? null : state,
    done: session?.status === "completed",
    missed: session?.status === "missed",
  };
}

/**
 * An activity no session claimed (`UnplannedActivityView`), as a tile ends: its name, its time and
 * distance, its TSS, then the done mark and "Unplanned", or "Standing" for a standing commitment's
 * occurrence (a commute leg), as the phone's row says it (UnplannedRow).
 */
export function activityFigures(activity) {
  const time = fmtDuration(activity.duration_min);
  return {
    title: activity.commitment_label ?? activity.title ?? `Unplanned ${activity.sport}`,
    lines: [[time || null, activity.distance_label], [activity.load_label ? `${activity.load_label} TSS` : null]]
      .map((line) => line.filter(Boolean)).filter((line) => line.length),
    word: activity.commitment_label ? "Standing" : "Unplanned",
  };
}

/** An expected standing commitment's second line: "2 × 25 min · Standing", "25 min · Standing". */
export function commitmentLine(commitment) {
  const each = commitment.count > 1 && commitment.duration_min
    ? `${commitment.count} × ${fmtDuration(commitment.duration_min / commitment.count)}`
    : fmtDuration(commitment.duration_min) || commitment.distance_label;
  return [each, "Standing"].filter(Boolean).join(" · ");
}

/** The week's place in its phase as the grid's column says it: "Base 2, 2 of 5", or its name alone. */
export function phaseShort(role) {
  if (!role?.phase_title) return "";
  return role.phase_week && role.phase_weeks
    ? `${role.phase_title}, ${role.phase_week} of ${role.phase_weeks}` : role.phase_title;
}

const SWATCH = {
  far_below: "var(--tsb-far-below)", below: "var(--tsb-below)", near: "var(--tsb-near)",
  above: "var(--tsb-above)", far_above: "var(--tsb-far-above)",
};

/**
 * CTL, ATL and TSB at the week's end (`GridLoad`), whole, as the column prints them, with when they are
 * of: "Sunday" (a past week), "today" (this week), "projected, as planned" (a drafted week, from the
 * forecast: no band). TSB's band says its words from the payload's `bands` ("Load below average") beside
 * its swatch; a band with no words draws no swatch either, so colour never says it alone.
 */
export function loadLine(load, state, bands = []) {
  if (!load) return null;
  const words = load.projected ? null : bands.find((b) => b.key === load.band)?.words ?? null;
  return {
    ctl: load.ctl == null ? "–" : String(Math.round(load.ctl)),
    atl: load.atl == null ? "–" : String(Math.round(load.atl)),
    tsb: load.tsb == null ? "–" : signed(load.tsb),
    words: words ? capitalised(words) : null,
    swatch: words ? SWATCH[load.band] ?? null : null,
    when: load.projected ? "projected, as planned" : state === "current" ? "today" : "Sunday",
    projected: !!load.projected,
  };
}

/** Minutes as the column sets them: the value and its unit apart, the unit set small; none is "0 min". */
const minutes = (value) => (value == null ? null : durationParts(value) ?? { value: "0", unit: "min" });

/**
 * The week's column (D5), the same lines in every row so they scan down the weeks, in the order the
 * desktop's mockup reads them (DESIGN.md, "Desktop"):
 *
 * 1. `title` as the phone names the week ("Last week", "Week 52"), its `role` word, and its `phase`;
 * 2. under it, `count`: "3 of 7 done" on a week begun (the phone's count, `doneAsPlanned`), "8 sessions"
 *    ahead; `standing`, the time the week's standing commitments are expected to take over all seven
 *    days ("2:30 h standing", `commitment_minutes`), which Planned counts though the row draws them from
 *    today on, or with none expected the items the row says Standing on ("1 standing"); and `ill`, the
 *    week's days ill ("2 days ill", the Illness card's words), D221's count;
 * 3. `times`, the figures that lead, each with its word under it: Trained on a week begun, everything
 *    done (unplanned and commutes included), then Planned, or with no plan the hours a role aims for
 *    (Aimed for); a week ahead, Planned, else Aimed for;
 * 4. `tss`, the load done of the load planned, under them: "72 of ≈ 531 TSS", "301 TSS" with none
 *    planned, "≈ 623 TSS" on a week ahead (a planned TSS is always an estimate);
 * 5. `load` (`loadLine`);
 * 6. `intent`, the plan's line for the week, last.
 *
 * The figures are the server's (`GridWeekFigures`).
 */
export function weekColumn(week, today, bands = []) {
  const figures = week.figures ?? {};
  const begun = figures.state === "past" || figures.state === "current";
  const role = week.role ?? null;
  const aimed = hoursRange(role?.hours_min, role?.hours_max);
  const plannedTime = minutes(figures.planned_minutes);
  const plannedTss = figures.planned_tss == null ? null : Math.round(figures.planned_tss);
  const trainedTss = begun && figures.trained_tss != null ? Math.round(figures.trained_tss) : null;
  const times = [];
  if (begun) times.push({ ...minutes(figures.trained_minutes ?? 0), label: "Trained" });
  if (plannedTime) times.push({ ...plannedTime, label: "Planned" });
  else if (aimed && plannedTss == null) times.push({ ...aimed, label: "Aimed for" });
  let tssLine = "";
  if (trainedTss != null) tssLine = plannedTss != null ? `${trainedTss} of ≈ ${plannedTss} TSS` : `${trainedTss} TSS`;
  else if (plannedTss != null) tssLine = `≈ ${plannedTss} TSS${begun ? " planned" : ""}`;
  const sessions = week.sessions ?? [];
  const standingMinutes = Object.values(week.commitment_minutes ?? {}).reduce((t, m) => t + m, 0);
  const standingItems = (week.commitments ?? []).length + (week.unplanned ?? []).filter((u) => u.commitment_label).length;
  const ill = daysIll(week.ill);
  return {
    title: weekTitle(week, today),
    role: role ? WEEK_ROLE[role.role] ?? role.role : null,
    phase: phaseShort(role),
    times,
    tss: tssLine,
    count: !sessions.length ? "" : begun ? `${sessions.filter(doneAsPlanned).length} of ${sessions.length} done`
      : count(sessions.length, "session"),
    standing: standingMinutes ? `${fmtDuration(standingMinutes)} standing`
      : standingItems ? `${standingItems} standing` : "",
    ill: ill ? `${ill} ${ill === 1 ? "day" : "days"} ill` : "",
    load: loadLine(figures.load, figures.state, bands),
    intent: role?.intent ? asLine(role.intent) : "",
  };
}
