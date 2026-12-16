import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import ShoesCard from "./ShoesCard.svelte";
import { resetShoeWrites } from "../shoes.svelte.js";
import { fast, grey, soft } from "../fixtures/shoes.js";
import { json } from "../testing.js";

// WP46 PR 2: "Which shoe for which run" on Profile's Shoes card, as traen/schemas/shoes.py serves it
// (ShoeList.table, one KindRow per kind of run).
const row = (kind, label, shoe, over = {}) => ({
  kind, label, shoe, set_by_you: false, stand_in: null, retired_note: null, sentence: null, ...over,
});
const TABLE = [
  row("race", "Race or race-pace run", fast),
  row("track_intervals", "Track session", fast, { stand_in: "Stand-in: you have no active track spikes" }),
  row("fast_intervals", "Fast intervals off the track", fast, { set_by_you: true }),
  row("tempo", "Tempo, threshold or fartlek", grey, { stand_in: "Stand-in: you have no active tempo shoe" }),
  row("long_quality", "Long run with quality", grey, { stand_in: "Stand-in: you have no active tempo shoe" }),
  row("long", "Long run", grey),
  row("easy", "Easy run", soft, { retired_note: "Changed: Old racer retired" }),
  row("hills_mixed", "Hills or mixed run", grey),
  row("trail", "Trail run", grey, { stand_in: "Stand-in: you have no active trail shoe (a road shoe)" }),
  row("test", "Test", null, { sentence: "The shoe of your last test of the same kind, if you chose or confirmed it; else you pick." }),
];
const view = (s, over = {}) => ({
  id: s.id, name: s.name, shoe_type: s.shoe_type, starting_km: 0, warn_at_km: null, first_choice: false,
  counts_from: "2026-10-12", retired: false, km: 100, runs: 1, no_distance_runs: 0, warning: null, ...over,
});
const card = (over = {}) => ({
  shoes: [view(soft), view(grey), view(fast)], unassigned_km: 0, unassigned_runs: 0,
  unassigned_no_distance_runs: 0, possible_double_runs: 0, types: TYPES, table: TABLE, ...over,
});
const TYPES = [["max_cushion", "max-cushion shoe"], ["daily", "daily shoe"], ["race", "race shoe"], ["tempo", "tempo shoe"]]
  .map(([shoe_type, word]) => ({ shoe_type, word, line: "" }));

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
  resetShoeWrites();
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

const text = (el = target) => el.textContent.replace(/\s+/g, " ").trim();
const rows = () => [...target.querySelectorAll(".kinds .kind")];
const rowOf = (label) => rows().find((r) => text(r.querySelector(".klabel")) === label);
// A kind's control shows once its row is opened (one row at a time).
const selectOf = (label) => {
  if (!rowOf(label).querySelector("select")) { rowOf(label).querySelector("button.khead").click(); flushSync(); }
  return rowOf(label).querySelector("select");
};
const button = (label) => [...target.querySelectorAll("button")].find((b) => text(b) === label);

describe("Which shoe for which run", () => {
  // DESIGN.md, principle 6: a long list folds. Eleven rows always open were more than half the phone's Profile
  // (the critic of round 25); the table opens by itself while a row has news, and a press wins after that.
  it("folds when no row has news, opens itself for a retirement's note, and a press opens and shuts it", () => {
    const quiet = TABLE.map((r) => ({ ...r, retired_note: null }));
    app = mount(ShoesCard, { target, props: { card: card({ table: quiet }) } });
    const fold = button("Which shoe for which run");
    const list = target.querySelector(`#${fold.getAttribute("aria-controls")}`);
    expect([fold.getAttribute("aria-expanded"), list.hidden, fold.closest("h3")?.id]).toEqual(["false", true, list.getAttribute("aria-labelledby")]);
    expect(target.querySelector(".khelp")).toBeNull(); // the convention is said over the rows it is about
    fold.click();
    flushSync();
    expect([fold.getAttribute("aria-expanded"), list.hidden]).toEqual(["true", false]);
    expect(text(target.querySelector(".khelp"))).toBe("traen's order is a convention; your choice always wins.");
    unmount(app);
    app = mount(ShoesCard, { target, props: { card: card() } }); // the easy row's "Changed: Old racer retired"
    const open = button("Which shoe for which run");
    expect([open.getAttribute("aria-expanded"), target.querySelector(".kinds").hidden]).toEqual(["true", false]);
    open.click();
    flushSync();
    expect([open.getAttribute("aria-expanded"), target.querySelector(".kinds").hidden]).toEqual(["false", true]);
  });

  it("lists every kind with its shoe and its marks, the convention said once, and never 'rotation'", () => {
    vi.stubGlobal("fetch", vi.fn());
    app = mount(ShoesCard, { target, props: { card: card() } });
    expect(text(target.querySelector(".ktitle"))).toBe("Which shoe for which run");
    expect(rows().map((r) => text(r.querySelector(".klabel")))).toEqual(TABLE.map((r) => r.label));
    expect(text(rowOf("Easy run").querySelector(".kshoe"))).toBe("Soft pair");
    expect(text(rowOf("Fast intervals off the track"))).toContain("Set by you");
    expect(text(rowOf("Tempo, threshold or fartlek"))).toContain("Stand-in: you have no active tempo shoe");
    expect(text(rowOf("Easy run"))).toContain("Changed: Old racer retired");
    expect(text(rowOf("Test").querySelector(".kshoe"))).toBe("The shoe of your last test of the same kind, if you chose or confirmed it; else you pick.");
    expect(rowOf("Test").querySelector("select")).toBeNull(); // a test cannot be set by hand
    const said = text(target).split("traen's order is a convention; your choice always wins.").length - 1;
    expect(said).toBe(1);
    expect(text(target)).not.toMatch(/rotation/i);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("offers every active shoe and traen's order on a row, each control labelled", () => {
    vi.stubGlobal("fetch", vi.fn());
    app = mount(ShoesCard, { target, props: { card: card() } });
    const select = selectOf("Long run");
    expect(select.getAttribute("aria-label")).toBe("Shoe for Long run");
    expect([...select.options].map((o) => o.textContent)).toEqual([
      "traen's order", "Soft pair (max-cushion shoe)", "Grey pair (daily shoe)", "Fast pair (race shoe)"]);
    expect(select.value).toBe(""); // from the order
    expect(selectOf("Fast intervals off the track").value).toBe("c"); // set by you
  });

  // Eleven open selects took 1,500 px of the phone's Profile (the design critic of 2026-12-03).
  it("shows each kind as a row that opens to its choice, one row at a time", async () => {
    vi.stubGlobal("fetch", vi.fn());
    app = mount(ShoesCard, { target, props: { card: card() } });
    expect(target.querySelectorAll(".kinds select")).toHaveLength(0);
    const head = rowOf("Long run").querySelector("button.khead");
    expect(head.getAttribute("aria-expanded")).toBe("false");
    head.click();
    flushSync();
    expect(head.getAttribute("aria-expanded")).toBe("true");
    await vi.waitFor(() => expect(document.activeElement).toBe(rowOf("Long run").querySelector("select")));
    selectOf("Easy run");
    expect(target.querySelectorAll(".kinds select")).toHaveLength(1);
    expect(rowOf("Long run").querySelector("select")).toBeNull();
    expect(rowOf("Test").querySelector("button")).toBeNull(); // a test cannot be set by hand
  });

  // Read back on production (12-03): with every kind set, ten rows each read "Set by you", all in bold.
  it("with every kind set by the athlete, says so once and marks no row", () => {
    vi.stubGlobal("fetch", vi.fn());
    const table = TABLE.map((r) => (r.kind === "test" ? r : { ...r, set_by_you: true, stand_in: null }));
    app = mount(ShoesCard, { target, props: { card: card({ table }) } });
    expect(text(target.querySelector(".khelp"))).toBe("You set the shoe for every kind of run.");
    expect(target.querySelectorAll(".kinds .kset")).toHaveLength(0);
    expect(target.querySelectorAll(".kinds .kshoe.own")).toHaveLength(0);
    expect(text(target)).not.toContain("traen's order is a convention");
  });

  it("an empty row says it has no shoe", () => {
    vi.stubGlobal("fetch", vi.fn());
    const table = TABLE.map((r) => (r.kind === "easy" ? row("easy", "Easy run", null) : r));
    app = mount(ShoesCard, { target, props: { card: card({ table }) } });
    expect(text(rowOf("Easy run").querySelector(".kshoe"))).toBe("No shoe");
  });

  it("sets a pin at once, sends it, and takes the answer's table", async () => {
    const answered = TABLE.map((r) => (r.kind === "long" ? { ...r, shoe: fast, set_by_you: true } : r));
    let answer;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { answer = resolve; })));
    app = mount(ShoesCard, { target, props: { card: card() } });
    const select = selectOf("Long run");
    select.value = "c";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    flushSync();
    expect(text(rowOf("Long run").querySelector(".kshoe"))).toBe("Fast pair"); // at once
    expect(text(rowOf("Long run"))).toContain("Set by you");
    const [url, init] = fetch.mock.calls[0];
    expect([url, init.method, JSON.parse(init.body)]).toEqual(["/api/shoes/kinds/long", "PUT", { shoe_id: "c" }]);
    answer(json(card({ table: answered })));
    await vi.waitFor(() => expect(rowOf("Long run").querySelector("select").value).toBe("c"));
  });

  it("goes back to traen's order", async () => {
    const answered = TABLE.map((r) => (r.kind === "fast_intervals" ? { ...r, set_by_you: false } : r));
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json(card({ table: answered })))));
    app = mount(ShoesCard, { target, props: { card: card() } });
    const select = selectOf("Fast intervals off the track");
    select.value = "";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    const [url, init] = fetch.mock.calls[0];
    expect([url, JSON.parse(init.body)]).toEqual(["/api/shoes/kinds/fast_intervals", { shoe_id: null }]);
    await vi.waitFor(() => expect(text(rowOf("Fast intervals off the track"))).not.toContain("Set by you"));
  });

  it("a pin taken but whose answer was cut off reads the shoes again", async () => {
    const answered = TABLE.map((r) => (r.kind === "long" ? { ...r, shoe: fast, set_by_you: true } : r));
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(new Response('{"shoes": [', { status: 200 }))
      .mockResolvedValueOnce(json(card({ table: answered }))));
    app = mount(ShoesCard, { target, props: { card: card() } });
    const select = selectOf("Long run");
    select.value = "c";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await vi.waitFor(() => expect(fetch.mock.calls[1]?.[0]).toBe("/api/shoes"));
    await vi.waitFor(() => expect(text(rowOf("Long run"))).toContain("Set by you"));
    expect(text(rowOf("Long run").querySelector(".kshoe"))).toBe("Fast pair");
  });

  it("takes a refused pin back and says why", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ detail: "That shoe is retired." }, 409))));
    app = mount(ShoesCard, { target, props: { card: card() } });
    const select = selectOf("Long run");
    select.value = "c";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await vi.waitFor(() => expect(text(rowOf("Long run").querySelector(".kerr"))).toBe("That shoe is retired."));
    expect(text(rowOf("Long run").querySelector(".kshoe"))).toBe("Grey pair");
    expect(text(rowOf("Long run"))).not.toContain("Set by you");
  });

  it("after a shoe is retired, marks the rows whose shoe changed", async () => {
    const after = TABLE.map((r) => (r.shoe?.id === "c"
      ? { ...r, shoe: grey, set_by_you: false, stand_in: "Stand-in: you have no active race shoe" } : r));
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      init?.method === "PATCH" ? json({ ...view(fast, { retired: true }), table: after })
        : json(card({ shoes: [view(soft), view(grey), view(fast, { retired: true })], table: after })),
    )));
    app = mount(ShoesCard, { target, props: { card: card() } });
    [...target.querySelectorAll("button.shead")].find((b) => b.textContent.includes("Fast pair")).click(); // retiring waits in the edit
    flushSync();
    target.querySelector('button[aria-label="Retire Fast pair"]').click();
    await vi.waitFor(() => expect(text(rowOf("Race or race-pace run"))).toContain("Changed: Fast pair retired"));
    expect(text(rowOf("Track session"))).toContain("Changed: Fast pair retired");
    expect(text(rowOf("Long run"))).not.toContain("Changed");
  });

  it("after a shoe is added, marks the rows whose shoe changed", async () => {
    const tempo = { id: "d", name: "Quick pair", shoe_type: "tempo", word: "tempo shoe", retired: false };
    const after = TABLE.map((r) => (r.kind === "tempo" ? { ...r, shoe: tempo, stand_in: null } : r));
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      init?.method === "POST" ? json({ ...view(tempo), table: after }, 201)
        : json(card({ shoes: [view(soft), view(grey), view(fast), view(tempo)], table: after })),
    )));
    app = mount(ShoesCard, { target, props: { card: card() } });
    button("Add a shoe").click();
    flushSync();
    const name = target.querySelector("form input[type=text]");
    name.value = "Quick pair";
    name.dispatchEvent(new Event("input", { bubbles: true }));
    flushSync();
    target.querySelector("form button[type=submit]").click();
    await vi.waitFor(() => expect(text(rowOf("Tempo, threshold or fartlek"))).toContain("Changed"));
    expect(text(rowOf("Long run"))).not.toContain("Changed");
  });

  it("shows no table while the athlete has no shoe", () => {
    vi.stubGlobal("fetch", vi.fn());
    app = mount(ShoesCard, { target, props: { card: card({ shoes: [], table: [] }) } });
    expect(target.querySelector(".ktitle")).toBeNull();
  });
});
