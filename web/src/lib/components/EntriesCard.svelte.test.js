import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRawSnippet, flushSync, mount, unmount } from "svelte";
import EntriesCard from "./EntriesCard.svelte";
import { fullEntries, newProfile } from "../fixtures/profile.js";
import { interactions } from "../interactions.svelte.js";
import { EQUIPMENT, LIMITS } from "../ownProfile.js";
import { all, alerts, answer, button, field, press, sent, settled, type, words } from "../testing.js";

const today = "2026-11-25";
let app;
let page; // the card's props: new `page.entries` are the page read again
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("offline"))));
});
afterEach(() => {
  if (app) unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

function show(card, entries = fullEntries(), more = {}) {
  const props = $state({ card, entries, today, ...more });
  page = props;
  app = mount(EntriesCard, { target: document.querySelector("#page"), props });
  flushSync();
  return document.querySelector("section.card");
}
const rows = (card) => all(card, ".rows > li").map(words);
const row = (card, title) => all(card, ".rows button.row").find((b) => words(b.querySelector(".name")) === title);
const chosen = (card) => all(card, "form [aria-pressed]").map((b) => [words(b), b.getAttribute("aria-pressed")]);

describe("the card of what an athlete says of themselves", () => {
  it("names each entry and what there is to say of it, in two cards", () => {
    const limits = show(LIMITS);
    expect(words(limits.querySelector("h2"))).toBe("Limits and preferences");
    expect(rows(limits)).toEqual([
      "No treadmill runs Your limit It bores me. A trail or the track instead.", "Nothing hard after 8 pm Your limit",
      "Long rides by feel No power targets, only how hard it should feel."]);
    unmount(app);
    const equipment = show(EQUIPMENT);
    expect(words(equipment.querySelector("h2"))).toBe("Equipment");
    expect(rows(equipment)).toEqual(["Rowing machine In the basement, with a heart rate strap.", "Swim cord"]);
  });

  it("says what goes there while there is none, until one is being added", () => {
    const card = show(LIMITS, newProfile().entries);
    expect(all(card, ".hint").map(words)).toEqual(["Training you won't do, and how you want things done. Your coach plans by it."]);
    press(button(card, "Add a limit or a preference"));
    expect(card.querySelector(".hint")).toBeNull();
  });

  it("has rows of its own before them, and holds those alone on a page without entries", () => {
    const first = createRawSnippet(() => ({ render: () => "<li>Shoes</li>" }));
    expect(rows(show(EQUIPMENT, fullEntries(), { first }))[0]).toBe("Shoes");
    unmount(app);
    const card = show(EQUIPMENT, null, { first });
    expect([rows(card), button(card, "Add equipment"), card.querySelector(".hint")]).toEqual([["Shoes"], undefined, null]);
  });

  it("says once, in the first card, how many entries could not be read", () => {
    const said = "1 entry could not be read and is left out.";
    expect(words(show(LIMITS, { ...fullEntries(), unreadable: 1 }))).toContain(said);
    unmount(app);
    expect(words(show(EQUIPMENT, { ...fullEntries(), unreadable: 1 }))).not.toContain(said);
  });
});

describe("an entry", () => {
  it("is added as a limit or a preference, which the form asks first, and the card goes to its row", async () => {
    const card = show(LIMITS);
    press(button(card, "Add a limit or a preference"));
    await settled(() => expect(document.activeElement).toBe(button(card, "A limit")));
    expect(chosen(card)).toEqual([["A limit", "false"], ["A preference", "false"]]); // which of the two is theirs to say
    press(button(card, "Add"));
    expect(alerts(card)).toEqual(["Choose a limit or a preference."]);
    press(button(card, "A preference"));
    press(button(card, "Add"));
    expect([alerts(card), document.activeElement]).toEqual([["Say it in a few words."], field(card, "In a few words")]);
    type(field(card, "In a few words"), "Short sessions before work");
    const after = fullEntries();
    after.standing.splice(2, 0, { ...after.standing[2], id: "i_short", title: "Short sessions before work", note: null });
    const read = interactions.planVersion;
    answer(after, 201);
    press(button(card, "Add"));
    await settled(() => expect(document.activeElement).toBe(row(card, "Short sessions before work")));
    expect(sent()).toEqual([["POST", "/api/profile/entries",
                             { profile_type: "preference", title: "Short sessions before work", note: null }]]);
    expect(card.querySelector("form")).toBeNull();
    expect(interactions.planVersion).toBe(read + 1); // what else shows them is read again
  });

  it("of the equipment is asked its name alone, and where shoes go", async () => {
    const card = show(EQUIPMENT);
    press(button(card, "Add equipment"));
    await settled(() => expect(document.activeElement).toBe(field(card, "Name")));
    expect(chosen(card)).toEqual([]);
    expect(words(document.getElementById(field(card, "Name").getAttribute("aria-describedby")))).toBe("Running shoes go under Shoes.");
  });

  it("opens to its form with who changed it last, and is sent whole", async () => {
    const card = show(LIMITS);
    press(row(card, "No treadmill runs"));
    expect(all(card, ".touched p").map(words)).toEqual(["Changed 22 Nov, Your Claude", "Note was It bores me."]);
    // What the row says shut, its form says open.
    expect([words(row(card, "No treadmill runs")), chosen(card), field(card, "In a few words").value, field(card, "Note").value]).toEqual([
      "No treadmill runs Your limit", [["A limit", "true"], ["A preference", "false"]], "No treadmill runs",
      "It bores me. A trail or the track instead."]);
    press(button(card, "A preference"));
    type(field(card, "Note"), " ");
    const after = fullEntries();
    Object.assign(after.standing[0], { profile_type: "preference", note: null, revision: 3 });
    answer(after);
    press(button(card, "Save"));
    await settled(() => expect(document.activeElement).toBe(row(card, "No treadmill runs")));
    expect(sent()).toEqual([["PATCH", "/api/profile/entries/i_treadmill",
                             { revision: 2, entry: { profile_type: "preference", title: "No treadmill runs", note: null } }]]);
    expect(rows(card)[0]).toBe("No treadmill runs");
  });

  it("closes without a write where nothing was changed", async () => {
    const card = show(EQUIPMENT);
    press(row(card, "Swim cord"));
    press(button(card, "Save"));
    await settled(() => expect(document.activeElement).toBe(row(card, "Swim cord")));
    expect([card.querySelector("form"), fetch.mock.calls.length]).toEqual([null, 0]);
  });

  it("leaves the card under a fold with its way back, which the other card does not show", async () => {
    const card = show(EQUIPMENT);
    press(row(card, "Rowing machine"));
    const after = fullEntries();
    const [boat] = after.standing.splice(3, 1);
    after.removed = [{ ...boat, by: "You", removed_on: today }, { ...after.standing[0], id: "i_gone", by: "You", removed_on: today }];
    answer(after);
    press(button(card, "Remove"));
    await settled(() => expect(document.activeElement).toBe(button(card, "Bring back Rowing machine")));
    expect(sent()).toEqual([["PATCH", "/api/profile/entries/i_boat", { revision: 1, removed: true }]]);
    expect(words(card.querySelector('[aria-label="Removed"]')))
      .toBe("Rowing machine In the basement, with a heart rate strap. Removed 25 Nov, You Bring back");
    answer(fullEntries());
    press(button(card, "Bring back Rowing machine"));
    await settled(() => expect(document.activeElement).toBe(row(card, "Rowing machine")));
    expect(sent()[1]).toEqual(["PATCH", "/api/profile/entries/i_boat", { revision: 1, removed: false }]);
    expect(button(card, "Removed (0)")).toBeUndefined();
  });

  it("has its last change taken back where that can be, its form still open", async () => {
    const card = show(LIMITS);
    press(row(card, "Nothing hard after 8 pm"));
    expect(all(card, ".touched button")).toEqual([]); // it was added, and nothing changed since
    press(row(card, "No treadmill runs"));
    const after = fullEntries();
    Object.assign(after.standing[0], { note: "It bores me.", revision: 3 });
    answer(after);
    press(button(card, "Undo the last change of No treadmill runs"));
    await settled(() => expect(field(card, "Note").value).toBe("It bores me."));
    expect(sent()).toEqual([["POST", "/api/profile/entries/i_treadmill/undo", { revision: 2 }]]);
  });

  it("keeps what was typed where the write did not land, and says why", async () => {
    const card = show(EQUIPMENT);
    press(row(card, "Swim cord"));
    type(field(card, "Name"), "Swim cord, 6 m");
    const changed = "This was changed meanwhile. Look at it again, then save.";
    answer({ code: "ENTRY_CHANGED", detail: changed }, 409);
    press(button(card, "Save"));
    await settled(() => expect(alerts(card)).toEqual([changed]));
    expect(field(card, "Name").value).toBe("Swim cord, 6 m");
  });

  it("that a coach took out while it was open is said to be gone", () => {
    const card = show(EQUIPMENT);
    press(row(card, "Swim cord"));
    const after = fullEntries();
    after.standing.pop();
    page.entries = after;
    flushSync();
    expect([card.querySelector("form"), words(card.querySelector('[role="status"]'))])
      .toEqual([null, "What you had open is no longer on your Profile."]);
  });
});
