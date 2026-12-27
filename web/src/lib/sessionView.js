// The Session screen's words and choices (m003 TASK-011; UX-008, FEAT-004): what the structure
// table and the hero's main set say about a session's steps, and which of the session's actions
// is the screen's one primary action. Every number comes
// from the snapshot's structured fields (StepView's `measure`, `intensity_target`, `profile`),
// never from a description (the Structured Authoring Contract). Pure, so each wording is a test.
import { durationParts, fmtDuration, stepDuration } from "./durations.js";
import { PACE_ANCHOR, THRESHOLD_NAME as THRESHOLD, mainSegment, noTest, segmentsOf } from "./intensityProfile.js";
import { completionLocked, isExecuted } from "./status.js";
import { metresOf } from "./units.js";
import { capitalised, inSentence } from "./words.js";

/** Whether any step of the session is a distance the athlete's thresholds cannot time yet. */
export function untimedDistance(steps) {
  const walk = (list) => (list ?? []).some((s) => s.profile?.unresolved === "distance_without_speed_anchor"
    || (s.kind === "group" && walk(s.children)));
  return walk(steps);
}

/** The coach's own minutes for a session with a distance its thresholds cannot time, or null: with none written, the
 *  plan stores the sum of its timed steps, which is no length of the session's (a swim's rests). */
function estimatedMinutes(session) {
  const timed = segmentsOf(session.structure.steps).reduce((t, s) => t + (s.seconds ?? 0), 0) / 60;
  return session.duration_min > timed + 1 ? session.duration_min : null;
}

/**
 * The plan's distance: the session's own distance when the plan states it, else the sum of its
 * steps' distances as the server wrote them (a set by its `set_total`). None when a step of the
 * work has no distance (a timed step), so a partial sum never poses as the session's.
 */
export function planDistance(session) {
  if (session?.distance_label) return session.distance_label;
  const steps = session?.structure?.steps ?? [];
  let total = 0;
  let km = false;
  for (const s of steps) {
    const measure = s.kind === "group" ? s.set_total : s.measure;
    const metres = metresOf(measure);
    if (metres == null) {
      if (s.kind === "rest" || s.intent === "rest" || s.intent === "recovery") continue;
      return null;
    }
    km ||= /km$/u.test(measure);
    total += metres;
  }
  if (!total) return null;
  return km ? `${(total / 1000).toFixed(1).replace(/\.0$/, "")} km` : `${total.toLocaleString("en-GB")} m`;
}

/**
 * A run's or ride's distance where the plan states none, before it is done: the server's estimate
 * from the athlete's own recent laps ("≈ 5.6 km"; `estimated_distance_label`), else null. The plan
 * stays in minutes; this is only read beside it.
 */
export function estimatedDistance(session) {
  if (!session?.estimated_distance_label || planDistance(session)) return null;
  return `≈ ${session.estimated_distance_label}`;
}

/** The distance a session's small print says: the plan's own, else its estimate, else null. */
export const distanceLine = (session) => planDistance(session) ?? estimatedDistance(session);

/**
 * A done distance (a DeltaView, its `actual` in km) in the plan's unit: a swim planned in metres reads
 * "1,800 m" done, never "1.8 km" beside "1,800 m" (UX-002), from the number, never its label rounded
 * to a tenth of a km. Else the server's label.
 */
export function doneDistance(delta, plan) {
  const km = delta?.actual;
  const planInMetres = metresOf(plan) != null && !String(plan).trim().endsWith("km");
  if (km == null || !planInMetres) return delta?.actual_label ?? null;
  return `${Math.round(km * 1000).toLocaleString("en-GB")} m`;
}

/**
 * The execution score's caption, as parts: "Execution score", and the one part it is made of when it
 * has one ("duration only", "intensity only"), which then needs no list of parts of its own
 * (scoreParts lists several).
 */
export function scoreCaption(components) {
  const names = (components ?? []).map((c) => String(c.name).replaceAll("_", " "));
  return names.length === 1 ? ["Execution score", `${names[0]} only`] : ["Execution score"];
}

const deltaOf = (session, metric) => (session?.execution?.deltas ?? []).find((d) => d.metric === metric) ?? null;

/**
 * The key figures the session card shows beside its photo, true in every state (UX-003, UX-008):
 *
 * - **executed**, once its result has arrived: the done duration, with the plan as its caption,
 *   and nothing else, so the result is stated once: "How it went" carries the distance and the
 *   execution score (a done distance only when no duration was recorded);
 * - **a distance the thresholds cannot time** (a swim without a CSS that sets its zones, a run without
 *   such a threshold pace): the coach's own time where it wrote one, and the planned distance; without one,
 *   the distance alone, its caption saying why it has no time, never the sum of the timed rests;
 * - **otherwise** the plan: its duration, and its distance when it has one.
 *
 * Each is `{ value, unit, caption, size, metric, done }`: `caption` is its parts ("Duration",
 * "planned 1:00 h"), for a line that breaks only between them; `size` is "hero" for the lead figure,
 * "normal" after it; `done` says it is a result, of `metric`.
 */
export function keyFigures(session) {
  if (!session) return [];
  const ex = session.execution;
  const out = [];
  const push = (parts, caption, metric, done = false) => {
    if (parts) out.push({ value: parts.value, unit: parts.unit, caption, size: out.length ? "normal" : "hero", metric, done });
  };
  if (isExecuted(session.status) && ex?.executed) {
    const dur = deltaOf(session, "duration");
    const dist = deltaOf(session, "distance");
    const plannedDur = fmtDuration(dur?.planned) || fmtDuration(session.duration_min) || null;
    const plannedDist = dist?.planned_label ?? planDistance(session);
    const caption = (name, plan) => (plan ? [name, `planned ${plan}`] : [name]);
    if (dur?.actual != null) push(durationParts(dur.actual), caption("Duration", plannedDur), "duration", true);
    else if (dist?.actual != null) {
      push(splitAmount(doneDistance(dist, plannedDist)), caption("Distance", plannedDist), "distance", true);
    }
    if (out.length) return out;
  }
  if (untimedDistance(session.structure?.steps)) {
    const anchor = PACE_ANCHOR[session.sport] ?? "threshold";
    const minutes = estimatedMinutes(session);
    push(durationParts(minutes), ["Duration"], "duration");
    push(splitAmount(planDistance(session)), minutes ? ["Distance"] : ["Distance", inSentence(noTest(anchor))], "distance");
    return out;
  }
  push(durationParts(session.duration_min), ["Duration"], "duration");
  push(splitAmount(planDistance(session)), ["Distance"], "distance");
  if (estimatedDistance(session)) push(splitAmount(session.estimated_distance_label), ["Distance", "estimated"], "distance");
  return out;
}

/**
 * How it went, as rows of planned against done (ExecutionSummary), from a session's `execution`: durations in the app's one format, a distance the comparison lacks taken
 * from `plannedDistance` (the plan's own, planDistance), and a side with no value left null, for
 * the screen to show as a dash with "not planned" or "not recorded" read out. A row without its
 * numbers keeps the server's labels. `omit` leaves out the metrics the
 * screen already states (the Session card's done duration).
 */
export function deltaRows(ex, { omit = [], plannedDistance = null } = {}) {
  // A manual strength completion is materialised from the plan: equal rows say nothing there.
  const planMaterialized = ex?.provenance === "manual_logged" && ex?.strength;
  return (ex?.deltas ?? [])
    .filter((d) => d.planned_label || d.actual_label)
    .filter((d) => !omit.includes(d.metric))
    .filter((d) => !planMaterialized || d.planned_label !== d.actual_label)
    .map((d) => {
      // A duration in the app's one format, from the number ("62 min" reads "1:02 h").
      const time = d.metric === "duration";
      const plan = (time ? fmtDuration(d.planned) || d.planned_label : d.planned_label)
        || (d.metric === "distance" ? plannedDistance : null);
      const done = time ? fmtDuration(d.actual) || d.actual_label
        : d.metric === "distance" ? doneDistance(d, plan) : d.actual_label;
      return { metric: d.metric, label: d.label, planned: plan || null, done: done || null,
               delta: d.delta_label ?? null };
    });
}

/**
 * Whether "How it went" leads with the execution score. A score of one part that the screen states
 * is that figure again ("100 of 100 · duration only" over "Duration 22 → 24", or under a card's
 * "24 min · planned 22 min", which `omit` names): it is left out and the figure says it (the design
 * critic of 2026-12-02; read back on production). A score of several parts, or of one the screen does
 * not state, leads. `rows`: the comparison's rows the screen draws (deltaRows).
 */
export function scoreShown(ex, { omit = [], rows = [] } = {}) {
  if (ex?.score == null) return false;
  const one = (ex.components?.length ?? 0) === 1 ? ex.components[0].name : null;
  return !one || !(omit.includes(one) || rows.some((d) => d.metric === one));
}

/** The execution score's parts, in words: "Duration on plan", 100 (of 100). */
export function scoreParts(components) {
  const NAME = { duration: "Duration", intensity: "Intensity", structure: "Structure" };
  return (components ?? []).map((c) => ({ name: `${NAME[c.name] ?? capitalised(c.name)} on plan`, value: Math.round(c.value) }));
}

/** Intents that frame or separate the work rather than being it. */
const NOT_EFFORT = new Set(["warmup", "cooldown", "recovery", "rest"]);

/**
 * How much of a step there is, as the plan wrote it ("100 m", "10 min", "20 s"), or its timed
 * duration when the measure is missing. None for a step with neither.
 */
export function amountOf(step) {
  if (step?.measure) return step.measure;
  const seconds = step?.profile?.duration_s;
  return seconds ? stepDuration(seconds) : null;
}

/**
 * An amount as a key figure: the number and its unit apart, so the unit is set smaller beside it
 * ("3 × 10" min, "1.8" km, "8 × 100" m). Words without a number stay whole ("open").
 */
export function splitAmount(text) {
  const t = (text ?? "").trim();
  if (!t) return null;
  const m = /^(.*\d)\s*([^\d\s][^\d]*)$/u.exec(t);
  return m ? { value: m[1], unit: m[2].trim() } : { value: t, unit: null };
}

/**
 * The step's other targets (cadence, stroke rate, …). While `intensity_target` is set,
 * `targets[0]` repeats the same intensity as a chip for older screens; this one skips it.
 */
export function extraTargets(step) {
  const all = step?.targets ?? [];
  return step?.intensity_target ? all.slice(1) : all;
}

/**
 * A target as the screen writes it: the absolute value with its unit, and the relative target
 * under it ("245" W, "98% FTP"). Without the threshold, the relative target is the value and the
 * note says it is relative and why ("Relative: no current FTP test", FEAT-004).
 */
export function targetParts(target) {
  if (!target) return null;
  if (target.is_relative) {
    const name = THRESHOLD[target.of];
    return { value: target.relative, unit: null, note: name ? `Relative: ${inSentence(noTest(name))}` : "Relative", relative: true };
  }
  return { value: target.value, unit: target.unit, note: target.relative, relative: false };
}

/** Whether a step is the work itself, rather than a warm-up, cool-down, recovery or rest. */
export function isEffort(step) {
  return step?.kind === "work" && !NOT_EFFORT.has(step.intent);
}

const targetKey = (t) => (t ? `${t.relative}|${t.value ?? ""}|${t.unit ?? ""}` : "");
const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** Two steps prescribe the same thing: amount, target, effort, cue, kit, drill and expected line. Names may differ. */
function sameStep(a, b) {
  return a.kind === b.kind && amountOf(a) === amountOf(b) && targetKey(a.intensity_target) === targetKey(b.intensity_target)
    && (a.rpe ?? null) === (b.rpe ?? null) && (a.cue ?? null) === (b.cue ?? null) && (a.stroke ?? null) === (b.stroke ?? null)
    && same(extraTargets(a), extraTargets(b)) && same(a.equipment ?? [], b.equipment ?? []) && same(a.drill, b.drill)
    && same(a.expected, b.expected);
}

/**
 * A group as one line of the structure, when it is a regular set: equal efforts, and equal rests
 * between them. A repeat holds one effort (and its rest) per round ("8 × 100 m", 20 s rest); a
 * block lists its efforts and rests in turn ("3 × 10 min", 5 min recovery between). None when the
 * efforts differ, a rest differs or the order is irregular: the table then lists every step.
 */
export function setSummary(group) {
  const kids = group?.children ?? [];
  if (!kids.length || kids.some((k) => k.kind === "group")) return null;
  const work = kids.filter(isEffort);
  const rest = kids.filter((k) => !isEffort(k));
  if (!work.length || !work.every((w) => sameStep(w, work[0]))) return null;
  if (rest.length && !rest.every((r) => sameStep(r, rest[0]))) return null;
  if (!kids.every((k, i) => isEffort(k) === (i % 2 === 0))) return null;
  let reps = work.length;
  if (group.count != null && group.count > 1) {
    if (work.length !== 1) return null;
    reps = group.count;
  }
  const amount = amountOf(work[0]);
  if (!amount) return null;
  const names = new Set(work.map((w) => w.name));
  // A rep's own name says nothing a set's does not ("Main rep", "Work 2", "Interval"); a drill's does.
  const generic = (name) => /\b(rep|work|interval|effort)s?(\s*\d+)?$/i.test(name ?? "");
  return {
    reps,
    amount: reps > 1 ? `${reps} × ${amount}` : amount,
    effort: work[0],
    // The efforts' own name when they share one that says more than the set's ("Catch-up drill").
    effortName: names.size === 1 && work[0].name && work[0].name !== group.name && !generic(work[0].name)
      ? work[0].name : null,
    rest: rest[0] ?? null,
  };
}

/** The rest or recovery between a set's efforts, in words: "20 s rest", "5 min recovery". */
export function restWords(step) {
  if (!step) return null;
  const amount = amountOf(step);
  const word = step.kind === "rest" || step.intent === "rest" ? "rest" : inSentence(step.name) || "recovery";
  return [amount, word].filter(Boolean).join(" ");
}

/**
 * The work the session is built around, for the hero's key figures: the step holding its main
 * effort (intensityProfile.js's `mainSegment`), as a set when it is one. `name` names it ("Main set",
 * "Steady run"), `amount` is how much ("3 × 10 min", "32 min"), `target` its intensity target and
 * `rest` the step between its efforts. None when no step has a target.
 */
export function mainSet(steps) {
  const main = mainSegment(steps);
  if (!main) return null;
  const step = steps[main.top];
  if (step?.kind === "group") {
    const set = setSummary(step);
    if (set) {
      return { top: main.top, name: step.name || set.effortName || main.name, amount: set.amount,
               target: set.effort.intensity_target ?? main.target, rest: set.rest };
    }
    return { top: main.top, name: main.label, amount: null, target: main.target, rest: null };
  }
  return { top: main.top, name: step?.name || main.name, amount: amountOf(step), target: step?.intensity_target ?? main.target,
           rest: null };
}

/** A strength session's size: its exercises, the sets it asks for, and the optional ones beside them. */
export function strengthCounts(session) {
  const items = (session?.structure?.blocks ?? []).flatMap((b) => b.items ?? []).filter((i) => i.kind !== "note");
  const sets = (of) => of.reduce((t, i) => t + (i.sets?.length ?? 0), 0);
  const optional = sets(items.filter((i) => i.priority === "nice_to_have"));
  const all = sets(items);
  return optional < all ? { exercises: items.length, sets: all - optional, optional } : { exercises: items.length, sets: all, optional: 0 };
}

/**
 * The session's actions, and which one is the screen's one primary action (UX-004, UX-008). UX-008
 * keeps "the session's existing primary action", so each comes from the screen before the redesign
 * (`SessionDetail.svelte` and `StrengthSetTable.svelte` on main before m003 TASK-011):
 *
 * - **a swim the device has not recorded, not yet done**: the swim report's Send. The old screen
 *   made the composer the primary action and marking it done by hand a quiet link ("On a planned
 *   swim the composer is the primary action"), so the toggle stays, quiet.
 * - **a strength session of the day**: "Start session", which opens its log one set at a time (StrengthLive), then
 *   "Resume" while its clock runs or a required set is still to log. On a day gone by it is logged afterwards, and
 *   the primary is the log's own "Log all sets" (`bulk`, StrengthSetTable) while a required set is left. A strength
 *   session not yet done has no toggle: it completes by its sets.
 * - **recorded by a device**: none, since the recording is on the screen; the device match locks the
 *   toggle, which is a line that says why, not a control.
 * - **otherwise** (planned run, ride or other, missed, or completed by the athlete's own mark):
 *   the completion toggle, "Mark completed", the old screen's one button once its handler-less
 *   "Export to Garmin" is gone. Pressed, it is the done state in the same place ("Completed"), and
 *   nothing new lands above it, under the athlete's thumb (UI review 2026-12-02).
 *
 * A session dated after the athlete's today (status "planned": the server's ladder says it only
 * of a day ahead) offers neither the toggle, the set log nor the swim report: its load would land on
 * a day that has not happened, and the completion route and the swim parse refuse it (the pipeline
 * bug hunt's BH-49). A mark made before that rule stays a toggle, so it can be taken back.
 *
 * `toggle` is the completion control and whether it is locked. `swim` says the swim report's composer
 * shows, in one card with the toggle: its Send the primary action, or a secondary one on a swim
 * already marked done by hand, whose report upgrades the mark. `strength` is where the log stands
 * (`StrengthLog.stage`: its clock running, a set logged, the required sets left), or null.
 */
export function sessionActions(session, strength = null) {
  const done = isExecuted(session?.status);
  const locked = completionLocked(session);
  const log = session?.structure?.kind === "strength";
  const ahead = !done && session?.status === "planned";
  const today = session?.date === session?.today;
  const toggle = (log && !done) || ahead ? null : { done, locked };
  const swim = session?.sport === "swim" && !locked && !ahead;
  let primary = null;
  if (swim && !done) {
    primary = { kind: "swim", label: "Send" };
  } else if (log && !locked && !ahead && strength && (strength.running || strength.left > 0)) {
    primary = strength.running || (strength.started && today) ? { kind: "resume", label: "Resume" }
      : today ? { kind: "start", label: "Start session" } : { kind: "log" };
  } else if (toggle && !locked) {
    primary = { kind: "toggle", label: done ? "Completed" : "Mark completed" };
  }
  return { primary, toggle, swim };
}

/** Per-rep outcomes in words, most common first: "3 on target", "2 on target, 1 under". */
export function outcomeSummary(outcomes) {
  const WORDS = {
    on_target: "on target", under: "under", over: "over", adjusted: "adjusted", missed: "missed", skipped: "skipped",
    not_reached: "not reached", extra: "extra",
  };
  const counts = new Map();
  for (const o of outcomes ?? []) counts.set(o, (counts.get(o) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1])
    .map(([o, n]) => `${n} ${WORDS[o] ?? String(o).replace(/_/g, " ")}`).join(", ");
}
