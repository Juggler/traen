import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import StrengthSetTable from "./StrengthSetTable.svelte";
import { interactions, saveStrengthCompletion, toggleCompletion } from "../interactions.svelte.js";

// The mounted form, and the answer that says a kept log came back (WP9). A plain tick with this form
// on screen is not something the session's own screen offers today (`sessionActions`: an un-ticked
// strength session's action is the log), so these tests reach it no other way; a save of the
// form is `tests/traen/e2e/test_unticking_keeps_the_sets.py`.

const row = (setIndex) => ({
  block_index: 0, item_index: 0, set_index: setIndex, title: "Back squat", program_exercise_id: "back-squat",
  prescription_id: "lower-a-squat", mode: "reps", target_reps_min: 5, target_reps_max: 6, target_load_min: 80,
  target_load_max: 85, load_unit: "kg", load_semantics: "external", side: "bilateral", outcome: "pending", actual: null,
});
const blank = () => ({
  id: "s_str0000042", duration_min: 40, status: "today", execution: null,
  structure: {
    kind: "strength",
    blocks: [{ block_type: "main", title: "Main lift", items: [{ kind: "exercise", title: "Back squat", sets: [row(1), row(2)] }] }],
  },
});
const stored = (setIndex, reps) => ({
  block_index: 0, item_index: 0, set_index: setIndex, title: "Back squat", program_exercise_id: "back-squat",
  prescription_id: "lower-a-squat", mode: "reps", actual_reps: reps, actual_seconds: null, actual_load: 82.5,
  load_unit: "kg", load_semantics: "external", actual_effort: null, side: "bilateral", status: "done", notes: null,
});
const answer = (activity) => new Response(JSON.stringify({ session_id: "s_str0000042", completed: true, activity }));

let app;
let log = null; // the log the list hands out (StrengthLog)
let target;

const input = (label) => target.querySelector(`input[aria-label="${label}"]`);
const duration = () => target.querySelector(".timed input");
const logged = () => target.querySelector(".counts strong").textContent.split(" ")[0];
const type = (element, value) => {
  element.value = value;
  element.dispatchEvent(new Event("input", { bubbles: true }));
  flushSync();
};
const open = (props = {}) => {
  app = mount(StrengthSetTable, { target, props: { session: blank(), ...props, get log() { return log; }, set log(value) { log = value; } } });
  flushSync();
};
/** What the form's nth request said. */
const body = (call) => JSON.parse(fetch.mock.calls[call][1].body).strength;
const nothingBack = () => answer({ restored_sets: null, duration_minutes: 40 });

beforeEach(() => {
  document.body.innerHTML = '<div id="form"></div>';
  target = document.querySelector("#form");
  localStorage.clear();
  interactions.strengthRestored = {};
  interactions.completions = {};
  interactions.timers = {};
  interactions.strengthSavedAt = {};
  interactions.writeErrors = {};
  // Answers anything a test did not line up, such as the save a form flushes as it unmounts: a request
  // that fails is retried 400 ms later, and that would land in the middle of the next test's count.
  vi.stubGlobal("fetch", vi.fn(async () => nothingBack()));
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("the reps left", () => {
  const session = (rep_max) => {
    const value = blank();
    const [item] = value.structure.blocks[0].items;
    Object.assign(item, { rep_max, sets: item.sets.map((one) => ({ ...one, target_reps_max: 5, target_load_max: 80 })) });
    return value;
  };
  const tick = (number) => {
    target.querySelector(`button[aria-label="Set ${number} as prescribed"]`).click();
    flushSync();
  };
  const answers = () => [...target.querySelectorAll(".left button")];

  it("are asked after the last set at the heaviest weight, stored with it, and taken back by a second tap", async () => {
    open({ session: session(true) });
    tick(1);
    expect(answers()).toEqual([]);
    tick(2);
    expect(answers().map((b) => b.textContent)).toEqual(["0", "1", "2", "3", "4", "5+"]);
    answers()[1].click();
    flushSync();
    expect(answers()[1].getAttribute("aria-pressed")).toBe("true"); // the log's last exercise: its answer stays in view
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(body(0).sets.map((one) => one.actual_effort)).toEqual([null, { mode: "rir", value: 1 }]);
    await vi.waitFor(() => expect(target.querySelector(".save").textContent).toBe("Saved")); // none left over for the next test
    answers()[1].click();
    flushSync();
    expect(answers()[1].getAttribute("aria-pressed")).toBe("false");
  });

  it("leave the exercise open while a lighter set after the heaviest is still to do", () => {
    const value = session(true);
    const [item] = value.structure.blocks[0].items;
    item.sets.push({ ...item.sets[0], set_index: 3, target_load_min: 60, target_load_max: 60 });
    value.structure.blocks[0].items.push({ kind: "exercise", title: "Press", sets: [{ ...row(1), item_index: 1, title: "Press" }] });
    open({ session: value });
    tick(1);
    tick(2);
    answers()[2].click();
    flushSync();
    expect(target.querySelector('.settable button[aria-label="Set 3 as prescribed"]')).not.toBeNull();
  });

  it("are asked after Log all sets too, which logs them with nobody looking", async () => {
    open({ session: session(true) });
    await log.logAll();
    flushSync();
    expect(answers()).toHaveLength(6);
  });

  it("are asked of a superset's exercises after its last round, one after the other", () => {
    const value = session(true);
    const [block] = value.structure.blocks;
    block.format_kind = "superset";
    const [squat] = block.items;
    squat.sets = [squat.sets[0]];
    block.items.push({ ...squat, title: "Press", sets: [{ ...squat.sets[0], item_index: 1, title: "Press" }] });
    open({ session: value });
    [...target.querySelectorAll("button")].find((b) => b.textContent.includes("Round 1 done")).click();
    flushSync();
    const asking = () => target.querySelector(".exercisehead[aria-expanded=true]").textContent;
    expect(answers()).toHaveLength(6);
    expect(asking()).toContain("Back squat");
    answers()[1].click();
    flushSync();
    expect(asking()).toContain("Press");
  });

  it("are not asked of an exercise with no rep max, which closes on its last set", () => {
    open({ session: session(false) });
    tick(1);
    tick(2);
    expect(target.querySelector(".settable")).toBeNull();
  });
});

describe("the open strength form when a kept log comes back", () => {
  it("shows the sets and the duration a plain tick brought back, without a reload", async () => {
    open();
    expect(logged()).toBe("0");
    expect(input("Set 1 reps").value).toBe("");
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5), stored(2, 6)], duration_minutes: 33 }));

    await toggleCompletion("s_str0000042", false);
    flushSync();

    expect(logged()).toBe("2");
    expect(input("Set 1 reps").value).toBe("5");
    expect(input("Set 2 reps").value).toBe("6");
    expect(input("Set 1 load").value).toBe("82.5");
    expect(duration().value).toBe("33");
    expect(interactions.strengthRestored).toEqual({}); // taken, once
  });

  it("saves the sets it took in with its next save: the log is a whole log", async () => {
    open();
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5)], duration_minutes: 33 }));
    await toggleCompletion("s_str0000042", false);
    flushSync();
    fetch.mockResolvedValueOnce(answer({ restored_sets: null, duration_minutes: 33 }));

    target.querySelector("button.savebutton").click();

    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    const sent = JSON.parse(fetch.mock.calls[1][1].body).strength;
    expect(sent.sets).toEqual([stored(1, 5)]);
    expect(sent.duration_minutes).toBe(33);
  });

  it("logs the rest as prescribed around what it took in, not over it", async () => {
    open({ session: { ...blank(), status: "completed" } }); // the tick's overlay, which the screen folds into the status
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5)], duration_minutes: 33 }));
    await toggleCompletion("s_str0000042", false);
    flushSync();
    fetch.mockResolvedValueOnce(answer({ restored_sets: null, duration_minutes: 33 }));

    await log.logAll();

    expect(fetch).toHaveBeenCalledTimes(2);
    const { sets } = body(1);
    expect(sets[0]).toEqual(stored(1, 5));
    expect(sets[1]).toMatchObject({ set_index: 2, status: "as_prescribed" });
  });

  it("leaves a set the athlete touched, and a duration they typed", async () => {
    open();
    type(input("Set 1 reps"), "4");
    type(duration(), "28");
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5), stored(2, 6)], duration_minutes: 33 }));

    await toggleCompletion("s_str0000042", false);
    flushSync();

    expect(input("Set 1 reps").value).toBe("4");
    expect(input("Set 2 reps").value).toBe("6");
    expect(duration().value).toBe("28");
  });

  it("leaves the duration to a running clock", async () => {
    interactions.timers = {
      s_str0000042: { running: true, elapsed_seconds: 600, received_at: Date.now() },
    };
    open();
    const running = duration().value;
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5)], duration_minutes: 33 }));

    await toggleCompletion("s_str0000042", false);
    flushSync();

    expect(input("Set 1 reps").value).toBe("5");
    expect(duration().value).toBe(running);
    expect(duration().value).not.toBe("33");
  });

  it("takes in what a tick answered before it opened, when its read was older than that", () => {
    interactions.strengthRestored = {
      s_str0000042: { sets: [stored(2, 6)], duration_minutes: 33 },
    };

    open();

    expect(input("Set 2 reps").value).toBe("6");
    expect(duration().value).toBe("33");
    expect(interactions.strengthRestored).toEqual({});
  });

  it("leaves another session's answer for that session's form", () => {
    interactions.strengthRestored = { s_other00042: { sets: [stored(1, 5)], duration_minutes: 33 } };

    open();

    expect(input("Set 1 reps").value).toBe("");
    expect(duration().value).toBe("40");
    expect(Object.keys(interactions.strengthRestored)).toEqual(["s_other00042"]);
  });

  it("takes in the set a save's answer brought back, beside the set that save stated, and keeps both", async () => {
    open();
    target.querySelector('button[aria-label="Set 2 as prescribed"]').click();
    flushSync();
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5)], duration_minutes: 40 }));

    target.querySelector("button.savebutton").click();

    await vi.waitFor(() => expect(input("Set 1 reps").value).toBe("5"));
    expect(logged()).toBe("2");
    await vi.waitFor(() => expect(target.querySelector(".save").textContent).toBe("Saved"));
    // Saved in between: the form still knows what the server holds, so a blanked field keeps it.
    fetch.mockResolvedValueOnce(answer({ restored_sets: null, duration_minutes: 40 }));
    type(input("Set 1 reps"), "");
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(JSON.parse(fetch.mock.calls[1][1].body).strength.sets[0]).toEqual(stored(1, 5));
  });

  it("stays still when nothing came back", async () => {
    open();
    fetch.mockResolvedValueOnce(answer({ restored_sets: null, duration_minutes: 40 }));

    await saveStrengthCompletion("s_str0000042", { sets: [] });
    flushSync();

    expect(logged()).toBe("0");
    expect(duration().value).toBe("40");
  });
});

// The words after the session are the post-session record's own fields (ReportFields), bound to this
// form's draft: what the athlete types there goes out with the log's next save.
describe("the log's words after the session", () => {
  it("go out with the save: effort, feel and notes, beside the duration typed", async () => {
    open();
    type(duration(), "35");
    const answer = (group, n) => [...target.querySelectorAll(`.tail [aria-label^="${group}"] button`)]
      .find((b) => b.textContent.trim() === String(n));
    answer("Effort", 7).click();
    answer("Feel", 4).click();
    flushSync();
    type(target.querySelector(".tail textarea"), "Felt strong");

    target.querySelector("button.savebutton").click();

    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    expect(body(0)).toMatchObject({ duration_minutes: 35, rpe: 7, feel: 4, notes: "Felt strong" });
  });
});

// The exercise's figures in the app's one number format (units.js), whatever the phone's locale.
describe("an exercise's figures", () => {
  it("say its volume with a thousands comma", () => {
    const exercise = { block_index: 0, item_index: 0, top_set_label: "85 kg × 5", volume_load: 2250, load_unit: "kg" };
    open({ session: { ...blank(), execution: { strength: { exercises: [exercise] } } } });
    expect(target.querySelector(".metrics").textContent).toBe("Top 85 kg × 5 · 2,250 kg volume");
  });
});

// A save the server took whose answer was cut off (api.js resolves it with no data) names none of the
// sets it brought back, and this form saves a whole log: its next save must not blank them.
describe("a save taken but whose answer was cut off", () => {
  const cutOff = () => new Response('{"session_id": "s_str', { status: 200 });
  const held = (sets) => {
    const session = blank();
    session.structure.blocks[0].items[0].sets = [{ ...row(1), actual: sets[0] }, { ...row(2), actual: sets[1] }];
    return new Response(JSON.stringify(session));
  };
  const urls = () => fetch.mock.calls.map(([url, init]) => `${init?.method ?? "GET"} ${url}`);

  it("reads the session, takes in what it holds, and saves it with the next save", async () => {
    open();
    target.querySelector('button[aria-label="Set 2 as prescribed"]').click();
    flushSync();
    fetch.mockImplementationOnce(async () => cutOff());
    fetch.mockImplementationOnce(async () => held([stored(1, 5), body(0).sets[0]]));
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(input("Set 1 reps").value).toBe("5"));
    expect(urls().slice(0, 2)).toEqual(["PUT /api/sessions/s_str0000042/completion", "GET /api/plan/sessions/s_str0000042"]);

    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3));
    expect(body(2).sets.map((set) => set.set_index)).toEqual([1, 2]);
    expect(body(2).sets[0]).toEqual(stored(1, 5));
  });

  it("hands a form opened while the save was on its way the set that save sent", async () => {
    open();
    target.querySelector('button[aria-label="Set 2 as prescribed"]').click();
    flushSync();
    let cut;
    fetch.mockImplementationOnce(() => new Promise((resolve) => { cut = () => resolve(cutOff()); }));
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(cut).toBeTypeOf("function"));
    const sent = body(0).sets[0];
    // The athlete leaves and comes back: the form opens again from a page read that raced the save, with the set the
    // server has not said it holds (strengthPlace.js).
    await unmount(app);
    app = null;
    open();
    expect(logged()).toBe("1");
    fetch.mockImplementationOnce(async () => held([stored(1, 5), sent]));
    cut();
    await vi.waitFor(() => expect(input("Set 1 reps").value).toBe("5"));
    expect(logged()).toBe("2");
  });

  it("sends no save before that read lands", async () => {
    open();
    target.querySelector('button[aria-label="Set 2 as prescribed"]').click();
    flushSync();
    fetch.mockImplementationOnce(async () => cutOff());
    fetch.mockImplementationOnce(async () => new Response("{}", { status: 500 }));
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(target.querySelector(".save").textContent).toBe("Saved"));

    fetch.mockImplementationOnce(async () => held([stored(1, 5), body(0).sets[0]]));
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(4));
    expect(urls()).toEqual([
      "PUT /api/sessions/s_str0000042/completion", "GET /api/plan/sessions/s_str0000042",
      "GET /api/plan/sessions/s_str0000042", "PUT /api/sessions/s_str0000042/completion",
    ]);
    expect(body(3).sets.map((set) => set.set_index)).toEqual([1, 2]);
  });
});

// "Log all sets" confirms only what stays pending, and on a session with no completion yet a save has to
// answer before anyone knows what that is (WORKLOG D25).
describe("Log all sets", () => {
  it("saves first, takes a kept log in, and confirms only what stays pending", async () => {
    open();
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5)], duration_minutes: 33 }));
    fetch.mockResolvedValueOnce(answer({ restored_sets: null, duration_minutes: 33 }));

    await log.logAll();
    flushSync();

    expect(fetch).toHaveBeenCalledTimes(2);
    expect(body(0)).toEqual({ sets: [] }); // states nothing, not even the plan's duration
    expect(body(1).sets[0]).toEqual(stored(1, 5));
    expect(body(1).sets[1]).toMatchObject({ set_index: 2, status: "as_prescribed", actual_reps: null });
    expect(body(1).duration_minutes).toBe(33);
    expect(logged()).toBe("2");
    expect(duration().value).toBe("33");
  });

  it("leaves an optional set to the athlete, says what it will log, and is taken back in one tap", async () => {
    const session = blank();
    session.structure.blocks[0].items[0].sets[1].required = false;
    open({ session });
    const all = target.querySelector(".logall");
    expect(all.textContent).toContain("As planned: Back squat 1. Optional sets stay open.");
    all.querySelector("button").click();
    await vi.waitFor(() => expect(target.querySelector(".undoall")).not.toBeNull());
    expect(target.querySelector(".counts").textContent).toMatch(/1 of 1 required set\s*1 optional/);
    target.querySelector(".undoall").click();
    flushSync();
    expect(log.draft.rows.map((one) => one.status)).toEqual(["pending", "pending"]);
    // Nothing is logged any more, so the session is not done either.
    await vi.waitFor(() => expect(JSON.parse(fetch.mock.calls.at(-1)[1].body)).toEqual({ completed: false }));
  });

  it("makes one save when the whole log came back: nothing was left to confirm", async () => {
    open();
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5), stored(2, 6)], duration_minutes: 33 }));

    await log.logAll();
    flushSync();

    expect(fetch).toHaveBeenCalledTimes(1);
    expect(logged()).toBe("2");
  });

  it("with no kept log ends where it did: every set as prescribed, the plan's duration unsaid", async () => {
    open();
    fetch.mockResolvedValueOnce(nothingBack());
    fetch.mockResolvedValueOnce(nothingBack());

    await log.logAll();
    flushSync();

    expect(fetch).toHaveBeenCalledTimes(2);
    expect(body(0)).toEqual({ sets: [] });
    expect(body(1)).not.toHaveProperty("duration_minutes");
    expect(body(1).sets.map((one) => [one.set_index, one.status])).toEqual([[1, "as_prescribed"], [2, "as_prescribed"]]);
    expect(logged()).toBe("2");
    expect(duration().value).toBe("40");
    expect(input("Set 1 reps")).toBeNull(); // nothing left to log, so the cursor closes
  });

  it("states what is stated in the first save, and confirms around it", async () => {
    open();
    type(input("Set 1 reps"), "4");
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(2, 6)], duration_minutes: 33 }));

    await log.logAll();
    flushSync();

    expect(fetch).toHaveBeenCalledTimes(1); // the kept set was the one left
    expect(body(0).sets).toHaveLength(1);
    expect(body(0).sets[0]).toMatchObject({ set_index: 1, status: "done", actual_reps: 4 });
    expect(logged()).toBe("2");
  });

  it("leaves a row holding only a load pending, and confirms the rest", async () => {
    open();
    type(input("Set 1 load"), "80");
    fetch.mockResolvedValueOnce(nothingBack());
    fetch.mockResolvedValueOnce(nothingBack());

    await log.logAll();
    flushSync();

    expect(fetch).toHaveBeenCalledTimes(2);
    expect(body(0).sets).toEqual([]);
    expect(body(1).sets.map((one) => one.set_index)).toEqual([2]);
    expect(logged()).toBe("1");
  });

  it("marks nothing when the first save fails, and the button still works", async () => {
    open();
    fetch.mockResolvedValueOnce(new Response(JSON.stringify({ detail: "no" }), { status: 500 }));

    await log.logAll();
    flushSync();

    expect(fetch).toHaveBeenCalledTimes(1);
    expect(logged()).toBe("0");
    expect(input("Set 1 reps")).not.toBeNull(); // the exercise stays open, and its rows pending
    expect(target.querySelector("button.retry")).not.toBeNull(); // shown as any save error is

    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5)], duration_minutes: 33 }));
    fetch.mockResolvedValueOnce(answer({ restored_sets: null, duration_minutes: 33 }));

    await log.logAll();
    flushSync();

    expect(fetch).toHaveBeenCalledTimes(3);
    expect(body(2).sets[0]).toEqual(stored(1, 5));
    expect(logged()).toBe("2");
  });

  it("keeps its one save on a session already done: no kept log waits behind a completion", async () => {
    open({ session: { ...blank(), status: "completed" } });
    fetch.mockResolvedValueOnce(nothingBack());

    await log.logAll();
    flushSync();

    expect(fetch).toHaveBeenCalledTimes(1);
    expect(body(0).sets.map((one) => one.status)).toEqual(["as_prescribed", "as_prescribed"]);
    expect(logged()).toBe("2");
  });

  it("saves on a session already done even with nothing to confirm, as it did", async () => {
    open({ session: { ...blank(), status: "completed" } });
    type(input("Set 1 load"), "80");
    type(input("Set 2 load"), "80");
    fetch.mockResolvedValueOnce(nothingBack());

    await log.logAll();

    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("does nothing on a second press while it runs", async () => {
    open();
    let release;
    fetch.mockReturnValueOnce(new Promise((resolve) => { release = resolve; }));
    fetch.mockResolvedValueOnce(nothingBack());

    const running = log.logAll();
    await log.logAll();
    expect(fetch).toHaveBeenCalledTimes(1);

    release(nothingBack());
    await running;

    expect(fetch).toHaveBeenCalledTimes(2);
    expect(body(1).sets).toHaveLength(2);
  });

  it("goes on around what came back when the screen is left mid-way", async () => {
    open();
    let release;
    fetch.mockReturnValueOnce(new Promise((resolve) => { release = resolve; }));
    fetch.mockResolvedValueOnce(answer({ restored_sets: null, duration_minutes: 33 }));

    const running = log.logAll();
    await unmount(app);
    app = null;
    release(answer({ restored_sets: [stored(1, 5)], duration_minutes: 33 }));
    await running;

    expect(fetch).toHaveBeenCalledTimes(2);
    expect(body(1).sets[0]).toEqual(stored(1, 5));
    expect(body(1).sets[1]).toMatchObject({ set_index: 2, status: "as_prescribed" });
    expect(interactions.strengthRestored).toEqual({});
  });

  it("does nothing on a session the watch recorded", async () => {
    open({ locked: true });

    await log.logAll();

    expect(fetch).not.toHaveBeenCalled();
  });
});

describe("the duration a save says", () => {
  const save = async () => {
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(target.querySelector(".save").textContent).toBe("Saved"));
  };

  it("says nothing of the plan's, which it only shows", async () => {
    open();
    fetch.mockResolvedValueOnce(nothingBack());

    await save();

    expect(body(0)).not.toHaveProperty("duration_minutes");
    expect(duration().value).toBe("40");
  });

  it("says what the athlete typed, and goes on saying it", async () => {
    open();
    type(duration(), "28");
    fetch.mockResolvedValueOnce(nothingBack());
    fetch.mockResolvedValueOnce(nothingBack());

    await save();
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));

    expect(body(0).duration_minutes).toBe(28);
    expect(body(1).duration_minutes).toBe(28);
  });

  it("says what it read from the server", async () => {
    open({ session: { ...blank(), execution: { strength: { duration_minutes: 33 } } } });
    fetch.mockResolvedValueOnce(nothingBack());

    await save();

    expect(body(0).duration_minutes).toBe(33);
  });

  it("says what it took in with a kept log, on the save after", async () => {
    open();
    fetch.mockResolvedValueOnce(answer({ restored_sets: [stored(1, 5)], duration_minutes: 33 }));
    fetch.mockResolvedValueOnce(nothingBack());

    await save();
    expect(body(0)).not.toHaveProperty("duration_minutes");
    target.querySelector("button.savebutton").click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));

    expect(body(1).duration_minutes).toBe(33);
  });

  it("says nothing of a clock that is not running: it proposes nothing", async () => {
    interactions.timers = { s_str0000042: { running: false, elapsed_seconds: 1200, received_at: Date.now() } };
    open();

    await save();

    expect(body(0)).not.toHaveProperty("duration_minutes");
  });

  it("says what a running clock proposes", async () => {
    interactions.timers = { s_str0000042: { running: true, elapsed_seconds: 600, received_at: Date.now() } };
    open();

    await log.logAll(); // any save will do, one that does not stop the clock

    expect(body(0).duration_minutes).toBe(10);
  });

  it("says the total a finished clock stopped at", async () => {
    interactions.timers = { s_str0000042: { running: true, elapsed_seconds: 600, received_at: Date.now() } };
    open();
    fetch.mockResolvedValueOnce(new Response(JSON.stringify({ running: false, elapsed_seconds: 900 })));

    target.querySelector("button.savebutton").click(); // "Finish session": it stops the clock and takes its total
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));

    expect(fetch.mock.calls[0][0]).toContain("/timer/stop");
    expect(body(1).duration_minutes).toBe(15);
  });
});

describe("the session clock", () => {
  it("that did not start says so in the bar, and the log goes on without it", async () => {
    fetch.mockImplementation(async (url) => (String(url).endsWith("/timer/start")
      ? new Response(JSON.stringify({ detail: "boom" }), { status: 500 }) : nothingBack()));
    open();
    await log.startClock();
    await vi.waitFor(() => expect(target.querySelector(".statusbar .clockerror")?.textContent)
      .toBe("Couldn’t start the clock. Try again."));
    expect(target.querySelector(".clock")).toBeNull();
  });

  const running = (seconds) => ({ s_str0000042: { running: true, elapsed_seconds: seconds, received_at: Date.now() } });

  it("discarded puts back the duration it took over from, and says so to the server when a save had said the clock's", async () => {
    vi.stubGlobal("confirm", () => true);
    open();
    interactions.timers = running(600);
    flushSync();
    expect(duration().value).toBe("10");
    target.querySelector("button.savebutton"); // nothing sent yet
    log.discardClock();
    flushSync();
    expect(duration().value).toBe("40"); // the plan's, which says nothing
    interactions.strengthSavedAt = { s_str0000042: 1 };
    interactions.timers = running(1200);
    flushSync();
    log.discardClock();
    await log.saveNow();
    expect(body(fetch.mock.calls.length - 1).duration_minutes).toBe(40);
  });

  it("left running long after the last set says how long the session lasted, not how long the clock ran", () => {
    interactions.timers = running(3600);
    open();
    target.querySelector('button[aria-label="Set 1 as prescribed"]').click();
    log.lastAt = Date.now() - 20 * 60_000;
    flushSync();
    expect(duration().value).toBe("40");
    log.lastAt = Date.now() - 5 * 60_000; // a long rest is not a clock forgotten
    flushSync();
    expect(duration().value).toBe("60");
  });
});

// A session the watch recorded is not logged here: the log is the plan to read. It said "0 / 8 sets" with
// greyed ticks and Skips under a done session (the design audit of 2026-12-03).
describe("a log the watch recorded", () => {
  // Headed "Planned" as How it went heads its column; a sentence saying the watch recorded it explained the
  // system (the critic of round 24), and a row that opened to nothing invited a tap.
  it("is the plan, labelled Planned: flat rows, no counter, set dots, ticks or Skips", () => {
    const session = blank();
    session.structure.blocks[0].items[0].rest_label = "rest 2 min";
    open({ session, locked: true });
    expect(target.querySelector(".watchline").textContent).toBe("Planned");
    expect(target.querySelector(".statusbar")).toBeNull();
    expect(target.querySelector(".counts")).toBeNull();
    expect(target.querySelector(".dots")).toBeNull();
    expect(target.querySelector("button.exercisehead")).toBeNull();
    expect(target.querySelector(".exercisehead").textContent).toContain("Back squat");
    expect(target.querySelector(".targets").textContent.replace(/\s+/g, " ")).toContain("rest 2 min");
    expect(target.querySelector(".panelmeta")).toBeNull();
    expect(target.querySelector("button.check")).toBeNull();
    expect(target.querySelector("button.skip")).toBeNull();
  });

  it("still shows what a set already holds", () => {
    const session = blank();
    session.structure.blocks[0].items[0].sets[0] = { ...row(1), actual: stored(1, 5) };
    open({ session, locked: true });
    expect(target.querySelector("[aria-label='1 of 2 sets logged']")).not.toBeNull();
  });
});

// Its log is refused until its day (BH-49), and the list offered every tick, "Log all sets" and "Save session" on it
// (read on a real session four days ahead, 2026-12-27).
describe("a session dated after today", () => {
  it("is the plan to read, with last time's sets and nothing to press", () => {
    const session = { ...blank(), status: "planned" };
    session.structure.blocks[0].items[0].last = { date: "2026-10-02", label: "80 kg × 5, 5" };
    open({ session });
    expect(target.querySelectorAll("button, input, textarea")).toHaveLength(0);
    expect(target.querySelector(".watchline")).toBeNull();
    expect(target.querySelector(".statusbar")).toBeNull();
    expect(target.querySelector(".panel").textContent).toContain("80 kg × 5, 5");
  });
});

describe("the log's blocks", () => {
  // The title, then a quiet line with the kind and how the block runs: the kind over the title, the format
  // beside it and the round counter under them ran together (the design audit of 2026-12-03).
  it("name a block's kind under its title, once: never \"Main\" over \"Main\"", () => {
    const blocks = [
      { block_type: "main", title: "Main", items: [{ kind: "exercise", title: "Back squat", sets: [row(1)] }] },
      { block_type: "accessory", title: "Core", items: [{ kind: "exercise", title: "Plank", sets: [] }] },
    ];
    open({ session: { ...blank(), structure: { kind: "strength", blocks } } });
    const heads = [...target.querySelectorAll(".blockhead")]
      .map((h) => [h.querySelector("h3").textContent.trim(), h.querySelector(".blockline")?.textContent.trim() ?? null]);
    expect(heads).toEqual([["Main", null], ["Core", "Accessory"]]);
  });

  it("say a round group's format on the line under its title, its round under it while logging", () => {
    const two = (title, i) => ({ kind: "exercise", title, sets: [{ ...row(1), item_index: i }, { ...row(2), item_index: i }] });
    const blocks = [{ block_type: "main", title: "Mobility", format_kind: "circuit", format_label: "Flow",
                      items: [two("Hip airplane", 0), two("Ankle rocker", 1)] }];
    open({ session: { ...blank(), structure: { kind: "strength", blocks } } });
    const head = target.querySelector(".blockhead");
    expect(head.querySelector("h3").textContent.trim()).toBe("Mobility");
    // The rounds are each dose's ("2 × 8"): "2 rounds" over it read as four sets each (the critic of round 24);
    // and the kind of a session's only block names nothing.
    expect(head.querySelector(".blockline")?.textContent.trim()).toBe("Flow");
    expect(target.querySelector(".roundlabel").textContent.trim()).toBe("Round 1 of 2");
  });

  it("head nothing when the one block is titled as its kind", () => {
    const blocks = [{ block_type: "main", title: "Main", items: [{ kind: "exercise", title: "Back squat", sets: [row(1)] }] }];
    open({ session: { ...blank(), structure: { kind: "strength", blocks } } });
    expect(target.querySelector(".blockhead")).toBeNull();
    expect(target.querySelector(".exercisehead").textContent).toContain("Back squat");
  });
});

describe("a set's row", () => {
  it("skips with a word, not a cross, and the meter leaves once every set is logged", () => {
    open();
    expect(target.querySelector(".meter")).not.toBeNull();
    const skip = target.querySelector('button[aria-label="Skip set 1"]');
    expect(skip.textContent.trim()).toBe("Skip");
    expect(skip.querySelector("svg")).toBeNull();
    skip.click();
    flushSync();
    target.querySelector('button[aria-label="Set 2 as prescribed"]').click();
    flushSync();
    expect(target.querySelector(".counts").textContent).toMatch(/1 of 2 sets\s*1 skipped/); // a set skipped is not done
    expect(target.querySelector(".meter")).toBeNull();
  });

  const click = (label) => { target.querySelector(`button[aria-label="${label}"]`).click(); flushSync(); };
  const leave = (element) => { element.dispatchEvent(new Event("change", { bubbles: true })); flushSync(); };

  it("logs what was typed once the field is left, never at a keystroke, and takes a decimal comma", () => {
    open();
    type(input("Set 1 reps"), "1");
    expect(logged()).toBe("0");
    type(input("Set 1 reps"), "12");
    leave(input("Set 1 reps"));
    type(input("Set 1 load"), "82,5");
    leave(input("Set 1 load"));
    expect(logged()).toBe("1");
    expect(target.querySelector('button[aria-label="Set 1 at 82.5 kg × 12"]').getAttribute("aria-pressed")).toBe("true");
    expect(target.querySelector(".rowissue").textContent).toBe("Over, planned 5–6 reps, 80–85 kg"); // the plan stays readable
  });

  it("has the same Undo whether it was ticked, typed or skipped", () => {
    open();
    click("Set 1 as prescribed");
    type(input("Set 2 reps"), "6");
    leave(input("Set 2 reps"));
    click("Undo set 2");
    click("Undo set 1");
    expect(logged()).toBe("0");
    click("Skip set 1");
    click("Undo set 1");
    expect(target.querySelectorAll(".skip")[0].textContent).toBe("Skip");
  });

  it("starts from last time where the plan gives a range: shown in its fields, and logged by its tick", () => {
    const session = blank();
    session.structure.blocks[0].items[0].starts = [{ set_index: 1, reps: 6, seconds: null, load: 82.5 }];
    session.structure.blocks[0].items[0].last = { date: "2026-10-01", label: "82.5 kg × 6, 5" };
    open({ session });
    expect([input("Set 1 reps").placeholder, input("Set 1 load").placeholder]).toEqual(["6", "82.5"]);
    expect([input("Set 2 reps").placeholder, input("Set 2 load").placeholder]).toEqual(["5–6", "80–85"]);
    expect(target.querySelector(".panel").textContent).toContain("Last time, 1 Oct: 82.5 kg × 6, 5");
    click("Set 1 at 82.5 kg × 6");
    expect(log.draft.rows[0]).toMatchObject({ status: "done", actual_reps: 6, actual_load: 82.5 });
  });
});

describe("a set the server does not hold yet", () => {
  const dead = () => Promise.reject(new TypeError("offline"));
  it("waits here through a reload, and is sent once the server answers again", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      fetch.mockImplementation(dead);
      open();
      target.querySelector('button[aria-label="Set 1 as prescribed"]').click();
      flushSync();
      await vi.advanceTimersByTimeAsync(3000);
      expect(target.querySelector("button.retry").textContent).toContain("Waiting to sync");
      await unmount(app); // the page goes with the phone's memory
      app = null;
      fetch.mockReset();
      fetch.mockImplementation(async () => nothingBack());
      open();
      expect(logged()).toBe("1");
      await vi.advanceTimersByTimeAsync(3000);
      expect(fetch).toHaveBeenCalledTimes(1);
      expect(body(0).sets.map((one) => one.set_index)).toEqual([1]);
      await unmount(app);
      app = null;
      open(); // saved: the server's copy is the log again
      expect(logged()).toBe("0");
    } finally {
      vi.useRealTimers();
    }
  });

  it("goes out by itself when the network is back", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      fetch.mockImplementation(dead);
      open();
      target.querySelector('button[aria-label="Set 1 as prescribed"]').click();
      flushSync();
      await vi.advanceTimersByTimeAsync(3000);
      fetch.mockReset();
      fetch.mockImplementation(async () => nothingBack());
      window.dispatchEvent(new Event("online"));
      await vi.advanceTimersByTimeAsync(1000);
      expect(fetch).toHaveBeenCalledTimes(1);
      expect(target.querySelector(".save").textContent).toBe("Saved");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("a save of the log that did not land", () => {
  it.each([
    [409, "The server refused these sets, so they are not saved."],
    [500, "Couldn’t save these sets. Try again."],
  ])("after a %s says so in the app's words, never the error's own text", async (status, sentence) => {
    fetch.mockImplementation(async () => new Response(JSON.stringify({ detail: "strength set coordinates do not match" }),
                                                      { status }));
    open();
    target.querySelector(".savebutton").click();
    await vi.waitFor(() => expect(target.querySelector(".saveerror")?.textContent).toBe(sentence));
    expect(target.textContent).not.toContain("HttpError");
    expect(target.textContent).not.toContain("coordinates");
  });
});
