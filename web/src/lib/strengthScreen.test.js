import { describe, expect, test } from "vitest";
import { basis, dayOf, partsOf } from "./strengthScreen.js";

const today = "2026-12-20";
const done = (key, body_part, date, one = null) => ({ key, body_part, one, sessions: [{ date }] });

describe("the list of exercises", () => {
  test("a card a body part, the lifts with a rep max first, those not done in three months apart", () => {
    const parts = partsOf([
      done("lunge", "lower", "2026-12-18"), done("squat", "lower", "2026-12-10", { load: 120 }),
      done("press", "lower", "2026-09-18", { load: 200 }), done("deadlift", "lower", "2026-09-19", { load: 150 }),
      done("plank", "core", "2026-01-05"),
    ], today);
    expect(parts.map((p) => [p.label, p.recent.map((e) => e.key), p.earlier.map((e) => e.key)])).toEqual([
      ["Lower body", ["squat", "deadlift", "lunge"], ["press"]], ["Core", [], ["plank"]]]);
  });
});

describe("where an estimate comes from", () => {
  test("its day and its set, and that it is the last one when nothing has said more in four weeks", () => {
    expect(basis({ est_on: "2026-11-22", est_from: "stated", maxes: [] }, today))
      .toBe("As of Sun 22 Nov, from the reps you said were left.");
    expect(basis({ est_on: "2026-11-21", est_from: "planned", maxes: [] }, today))
      .toBe("Last estimate Sat 21 Nov, from the reps your plan asked you to leave.");
    // A typed set of three is stated too, and nobody was asked how many reps were left.
    expect(basis({ est_on: "2026-12-18", est_from: "stated", maxes: [{ date: "2026-12-18", reps: 3 }] }, today))
      .toBe("As of Fri 18 Dec, from the set you typed in.");
  });

  test("a day of another year says its year", () => {
    expect(dayOf("2025-12-20", today)).toContain("2025");
  });
});
