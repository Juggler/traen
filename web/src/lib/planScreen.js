// The Plan screen's words and geometry (P3-SPEC, PR B), pure so vitest reads them without a
// component. The page (`/api/plan`, traen/pages/dashboard/plan_page.py) carries the plan's own
// words and dates; this module says them: a due line and its state, a week's hours, a goal's day,
// and where each phase and goal sits on the season's timeline. The Profile's goals and Memory's
// say a goal's measures and how long until its day by it too.
import { MON, dayNumber, fmtDate } from "./dates.js";
import { hoursText } from "./durations.js";
import { capitalised, count, unbroken } from "./words.js";

/** A due row's line: what is due, in the plan's words. */
export function dueText(row) {
  switch (row.kind) {
    case "hypothesis": return `Check: ${row.label}`;
    case "rule": case "goal_review": return `Review: ${row.label}`;
    case "episode": return `${row.label} check`;
    case "week": return `${row.label} has no role yet`;
    case "uncovered": return `${row.label}: no phase covers it`;
    case "phase_gap": return `No phase from ${fmtDate(row.gap_from)} to ${fmtDate(row.gap_to)}`;
    default: return row.label;
  }
}

/**
 * A due row's state, in words and in the quiet ink: what is due is the athlete's Claude's to settle,
 * so the screen says it and does not alarm (the design critic of 2026-12-03). The plan's gaps fold
 * into one line of their own and take no state.
 */
export function dueState(row) {
  if (row.state === "today") return "Today";
  const days = Math.abs(row.days ?? 0);
  if (row.state === "overdue") return `${count(days, "day")} overdue`;
  return days === 1 ? "Tomorrow" : `In ${days} days`;
}

/** A week's facts under its intent, each kept whole on a narrow line: the hours aimed for and what is drafted. */
export function weekFacts(week) {
  const hours = hoursText(week.hours_min, week.hours_max);
  const drafted = week.sessions ? `${count(week.sessions, "session")} drafted` : "Not drafted yet";
  return [hours ? `Aimed for ${hours}` : null, drafted].filter(Boolean);
}

/** A measure on one line: "CSS when written: 1:22 /100 m, today: 1:21 /100 m"; an ongoing goal's, written again
 *  since it began, "Best logged set, pull up: 4 reps at the start, 6 reps since". */
export function measureLine(m) {
  const then = m.then ?? m.then_note;
  if (m.began) {
    return `${m.label}: ${[`${m.began} at the start`, then, m.today ? `${m.today} today` : null]
      .filter(Boolean).join(", ")}`;
  }
  const parts = [then ? `when written: ${then}` : null, m.today ? `today: ${m.today}` : null].filter(Boolean);
  return parts.length ? `${m.label} ${parts.join(", ")}` : m.label;
}

/** A measure as the Profile sets it under its goal: its name, the newest figure there is of it, and in the quiet ink
 *  what that is read against: "272 W" ", was 268 W on 12 Nov" (the goal's latest stamp), or the day of a figure that
 *  is the stamp's own, " on 12 Nov". An ongoing goal's, written again since it began: "6 reps since" ", 4 reps at the
 *  start", or "4 reps at the start" ", nothing new since". One with no figure to print says so there, and its
 *  figure is null. `day` writes a date. */
export function measureParts(m, day) {
  const start = m.began ? `${m.began} at the start` : null;
  const stamped = !m.began && m.then && m.then_on ? ` on ${day(m.then_on)}` : "";
  // Newest first. Words with no number in them ("nothing new since", "no full week") are never the figure.
  const said = (m.began ? [m.today, m.then, start] : [m.today ?? m.then]).filter(Boolean);
  const figure = said.find((text) => /\d/.test(text));
  if (!figure) {
    const words = said.reverse().join(", ") || (m.then_note ?? "no figure yet");
    return { label: m.label, figure: null, beside: unbroken(` ${words}${stamped}`) };
  }
  const beside = m.began ? said.filter((text) => text !== figure).reverse().map((text) => `, ${text}`).join("")
    : m.today ? (stamped && m.then !== m.today ? `, was ${m.then}${stamped}` : "") : stamped;
  return { label: m.label, figure: unbroken(figure), beside: unbroken(beside) };
}

/** A season's goals as its screens list them: the events, each with its day, and the ongoing goals, which have
 *  none (a performance, a skill, a habit, a level kept) and are judged at a review. */
export const eventGoals = (season) => (season?.goals ?? []).filter((g) => g.on);
export const ongoingGoals = (season) => (season?.goals ?? []).filter((g) => !g.on);

/** A goal's quiet word at its row's end: "A · Sun 13 Jun", or an ongoing goal's "Review Wed 27 Jan". */
export const goalWhen = (g) => (g.on ? `${g.priority} · ${fmtDate(g.on)}` : `Review ${fmtDate(g.review_on)}`);

/** A goal's line under its title, which has the room: "Sun 13 Jun · A race", "Habit · review Wed 27 Jan". */
export const goalLine = (g) => (g.on ? [fmtDate(g.on), `${g.priority} race`]
  : [capitalised(g.goal_type), `review ${fmtDate(g.review_on)}`]);

/** Whether the season has a line to draw: a phase, or a day to aim at. */
export const hasLine = (season) => !!season && season.phases.length + eventGoals(season).length > 0;

// ── the timeline ────────────────────────────────────────────────────────────

// A month's first day as a `dayNumber`; `m` counts from 0 and may run past December.
const monthStart = (y, m) => Date.UTC(y, m, 1) / 86_400_000;
// The most month labels the timeline writes; a longer season labels every second, third or fourth
// month. Five leave a phone's 300 px line room for a whole year ("Jan 2027") beside the next month.
const MAX_TICKS = 5;

/** Where each phase, each goal with a day and today sit on the season's line, as percentages of its width: the
 *  span runs from the first of the month that holds the earliest day to the end of the month that
 *  holds the latest. Month labels are spaced so no two touch. */
export function timeline(season, today) {
  const [sy, sm] = season.starts_on.split("-").map(Number);
  const [ey, em] = season.ends_on.split("-").map(Number);
  const start = monthStart(sy, sm - 1);
  const end = monthStart(ey, em);
  const span = Math.max(1, end - start);
  const at = (iso) => ((dayNumber(iso) - start) / span) * 100;
  const months = (ey - sy) * 12 + (em - sm) + 1;
  const step = Math.ceil(months / MAX_TICKS);
  const ticks = [];
  let year = sy;
  for (let i = 0; i < months; i += step) {
    const y = sy + Math.floor((sm - 1 + i) / 12);
    const m = (sm - 1 + i) % 12;
    // The first label of a new year carries the year, whole: "Jan 27" read as a day (the design audit of 2026-12-03).
    ticks.push({ key: `${y}-${m}`, label: y !== year ? `${MON[m]} ${y}` : MON[m],
                 left: ((monthStart(y, m) - start) / span) * 100 });
    year = y;
  }
  return {
    ticks,
    today: at(today),
    phases: season.phases.map((p) => ({
      id: p.id, current: p.current, left: at(p.starts_on), width: Math.max(0.5, at(p.ends_on) - at(p.starts_on) + 100 / span),
    })),
    goals: eventGoals(season).map((g) => ({ id: g.id, priority: g.priority, left: at(g.on) + 50 / span })),
  };
}

/** The timeline's one sentence for a screen reader. */
export function timelineLabel(season, today) {
  const from = season.starts_on.split("-").map(Number);
  const to = season.ends_on.split("-").map(Number);
  const current = season.phases.find((p) => p.current);
  const now = current ? `today in ${current.title}` : `today, ${fmtDate(today)}, in no phase`;
  return `Season from ${MON[from[1] - 1]} ${from[0]} to ${MON[to[1] - 1]} ${to[0]}: `
    + `${count(season.phases.length, "phase")}, ${count(eventGoals(season).length, "goal")}; ${now}.`;
}

// ── the season at a glance (a wide Today's Season card) ─────────────────────

/** How long until `on` from `today`, as a figure and its unit: days under two weeks, else whole weeks
 *  ("26 weeks" for 26 weeks and 3 days); null for a day already past. */
export function untilParts(today, on) {
  const days = dayNumber(on) - dayNumber(today);
  if (days < 0) return null;
  if (days < 14) return { value: String(days), unit: days === 1 ? "day" : "days" };
  const weeks = Math.floor(days / 7);
  return { value: String(weeks), unit: "weeks" };
}

/** The most goals the card lists under its figure. */
const GLANCE_GOALS = 3;

/**
 * The season as a wide Today shows it (SeasonCard.svelte): the race it counts down to (the nearest A goal
 * ahead, else the nearest goal ahead), the phase today is in with its week ("Week 7 of 7"), the phase after
 * it, the other goals ahead, nearest first, at most three, and as many of the ongoing ones, by review. Each
 * part is null or empty where the plan has none. Goals and phases come as the Plan page serves them (`PlanSeasonView`), in date order.
 */
export function seasonGlance(season, today) {
  const ahead = eventGoals(season).filter((g) => g.on >= today)
    .sort((a, b) => (a.on < b.on ? -1 : a.on > b.on ? 1 : 0));
  const race = ahead.find((g) => g.priority === "A") ?? ahead[0] ?? null;
  const phases = season?.phases ?? [];
  const at = phases.findIndex((p) => p.current);
  const now = at >= 0 ? phases[at] : null;
  const week = now ? Math.min(now.weeks, Math.floor((dayNumber(today) - dayNumber(now.starts_on)) / 7) + 1) : null;
  const next = (at >= 0 ? phases[at + 1] : phases.find((p) => p.starts_on > today)) ?? null;
  return {
    race: race ? { ...race, until: untilParts(today, race.on) } : null,
    phase: now ? { ...now, week } : null,
    next,
    goals: ahead.filter((g) => g !== race).slice(0, GLANCE_GOALS).map((g) => ({ ...g, until: untilParts(today, g.on) })),
    ongoing: ongoingGoals(season).slice(0, GLANCE_GOALS),
  };
}
