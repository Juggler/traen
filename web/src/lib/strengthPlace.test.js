import { expect, it } from "vitest";
import { keepPlace, readPlace } from "./strengthPlace.js";
import { memoryStorage } from "./testing.js";

const HOUR = 3600_000;

it("comes back to a place for six hours, and to what a save still needs for a week", () => {
  const storage = memoryStorage();
  const log = { unsent: { sets: [{ set_index: 1 }], undone: [] }, lastAt: 5, marked: true };
  keepPlace("s_a", { cursor: "0:1:2", ...log }, { storage, now: 0 });
  expect(readPlace("s_a", { storage, now: 5 * HOUR })).toEqual({ cursor: "0:1:2", ...log });
  expect(readPlace("s_a", { storage, now: 7 * HOUR })).toEqual(log);
  expect(readPlace("s_a", { storage, now: 8 * 24 * HOUR })).toEqual({});
});

it("keeps each session's own, and lets a lapsed one go when another is kept", () => {
  const storage = memoryStorage();
  keepPlace("s_a", { open: "0:0" }, { storage, now: 0 });
  keepPlace("s_b", { open: "0:1" }, { storage, now: HOUR });
  expect(readPlace("s_a", { storage, now: HOUR })).toEqual({ open: "0:0" });
  keepPlace("s_b", { open: null }, { storage, now: 8 * 24 * HOUR });
  expect(JSON.parse(storage.getItem(storage.keys()[0]))).toEqual({});
});

it("goes without a place where the browser refuses its storage or holds something else there", () => {
  const refusing = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } };
  expect(readPlace("s_a", { storage: refusing })).toEqual({});
  expect(() => keepPlace("s_a", { open: "0:0" }, { storage: refusing })).not.toThrow();
  expect(readPlace("s_a", { storage: { getItem: () => "not json" } })).toEqual({});
  expect(readPlace("s_a", { storage: null })).toEqual({});
});
