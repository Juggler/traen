// The Week screen's pure logic (m003 TASK-012; UX-009, FEAT-008). The Calendar tab shows
// one week at a time, so all seven days fit a phone's screen: the weeks the plan stores, with the
// weeks between them and this week filled in as empty ones, so navigation steps one week at a time
// and "This week" always exists. Everything the screen counts comes from the sessions' structured
// fields (`duration_min`, `status`, `key`), never from a description.
import { DOW_LONG, DOW_STRIP, MON, addDays, dayNumber, fmtDate, isoWeekLabel, isoWeekNumber, mondayForWeek, mondayOf } from "./dates.js";
import { durationParts, fmtDuration, hoursRange, timeText } from "./durations.js";
import { doneAsPlanned, isExecuted } from "./status.js";
import { SPORT_LABEL, count, noneOf } from "./words.js";
import { estimatedDistance, mainSet, planDistance } from "./sessionView.js";

/** A week the plan does not store: nothing planned, nothing recorded against it. */
export function emptyWeek(monday) {
  return {
    iso_week: isoWeekLabel(monday), start_date: monday, end_date: addDays(monday, 6),
    notes: null, role: null, sessions: [], unplanned: [], commitments: [], empty: true,
  };
}

//: At most this many weeks are filled in, so a plan stored years apart stays a short list.
const MAX_WEEKS = 520;

/**
 * Every week the athlete can step through, oldest first: the plan's stored weeks, this week, and
 * an empty week for every gap between them.
 */
export function weekList(weeks, today) {
  const stored = new Map((weeks ?? []).map((w) => [w.start_date, w]));
  const starts = [...stored.keys()];
  if (today) starts.push(mondayOf(today));
  if (!starts.length) return [];
  starts.sort();
  const out = [];
  for (let s = starts[0]; s <= starts.at(-1) && out.length < MAX_WEEKS; s = addDays(s, 7)) {
    out.push(stored.get(s) ?? emptyWeek(s));
  }
  return out;
}

/** The screen's name for a week, relative to the week that holds `today`. */
export function weekTitle(week, today) {
  if (!today) return `Week ${isoWeekNumber(week.start_date)}`;
  const offset = Math.round((dayNumber(week.start_date) - dayNumber(mondayOf(today))) / 7);
  if (offset === 0) return "This week";
  if (offset === 1) return "Next week";
  if (offset === -1) return "Last week";
  return `Week ${isoWeekNumber(week.start_date)}`;
}

/**
 * What a planned day runs into in the athlete's own week (`DayOutside`, traen/schemas/own_week.py), a line each: how
 * far it is over the time they have that day, whose time it is where that is not the usual week's, and the fixed session
 * it counts though the plan has none; then what they can't do that day. Facts, said in plain words and never as a
 * warning: nothing is moved or refused for them (the owner, 2026-12-30).
 */
export function outsideLines({ counted_min: counted, time_min: time, stretch, not_planned: fixed, closed }) {
  const lines = [];
  if (counted != null) {
    const over = time === 0 ? `${timeText(counted)} on a day with no time${stretch ? `: ${stretch}` : ""}`
      : `${timeText(counted - time)} over ${stretch ? `the ${timeText(time)} of ${stretch}` : `your ${timeText(time)}`}`;
    lines.push([over, ...(fixed ?? []).map((f) => `with ${f.title}`)].join(", "));
  }
  if (closed?.length) lines.push(`${noneOf(closed)} this day`);
  return lines;
}

/** The week's seven days, Monday first, each with what it holds, in the old agenda's order, and what the plan of it
 *  runs into (`outside`). */
export function weekDays(week, today) {
  const out = [];
  for (let i = 0; i < 7; i++) {
    const iso = addDays(week.start_date, i);
    const [, m, d] = iso.split("-").map(Number);
    const sessions = (week.sessions ?? []).filter((s) => s.date === iso);
    // Off-plan context under the plan rows: executed-but-unmatched activities (commute legs
    // included), then the standing commitments the athlete expects.
    const unplanned = (week.unplanned ?? []).filter((u) => u.date === iso);
    const commitments = (week.commitments ?? []).filter((c) => c.date === iso);
    const outside = (week.outside_own_week ?? []).filter((d) => d.date === iso).flatMap(outsideLines);
    out.push({
      iso, dow: DOW_STRIP[i], weekday: DOW_LONG[i], num: d, month: MON[m - 1], isToday: iso === today,
      rest: !sessions.length && !unplanned.length && !commitments.length, sessions, unplanned, commitments, outside,
    });
  }
  return out;
}

/** The order the server's rollup lists sports in. */
const SPORT_ORDER = ["swim", "bike", "run", "strength", "other"];

/**
 * The minutes a done session actually took: the recorded duration its execution compares with the
 * plan (the same one Session's key figure reads), else, when nothing was recorded, its planned
 * minutes. None for a session not done.
 */
export function doneMinutes(session) {
  if (!isExecuted(session?.status)) return null;
  if (session.actual_duration_min != null) return session.actual_duration_min;
  const recorded = (session.execution?.deltas ?? []).find((d) => d.metric === "duration")?.actual;
  return recorded ?? session.duration_min ?? null;
}

/**
 * The week's figures. Planned time comes from each session's `duration_min`: the server's derived
 * duration, or the plan author's own estimate where the structure cannot be timed (Session shows the
 * same minutes for each session). Done time is what the done sessions actually took
 * (`doneMinutes`). Today's week card calls this function too, so a week reads the same on both.
 *
 * - `planned`: the planned time, the week's sessions and its standing commitments' expected minutes
 *   over all seven days (`commitment_minutes`, by sport; the rows in `commitments` start today), the
 *   commitments counted as Stats counts them (`StatsContext.expected_minutes`, WORKLOG D220);
 *   `untimed`: the sessions with no minutes, said beside it;
 * - `done`: the training done, over the same days the week strip draws as done: the time the
 *   sessions done (completed, partial, modified) took, and every activity no session
 *   matched. The screens caption it "Trained", not "Done", so it never reads as the plan's share
 *   done beside "Planned" (the design critic of 2026-12-03);
 * - `sessions`; `completed`: the sessions done as planned (status `completed`, "Done" on their
 *   rows); `partial`, `modified` and `missed` are said beside it;
 *   `key`;
 * - `bySport`: each sport's planned time, the commitments' included, in the rollup's order, the sport named.
 */
export function weekFigures(week) {
  const sessions = week?.sessions ?? [];
  const minutes = (list) => list.reduce((t, s) => t + (s.duration_min ?? 0), 0);
  const done = sessions.filter((s) => isExecuted(s.status));
  const unplanned = week?.unplanned ?? [];
  const commitments = Object.entries(week?.commitment_minutes ?? {})
    .map(([sport, duration_min]) => ({ sport, duration_min }));
  const sports = new Map();
  for (const s of [...sessions, ...commitments]) {
    const sport = SPORT_ORDER.includes(s.sport) ? s.sport : "other";
    sports.set(sport, (sports.get(sport) ?? 0) + (s.duration_min ?? 0));
  }
  return {
    planned: durationParts(minutes(sessions) + minutes(commitments)),
    done: durationParts(done.reduce((t, s) => t + (doneMinutes(s) ?? 0), 0) + minutes(unplanned)),
    untimed: sessions.filter((s) => !s.duration_min).length,
    sessions: sessions.length,
    completed: sessions.filter(doneAsPlanned).length,
    partial: sessions.filter((s) => s.status === "partial").length,
    modified: sessions.filter((s) => s.status === "modified").length,
    missed: sessions.filter((s) => s.status === "missed").length,
    key: sessions.filter((s) => s.key).length,
    bySport: SPORT_ORDER.filter((sport) => sports.has(sport)).map((sport) => ({
      sport, label: SPORT_LABEL[sport], minutes: sports.get(sport), time: fmtDuration(sports.get(sport)) || null,
    })),
  };
}

/**
 * What the session count leaves out, in words: "1 modified, 1 partial, 1 missed". Empty when every
 * session is done as planned or still to come.
 */
export function countAside(figures) {
  return [[figures.modified, "modified"], [figures.partial, "partial"], [figures.missed, "missed"]]
    .filter(([n]) => n).map(([n, word]) => `${n}\u00a0${word}`).join(", ");
}

/**
 * A row's distance, its second figure after the time (DESIGN.md, Rows: time · distance · load): once
 * done, the distance it covered, if recorded; before, a run's or ride's estimated distance ("≈ 30 km").
 */
export function rowDistance(session) {
  if (isExecuted(session?.status)) {
    return (session.execution?.deltas ?? []).find((d) => d.metric === "distance")?.actual_label ?? null;
  }
  return estimatedDistance(session);
}

/**
 * A planned row's main target, after its distance and Key: the main set's target in absolute units
 * ("245 W", "5:07–5:46 /km"), or relative when the threshold is missing ("98% FTP"). None once done:
 * the plan's target is the plan, not the result, and the verdict says how closely it was followed.
 */
export const rowTarget = (session) => (isExecuted(session?.status) ? null : mainTarget(session));

function mainTarget(session) {
  const steps = session?.structure?.kind === "endurance" ? session.structure.steps ?? [] : [];
  const target = steps.length ? mainSet(steps)?.target : null;
  if (!target) return null;
  if (target.is_relative || !target.value) return target.relative ?? null;
  return target.unit ? `${target.value} ${target.unit}` : target.value;
}

/**
 * How closely a done session followed its plan, in words: the old agenda's adherence dot said it
 * by colour alone.
 */
const VERDICTS = { as_prescribed: "As planned", mostly: "Mostly as planned", partial: "Partly as planned", off_plan: "Off plan" };
export function verdictWords(session) {
  if (!isExecuted(session?.status)) return null;
  return VERDICTS[session.execution?.adherence_verdict] ?? null;
}

/** How many of its sets a strength session done in part was, "5 of 8 sets": the ones its status is read from, the
 *  required ones, or every set where all are optional (E-S308). Null for any other session. */
export function setsDone(session) {
  const [done, planned] = (session?.status === "partial" && session.execution?.judged_sets) || [];
  return planned ? `${done} of ${count(planned, "set")}` : null;
}

/** What a row's right-hand figure says: the planned time, or the distance when it has no time. */
export function rowAmount(item) {
  return fmtDuration(item?.duration_min) || planDistance(item) || "";
}

/** The planned week after `week` that has sessions, for an empty week's way onward. */
export function nextPlannedWeek(list, week) {
  return list.find((w) => w.start_date > week.start_date && ((w.sessions ?? []).length || w.available)) ?? null;
}

// A week's role from the plan (the `week` item, `WeekRoleView`; its word is words.js's WEEK_ROLE):
// the hours aimed for and the phase it sits in. Said beside the week, never as a verdict on it.

/** The hours the week aims for as one figure ("5–6", unit "h"), or null where the role names none. */
export const hoursAimed = (role) => hoursRange(role?.hours_min, role?.hours_max);

/** The week's place in its phase: "Base 2, week 2 of 5", or the phase's name alone. */
export function phasePlace(role) {
  if (!role?.phase_title) return "";
  return role.phase_week && role.phase_weeks
    ? `${role.phase_title}, week ${role.phase_week} of ${role.phase_weeks}` : role.phase_title;
}

/** The role card's last line: the hours aimed for and the phase, as far as the role names them. */
export function roleLine(role) {
  const aim = hoursAimed(role);
  return [aim ? `Aimed for ${aim.value} ${aim.unit}` : "", phasePlace(role)].filter(Boolean).join(" · ");
}

/**
 * What Today says when the day has no session to lead with: a rest day in a week with sessions; in
 * a week with none, "Nothing planned today" when the plan has given it a role (its sessions are
 * still to be written), else "Nothing planned this week", with the day the plan picks up again.
 */
export function quietDay(week, { daily = false, next = null } = {}) {
  if ((week?.sessions ?? []).length) {
    return { title: "Rest day", line: daily ? "Only your daily work is planned today." : "Nothing is planned today." };
  }
  if (week?.role) return { title: "Nothing planned today", line: "This week's sessions are not written yet." };
  return {
    title: "Nothing planned this week",
    line: next ? `Your plan picks up on ${fmtDate(next.date)}.` : "No sessions are planned after today yet.",
  };
}

/**
 * What the Calendar says under a week with nothing in it: on a week the plan gives a role, that its
 * sessions are not written yet, or, once the week is past, were never written; else nothing planned.
 */
export function quietLine(week, today) {
  if (!week?.role) return "Nothing is planned for this week.";
  return today && week.end_date < today
    ? "No sessions were written for this week." : "No sessions are written for this week yet.";
}

// Lightweight navigation slots are not session data. Only the requested week is
// ever rendered; the Calendar asks for another payload when the selection changes.
// The slots are the stored rows' weeks and the weeks the plan gives a role
// (`role_weeks`), so a week that holds only its role is a step away like any other.
export function calendarPlan(data, selectedMonday) {
  const slots = [...(data.available_weeks ?? []), ...(data.role_weeks ?? [])];
  const weeks = new Map(slots.map((iso) => {
    const week = emptyWeek(mondayForWeek(iso));
    week.available = true;
    return [week.iso_week, week];
  }));
  if (selectedMonday) {
    const selected = emptyWeek(mondayOf(selectedMonday));
    weeks.set(selected.iso_week, selected);
  }
  for (const week of data.weeks ?? []) weeks.set(week.iso_week, week);
  return { ...data, weeks: [...weeks.values()].sort((a, b) => a.start_date.localeCompare(b.start_date)) };
}
