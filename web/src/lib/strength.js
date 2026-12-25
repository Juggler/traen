// Pure strength-capture state helpers. UI-only "pending" rows are omitted from
// the Pydantic payload; as_prescribed confirms a target without fabricating an
// exact value from a range.
//
// Effort is asked of one set an exercise, the last at its heaviest weight (`repsLeftRow`): a guess after
// every set was noise the session's RPE already carries, but that one says most of the rep max (WORKLOG
// D317). log_activity can record it on any set, so every row carries what it holds and writes it back
// untouched: an edit here never destroys an effort another surface recorded.

const finiteOrNull = (value) => {
  if (value === "" || value == null) return null;
  const number = Number(value);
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

/** Any athlete-entered value on a row, whatever its status. */
const hasPartialInput = (row) =>
  [row.actual_reps, row.actual_seconds, row.actual_load].some((value) => finiteOrNull(value) != null);

/** Plan coordinates of the exercise a row belongs to. */
export const exerciseKey = (blockIndex, itemIndex) => `${blockIndex}:${itemIndex}`;

export function createStrengthDraft(session) {
  const summary = session.execution?.strength;
  const rows = (session.structure?.blocks ?? []).flatMap((block) =>
    (block.items ?? []).flatMap((item) =>
      (item.sets ?? []).map((set) => ({
        ...set,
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

export function setAsPrescribed(row) {
  // Exact entries use the same left-hand state control, but tapping it must
  // never convert the row to as_prescribed and erase athlete-entered data.
  if (row.status === "done") return false;
  const clearing = row.status === "as_prescribed";
  row.status = clearing ? "pending" : "as_prescribed";
  row.actual_reps = null;
  row.actual_seconds = null;
  row.actual_load = null;
  // Resetting a row to untouched drops its effort too; confirming keeps any
  // effort a previous log recorded for this set.
  if (clearing) row.effort = null;
  return true;
}

export function editExact(row, field, value) {
  // Keep the raw input string while the athlete is typing so decimal values
  // such as 22.5 are not rewritten after the first keystroke.
  row[field] = value;
  if (field === "actual_load" && row.status !== "done") {
    // Load alone cannot form an exact set: the athlete must also state the
    // performed reps/time. Keep any existing prescribed confirmation intact
    // and surface the missing dose through strengthDraftIssues().
    return;
  }
  row.status = "done";
}

/** Confirm what stays pending, around anything entered. Returns whether anything changed. */
export function markAllAsPrescribed(draft) {
  let changed = false;
  draft.rows.forEach((row) => {
    if (row.status !== "pending" || hasPartialInput(row)) return;
    row.status = "as_prescribed";
    changed = true;
  });
  return changed;
}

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
  const counted = draft.rows.filter((row) => !isExtra(row));
  const planned = counted.length;
  const logged = counted.filter((row) => row.status !== "pending").length;
  return { planned, logged, pending: planned - logged, complete: planned > 0 && logged === planned };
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

/** Lowest set index in a block that still holds a pending row. */
export function currentRound(draft, blockIndex) {
  const pending = draft.rows
    .filter((row) => row.block_index === blockIndex && row.status === "pending")
    .map((row) => row.set_index);
  return pending.length ? Math.min(...pending) : null;
}

/**
 * Confirm one round across every member of a block. Returns true if anything changed.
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
    setAsPrescribed(row);
    changed = true;
  }
  return changed;
}

/** More reps than this say nothing of the rep max (`MOST_REPS`, traen/analytics/strength_max.py). */
const MOST_REPS = 12;
/** The answers to "how many more could you have done?"; the last is "5 or more". */
export const REPS_LEFT = [0, 1, 2, 3, 4, 5];

/**
 * The set of an exercise's `rows` whose reps left the log asks for: the last at its heaviest weight, once
 * it is logged. Null when that set's weight or reps are not known, which leaves nothing to read them against.
 */
export function repsLeftRow(rows) {
  const known = (actual, low, high) => finiteOrNull(actual) ?? (low === high ? finiteOrNull(low) : null);
  const load = (row) => (row.load_semantics === "external" ? known(row.actual_load, row.target_load_min, row.target_load_max) : null) ?? 0;
  const lifted = rows.filter((row) => row.mode === "reps" && row.side !== "alternating" && row.status !== "skipped" && load(row) > 0);
  const row = lifted.findLast((one) => load(one) === Math.max(...lifted.map(load)));
  const reps = row && known(row.actual_reps, row.target_reps_min, row.target_reps_max);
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

export function strengthTargetLabel(row) {
  const side = row.side === "each_side" ? "/side" : row.side === "alternating" ? " total" : "";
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
  if (row.load_unit === "assisted") return low == null ? "Assisted" : `${value} assist`;
  const prefix = row.load_semantics === "added_to_bodyweight" ? "+" : "";
  return `${prefix}${value} ${row.load_unit}`;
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
