import { describe, expect, test } from "vitest";
import { fullMemory } from "./fixtures/memory.js";
import { GROUPS, columns, countsLine, entryMeta, found, grouped, mentionedIn, pageAt, searchWords, snippet } from "./memoryScreen.js";

const { entries, today } = fullMemory();
const one = (id) => entries.find((e) => e.id === id);

describe("Memory's groups", () => {
  test("every entry stands in one group, a kind no group knows in the last; an empty group is left out", () => {
    const groups = grouped(entries);
    expect(groups.map((g) => [g.id, g.inUse.length, g.past.length])).toEqual([
      ["goals", 1, 1], ["body", 1, 0], ["own", 1, 1], ["rules", 1, 0], ["facts", 4, 1], ["notes", 1, 0], ["opinions", 1, 0],
      ["followups", 1, 1], ["checkins", 1, 0], ["older", 1, 0]]);
    expect(groups.flatMap((g) => [...g.inUse, ...g.past]).length).toBe(entries.length);
  });

  test("an address names a group, an entry in its group, the changes, or nothing", () => {
    expect(pageAt("rules", entries)).toEqual({ group: "rules", entry: null });
    expect(pageAt("i_race", entries)).toEqual({ group: "goals", entry: "i_race" });
    expect(pageAt("i_new", entries)).toEqual({ group: "older", entry: "i_new" });
    expect(pageAt("changes", [])).toEqual({ group: "changes", entry: null });
    for (const nothing of [null, "", "i_gone", "reviews"]) expect(pageAt(nothing, entries)).toBeNull();
  });

  test("which entries name an entry", () => {
    expect(mentionedIn(entries).get("i_f1")).toEqual(["i_rule", "i_f5"]);
    expect(mentionedIn(entries).get("i_goal")).toEqual(["i_note"]);
    expect(mentionedIn(entries).get("i_rule")).toBeUndefined();
  });

  // The owner, 2026-12-30: Memory lists the coach's work and the athlete's words, not what another screen shows.
  test("what the Profile or the Plan shows has no card of its own on the overview", () => {
    expect(GROUPS.filter((g) => g.elsewhere).flatMap((g) => g.kinds))
      .toEqual(["goal", "schedule", "stated_value", "profile", "episode", "rule"]);
  });

  test("each group's page has an address no entry's id can take", () => {
    for (const g of GROUPS) expect(g.id).not.toMatch(/^([iq]|wake)_/);
  });
});

describe("a row's quiet line", () => {
  test("its state and its day, what the day is said where it does not say itself", () => {
    expect(entryMeta(one("i_goal"), today)).toBe("Priority A · 13 Jun 2027");
    expect(entryMeta(one("i_f1"), today)).toBe("20 Nov");
    expect(entryMeta(one("q_1"), today)).toBe("10–30 Nov");
    expect(entryMeta(one("i_rule"), today)).toBe("");
    expect(entryMeta(one("i_note"), today)).toBe("Changed 20 Nov");
    expect(entryMeta(one("wake_a"), today)).toBe("By 28 Nov");
    expect(entryMeta(one("wake_b"), today)).toBe("Followed up · 19 Nov");
    const hypothesis = { ...one("i_f1"), kind: "hypothesis" };
    expect(entryMeta(hypothesis, today)).toBe("Check 20 Nov");
    expect(entryMeta({ ...hypothesis, in_use: false, state: "Supported" }, today)).toBe("Supported · 20 Nov");
    expect(entryMeta({ ...one("i_f1"), kind: "episode" }, today)).toBe("Since 20 Nov");
    const trip = { ...one("i_f1"), kind: "schedule" };
    expect(entryMeta(trip, today)).toBe("From 20 Nov");
    expect(entryMeta({ ...trip, until: "2026-11-28" }, today)).toBe("20–28 Nov");
    expect(entryMeta({ ...one("i_rule"), in_use: false, state: "Lifted" }, today)).toBe("Lifted · Changed 21 Nov");
  });

  test("the counts, what no longer counts named only where there is any", () => {
    expect(countsLine(entries)).toBe("13 in use, 4 no longer in use");
    expect(countsLine([one("i_goal")])).toBe("1 in use");
  });
});

describe("the search", () => {
  const ids = (query) => found(entries, searchWords(query)).map((e) => e.id);

  test("finds every word anywhere in an entry, closed ones too, without case or accents", () => {
    expect(ids("CALF")).toEqual(["i_rule", "i_f1", "q_1"]);
    expect(ids("calf flat")).toEqual(["i_rule", "i_f1"]);
    expect(ids("4:36")).toEqual(["i_race"]);
    expect(ids("suit")).toEqual(["i_note"]);
    expect(ids("review moved")).toEqual(["i_rule"]);
    expect(ids("nowhere")).toEqual([]);
    expect(searchWords("  ")).toEqual([]);
  });

  test("shows where a word stands when the title does not hold it", () => {
    expect(snippet(one("i_f1"), ["calf"])).toBeNull();
    const [before, word, after] = snippet(one("i_note"), ["suit"]);
    expect(before.startsWith("…")).toBe(true);
    expect(before.length).toBeLessThan(90);
    expect([before.slice(-11), word, after]).toEqual(["Ice in the ", "Süit", " <b>now</b>."]);
    expect(snippet(one("i_rule"), ["calf"])).toEqual(["The ", "calf", " went tight."]);
  });
});

describe("two columns", () => {
  test("a list is cut in its own order, where the two stand closest to equal height", () => {
    const height = (n) => n;
    expect(columns([1, 1, 1, 3], height, true)).toEqual([[1, 1, 1], [3]]);
    expect(columns([5, 1, 1], height, true)).toEqual([[5], [1, 1]]);
    expect(columns([5, 1, 1], height, false)).toEqual([[5, 1, 1]]);
    expect(columns([5], height, true)).toEqual([[5]]);
    expect(columns([], height, true)).toEqual([[]]);
  });
});
