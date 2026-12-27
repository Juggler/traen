// Pure strength-capture state helpers. UI-only "pending" rows are omitted from
// the Pydantic payload; as_prescribed confirms a target without fabricating an
// exact value from a range.
//
// Effort is asked of one set an exercise, the last at its heaviest weight (`repsLeftRow`): a guess after
// every set was noise the session's RPE already carries, but that one says most of the rep max (WORKLOG
// D317). log_activity can record it on any set, so every row carries what it holds and writes it back
// untouched: an edit here never destroys an effort another surface recorded.

/** What a field holds as a number, or null: a decimal comma reads as a point ("107,5"). */
export const finiteOrNull = (value) => {
  if (value == null || String(value).trim() === "") return null;
  const number = Number(String(value).trim().replace(",", "."));
  return Number.isFinite(number) ? number : null;
};

const clamp = (value, minimum, maximum) => Math.min(maximum, Math.max(minimum, value));

const boundedNumber = (value, minimum, maximum, { integer = false, step = null } = {}) => {
  const number = finiteOrNull(value);
  if (number == null) return null;
  let normalized = clamp(number, minimum, maximum);
  if (integer) normalized = Math.round(normalized);
  if (step != null) normalized = Math.round(normalized / step) * step;
  return normalized;
};

/** A set's plan coordinates as one key: a row, a logged set and a stored set share it. */
export const rowKey = (row) => `${row.block_index}:${row.item_index}:${row.set_index}`;

/**
 * A set logged against coordinates the plan doesn't have — build_strength_execution
 * retains these as `outcome: "extra"` and _structure_view attaches them to the item.
 * Extra-ness is structural, not a value comparison, so it survives editing and the
 * server's own counts exclude it from the prescription.
 */
const isExtra = (row) => row.outcome === "extra";

/** Any athlete-entered value on a row, whatever its status, one still being typed too. */
const hasPartialInput = (row) => !!row.typed
  || [row.actual_reps, row.actual_seconds, row.actual_load].some((value) => finiteOrNull(value) != null);

/** Plan coordinates of the exercise a row belongs to. */
export const exerciseKey = (blockIndex, itemIndex) => `${blockIndex}:${itemIndex}`;

export function createStrengthDraft(session) {
  const summary = session.execution?.strength;
  const rows = (session.structure?.blocks ?? []).flatMap((block) =>
    (block.items ?? []).flatMap((item) =>
      (item.sets ?? []).map((set) => ({
        ...set,
        // What this set's form starts from: the server's suggestion (traen/analytics/strength_suggestion.py).
        start: item.starts?.find((start) => start.set_index === set.set_index) ?? null,
        status: set.actual?.status ?? "pending",
        actual_reps: set.actual?.actual_reps ?? null,
        actual_seconds: set.actual?.actual_seconds ?? null,
        actual_load: set.actual?.actual_load ?? null,
        effort: set.actual?.actual_effort ? { ...set.actual.actual_effort } : null,
        notes: set.actual?.notes ?? "",
        persisted_actual: set.actual ? {
          ...set.actual,
          actual_effort: set.actual.actual_effort ? { ...set.actual.actual_effort } : null,
        } : null,
      })),
    ),
  );
  return {
    rows,
    duration_minutes: summary?.duration_minutes ?? session.duration_min ?? null,
    rpe: summary?.session_rpe ?? null,
    // Select option values are strings; normalising here makes saved values
    // reopen on the correct option instead of falling back to the blank row.
    feel: summary?.feel != null ? String(summary.feel) : "",
    notes: summary?.notes ?? "",
    // Which of the three words and the duration this form has held a value for: it read one here,
    // or saved one or was given one since (`serializeStrengthDraft` says why that matters). The plan's
    // duration above is only a number to show until then.
    held: {
      rpe: summary?.session_rpe != null,
      feel: summary?.feel != null,
      notes: !!summary?.notes,
      duration_minutes: summary?.duration_minutes != null,
    },
  };
}

/** The plan's one value where it names one, else null: a range is never read as a value. */
const exactly = (low, high) => (low != null && low === high ? finiteOrNull(low) : null);
/** A set's load is stated: not for a bodyweight set with nothing added. */
export const takesLoad = (row) => row.load_semantics !== "bodyweight";

/** Whether a form's values say enough to log a set: its reps, or its seconds. A load may be left out. */
export const canRecord = (row, { reps, seconds }) => finiteOrNull(row.mode === "time" ? seconds : reps) != null;

/** Whether a form's values are exactly what the plan asks of the set; never of a range, which names no one value. */
export function isAsPlanned(row, { reps = null, seconds = null, load = null }) {
  const planned = row.mode === "time" ? finiteOrNull(row.target_seconds) : exactly(row.target_reps_min, row.target_reps_max);
  return !isExtra(row) && planned != null && finiteOrNull(row.mode === "time" ? seconds : reps) === planned
    && (!takesLoad(row) || finiteOrNull(load) === exactly(row.target_load_min, row.target_load_max));
}

/** Log a set as it was done (`reps` or `seconds`, and `load`): as prescribed when that is exactly the plan, so
 *  nothing is stated that the plan already says. For values that `canRecord`. */
export function recordSet(row, values) {
  clearSet(row, isAsPlanned(row, values) ? "as_prescribed" : "done", row.effort);
  if (row.status === "done") {
    if (row.mode === "time") row.actual_seconds = finiteOrNull(values.seconds);
    else row.actual_reps = finiteOrNull(values.reps);
    row.actual_load = takesLoad(row) ? finiteOrNull(values.load) : null;
  }
  row.undone = null;
}

const LOGGED = ["status", "actual_reps", "actual_seconds", "actual_load", "effort"];

/** Take a set back to not logged. What it held is kept beside it (`undone`), so an Undo tapped by mistake is itself
 *  undone by logging the set again. */
export function undoSet(row) {
  if (row.status === "pending") return;
  row.undone = Object.fromEntries(LOGGED.map((field) => [field, row[field]]));
  clearSet(row);
}

/** A row with no value of its own: not logged, skipped, or done as the plan says. */
function clearSet(row, status = "pending", effort = null) {
  Object.assign(row, { status, actual_reps: null, actual_seconds: null, actual_load: null, effort });
}

/** The tick of the exercise list, on one of an exercise's `rows`: a logged set is taken back, one just taken back
 *  returns as it was, and one not logged is logged at what its row shows (`formStart`), or as prescribed where the
 *  plan's range leaves nothing to show. */
export function tickSet(rows, row) {
  if (PERFORMED.has(row.status)) return undoSet(row);
  if (row.undone && row.undone.status !== "skipped" && finiteOrNull(row.actual_load) == null) {
    Object.assign(row, row.undone, { undone: null });
    return;
  }
  const form = formStart(rows, row);
  if (canRecord(row, form)) recordSet(row, form);
  else clearSet(row, "as_prescribed");
}

/** Skip a set, or take the skip back. */
export function skipSet(row) {
  clearSet(row, row.status === "skipped" ? "pending" : "skipped");
  row.undone = null;
}

/** Take in what the athlete typed in a row's fields (`row.typed`, by field), once they leave one: a set with its reps
 *  or seconds is logged, and one emptied is not logged any more. Until then the row holds what it held, so a save
 *  never carries half a number. A load alone waits for its reps (`strengthDraftIssues`), and a set the server holds
 *  stays what it was until they come. Whether it changed. */
export function commitTyped(row) {
  if (!row.typed) return false;
  Object.assign(row, row.typed, { typed: null });
  const amount = finiteOrNull(row.mode === "time" ? row.actual_seconds : row.actual_reps);
  if (amount != null) {
    row.status = "done";
    row.undone = null;
  } else if (row.status === "done" && finiteOrNull(row.actual_load) == null) {
    clearSet(row);
  }
  return true;
}

/** What "Log all" logs, as prescribed: the required sets still pending with nothing entered, or in a session of
 *  optional exercises alone every one. An optional set is never logged for the athlete. */
export function setsLeft(draft) {
  const all = !draft.rows.some((row) => !isExtra(row) && row.required !== false);
  return draft.rows.filter((row) => row.status === "pending" && !hasPartialInput(row) && (all || row.required !== false));
}

/** What the server is still to be told of a draft, kept in this browser until it holds it: every set as it stands, and
 *  the ones taken back since the last save (`undone`). */
export const unsentOf = (draft) => ({
  sets: serializeStrengthDraft(draft).sets,
  undone: draft.rows.filter((row) => row.status === "pending" && row.persisted_actual != null).map(rowKey),
});

/** What makes a logged set the plan's set at its place (`_same_planned_set`, traen/sync/manual.py). */
const SAME_SET = ["title", "mode", "load_unit", "load_semantics", "side", "program_exercise_id", "prescription_id"];
const samePlannedSet = (row, set) => SAME_SET.every((field) => (row[field] ?? null) === (set[field] ?? null));

/** Take in what this browser kept (`unsentOf`): the athlete's own last word. Never on another exercise the plan has put
 *  in its place since. Whether anything was taken in. */
export function adoptUnsent(draft, { sets, undone }) {
  let changed = false;
  for (const row of draft.rows) {
    const set = sets.find((one) => rowKey(one) === rowKey(row) && samePlannedSet(row, one));
    if (set) {
      row.status = set.status;
      row.actual_reps = set.actual_reps;
      row.actual_seconds = set.actual_seconds;
      row.actual_load = set.actual_load;
      row.effort = set.actual_effort ? { ...set.actual_effort } : null;
      row.notes = set.notes ?? "";
    } else if (undone.includes(rowKey(row))) undoSet(row);
    else continue;
    changed = true;
  }
  return changed;
}

/** What a session's plan asks set by set, as one string: a log is of the plan it started from, and a plan changed
 *  under it is a new one. */
export const planKey = (session) => JSON.stringify((session.structure?.blocks ?? []).map((block) => (block.items ?? []).map((item) =>
  (item.sets ?? []).filter((set) => !isExtra(set)).map((set) => [...SAME_SET, "target_reps_min", "target_reps_max", "target_seconds",
    "target_load_min", "target_load_max"].map((field) => set[field] ?? null)))));

/** Pending with nothing in it, and nothing the server held for it: a row they emptied keeps that until the next save. */
const untouched = (row) =>
  row.status === "pending" && !hasPartialInput(row) && row.effort == null && !row.notes && row.persisted_actual == null;

/**
 * Take in the sets a tick brought back from a kept log (`restored_sets` on its answer). The log saves
 * whole, so a row left blank here would overwrite its set on the server at the next autosave.
 *
 * Fills only an untouched row, never one the athlete confirmed, typed in or emptied. A set with no row
 * is ignored. Returns whether anything changed.
 */
export function adoptRestoredSets(draft, sets) {
  const rows = new Map(draft.rows.map((row) => [rowKey(row), row]));
  let changed = false;
  for (const set of sets) {
    const row = rows.get(rowKey(set));
    if (!row || !untouched(row)) continue;
    row.status = set.status;
    row.actual_reps = set.actual_reps ?? null;
    row.actual_seconds = set.actual_seconds ?? null;
    row.actual_load = set.actual_load ?? null;
    row.effort = set.actual_effort ? { ...set.actual_effort } : null;
    row.notes = set.notes ?? "";
    row.persisted_actual = { ...set, actual_effort: set.actual_effort ? { ...set.actual_effort } : null };
    changed = true;
  }
  return changed;
}

/**
 * Live outcome for one draft row — the same comparison
 * `traen/analytics/strength_execution.py::_outcome` makes server-side, restated
 * here so a dot reacts to a tap instead of waiting for a save round-trip. The
 * server stays authoritative for everything persisted; the worst a drift can do
 * is colour an in-flight dot amber instead of green.
 */
export function liveOutcome(row) {
  if (row.status === "pending") return "pending";
  if (row.status === "skipped") return "skipped";
  // An extra has no plan targets to compare against, so the comparison below
  // would read "nothing out of range" and call it on_target — silently losing
  // the server's own word for it.
  if (isExtra(row)) return "extra";
  if (row.status === "as_prescribed") return "on_target";
  const dose = row.mode === "reps" ? finiteOrNull(row.actual_reps) : finiteOrNull(row.actual_seconds);
  const targetLow = row.mode === "reps" ? row.target_reps_min : row.target_seconds;
  const targetHigh = row.mode === "reps" ? row.target_reps_max : row.target_seconds;
  const directions = new Set(
    [
      direction(dose, targetLow, targetHigh),
      direction(finiteOrNull(row.actual_load), row.target_load_min, row.target_load_max),
    ].filter(Boolean),
  );
  if (!directions.size) return "on_target";
  if (directions.size > 1) return "adjusted";
  return directions.has(-1) ? "under" : "over";
}

function direction(value, low, high) {
  if (value == null || (low == null && high == null)) return 0;
  if (low != null && value < low) return -1;
  if (high != null && value > high) return 1;
  return 0;
}

/**
 * Session-wide capture progress, for the sticky bar and the status badge.
 * Extras are excluded from both sides so this counter agrees with the server's
 * planned_set_count / logged_set_count — otherwise a 3-set prescription with one
 * extra logged reads 4/4 here and 3/3 in the header.
 */
export function strengthProgress(draft) {
  const planned = draft.rows.filter((row) => !isExtra(row));
  const required = planned.filter((row) => row.required !== false);
  const optional = required.length ? planned.filter((row) => row.required === false) : [];
  return { ...tally(planned), required: tally(required.length ? required : planned), optional: tally(optional) };
}

/** How many sets there are, how many are done (a skipped one is not), and how many still wait. */
const tally = (rows) => ({
  planned: rows.length,
  done: rows.filter((row) => PERFORMED.has(row.status)).length,
  pending: rows.filter((row) => row.status === "pending").length,
});
const PERFORMED = new Set(["done", "as_prescribed"]);

/** The count of a log in words, the required sets first: "5 of 8 required sets", "5 of 8 sets" with none optional. */
export const setsLine = ({ required, optional }) =>
  `${required.done} of ${required.planned} ${optional.planned ? "required " : ""}${required.planned === 1 ? "set" : "sets"}`;
/** What stands beside it: the required sets skipped, and the optional ones ("4 optional", "1 of 4 optional"). */
export function besideLine({ required, optional }) {
  const skipped = required.planned - required.done - required.pending;
  return [
    skipped ? `${skipped} skipped` : null,
    optional.planned ? `${optional.done ? `${optional.done} of ` : ""}${optional.planned} optional` : null,
  ].filter(Boolean).join(" · ");
}

/**
 * "pending" (untouched) | "partial" | "done", for an exercise's rail and title.
 * Unlike the counter this DOES include extras: the rail describes the dots on
 * screen, and a filled extra dot above a "pending" rail would just look broken.
 */
export function exerciseState(rows) {
  if (!rows.length) return "pending";
  const logged = rows.filter((row) => row.status !== "pending").length;
  if (!logged) return "pending";
  return logged === rows.length ? "done" : "partial";
}

/** Draft rows for one exercise, in set order. */
export function rowsForExercise(draft, blockIndex, itemIndex) {
  return draft.rows.filter((row) => row.block_index === blockIndex && row.item_index === itemIndex);
}

/**
 * The next exercise still holding pending sets, searched forward from `afterKey`
 * in plan order and wrapping once — so finishing the last exercise still lands on
 * an earlier one the athlete skipped past. Null when nothing is left to log.
 */
export function nextPendingExercise(draft, afterKey) {
  const order = [];
  const pending = new Set();
  for (const row of draft.rows) {
    const key = exerciseKey(row.block_index, row.item_index);
    if (!order.includes(key)) order.push(key);
    if (row.status === "pending") pending.add(key);
  }
  if (!pending.size) return null;
  const start = order.indexOf(afterKey);
  for (let step = 1; step <= order.length; step += 1) {
    const candidate = order[(start + step + order.length) % order.length];
    if (pending.has(candidate)) return candidate;
  }
  return null;
}

const ROUND_FORMATS = new Set(["superset", "circuit", "flow"]);

/**
 * Whether a block's items are executed together, and whether set index can be
 * read as round number.
 *
 * `format.rounds` and each item's `dose.sets` are independent plan fields
 * (traen/plan/prescriptions/strength.py) — nothing enforces agreement. The
 * bracket is drawn whenever the format says the members interleave, but the
 * round counter and the round action appear only when every member's set count
 * agrees, so a mismatched block degrades to plain per-exercise dots instead of
 * showing a round number that means nothing.
 */
export function roundGroup(block) {
  const exercises = (block.items ?? []).filter((item) => item.kind !== "note");
  if (!ROUND_FORMATS.has(block.format_kind) || exercises.length < 2) return null;
  const counts = new Set(exercises.map((item) => item.sets?.length ?? 0));
  const shared = counts.size === 1 ? [...counts][0] : null;
  const rounds = shared && (block.rounds == null || block.rounds === shared) ? shared : null;
  return { rounds };
}

/**
 * Every planned set in the order it is done: exercise by exercise as the plan writes them, and round by round
 * through a block done in rounds.
 */
export function liveOrder(session, draft) {
  return (session.structure?.blocks ?? []).flatMap((block, blockIndex) => {
    const rows = draft.rows.filter((row) => row.block_index === blockIndex && !isExtra(row));
    return roundGroup(block)?.rounds ? rows.toSorted((a, b) => a.set_index - b.set_index) : rows;
  });
}

/** The next set of `order` still to do, after `key` and from the start again past the end; null with none left. */
export function nextRow(order, key = null) {
  const at = order.findIndex((row) => rowKey(row) === key);
  return [...order.slice(at + 1), ...order.slice(0, at + 1)].find((row) => row.status === "pending") ?? null;
}

/** The rest the plan gives after a set, in seconds, or null: between the rounds of a block done in rounds, else the
 *  exercise's own. */
export function restAfter(session, row) {
  const block = session.structure.blocks[row.block_index];
  const exercises = block.items.map((item, index) => (item.kind === "note" ? null : index)).filter((index) => index != null);
  const endsRound = roundGroup(block)?.rounds && row.item_index === exercises.at(-1);
  return (endsRound ? block.rest_between_rounds_seconds : null) ?? block.items[row.item_index].rest_seconds ?? null;
}

/** What a logged set was done at, the plan's one value where its log left it to the plan. */
const doneAt = (row, field, low, high) => finiteOrNull(row[field]) ?? exactly(low, high);

/**
 * What the form of one of an exercise's `rows` holds before it is touched: the set as logged, else as it was before
 * an Undo, else where it starts from. A load changed on an earlier set carries on to the sets that started from the
 * same load as that one, with no more reps or seconds than were done at it; a missed set carries nothing, and a
 * warm-up's later, heavier sets keep their own (E-S309). A load typed ahead of its reps stays.
 */
export function formStart(rows, row) {
  const typed = finiteOrNull(row.actual_load);
  const held = row.status === "pending" ? (row.undone?.status === "skipped" ? null : row.undone) : row;
  if (held && held.status !== "skipped") {
    return {
      reps: doneAt(held, "actual_reps", row.target_reps_min, row.target_reps_max),
      seconds: doneAt(held, "actual_seconds", row.target_seconds, row.target_seconds),
      load: typed ?? doneAt(held, "actual_load", row.target_load_min, row.target_load_max),
    };
  }
  const { reps = null, seconds = null, load = null } = row.start ?? {};
  const before = rows.filter((one) => one.set_index < row.set_index && PERFORMED.has(one.status) && (one.start?.load ?? null) === load)
    .map((one) => ({ reps: doneAt(one, "actual_reps", one.target_reps_min, one.target_reps_max),
                     seconds: doneAt(one, "actual_seconds", one.target_seconds, one.target_seconds),
                     load: doneAt(one, "actual_load", one.target_load_min, one.target_load_max) }))
    .findLast((one) => one.load != null && (row.mode === "time" ? one.seconds : one.reps) !== 0);
  if (!before || before.load === load) return { reps, seconds, load: typed ?? load };
  const atMost = (own, done) => (own == null || done == null ? own : Math.min(own, done));
  return { reps: atMost(reps, before.reps), seconds: atMost(seconds, before.seconds), load: typed ?? before.load };
}

/** A step of a load's − and +: a small plate a side, or one kilogram on a light weight; never under nothing. */
export function stepLoad(row, load, direction) {
  const from = finiteOrNull(load) ?? finiteOrNull(row.target_load_min) ?? 0;
  const [light, small, step] = row.load_unit === "lb" ? [40, 2.5, 5] : [20, 1, 2.5];
  return Math.max(0, from + direction * (from < light || (from === light && direction < 0) ? small : step));
}

/** A step of a set's reps, or of a timed set's seconds. */
export const stepAmount = (row, amount, direction) =>
  Math.max(row.mode === "time" ? 5 : 0, (finiteOrNull(amount) ?? 0) + direction * (row.mode === "time" ? 5 : 1));

/** Lowest set index in a block that still holds a pending row. */
export function currentRound(draft, blockIndex) {
  const pending = draft.rows
    .filter((row) => row.block_index === blockIndex && row.status === "pending")
    .map((row) => row.set_index);
  return pending.length ? Math.min(...pending) : null;
}

/**
 * Confirm one round across every member of a block, as prescribed: the figures of the exercises not open are not on
 * screen, so none is stored as measured (E-S309). Returns true if anything changed.
 *
 * A row holding a load but no reps stays deliberately `pending` so validation can
 * ask for the dose — confirming it here would erase the number the athlete just
 * typed. Those rows are left alone (same rule as markAllAsPrescribed), which also
 * holds the round counter on that round until the dose is finished.
 */
export function confirmRound(draft, blockIndex, round) {
  let changed = false;
  for (const row of draft.rows) {
    if (row.block_index !== blockIndex || row.set_index !== round) continue;
    if (row.status !== "pending" || hasPartialInput(row)) continue;
    clearSet(row, "as_prescribed");
    row.undone = null;
    changed = true;
  }
  return changed;
}

/** The load of a set as the reps left are read against it: what was lifted, or, still to do, what its form starts
 *  from, so the sets of a planned range wait for their last as the sets of one load do. 0 when it is not known. */
const weight = (row) => {
  if (row.load_semantics !== "external") return 0;
  const known = doneAt(row, "actual_load", row.target_load_min, row.target_load_max);
  return known ?? (row.status === "pending" ? row.start?.load : null) ?? 0;
};

/** More reps than this say nothing of the rep max (`MOST_REPS`, traen/analytics/strength_max.py). */
const MOST_REPS = 12;
/** The answers to "how many more could you have done?"; the last is "5 or more". */
export const REPS_LEFT = [0, 1, 2, 3, 4, 5];

/**
 * The set of an exercise's `rows` whose reps left the log asks for: the last at its heaviest weight, once
 * it is logged. Null when that set's weight or reps are not known, which leaves nothing to read them against.
 */
export function repsLeftRow(rows) {
  const lifted = rows.filter((row) => row.mode === "reps" && row.side !== "alternating" && row.status !== "skipped" && weight(row) > 0);
  const row = lifted.findLast((one) => weight(one) === Math.max(...lifted.map(weight)));
  const reps = row && doneAt(row, "actual_reps", row.target_reps_min, row.target_reps_max);
  return row && row.status !== "pending" && reps > 0 && reps <= MOST_REPS ? row : null;
}

/** The answer a row holds, one of `REPS_LEFT`, or null; an RPE reads as 10 less the reps left. */
export function repsLeftOf(row) {
  const value = finiteOrNull(row.effort?.value);
  return value == null ? null : Math.min(row.effort.mode === "rir" ? value : 10 - value, REPS_LEFT.at(-1));
}

export function strengthDraftIssues(draft) {
  const issues = [];
  for (const row of draft.rows) {
    const dose = row.mode === "time" ? finiteOrNull(row.actual_seconds) : finiteOrNull(row.actual_reps);
    const load = finiteOrNull(row.actual_load);
    if (load != null && row.status !== "done") {
      issues.push({
        key: rowKey(row),
        message: `Set ${row.set_index}: enter ${row.mode === "time" ? "time" : "reps"} to save this load.`,
      });
    } else if (row.status === "done" && dose == null) {
      issues.push({
        key: rowKey(row),
        message: `Set ${row.set_index}: enter ${row.mode === "time" ? "time" : "reps"} to save the exact set.`,
      });
    } else if (row.mode === "time" && dose != null && dose <= 0) {
      issues.push({ key: rowKey(row), message: `Set ${row.set_index}: time must be greater than 0 seconds.` });
    }
  }
  return issues;
}

const sideOf = (row) => (row.side === "each_side" ? "/side" : row.side === "alternating" ? " total" : "");

/** The word after a load's figure: its unit, or what the figure is of an assisted set. */
export const loadUnit = (row) =>
  ({ bodyweight: "kg", assisted: "assist" })[row.load_unit] ?? row.load_unit;

/** A logged set in words, from the values its form reads (`formStart`). */
export const loggedLabel = (row, values) =>
  (row.status === "skipped" ? "Skipped" : canRecord(row, values) ? setLabel(row, values) : "As planned");

/** What a row's reps or seconds are counted in, as a field's label: "Reps", "Reps a side", "Seconds". */
export const amountUnit = (row) =>
  `${row.mode === "time" ? "Seconds" : "Reps"}${{ each_side: " a side", alternating: " in total" }[row.side] ?? ""}`;
/** And its load: "Load, kg", "Added, kg", "Assist, kg". */
export const loadName = (row) =>
  (row.load_unit === "assisted" ? "Assist, kg"
    : `${row.load_semantics === "added_to_bodyweight" ? "Added" : "Load"}, ${loadUnit(row)}`);

/** A set in words, as its button logs it and its receipt says it: "92.5 kg × 5", "+10 kg × 8/side", "9 reps", "30 s". */
export function setLabel(row, { reps, seconds, load }) {
  const amount = row.mode === "time" ? `${finiteOrNull(seconds)} s${sideOf(row)}` : `${finiteOrNull(reps)}${sideOf(row)}`;
  const lifted = takesLoad(row) ? finiteOrNull(load) : null;
  if (lifted == null) return row.mode === "time" ? amount : `${finiteOrNull(reps)} ${finiteOrNull(reps) === 1 ? "rep" : "reps"}${sideOf(row)}`;
  return `${row.load_semantics === "added_to_bodyweight" ? "+" : ""}${lifted} ${loadUnit(row)} × ${amount}`;
}

export function strengthTargetLabel(row) {
  const side = sideOf(row);
  if (row.mode === "time") return `${row.target_seconds ?? "—"} s${side}`;
  const low = row.target_reps_min;
  const high = row.target_reps_max;
  const reps = low == null ? "—" : high != null && high !== low ? `${low}–${high}` : `${low}`;
  return `${reps} reps${side}`;
}

export function strengthLoadLabel(row) {
  if (row.load_unit === "bodyweight" && row.load_semantics === "bodyweight") return "Bodyweight";
  const low = row.target_load_min;
  const high = row.target_load_max;
  const value = low == null ? "—" : high != null && high !== low ? `${low}–${high}` : `${low}`;
  if (row.load_unit === "assisted" && low == null) return "Assisted";
  const prefix = row.load_semantics === "added_to_bodyweight" ? "+" : "";
  return `${prefix}${value} ${loadUnit(row)}`;
}

export function serializeStrengthDraft(draft) {
  const sets = draft.rows
    .filter((row) => row.status !== "pending" && (
      row.status !== "done"
      || (row.mode === "reps" && finiteOrNull(row.actual_reps) != null)
      || (row.mode === "time" && finiteOrNull(row.actual_seconds) > 0)
      || row.persisted_actual != null
    ))
    .map((row) => {
      const exact = row.status === "done";
      const doseIsValid = row.mode === "reps"
        ? finiteOrNull(row.actual_reps) != null
        : finiteOrNull(row.actual_seconds) > 0;
      if (exact && !doseIsValid && row.persisted_actual) return { ...row.persisted_actual };
      // A skipped set carries no effort.
      const effortValue = boundedNumber(row.effort?.value, 0, 10, { step: 0.5 });
      const actualEffort = effortValue != null && row.effort?.mode && row.status !== "skipped"
        ? { mode: row.effort.mode, value: effortValue }
        : null;
      return {
        block_index: row.block_index,
        item_index: row.item_index,
        set_index: row.set_index,
        title: row.title,
        program_exercise_id: row.program_exercise_id ?? null,
        prescription_id: row.prescription_id ?? null,
        mode: row.mode,
        actual_reps: exact && row.mode === "reps"
          ? boundedNumber(row.actual_reps, 0, 1000, { integer: true }) : null,
        actual_seconds: exact && row.mode === "time"
          ? boundedNumber(row.actual_seconds, 0, 3600) : null,
        actual_load: exact ? boundedNumber(row.actual_load, 0, 2000) : null,
        load_unit: row.load_unit,
        load_semantics: row.load_semantics,
        actual_effort: actualEffort,
        side: row.side,
        status: row.status,
        notes: row.notes?.trim().slice(0, 500) || null,
      };
    });
  const words = {
    rpe: boundedNumber(draft.rpe, 1, 10, { integer: true }),
    feel: boundedNumber(draft.feel, 1, 5, { integer: true }),
    notes: draft.notes?.trim().slice(0, 2000) || null,
  };
  return {
    // Only a duration this form has held. The plan's default says nothing and must not: left out, the server
    // retains what it has, so a first save brings back the duration a kept log holds, lands on the plan's when
    // there is none, and an existing completion keeps its own (the same reasoning as the words below).
    ...(draft.held.duration_minutes
      ? { duration_minutes: boundedNumber(draft.duration_minutes, 1, 600, { integer: true }) }
      : {}),
    // The three words are a patch, as the post-session record is (`sessionReport.js`): a field left
    // out is untouched and a null clears. So a blank goes out only where this form has held a
    // value, which makes it the athlete emptying the field. A blank it never held says nothing, and
    // must not: un-ticking keeps the session's report and the first save of a new log brings it back,
    // so the server can hold words a form opened before that never showed, and this log saves on
    // every set.
    ...Object.fromEntries(Object.entries(words).filter(([word, value]) => value != null || draft.held[word])),
    sets,
  };
}

export function markStrengthDraftSaved(draft, payload) {
  const saved = new Map(payload.sets.map((set) => [rowKey(set), set]));
  for (const row of draft.rows) {
    const actual = saved.get(rowKey(row));
    if (actual) {
      row.persisted_actual = {
        ...actual,
        actual_effort: actual.actual_effort ? { ...actual.actual_effort } : null,
      };
    } else if (row.status === "pending") {
      // Only a row the athlete emptied lets go. One this payload did not carry and still holding a set
      // came back in this save's own answer (adoptRestoredSets), and the server does hold it.
      row.persisted_actual = null;
    }
  }
  for (const field of Object.keys(draft.held)) {
    if (field in payload) draft.held[field] = payload[field] != null;
  }
}

/** Serialize autosaves so older whole-session PUTs can never land last. */
export function createStrengthSaveQueue({
  ready = () => true,
  snapshot,
  save,
  onSaved = () => {},
  onState = () => {},
  delay = 650,
}) {
  let requestedRevision = 0;
  let completedRevision = 0;
  let timer = null;
  let inFlight = null;

  const drain = () => {
    if (inFlight) return inFlight;
    inFlight = (async () => {
      let succeeded = true;
      while (completedRevision < requestedRevision) {
        // `ready` (true, or a promise of whether to go on) holds the save until what it waits on has
        // landed, and the snapshot is taken after it. A refusal drops the revision as a failed save does.
        let go = ready();
        if (go !== true) go = await go;
        if (!go) {
          completedRevision = requestedRevision;
          succeeded = false;
          onState("error", []);
          break;
        }
        const targetRevision = requestedRevision;
        const { payload, issues } = snapshot();
        onState("saving", issues);
        succeeded = await save(payload);
        completedRevision = targetRevision;
        if (succeeded) onSaved(payload);
        onState(succeeded ? (issues.length ? "needs_input" : "saved") : "error", issues);
        if (!succeeded) break;
      }
      return succeeded;
    })().finally(() => {
      inFlight = null;
      // An edit can arrive after the loop condition but before finally.
      if (completedRevision < requestedRevision) void drain();
    });
    return inFlight;
  };

  const clear = () => {
    if (timer != null) clearTimeout(timer);
    timer = null;
  };

  return {
    /** Whether an edit waits that no save has carried. */
    waiting: () => completedRevision < requestedRevision,
    queue() {
      requestedRevision += 1;
      clear();
      timer = setTimeout(() => {
        timer = null;
        void drain();
      }, delay);
    },
    flush({ force = false } = {}) {
      clear();
      if (force) requestedRevision += 1;
      return drain() ?? Promise.resolve(true);
    },
    destroy() {
      const pending = timer != null || completedRevision < requestedRevision;
      clear();
      return pending ? drain() : (inFlight ?? Promise.resolve(true));
    },
  };
}
