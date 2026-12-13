// The Plan screen's words and geometry (P3-SPEC, PR B), pure so vitest reads them without a
// component. The page (`/api/plan`, traen/pages/dashboard/plan_page.py) carries the plan's own
// words and dates; this module says them: a due line and its tag, a week's role and hours, who set a
// rule, a change's before and after, and where each phase and goal sits on the season's timeline.
import { MON, dayNumber, fmtDate } from "./dates.js";
import { hoursText } from "./durations.js";
import { capitalised, count } from "./words.js";

/** A due row's line: what is due, in the plan's words. */
export function dueText(row) {
  switch (row.kind) {
    case "hypothesis": return `Check: ${row.label}`;
    case "rule": return `Review: ${row.label}`;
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

const SET_BY = { athlete: "You", clinician: "Clinician" };

export function setByLabel(setBy) {
  return SET_BY[setBy] ?? "Not stated";
}

export function sportsText(rule) {
  if (rule.all_sports) return "All sports";
  if (!rule.sports?.length) return "Not stated";
  return capitalised(rule.sports.join(", "));
}

export function reviewText(rule) {
  if (rule.review === "standing") return "Standing";
  if (rule.review === "not stated" || !rule.review_on) return "Not stated";
  return fmtDate(rule.review_on);
}

export function ruleTag(rule) {
  return rule.rule_class === "restriction" ? "Restriction" : "Plan rule";
}

/**
 * A hypothesis's check day, said the same way whether it has passed or not: Due and open alone says
 * how late a check is, once.
 */
export function checkDay(on) {
  return on ? `Check ${fmtDate(on)}` : "No check date";
}

/** A measure on one line: "CSS when written: 1:22 /100 m, today: 1:21 /100 m". */
export function measureLine(m) {
  const then = m.then ?? m.then_note;
  const parts = [then ? `when written: ${then}` : null, m.today ? `today: ${m.today}` : null].filter(Boolean);
  return parts.length ? `${m.label} ${parts.join(", ")}` : m.label;
}

/** A change's head: its day and who wrote it. */
export function changeWhen(change) {
  return `${fmtDate(change.on)} · ${change.author}`;
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/** A changed field's value as it reads: a day as a day, nothing stated as such. */
export function fieldValue(value) {
  if (value == null) return "not stated";
  return ISO_DAY.test(value) ? fmtDate(value) : value;
}

// ── the timeline ────────────────────────────────────────────────────────────

// A month's first day as a `dayNumber`; `m` counts from 0 and may run past December.
const monthStart = (y, m) => Date.UTC(y, m, 1) / 86_400_000;
// The most month labels the timeline writes; a longer season labels every second, third or fourth
// month. Five leave a phone's 300 px line room for a whole year ("Jan 2027") beside the next month.
const MAX_TICKS = 5;

/** Where each phase, goal and today sit on the season's line, as percentages of its width: the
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
    goals: season.goals.map((g) => ({ id: g.id, priority: g.priority, left: at(g.on) + 50 / span })),
  };
}

/** The timeline's one sentence for a screen reader. */
export function timelineLabel(season, today) {
  const from = season.starts_on.split("-").map(Number);
  const to = season.ends_on.split("-").map(Number);
  const current = season.phases.find((p) => p.current);
  const now = current ? `today in ${current.title}` : `today, ${fmtDate(today)}, in no phase`;
  return `Season from ${MON[from[1] - 1]} ${from[0]} to ${MON[to[1] - 1]} ${to[0]}: `
    + `${count(season.phases.length, "phase")}, ${count(season.goals.length, "goal")}; ${now}.`;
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
 * it, and the other goals ahead, nearest first, at most three. Each part is null or empty where the plan
 * has none. Goals and phases come as the Plan page serves them (`PlanSeasonView`), in date order.
 */
export function seasonGlance(season, today) {
  const ahead = (season?.goals ?? []).filter((g) => g.on >= today)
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
  };
}
