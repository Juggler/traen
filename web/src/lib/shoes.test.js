import { beforeEach, describe, expect, it } from "vitest";
import {
  SOURCE_LINE, changeInList, changedRows, kindShown, plannedShown, recordedShown, runCount, settleShoeWrites, shoeBody,
  resetShoeWrites, shoeLine, shoeWrites, splitShoes, tableWithPin, typeLabel, wholeKm,
  writeError,
} from "./shoes.svelte.js";
import { HttpError } from "./api.js";
import { fast, grey, planned, recorded, soft } from "./fixtures/shoes.js";

describe("a planned run's shoe", () => {
  it("shows the job's pick with its line, not confirmed, and the server's warning as it is", () => {
    const shown = plannedShown(planned(), undefined);
    expect(shown.shoe.name).toBe("Soft pair");
    expect(shown.ruleLine).toBe("Easy run → max-cushion shoe");
    expect(shown.notConfirmed).toBe(true);
    expect(shown.warning).toBe("Soft pair has reached 800 km, the limit you set.");
  });

  it("says No shoe yet with no pick, and a test's own prompt", () => {
    expect(plannedShown(planned({ shoe: null, chosen_by: null, rule_line: null, warning: null }), undefined).emptyLine)
      .toBe("No shoe yet");
    expect(plannedShown(planned({ shoe: null, chosen_by: null, prompt: "Pick the shoe you test in." }), undefined)
      .emptyLine).toBe("Pick the shoe you test in.");
  });

  it("shows the athlete's choice at once, without the job's line, until the page carries it", () => {
    const shown = plannedShown(planned(), { shoe_id: "b" });
    expect([shown.shoe.name, shown.chosenBy, shown.ruleLine, shown.notConfirmed, shown.warning])
      .toEqual(["Grey pair", "athlete", null, false, null]);
    // A confirmation keeps the shoe and its warning, and drops "not confirmed" at once.
    const confirmed = plannedShown(planned(), { shoe_id: "a" });
    expect([confirmed.notConfirmed, confirmed.warning]).toEqual([false, planned().warning]);
    // Once the page carries the choice, the page's own view is shown.
    const carried = planned({ shoe: grey, chosen_by: "athlete", rule_line: null, warning: null });
    expect(plannedShown(carried, { shoe_id: "b" })).toEqual(plannedShown(carried, undefined));
  });

  it("reads in one line where the row is not the place to change it", () => {
    expect(shoeLine(planned(), undefined)).toBe("Shoe: Soft pair, not confirmed");
    expect(shoeLine(planned(), { shoe_id: "b" })).toBe("Shoe: Grey pair");
    expect(shoeLine(planned({ shoe: null, chosen_by: null }), undefined)).toBe("No shoe yet");
    expect(shoeLine(null, undefined)).toBe("");
  });

  it("takes a shoe off: no shoe, and the test's prompt", () => {
    const shown = plannedShown(planned({ prompt: "Pick the shoe you test in." }), { shoe_id: null });
    expect([shown.shoe, shown.emptyLine]).toEqual([null, "Pick the shoe you test in."]);
  });
});

describe("a recorded run's shoe", () => {
  it("says where it came from", () => {
    expect(recordedShown(recorded(), undefined).sourceLine).toBe("From the planned session, not confirmed");
    expect(recordedShown(recorded({ source: "session_athlete" }), undefined).sourceLine).toBe("From the planned session");
    expect(recordedShown(recorded({ source: "athlete" }), undefined).sourceLine).toBe("Your choice");
    expect(recordedShown(recorded({ shoe: null, source: null }), undefined).sourceLine).toBe(null);
    expect(SOURCE_LINE).toEqual({ athlete: "Your choice", session_athlete: "From the planned session",
                                  session_job: "From the planned session, not confirmed" });
  });

  it("carries the server's adds-nothing flag, and shows a change at once as the athlete's", () => {
    expect(recordedShown(recorded({ adds_nothing: true }), undefined).addsNothing).toBe(true);
    const shown = recordedShown(recorded(), { shoe_id: "c" });
    expect([shown.shoe.name, shown.source, shown.notConfirmed]).toEqual(["Old racer", "athlete", false]);
  });
});

describe("this tab's own choice gives way once a payload carries it", () => {
  const ID = "s_easy100042";
  beforeEach(resetShoeWrites);

  it("resetShoeWrites empties every map, so no test inherits another's writes", () => {
    for (const map of Object.keys(shoeWrites)) shoeWrites[map] = { [ID]: { shoe_id: "b" } };
    resetShoeWrites();
    expect(Object.entries(shoeWrites).filter(([, held]) => Object.keys(held).length)).toEqual([]);
  });

  it("a planned run's shoe: kept until carried, then dropped, so a later server value shows", () => {
    shoeWrites.sessions = { [ID]: { shoe_id: "b" } };
    settleShoeWrites("session", ID, planned()); // the payload before the write landed: kept
    expect(plannedShown(planned(), shoeWrites.sessions[ID]).shoe.name).toBe("Grey pair");
    settleShoeWrites("session", ID, planned({ shoe: grey, chosen_by: "athlete", rule_line: null }));
    expect(shoeWrites.sessions).toEqual({});
    // Changed on the phone, then re-picked by the job after a rewrite: each shows as served.
    const phone = planned({ shoe: soft, chosen_by: "athlete", rule_line: null });
    expect(plannedShown(phone, shoeWrites.sessions[ID])).toMatchObject({ shoe: soft, chosenBy: "athlete" });
    expect(shoeLine(planned(), shoeWrites.sessions[ID])).toBe("Shoe: Soft pair, not confirmed");
  });

  it("a planned run's kind: kept until carried, then dropped", () => {
    const kinds = [{ kind: "long", label: "Long run" }, { kind: "tempo", label: "Tempo run" }];
    const view = (over) => planned({ kinds, kind: "easy", kind_label: "Easy run", kind_line: "Read as: Easy run",
                                     kind_source: "model", ...over });
    shoeWrites.kinds = { [ID]: { kind: "long" } };
    settleShoeWrites("session", ID, view());
    expect(kindShown(view(), shoeWrites.kinds[ID]).kindLine).toBe("Kind: Long run");
    settleShoeWrites("session", ID, view({ kind: "long", kind_label: "Long run", kind_line: "Kind: Long run",
                                           kind_source: "athlete" }));
    expect(shoeWrites.kinds).toEqual({});
    const tempo = view({ kind: "tempo", kind_label: "Tempo run", kind_line: "Kind: Tempo run", kind_source: "athlete" });
    expect(kindShown(tempo, shoeWrites.kinds[ID]).kindLine).toBe("Kind: Tempo run");
  });

  it("a recorded run's shoe: kept until carried, then dropped", () => {
    shoeWrites.activities = { "7300000001": { shoe_id: "b" } };
    settleShoeWrites("activity", "7300000001", recorded());
    expect(recordedShown(recorded(), shoeWrites.activities["7300000001"]).shoe.name).toBe("Grey pair");
    settleShoeWrites("activity", "7300000001", recorded({ shoe: grey, source: "athlete" }));
    expect(shoeWrites.activities).toEqual({});
    expect(recordedShown(recorded({ source: "athlete" }), shoeWrites.activities["7300000001"]).shoe.name)
      .toBe("Soft pair");
  });
});

describe("the shoes card", () => {
  it("counts whole kilometres, never rounding a shoe up to a limit it has not reached", () => {
    expect(wholeKm(799.6)).toBe(799);
    expect(wholeKm(812.4)).toBe(812);
    expect([runCount(1), runCount(3), runCount(0)]).toEqual(["1 run", "3 runs", "0 runs"]);
    expect(typeLabel("max-cushion shoe")).toBe("Max-cushion shoe");
  });

  it("splits the retired shoes from the active ones", () => {
    const { active, retired } = splitShoes([{ id: "a", retired: false }, { id: "c", retired: true }]);
    expect([active.map((s) => s.id), retired.map((s) => s.id)]).toEqual([["a"], ["c"]]);
  });

  it("moves the first-choice mark within a type, and a retired shoe loses it", () => {
    const shoes = [
      { id: "a", shoe_type: "daily", first_choice: true, retired: false },
      { id: "b", shoe_type: "daily", first_choice: false, retired: false },
      { id: "c", shoe_type: "race", first_choice: true, retired: false },
    ];
    const marked = changeInList(shoes, "b", { first_choice: true });
    expect(marked.map((s) => s.first_choice)).toEqual([false, true, true]);
    expect(changeInList(shoes, "a", { retired: true })[0]).toMatchObject({ retired: true, first_choice: false });
  });

  it("sends warn-at empty as null and refuses a fractional one, suggesting no number", () => {
    const { body } = shoeBody({ name: " Grey pair ", shoe_type: "daily", starting_km: "", warn_at_km: "" });
    expect(body).toEqual({ name: "Grey pair", shoe_type: "daily", starting_km: 0, warn_at_km: null, first_choice: false });
    expect(shoeBody({ name: "x", shoe_type: "daily", warn_at_km: "499.6" }).error).toBe("Warn at is a whole number of km, or empty.");
    expect(shoeBody({ name: "x", shoe_type: "daily", warn_at_km: 600 }).body.warn_at_km).toBe(600);
    expect(shoeBody({ name: "", shoe_type: "daily" }).error).toBe("Give the shoe a name.");
    expect(shoeBody({ name: "x", shoe_type: "daily", warn_at_km: null, first_choice: true }).body)
      .toEqual({ name: "x", shoe_type: "daily", starting_km: 0, warn_at_km: null, first_choice: true });
  });

  it("reads a refusal's sentence, and a 422's fields", () => {
    const retired = "That shoe is retired: bring it back before you plan a run in it.";
    expect(writeError(new HttpError(409, { detail: retired }))).toBe(retired);
    expect(writeError(new HttpError(422, { detail: [{ loc: ["body", "warn_at_km"], msg: "x" }] }))).toBe("Check warn at km.");
  });

  it("names no field for a 422 of the whole body, never \"Check body.\": the character it cannot save, else a refusal", () => {
    const unstorable = new HttpError(422, { detail: [{ loc: ["body"], msg: "Value error, anything" }], code: "UNSTORABLE" });
    expect(writeError(unstorable)).toBe("The text holds a character that can’t be saved. Retype it and try again.");
    // The words alone say nothing: only the code tells the character apart.
    const other = new HttpError(422, { detail: [{ loc: ["body"], msg: "Value error, it cannot be stored" }],
      code: "INVALID_REQUEST" });
    expect(writeError(other)).toBe("The server refused this request.");
  });

  it("blames a 5xx or a lost connection as LoadError does, never in the error's own words", () => {
    expect(writeError(new HttpError(500, {}))).toBe("The server didn’t answer as it should. Try again in a moment.");
    expect(writeError(new TypeError("Failed to fetch"))).toBe("Check your connection and try again.");
  });
});

describe("Which shoe for which run (WP46 PR 2)", () => {
  const row = (kind, shoe, over = {}) => ({ kind, label: kind, shoe, set_by_you: false, stand_in: null,
                                            retired_note: null, sentence: null, ...over });

  it("sets one row at once, clearing its marks; back to the order keeps the shoe until the answer", () => {
    const table = [row("easy", soft, { stand_in: "Stand-in: you have no active max-cushion shoe" }), row("long", grey)];
    expect(tableWithPin(table, "easy", fast)[0]).toEqual(row("easy", fast, { set_by_you: true }));
    expect(tableWithPin(table, "easy", fast)[1]).toBe(table[1]);
    const pinned = [row("easy", fast, { set_by_you: true })];
    expect(tableWithPin(pinned, "easy", null)[0]).toEqual(row("easy", fast));
  });

  it("marks only the rows whose shoe changed, naming a retired shoe", () => {
    const before = [row("easy", soft), row("long", grey), row("race", fast)];
    const after = [row("easy", soft), row("long", soft), row("race", grey)];
    expect(changedRows(before, after, "Grey pair")).toEqual({ long: "Changed: Grey pair retired",
                                                             race: "Changed: Grey pair retired" });
    expect(changedRows(before, after)).toEqual({ long: "Changed", race: "Changed" });
    expect(changedRows([], after)).toEqual({});
  });
});
