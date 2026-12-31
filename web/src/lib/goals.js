// The goals on the Profile (components/GoalsCard.svelte): the words its form asks in, what it sends, and the writes of a
// goal (traen/app/goals_api.py). Pure but for the requests, so vitest reads it without a component.
//
// The athlete edits their part of a goal there: its name, day and priority, the target and the target time. A form is
// the goal as the page has it with what the athlete has touched laid over it (`draft`): when the goal moves meanwhile,
// the page's new values show through everywhere else and what was typed stays.
import { fetchJson } from "./api.js";
import { withoutIds } from "./words.js";

/** What kind of goal the athlete adds, by the name its row has (planScreen.js, `goalLine`), each with what it is. */
export const GOAL_KINDS = [
  { id: "event", label: "Race", line: "A day to be ready for." },
  { id: "performance", label: "Performance", line: "A level to reach, like ten pull-ups in one set." },
  { id: "skill", label: "Skill", line: "Something you want to be able to do." },
  { id: "habit", label: "Habit", line: "Something to keep doing, like training three days a week." },
  { id: "maintenance", label: "Maintenance", line: "A level to hold while other goals lead." },
];

export const PRIORITIES = ["A", "B", "C"].map((id) => ({ id, label: id }));

/** The goals as the card lists them: each with the races that lead to it (`leads_to`) under it, in the order served. */
export function withRacesBefore(goals) {
  const shown = new Set(goals.map((g) => g.id));
  return goals.filter((g) => !shown.has(g.leads_to))
    .map((goal) => ({ goal, before: goals.filter((g) => g.leads_to === goal.id) }));
}

/** What the last change of a goal was (`GoalTouch`), in a word. */
export const changeWord = (touched) => (touched.added ? "Added" : touched.was.length ? "Changed" : "Brought back");

// ── the form ────────────────────────────────────────────────────────────────

const NO_TIME = { h: "", min: "", s: "" };
/** An empty form: a race, as most goals added are. */
export const BLANK = { goal_type: "event", title: "", on: "", priority: null, time: NO_TIME, target: "" };

/** A target time as its three fields: 18600 s is 5 h 10 min 0 s, and under an hour the hours are left empty. */
export function timeFields(seconds) {
  if (seconds == null) return NO_TIME;
  const h = Math.floor(seconds / 3600);
  return { h: h ? String(h) : "", min: String(Math.floor((seconds % 3600) / 60)), s: String(seconds % 60) };
}

// The longest time a goal takes (traen/schemas/plan_items.py, OFFICIAL_TIME_MAX_S): 30 days.
const MAX_SECONDS = 720 * 3600;

/** The three fields as seconds: null when nothing is written in them, undefined when they are no time. */
export function secondsOf(time) {
  const [h, min, s] = [time.h, time.min, time.s].map((part) => String(part ?? "").trim());
  if (![h, min, s].every((part) => /^\d*$/.test(part))) return undefined;
  const seconds = Number(h) * 3600 + Number(min) * 60 + Number(s);
  return seconds > MAX_SECONDS ? undefined : seconds || null;
}

/** A goal as its form shows it. */
export const formOf = (goal) => ({
  goal_type: goal.goal_type, title: goal.title, on: goal.on ?? "", priority: goal.priority,
  time: timeFields(goal.target_time_s), target: withoutIds(goal.target),
});

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const LAST_DAY = "2200-12-31"; // the plan's (traen/schemas/plan_items.py, DAY_LAST): a year mistyped, no race's
const fault = (field, error) => ({ field, error });
const READ = {
  title: (value) => value.trim() || fault("title", "Give the goal a name."),
  on: (value, today) => (!ISO_DAY.test(value) || value > LAST_DAY ? fault("on", "Choose the day of the race.")
    : value < today ? fault("on", "That day has passed. Choose today or a later day.") : value),
  priority: (value) => value ?? fault("priority", "Choose a priority: A, B or C."),
  time: (value) => {
    const seconds = secondsOf(value);
    return seconds === undefined
      ? fault("time", "Write the target time in whole hours, minutes and seconds, 720 hours at most.") : seconds;
  },
  target: (value) => value.trim() || null,
};
const RACE_ONLY = ["on", "priority", "time"];
const SENT_AS = { time: "target_time_s" };

/**
 * The form's fields as the API takes them, `{ body }`, or `{ field, error }`: the first one to put right and what to do.
 * A new goal states each of its kind's fields; a change (`goal`) states only those that now say something else, so a
 * field nobody touched is never sent and a race whose day has passed can still have its name put right.
 */
export function goalBody(values, { goal = null, today }) {
  const race = values.goal_type === "event";
  const was = goal && formOf(goal);
  const body = {};
  for (const field of Object.keys(READ)) {
    if (!race && RACE_ONLY.includes(field)) continue;
    const same = was && (field === "time" ? secondsOf(values.time) === goal.target_time_s : values[field] === was[field]);
    if (same) continue;
    const read = READ[field](values[field], today);
    if (read?.error) return read;
    body[SENT_AS[field] ?? field] = read;
  }
  return { body: goal ? body : { goal_type: values.goal_type, ...body } };
}

// ── the writes ──────────────────────────────────────────────────────────────
// Each answers with every goal as it then stands (`ProfileGoals`), and each is safe to send again: a goal that already
// says the same is not added twice, and a change already made is answered as it is (traen/coach/items/goal_edit.py).

const send = (path, method, body) => fetchJson(path, {
  method, headers: { "content-type": "application/json" }, body: JSON.stringify(body), retry: true,
});

/** Add a goal: `goalBody`'s body. */
export const addGoal = (body) => send("/api/goals", "POST", body);

/** Change a goal as the page shows it, drop it (`{ dropped: true }`) or bring it back (`{ dropped: false }`). */
export const changeGoal = (goal, changes) => send(`/api/goals/${goal.id}`, "PATCH", { revision: goal.revision, ...changes });

/** Take the goal's last change back, whoever made it. */
export const undoGoalChange = (goal) => send(`/api/goals/${goal.id}/undo`, "POST", { revision: goal.revision });
