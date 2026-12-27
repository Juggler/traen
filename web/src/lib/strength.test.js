import { describe, expect, test, vi } from "vitest";
import {
  adoptRestoredSets,
  adoptUnsent,
  besideLine,
  commitTyped,
  confirmRound,
  createStrengthSaveQueue,
  createStrengthDraft,
  currentRound,
  exerciseState,
  formStart,
  liveOrder,
  liveOutcome,
  markStrengthDraftSaved,
  nextPendingExercise,
  nextRow,
  planKey,
  repsLeftOf,
  repsLeftRow,
  restAfter,
  roundGroup,
  rowKey,
  rowsForExercise,
  serializeStrengthDraft,
  setLabel,
  setsLeft,
  setsLine,
  stepAmount,
  stepLoad,
  strengthDraftIssues,
  strengthProgress,
  strengthTargetLabel,
  tickSet,
  undoSet,
  unsentOf,
} from "./strength.js";

const set = {
  block_index: 0,
  item_index: 0,
  set_index: 1,
  title: "Split squat",
  program_exercise_id: "split-squat",
  prescription_id: "lower-a-split",
  mode: "reps",
  target_reps_min: 6,
  target_reps_max: 8,
  target_load_min: 20,
  target_load_max: 24,
  load_unit: "kg",
  load_semantics: "external",
  side: "each_side",
  outcome: "pending",
  actual: null,
};

const session = {
  duration_min: 45,
  execution: null,
  structure: { kind: "strength", blocks: [{ items: [{ sets: [set] }] }] },
};

// Two exercises × two sets in one block — enough to exercise the cursor,
// the per-exercise state, and the round helpers.
const twoExercises = () => ({
  ...session,
  structure: {
    kind: "strength",
    blocks: [{
      format_kind: "superset",
      rounds: 2,
      items: [
        { kind: "exercise", sets: [set, { ...set, set_index: 2 }] },
        { kind: "exercise", sets: [
          { ...set, item_index: 1, title: "Hip thrust" },
          { ...set, item_index: 1, set_index: 2, title: "Hip thrust" },
        ] },
      ],
    }],
  },
});

/** What the list does with a row: its tick, a field typed in and left, and "Log all sets". */
const tick = (draft, index = 0) => {
  const row = draft.rows[index];
  tickSet(rowsForExercise(draft, row.block_index, row.item_index), row);
};
const typeIn = (row, field, value) => {
  row.typed = { [field]: value };
  commitTyped(row);
};
const logLeft = (draft) => setsLeft(draft).forEach((row) => { row.status = "as_prescribed"; });

describe("the set whose reps left the log asks for", () => {
  /** An exercise's rows, each `[status, planned load, typed load, typed reps]`, planned at 5 reps. */
  const rows = (...given) => given.map(([status, load, actual_load = null, actual_reps = null], i) => ({
    ...set, set_index: i + 1, target_reps_min: 5, target_reps_max: 5, target_load_min: load, target_load_max: load,
    status, actual_load, actual_reps }));
  const asked = (...given) => repsLeftRow(rows(...given))?.set_index ?? null;

  test("the last at the heaviest weight, once it is logged", () => {
    expect(asked(["as_prescribed", 60], ["as_prescribed", 80], ["as_prescribed", 80], ["pending", 60])).toBe(3);
    expect(asked(["as_prescribed", 80], ["pending", 80])).toBeNull();
    expect(asked(["as_prescribed", 80], ["skipped", 80])).toBe(1);
    expect(asked(["done", 80, "85", "4"], ["as_prescribed", 80])).toBe(1); // typed over the plan
  });

  test("none where the weight or the reps are not known, or say nothing of a rep max", () => {
    const [row] = rows(["as_prescribed", 80]);
    for (const change of [
      { target_reps_max: 6 }, { target_load_max: 85 }, { target_reps_min: 13, target_reps_max: 13 }, { mode: "time" }, { side: "alternating" },
      { load_semantics: "bodyweight", target_load_min: null, target_load_max: null }, { actual_reps: "0" },
    ]) expect(repsLeftRow([{ ...row, ...change }])).toBeNull();
    expect(repsLeftRow([{ ...row, target_reps_max: 6, status: "done", actual_reps: "5" }])).not.toBeNull();
    expect(repsLeftRow([])).toBeNull();
  });

  test("reads an effort recorded either way as reps left, and five or more as one answer", () => {
    const left = (mode, value) => repsLeftOf({ effort: { mode, value } });
    expect([left("rir", 2), left("rpe", 8), left("rir", 7), repsLeftOf({ effort: null })]).toEqual([2, 2, 5, null]);
  });
});

describe("one set at a time", () => {
  const given = (load, reps) => ({ target_load_min: load, target_load_max: load, target_reps_min: reps, target_reps_max: reps });
  const draftOf = (block) => {
    const one = { ...session, structure: { kind: "strength", blocks: [block] } };
    return [one, createStrengthDraft(one)];
  };

  test("goes exercise by exercise, and round by round where the block is done in rounds", () => {
    const superset = twoExercises();
    const order = (value) => liveOrder(value, createStrengthDraft(value)).map(rowKey);
    expect(order(superset)).toEqual(["0:0:1", "0:1:1", "0:0:2", "0:1:2"]);
    superset.structure.blocks[0].format_kind = "straight_sets";
    expect(order(superset)).toEqual(["0:0:1", "0:0:2", "0:1:1", "0:1:2"]);
  });

  test("the next set is the one after, and past the end the first still waiting", () => {
    const value = twoExercises();
    const rows = liveOrder(value, createStrengthDraft(value));
    rows[1].status = "skipped";
    expect(rowKey(nextRow(rows))).toBe("0:0:1");
    expect(rowKey(nextRow(rows, "0:0:1"))).toBe("0:0:2");
    expect(rowKey(nextRow(rows, "0:1:2"))).toBe("0:0:1");
    rows.forEach((row) => { row.status = "as_prescribed"; });
    expect(nextRow(rows, "0:0:1")).toBeNull();
  });

  test("rests as the exercise says, and between the rounds of a superset as its block says", () => {
    const value = twoExercises();
    const [block] = value.structure.blocks;
    block.rest_between_rounds_seconds = 90;
    block.items[0].rest_seconds = 15;
    const [a1, b1] = liveOrder(value, createStrengthDraft(value));
    expect([restAfter(value, a1), restAfter(value, b1)]).toEqual([15, 90]);
    block.format_kind = "straight_sets";
    expect(restAfter(value, b1)).toBeNull();
  });

  test("a load changed on one set is the next one's too, but a warm-up's heavier set keeps its own", () => {
    const starts = [50, 80, 100, 100].map((load, i) => ({ set_index: i + 1, reps: 5, seconds: null, load }));
    const [, draft] = draftOf({ items: [{ starts, sets: starts.map(({ load }, i) => ({ ...set, ...given(load, 5), set_index: i + 1 })) }] });
    const [warm, ramp, first, second] = draft.rows;
    Object.assign(warm, { status: "done", actual_reps: 5, actual_load: 45 });
    expect(formStart(draft.rows, ramp).load).toBe(80);
    Object.assign(first, { status: "done", actual_reps: 3, actual_load: 95 });
    expect(formStart(draft.rows, second)).toEqual({ reps: 3, seconds: null, load: 95 }); // no more than were done at it
    first.status = "skipped";
    expect(formStart(draft.rows, second).load).toBe(100);
  });

  test("the load of a set that was missed is not the next one's, and fewer reps at the same load leave the plan's", () => {
    const starts = [1, 2, 3].map((set_index) => ({ set_index, reps: 5, seconds: null, load: 100 }));
    const [, draft] = draftOf({ items: [{ starts, sets: starts.map(({ set_index }) => ({ ...set, ...given(100, 5), set_index })) }] });
    const [first, second, third] = draft.rows;
    Object.assign(first, { status: "done", actual_reps: 4, actual_load: 100 });
    expect(formStart(draft.rows, second)).toEqual({ reps: 5, seconds: null, load: 100 });
    Object.assign(second, { status: "done", actual_reps: 0, actual_load: 105 }); // it offered 105 kg for 5
    expect(formStart(draft.rows, third)).toEqual({ reps: 5, seconds: null, load: 100 });
  });

  test("a load typed ahead of its reps is the one the tick logs", () => {
    const starts = [{ set_index: 1, reps: 6, seconds: null, load: 80 }];
    const [, draft] = draftOf({ items: [{ starts, sets: [{ ...set, target_reps_min: 5, target_reps_max: 6, target_load_min: 80, target_load_max: 85 }] }] });
    const [row] = draft.rows;
    row.typed = { actual_load: "85" };
    commitTyped(row);
    tickSet(draft.rows, row); // it logged the suggested 80
    expect(row).toMatchObject({ status: "done", actual_reps: 6, actual_load: 85 });
    tickSet(draft.rows, row);
    row.typed = { actual_load: "82.5" };
    commitTyped(row);
    tickSet(draft.rows, row);
    expect(row).toMatchObject({ status: "done", actual_reps: 6, actual_load: 82.5 });
  });

  test("steps a load by a plate a side, a light one by a kilogram, and nothing under zero", () => {
    const kg = { load_unit: "kg" };
    expect([stepLoad(kg, 80, 1), stepLoad(kg, "82,5", -1), stepLoad(kg, 20, -1), stepLoad(kg, 20, 1), stepLoad(kg, 0, -1)])
      .toEqual([82.5, 80, 19, 22.5, 0]);
    expect(stepLoad({ load_unit: "lb" }, 100, 1)).toBe(105);
    expect([stepAmount({ mode: "reps" }, 5, -1), stepAmount({ mode: "reps" }, 0, -1), stepAmount({ mode: "time" }, 5, -1)]).toEqual([4, 0, 5]);
  });

  test("says a set in the words its button logs it with", () => {
    const said = (change, values) => setLabel({ ...set, side: "bilateral", ...change }, values);
    expect(said({}, { reps: "5", load: "107,5" })).toBe("107.5 kg × 5");
    expect(said({ side: "each_side" }, { reps: 8, load: 24 })).toBe("24 kg × 8/side");
    expect(said({ load_unit: "bodyweight", load_semantics: "added_to_bodyweight" }, { reps: 6, load: 10 })).toBe("+10 kg × 6");
    expect(said({ load_unit: "bodyweight", load_semantics: "bodyweight" }, { reps: 1, load: null })).toBe("1 rep");
    expect(said({ mode: "time", load_unit: "bodyweight", load_semantics: "bodyweight" }, { seconds: 30 })).toBe("30 s");
  });

  test("counts the required sets, with the skipped and the optional beside them", () => {
    const [, draft] = draftOf({ items: [{ sets: [set, { ...set, set_index: 2 }, { ...set, set_index: 3, required: false }] }] });
    const said = () => [setsLine(strengthProgress(draft)), besideLine(strengthProgress(draft))];
    expect(said()).toEqual(["0 of 2 required sets", "1 optional"]);
    draft.rows[0].status = "as_prescribed";
    draft.rows[1].status = "skipped";
    expect(said()).toEqual(["1 of 2 required sets", "1 skipped · 1 optional"]);
    draft.rows[2].status = "done";
    expect(besideLine(strengthProgress(draft))).toBe("1 skipped · 1 of 1 optional");
    draft.rows.forEach((row) => { row.required = false; }); // all optional: they are what there is to do
    expect(said()[0]).toBe("2 of 3 sets");
  });

  const unsent = { ...set, set_index: 2, status: "done", actual_reps: 6, actual_load: 24, actual_effort: { mode: "rir", value: 1 } };

  test("takes in the sets that never reached the server over what the page read", () => {
    const [, draft] = draftOf({ items: [{ sets: [set, { ...set, set_index: 2 }] }] });
    expect(adoptUnsent(draft, { sets: [unsent], undone: [] })).toBe(true);
    expect(draft.rows.map((row) => row.status)).toEqual(["pending", "done"]);
    expect(draft.rows[1]).toMatchObject({ actual_reps: 6, actual_load: 24, effort: { mode: "rir", value: 1 }, notes: "" });
  });

  test("a set taken back without a connection stays taken back", () => {
    const actual = { ...unsent, set_index: 1 };
    const logged = () => draftOf({ items: [{ sets: [{ ...set, actual }] }] })[1];
    const before = logged();
    undoSet(before.rows[0]);
    const after = logged(); // the page read again: the server still holds it
    expect(after.rows[0].status).toBe("done");
    adoptUnsent(after, unsentOf(before));
    expect(after.rows[0].status).toBe("pending");
  });

  test("never puts a kept set on another exercise the plan has in its place since", () => {
    const [, draft] = draftOf({ items: [{ sets: [{ ...set, set_index: 2, title: "Bench press" }] }] });
    expect(adoptUnsent(draft, { sets: [unsent], undone: [] })).toBe(false);
    expect(draft.rows[0].status).toBe("pending");
  });

  test("a plan is another once what it asks changes, not once a set is logged", () => {
    const of = (change) => planKey({ structure: { blocks: [{ items: [{ sets: [{ ...set, ...change }] }] }] } });
    expect(of({ actual: unsent, outcome: "on_target" })).toBe(of({}));
    expect(of({ target_load_min: 99 })).not.toBe(of({}));
    expect(of({ title: "Bench press" })).not.toBe(of({}));
  });
});

describe("strength capture", () => {
  test("keeps range targets visible without preselecting an invented exact", () => {
    const draft = createStrengthDraft(session);
    expect(draft.rows[0].status).toBe("pending");
    expect(draft.rows[0].actual_reps).toBeNull();
    expect(strengthTargetLabel(draft.rows[0])).toBe("6–8 reps/side");
    expect(serializeStrengthDraft(draft).sets).toEqual([]);
  });

  test("as prescribed serializes without fake reps or load", () => {
    const draft = createStrengthDraft(session);
    tick(draft);
    const actual = serializeStrengthDraft(draft).sets[0];
    expect(actual.status).toBe("as_prescribed");
    expect(actual.actual_reps).toBeNull();
    expect(actual.actual_load).toBeNull();
  });

  test("an exact edit switches to done and preserves side semantics", () => {
    const draft = createStrengthDraft(session);
    typeIn(draft.rows[0], "actual_reps", "7");
    typeIn(draft.rows[0], "actual_load", "22.5");
    const actual = serializeStrengthDraft(draft).sets[0];
    expect(actual).toMatchObject({
      status: "done",
      actual_reps: 7,
      actual_load: 22.5,
      side: "each_side",
    });
  });

  test("the tick takes a logged set back, and a second one brings it back as it was", () => {
    const draft = createStrengthDraft(session);
    typeIn(draft.rows[0], "actual_reps", "7");
    typeIn(draft.rows[0], "actual_load", "22,5");
    tick(draft);
    expect(serializeStrengthDraft(draft).sets).toEqual([]);
    tick(draft);
    expect(serializeStrengthDraft(draft).sets[0]).toMatchObject({ status: "done", actual_reps: 7, actual_load: 22.5 });
  });

  test("a figure half typed is not the set's yet: a save meanwhile carries what the set held", () => {
    const draft = createStrengthDraft(session);
    typeIn(draft.rows[0], "actual_reps", "12");
    draft.rows[0].typed = { actual_reps: "1" };
    expect(serializeStrengthDraft(draft).sets[0].actual_reps).toBe(12);
    expect(strengthProgress(draft)).toMatchObject({ done: 1, pending: 0 });
    draft.rows[0].typed = { actual_reps: "" };
    expect(commitTyped(draft.rows[0])).toBe(true);
    expect(draft.rows[0].status).toBe("pending"); // emptied, so not logged any more
    expect(commitTyped(draft.rows[0])).toBe(false); // nothing typed since
  });

  test("effort recorded elsewhere survives a dashboard edit", () => {
    // The log asks the reps left of one set an exercise; log_activity can record any set's. An
    // edit here must not silently delete what another surface recorded.
    const logged = { ...set, actual: {
      ...set, status: "as_prescribed", actual_reps: null, actual_seconds: null,
      actual_load: null, actual_effort: { mode: "rpe", value: 8 }, notes: null,
    } };
    const draft = createStrengthDraft({
      ...session,
      structure: { kind: "strength", blocks: [{ items: [{ sets: [logged] }] }] },
    });
    typeIn(draft.rows[0], "actual_reps", "7");
    expect(serializeStrengthDraft(draft).sets[0]).toMatchObject({
      status: "done", actual_reps: 7, actual_effort: { mode: "rpe", value: 8 },
    });
  });

  test("resetting a row to untouched drops its effort, skipping clears it too", () => {
    const logged = { ...set, actual: {
      ...set, status: "as_prescribed", actual_reps: null, actual_seconds: null,
      actual_load: null, actual_effort: { mode: "rpe", value: 8 }, notes: null,
    } };
    const draft = createStrengthDraft({
      ...session,
      structure: { kind: "strength", blocks: [{ items: [{ sets: [logged] }] }] },
    });
    tick(draft);
    expect(draft.rows[0]).toMatchObject({ status: "pending", effort: null });
    expect(serializeStrengthDraft(draft).sets).toEqual([]);
  });

  test("load-only input is visible as incomplete without deleting confirmation", () => {
    const draft = createStrengthDraft(session);
    tick(draft);
    typeIn(draft.rows[0], "actual_load", "24");
    expect(draft.rows[0].status).toBe("as_prescribed");
    expect(strengthDraftIssues(draft)[0].message).toContain("enter reps");
    expect(serializeStrengthDraft(draft).sets[0]).toMatchObject({
      status: "as_prescribed", actual_load: null,
    });
  });

  test("log remaining leaves a row with anything entered in it", () => {
    const draft = createStrengthDraft({
      ...session,
      structure: { kind: "strength", blocks: [{ items: [{ sets: [set, { ...set, set_index: 2 }] }] }] },
    });
    typeIn(draft.rows[0], "actual_reps", "7");
    typeIn(draft.rows[0], "actual_load", "22.5");
    typeIn(draft.rows[1], "actual_load", "20");
    expect(setsLeft(draft)).toEqual([]);
    expect(draft.rows[0]).toMatchObject({ status: "done", actual_reps: "7", actual_load: "22.5" });
    expect(draft.rows[1]).toMatchObject({ status: "pending", actual_load: "20" });
  });

  test("log remaining is of the required sets: an optional one is never logged for the athlete", () => {
    const draft = createStrengthDraft({
      ...session,
      structure: { kind: "strength", blocks: [{ items: [{ sets: [set, { ...set, set_index: 2, required: false }] }] }] },
    });
    expect(setsLeft(draft).map((row) => row.set_index)).toEqual([1]);
    draft.rows[0].required = false; // a session of optional exercises alone: each of them counts
    expect(setsLeft(draft).map((row) => row.set_index)).toEqual([1, 2]);
  });

  // The same class as the words below (OD-8): a blank form opened after an un-tick holds no duration, only
  // the plan's to show, and sending that beat the duration the kept log came back with.
  test("the plan's duration is only shown: a form that never held one says nothing of it", () => {
    const draft = createStrengthDraft(session);
    expect(draft.duration_minutes).toBe(45);
    const body = serializeStrengthDraft(draft);
    expect(body).not.toHaveProperty("duration_minutes");

    markStrengthDraftSaved(draft, body); // still none held: the next save says nothing either
    expect(serializeStrengthDraft(draft)).not.toHaveProperty("duration_minutes");
  });

  test("a duration the form read from the server goes out", () => {
    const draft = createStrengthDraft({ ...session, execution: { strength: { duration_minutes: 33 } } });
    expect(serializeStrengthDraft(draft).duration_minutes).toBe(33);
  });

  test("a save that left the duration out does not let go of one held since it set out", () => {
    const draft = createStrengthDraft(session);
    const body = serializeStrengthDraft(draft);
    draft.duration_minutes = "28"; // typed while that save was on its way
    draft.held.duration_minutes = true;

    markStrengthDraftSaved(draft, body);

    expect(serializeStrengthDraft(draft).duration_minutes).toBe(28);
  });

  test("a held duration emptied goes out as the null the server retains by, once", () => {
    const draft = createStrengthDraft({ ...session, execution: { strength: { duration_minutes: 33 } } });
    draft.duration_minutes = "";
    const emptied = serializeStrengthDraft(draft);
    expect(emptied.duration_minutes).toBeNull();

    markStrengthDraftSaved(draft, emptied);

    expect(serializeStrengthDraft(draft)).not.toHaveProperty("duration_minutes");
  });

  test("serialization normalizes values to server bounds", () => {
    const draft = createStrengthDraft(session);
    typeIn(draft.rows[0], "actual_reps", "1001");
    typeIn(draft.rows[0], "actual_load", "2400");
    draft.duration_minutes = 700;
    draft.held.duration_minutes = true;
    draft.rpe = 11;
    draft.feel = "6";
    expect(serializeStrengthDraft(draft)).toMatchObject({
      duration_minutes: 600,
      rpe: 10,
      feel: 5,
      sets: [{ actual_reps: 1000, actual_load: 2000, actual_effort: null }],
    });
  });

  // OD-8: the first save of a new log can bring back the report an un-tick kept, which this
  // form, opened before it, never showed. Its next save must leave those words alone.
  test("a word the form never held is left out, so a later save cannot empty it", () => {
    const draft = createStrengthDraft(session);
    const body = serializeStrengthDraft(draft);
    expect(body).not.toHaveProperty("rpe");
    expect(body).not.toHaveProperty("feel");
    expect(body).not.toHaveProperty("notes");
    expect(body).toHaveProperty("sets");

    markStrengthDraftSaved(draft, body); // still none held: the next save says nothing either
    expect(serializeStrengthDraft(draft)).not.toHaveProperty("rpe");

    // Typed and blanked again before any save reached the server: there is nothing to clear.
    draft.rpe = 7;
    draft.rpe = "";
    expect(serializeStrengthDraft(draft)).not.toHaveProperty("rpe");
  });

  test("a word the form states goes out, and only that word", () => {
    const draft = createStrengthDraft(session);
    draft.rpe = 7;
    const body = serializeStrengthDraft(draft);
    expect(body).toMatchObject({ rpe: 7 });
    expect(body).not.toHaveProperty("feel");
    expect(body).not.toHaveProperty("notes");
  });

  test("a word the form saved and the athlete emptied goes out as the null that clears it", () => {
    const draft = createStrengthDraft(session);
    draft.rpe = 7;
    draft.notes = "squats felt sharp";
    markStrengthDraftSaved(draft, serializeStrengthDraft(draft));

    draft.rpe = "";
    draft.notes = "   ";
    const cleared = serializeStrengthDraft(draft);
    expect(cleared).toMatchObject({ rpe: null, notes: null });
    expect(cleared).not.toHaveProperty("feel");

    markStrengthDraftSaved(draft, cleared); // cleared on the server: nothing left to clear
    const after = serializeStrengthDraft(draft);
    expect(after).not.toHaveProperty("rpe");
    expect(after).not.toHaveProperty("notes");
  });

  test("a failed save holds nothing: only markStrengthDraftSaved moves what the form has held", () => {
    const draft = createStrengthDraft(session);
    draft.rpe = 7;
    serializeStrengthDraft(draft); // sent, and the save failed: markStrengthDraftSaved never ran
    draft.rpe = "";
    expect(serializeStrengthDraft(draft)).not.toHaveProperty("rpe");
  });

  test("a word the form read from the server counts as held", () => {
    const draft = createStrengthDraft({
      ...session,
      execution: { strength: { session_rpe: 6, feel: 4, notes: "kept" } },
    });
    expect(serializeStrengthDraft(draft)).toMatchObject({ rpe: 6, feel: 4, notes: "kept" });

    draft.rpe = "";
    draft.feel = "";
    draft.notes = "";
    expect(serializeStrengthDraft(draft)).toMatchObject({ rpe: null, feel: null, notes: null });
  });

  test("autosaves are serialized and rerun with the newest snapshot", async () => {
    let version = 1;
    let active = 0;
    let maxActive = 0;
    const resolvers = [];
    const save = vi.fn(() => new Promise((resolve) => {
      active += 1;
      maxActive = Math.max(maxActive, active);
      resolvers.push((value) => { active -= 1; resolve(value); });
    }));
    const queue = createStrengthSaveQueue({
      snapshot: () => ({ payload: { version }, issues: [] }),
      save,
      delay: 10_000,
    });
    const first = queue.flush({ force: true });
    await Promise.resolve();
    version = 2;
    queue.queue();
    const joined = queue.flush();
    expect(save).toHaveBeenCalledTimes(1);
    resolvers.shift()(true);
    await vi.waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    resolvers.shift()(true);
    await Promise.all([first, joined]);
    expect(save.mock.calls.map(([payload]) => payload.version)).toEqual([1, 2]);
    expect(maxActive).toBe(1);
  });

  test("live outcome reacts to a tap instead of waiting for the server", () => {
    const draft = createStrengthDraft(session);
    expect(liveOutcome(draft.rows[0])).toBe("pending");
    tick(draft);
    expect(liveOutcome(draft.rows[0])).toBe("on_target");

    const under = createStrengthDraft(session);
    typeIn(under.rows[0], "actual_reps", "4");        // target 6–8
    expect(liveOutcome(under.rows[0])).toBe("under");

    const over = createStrengthDraft(session);
    typeIn(over.rows[0], "actual_reps", "12");
    expect(liveOutcome(over.rows[0])).toBe("over");

    const inRange = createStrengthDraft(session);
    typeIn(inRange.rows[0], "actual_reps", "7");
    typeIn(inRange.rows[0], "actual_load", "22");     // target 20–24
    expect(liveOutcome(inRange.rows[0])).toBe("on_target");

    const mixed = createStrengthDraft(session);
    typeIn(mixed.rows[0], "actual_reps", "4");        // under
    typeIn(mixed.rows[0], "actual_load", "30");       // over
    expect(liveOutcome(mixed.rows[0])).toBe("adjusted");

    const skipped = createStrengthDraft(session);
    skipped.rows[0].status = "skipped";
    expect(liveOutcome(skipped.rows[0])).toBe("skipped");
  });

  test("progress and exercise state count only confirmed rows", () => {
    const draft = createStrengthDraft(twoExercises());
    expect(strengthProgress(draft)).toMatchObject({ planned: 4, done: 0, pending: 4 });
    expect(exerciseState(rowsForExercise(draft, 0, 0))).toBe("pending");

    tick(draft);
    expect(exerciseState(rowsForExercise(draft, 0, 0))).toBe("partial");
    tick(draft, 1);
    expect(exerciseState(rowsForExercise(draft, 0, 0))).toBe("done");

    logLeft(draft);
    expect(strengthProgress(draft)).toMatchObject({ planned: 4, done: 4, pending: 0 });
  });

  test("auto-advance walks forward, wraps once, then stops", () => {
    const draft = createStrengthDraft(twoExercises());
    expect(nextPendingExercise(draft, null)).toBe("0:0");

    draft.rows.filter((row) => row.item_index === 0).forEach((row) => { row.status = "as_prescribed"; });
    expect(nextPendingExercise(draft, "0:0")).toBe("0:1");

    // Finishing the last exercise wraps back to one left behind earlier.
    const skipped = createStrengthDraft(twoExercises());
    skipped.rows.filter((row) => row.item_index === 1).forEach((row) => { row.status = "as_prescribed"; });
    expect(nextPendingExercise(skipped, "0:1")).toBe("0:0");

    logLeft(draft);
    expect(nextPendingExercise(draft, "0:1")).toBeNull();
  });

  test("round affordances appear only when set counts agree with the format", () => {
    const items = [{ kind: "exercise", sets: [1, 2, 3] }, { kind: "exercise", sets: [1, 2, 3] }];
    expect(roundGroup({ format_kind: "superset", rounds: 3, items })).toEqual({ rounds: 3 });
    // rounds unset — the members still agree with each other.
    expect(roundGroup({ format_kind: "circuit", rounds: null, items })).toEqual({ rounds: 3 });
    // Bracket still drawn, but no round number: the plan fields disagree.
    expect(roundGroup({ format_kind: "superset", rounds: 4, items })).toEqual({ rounds: null });
    expect(roundGroup({
      format_kind: "superset", rounds: 3,
      items: [{ kind: "exercise", sets: [1, 2, 3] }, { kind: "exercise", sets: [1, 2] }],
    })).toEqual({ rounds: null });
    // Straight sets and single-member blocks are not round groups at all.
    expect(roundGroup({ format_kind: "straight_sets", rounds: null, items })).toBeNull();
    expect(roundGroup({ format_kind: "superset", rounds: 3, items: [items[0]] })).toBeNull();
  });

  test("a round confirms every member's set at that index, as planned: the suggested figures are not on screen", () => {
    const draft = createStrengthDraft(twoExercises());
    draft.rows.forEach((row) => { row.start = { set_index: row.set_index, reps: 7, seconds: null, load: 22 }; });
    expect(currentRound(draft, 0)).toBe(1);
    expect(confirmRound(draft, 0, 1)).toBe(true);
    expect(draft.rows.filter((row) => row.set_index === 1).every((row) => row.status === "as_prescribed")).toBe(true);
    expect(draft.rows.every((row) => row.actual_reps == null && row.actual_load == null)).toBe(true);
    expect(currentRound(draft, 0)).toBe(2);
    expect(confirmRound(draft, 0, 1)).toBe(false);  // nothing pending left in round 1
    confirmRound(draft, 0, 2);
    expect(currentRound(draft, 0)).toBeNull();
  });

  test("a round never erases a load the athlete already typed", () => {
    // A load without reps stays pending so validation can ask for the dose.
    // Confirming the round must not overwrite it with the prescription.
    const draft = createStrengthDraft(twoExercises());
    typeIn(draft.rows[0], "actual_load", "22.5");
    expect(confirmRound(draft, 0, 1)).toBe(true);   // the other member still confirms
    expect(draft.rows[0]).toMatchObject({ status: "pending", actual_load: "22.5" });
    expect(strengthDraftIssues(draft)[0].message).toContain("enter reps");
    // That row holds the counter on its round rather than silently skipping it.
    expect(currentRound(draft, 0)).toBe(1);
  });

  test("an extra set keeps its outcome and stays out of the planned count", () => {
    // build_strength_execution retains sets logged against coordinates the plan
    // lacks; _structure_view attaches them to the item, so they reach the draft.
    const extra = {
      ...set, set_index: 3, outcome: "extra",
      target_reps_min: null, target_reps_max: null, target_load_min: null, target_load_max: null,
      actual: { ...set, set_index: 3, status: "done", actual_reps: 8, actual_load: 22,
                actual_effort: null, notes: null },
    };
    const draft = createStrengthDraft({
      ...session,
      structure: { kind: "strength", blocks: [{ items: [{ sets: [set, { ...set, set_index: 2 }, extra] }] }] },
    });
    // Planned progress must agree with the server's planned_set_count of 2.
    expect(strengthProgress(draft)).toMatchObject({ planned: 2, done: 0, pending: 2 });
    expect(liveOutcome(draft.rows[2])).toBe("extra");
    // The rail still reflects what is on screen, extras included.
    expect(exerciseState(rowsForExercise(draft, 0, 0))).toBe("partial");

    logLeft(draft);
    expect(strengthProgress(draft)).toMatchObject({ planned: 2, done: 2, pending: 0 });
    expect(liveOutcome(draft.rows[2])).toBe("extra");
  });

  test("a gate holds each save until it lands, and the snapshot is taken after it", async () => {
    let version = 1;
    let open;
    const save = vi.fn(async () => true);
    const queue = createStrengthSaveQueue({
      ready: () => new Promise((resolve) => { open = resolve; }),
      snapshot: () => ({ payload: { version }, issues: [] }),
      save,
      delay: 10_000,
    });
    const saving = queue.flush({ force: true });
    await Promise.resolve();
    version = 2;
    expect(save).not.toHaveBeenCalled();
    open(true);
    await saving;
    expect(save.mock.calls.map(([payload]) => payload.version)).toEqual([2]);
  });

  test("a gate that refuses sends nothing, reports an error and waits for the next edit", async () => {
    const save = vi.fn(async () => true);
    const states = [];
    const ready = vi.fn(async () => false);
    const queue = createStrengthSaveQueue({
      ready,
      snapshot: () => ({ payload: {}, issues: [] }),
      save,
      onState: (state) => states.push(state),
      delay: 10_000,
    });
    expect(await queue.flush({ force: true })).toBe(false);
    await Promise.resolve();
    expect(save).not.toHaveBeenCalled();
    expect(ready).toHaveBeenCalledOnce();
    expect(states).toEqual(["error"]);
  });

  test("destroy flushes a pending debounced save", async () => {
    const save = vi.fn(async () => true);
    const queue = createStrengthSaveQueue({
      snapshot: () => ({ payload: { ok: true }, issues: [] }),
      save,
      delay: 10_000,
    });
    queue.queue();
    await queue.destroy();
    expect(save).toHaveBeenCalledOnce();
  });
});

// A kept log comes back on a tick, and the answer names it: the open form takes in what it can,
// because it saves a whole log and a blank row would otherwise overwrite the set on the server.
describe("adoptRestoredSets", () => {
  const twoSets = () => ({
    ...session,
    structure: { kind: "strength", blocks: [{ items: [{ sets: [set, { ...set, set_index: 2 }] }] }] },
  });
  const exact = {
    block_index: 0, item_index: 0, set_index: 1, title: "Split squat", program_exercise_id: "split-squat",
    prescription_id: "lower-a-split", mode: "reps", actual_reps: 7, actual_seconds: null, actual_load: 22.5,
    load_unit: "kg", load_semantics: "external", actual_effort: { mode: "rir", value: 2 }, side: "each_side",
    status: "done", notes: "a made-up note",
  };

  test("fills a pending row with the set: its status, actuals, effort, notes and what the server holds", () => {
    const draft = createStrengthDraft(twoSets());

    expect(adoptRestoredSets(draft, [exact])).toBe(true);

    expect(draft.rows[0]).toMatchObject({
      status: "done", actual_reps: 7, actual_seconds: null, actual_load: 22.5,
      effort: { mode: "rir", value: 2 }, notes: "a made-up note", persisted_actual: exact,
    });
    expect(draft.rows[0].effort).not.toBe(exact.actual_effort);
    expect(draft.rows[1]).toMatchObject({ status: "pending", actual_reps: null, persisted_actual: null });
    expect(strengthProgress(draft)).toMatchObject({ planned: 2, done: 1, pending: 1 });
  });

  test("a set confirmed as prescribed comes back confirmed, with nothing invented", () => {
    const draft = createStrengthDraft(twoSets());
    const confirmed = { ...exact, set_index: 2, status: "as_prescribed", actual_reps: null, actual_load: null,
                        actual_effort: null, notes: null };

    expect(adoptRestoredSets(draft, [confirmed])).toBe(true);

    expect(draft.rows[1]).toMatchObject({ status: "as_prescribed", actual_reps: null, actual_load: null, effort: null,
                                          notes: "" });
  });

  test.each([
    ["confirmed", (row) => { row.status = "as_prescribed"; }],
    ["skipped", (row) => { row.status = "skipped"; }],
    ["typed exactly", (row) => { row.status = "done"; row.actual_reps = "4"; }],
    ["holding only a load", (row) => { row.actual_load = "20"; }],
    ["holding only a time", (row) => { row.actual_seconds = "30"; }],
    ["holding an effort another surface recorded", (row) => { row.effort = { mode: "rpe", value: 8 }; }],
    ["holding a note", (row) => { row.notes = "a made-up note of its own"; }],
    ["a row the athlete cleared, the server's copy not yet gone", (row) => { row.persisted_actual = { ...exact }; }],
  ])("never a row the athlete touched: %s", (_, touch) => {
    const draft = createStrengthDraft(twoSets());
    touch(draft.rows[0]);
    const before = JSON.parse(JSON.stringify(draft.rows[0]));

    expect(adoptRestoredSets(draft, [exact])).toBe(false);

    expect(draft.rows[0]).toEqual(before);
  });

  test("ignores a set the form has no row for, and says nothing changed", () => {
    const draft = createStrengthDraft(twoSets());
    const before = JSON.parse(JSON.stringify(draft.rows));

    expect(adoptRestoredSets(draft, [{ ...exact, set_index: 9 }, { ...exact, item_index: 4 }])).toBe(false);
    expect(adoptRestoredSets(draft, [])).toBe(false);

    expect(draft.rows).toEqual(before);
  });

  test("takes what it can of several sets, and says something changed", () => {
    const draft = createStrengthDraft(twoSets());
    draft.rows[0].status = "as_prescribed";

    expect(adoptRestoredSets(draft, [exact, { ...exact, set_index: 2, actual_reps: 6 }])).toBe(true);

    expect(draft.rows[0]).toMatchObject({ status: "as_prescribed", actual_reps: null });
    expect(draft.rows[1]).toMatchObject({ status: "done", actual_reps: 6 });
  });

  test("what it took in goes out on the next save, whole, and the bulk action leaves it", () => {
    const draft = createStrengthDraft(twoSets());
    adoptRestoredSets(draft, [exact]);

    logLeft(draft);
    const { sets } = serializeStrengthDraft(draft);

    expect(sets[0]).toEqual(exact);
    expect(sets[1]).toMatchObject({ set_index: 2, status: "as_prescribed", actual_reps: null });
  });

  test("the save whose answer brought it back did not carry it, and does not forget it", () => {
    // The answer's effect runs before the save queue marks the payload saved.
    const draft = createStrengthDraft(twoSets());
    tick(draft, 1);
    const payload = serializeStrengthDraft(draft);
    adoptRestoredSets(draft, [exact]);

    markStrengthDraftSaved(draft, payload);

    expect(draft.rows[0].persisted_actual).toEqual(exact);
    expect(draft.rows[1].persisted_actual).toMatchObject({ set_index: 2, status: "as_prescribed" });
    // Blanked on the way to a new value, the set still goes out as the server holds it.
    typeIn(draft.rows[0], "actual_reps", "");
    expect(serializeStrengthDraft(draft).sets[0]).toEqual(exact);
  });

  test("a row emptied since still lets go of what the server held", () => {
    const draft = createStrengthDraft(twoSets());
    tick(draft);
    markStrengthDraftSaved(draft, serializeStrengthDraft(draft));
    expect(draft.rows[0].persisted_actual).not.toBeNull();

    tick(draft); // tapped again: pending
    markStrengthDraftSaved(draft, serializeStrengthDraft(draft));

    expect(draft.rows[0].persisted_actual).toBeNull();
  });

  test("the words stay as they are: a form that takes sets in has held no word", () => {
    const draft = createStrengthDraft(twoSets());
    adoptRestoredSets(draft, [exact]);
    const body = serializeStrengthDraft(draft);
    expect(body).not.toHaveProperty("rpe");
    expect(body).not.toHaveProperty("feel");
    expect(body).not.toHaveProperty("notes");
  });
});
