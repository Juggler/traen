import { afterEach, describe, expect, it, vi } from "vitest";
import { EQUIPMENT, LIMITS, entryParts, formOf, ofCard, readForm, readStated, stateValues, statedOf } from "./ownProfile.js";
import { fullEntries } from "./fixtures/profile.js";
import { json } from "./testing.js";

const today = "2026-11-25";
const entries = fullEntries().standing;
const [treadmill, late, feel, boat, cord] = entries;

describe("what an athlete says of themselves", () => {
  it("is a card of limits and preferences and one of equipment, in the page's order", () => {
    expect(ofCard(LIMITS, entries)).toEqual([treadmill, late, feel]);
    expect(ofCard(EQUIPMENT, entries)).toEqual([boat, cord]);
    expect([LIMITS, EQUIPMENT].map((card) => ofCard(card, undefined))).toEqual([[], []]); // a page stored before it had them
  });

  it("says of a limit that it is one, and nothing of the others", () => {
    expect([late, feel, cord].map(entryParts)).toEqual([["Your limit"], [], []]);
  });

  it("is sent whole, the note gone where it is empty", () => {
    expect(readForm(LIMITS, { ...formOf(LIMITS, treadmill), title: " No treadmills ", note: "  " }, treadmill))
      .toEqual({ entry: { profile_type: "limit", title: "No treadmills", note: null } });
    expect(readForm(LIMITS, { ...formOf(LIMITS, late), type: "preference" }, late))
      .toEqual({ entry: { profile_type: "preference", title: late.title, note: null } });
    expect(readForm(EQUIPMENT, { ...formOf(EQUIPMENT), title: "Turbo", note: "Loud." }))
      .toEqual({ entry: { profile_type: "equipment", title: "Turbo", note: "Loud." } });
  });

  it("asks which of the two it is, and for its name", () => {
    expect(formOf(LIMITS)).toEqual({ type: null, title: "", note: "" });
    expect(readForm(LIMITS, formOf(LIMITS))).toEqual({ field: "type", error: "Choose a limit or a preference." });
    expect(readForm(LIMITS, { ...formOf(LIMITS), type: "limit" })).toEqual({ field: "title", error: "Say it in a few words." });
    expect(readForm(EQUIPMENT, formOf(EQUIPMENT))).toEqual({ field: "title", error: "Give it a name." });
  });

  it("sends nothing where the form says what the entry already says", () => {
    for (const e of entries) {
      const card = e.profile_type === "equipment" ? EQUIPMENT : LIMITS;
      expect(readForm(card, formOf(card, e), e)).toEqual({ same: true });
    }
  });
});

describe("what an athlete states of their body", () => {
  const body = { born_on: "1989-03-14", height_cm: 180, weight_today: null };
  const was = statedOf(body);
  const read = (typed, from = was) => readStated({ ...from, ...typed }, from, today);

  it("shows a weight only where it is today's", () => {
    expect(was).toEqual({ born_on: "1989-03-14", height_cm: "180", weight_kg: "" });
    expect(statedOf({ ...body, weight_today: 68.5 }).weight_kg).toBe("68.5");
    expect(statedOf({ born_on: null, height_cm: null, weight_today: null })).toEqual({ born_on: "", height_cm: "", weight_kg: "" });
  });

  it("sends those that now say something else, a number with either decimal mark", () => {
    expect(read({})).toEqual({ same: true });
    expect(read({ height_cm: "181,5 " })).toEqual({ values: { height_cm: 181.5 } });
    expect(read({ born_on: "1990-03-14", weight_kg: "68.4" })).toEqual({ values: { born_on: "1990-03-14", weight_kg: 68.4 } });
  });

  it("says what to put right: what no one can be, and what was stated and is emptied", () => {
    const born = { field: "born_on", error: "Choose the day you were born." };
    expect(["", today, "2026-12-01", "1900-01-01"].map((born_on) => read({ born_on }))).toEqual(Array(4).fill(born));
    const height = { field: "height_cm", error: "Write your height in cm, such as 172." };
    expect(["", "1.80", "99", "251", "six feet", "1e2"].map((height_cm) => read({ height_cm }))).toEqual(Array(6).fill(height));
    expect(["24.9", "250.1", "-70", "70 kg"].map((weight_kg) => read({ weight_kg })))
      .toEqual(Array(4).fill({ field: "weight_kg", error: "Write your weight in kg, such as 68.5." }));
    expect(["100", "250"].map((height_cm) => read({ height_cm }).values)).toEqual([{ height_cm: 100 }, { height_cm: 250 }]);
  });

  describe("is stated", () => {
    afterEach(() => vi.unstubAllGlobals());

    it("by the names the store has for them", async () => {
      vi.stubGlobal("fetch", vi.fn(async () => json(body)));
      await stateValues({ height_cm: 181.5 });
      expect(fetch.mock.calls.map(([url, init]) => [init.method, url, JSON.parse(init.body)]))
        .toEqual([["PATCH", "/api/profile/you", { height_cm: 181.5 }]]);
    });
  });
});
