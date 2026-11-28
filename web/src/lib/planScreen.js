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
    case "gate": return `Gate: ${row.label}`;
    case "hypothesis": return `Check: ${row.label}`;
    case "rule": return `Review: ${row.label}`;
    case "episode": return `${row.label} check`;
    case "week": return `${row.label} has no role yet`;
    case "uncovered": return `${row.label}: no phase covers it`;
    case "phase_gap": return `No phase from ${fmtDate(row.gap_from)} to ${fmtDate(row.gap_to)}`;
    default: return row.label;
  }
}

/** A due row's tag: its state in words, never by colour alone. `warn` marks what is overdue. */
export function dueTag(row) {
  if (row.state === "gap") return { text: "Gap", warn: false };
  if (row.state === "today") return { text: "Today", warn: false };
  const days = Math.abs(row.days ?? 0);
  if (row.state === "overdue") return { text: `${count(days, "day")} overdue`, warn: true };
  return { text: days === 1 ? "Tomorrow" : `In ${days} days`, warn: false };
}

/** A week's line under its intent: the hours aimed for and what is drafted. */
export function weekFacts(week) {
  const hours = hoursText(week.hours_min, week.hours_max);
  const drafted = week.sessions ? `${count(week.sessions, "session")} drafted` : "Not drafted yet";
  return [hours ? `Aimed for ${hours}` : null, drafted].filter(Boolean).join(" · ");
}

/** A week's handle beside its number: this week and the next by name. */
export function weekName(week, weeks) {
  const index = weeks.findIndex((w) => w.current);
  const at = weeks.indexOf(week);
  if (index < 0) return "";
  if (at === index) return "This week";
  if (at === index + 1) return "Next week";
  return "";
}

export function weekNumber(isoWeek) {
  return Number(isoWeek.slice(6));
}

const SET_BY = { athlete: "You", clinician: "Clinician", planner: "Your Claude" };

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

/** A hypothesis's check day as its tag says it; `warn` once the day has passed. */
export function checkTag(hypothesis, today) {
  if (!hypothesis.check_on) return { text: "No check date", warn: false };
  if (hypothesis.check_on < today) return { text: `Check was ${fmtDate(hypothesis.check_on)}`, warn: true };
  return { text: `Check ${fmtDate(hypothesis.check_on)}`, warn: false };
}

/** A gate's tag: its state and its day. */
export function gateTag(gate) {
  return gate.due_on ? `Open · ${fmtDate(gate.due_on)}` : "Open";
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
// The most month labels the timeline writes; a longer season labels every second or third month.
const MAX_TICKS = 7;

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
    // The first label of a new year carries the year.
    ticks.push({ key: `${y}-${m}`, label: y !== year ? `${MON[m]} ${String(y).slice(2)}` : MON[m],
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
