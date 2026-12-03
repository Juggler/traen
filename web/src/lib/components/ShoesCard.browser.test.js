import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, tick, unmount } from "svelte";
import ShoesCard from "./ShoesCard.svelte";
import { resetShoeWrites } from "../shoes.svelte.js";
import { json } from "../testing.js";

// Profile's card as the snapshot carries it (traen/schemas/shoes.py ShoesCard).
const TYPES = [
  ["race", "race shoe", "Plated race shoe: races and race-pace work."],
  ["track_spikes", "track spikes", "Track sessions only."],
  ["tempo", "tempo shoe", "Light trainer: tempo, threshold, fartlek and fast intervals off the track."],
  ["daily", "daily shoe", "General aerobic, long and hill runs."],
  ["max_cushion", "max-cushion shoe", "Easy and recovery runs."],
  ["trail", "trail shoe", "Off-road terrain."],
  ["other", "other shoe", "Picked for you only for a test you last ran in it."],
].map(([shoe_type, word, line]) => ({ shoe_type, word, line }));
const shoe = (over) => ({
  id: "a", name: "Soft pair", shoe_type: "max_cushion", starting_km: 812, warn_at_km: 800, first_choice: false,
  counts_from: "2026-10-12", retired: false, km: 821.7, runs: 3, no_distance_runs: 1,
  warning: "Soft pair has reached 800 km, the limit you set.", ...over,
});
const card = (over = {}) => ({
  shoes: [
    shoe(),
    shoe({ id: "b", name: "Grey pair", shoe_type: "daily", starting_km: 320, warn_at_km: null, first_choice: true,
           km: 352.4, runs: 4, no_distance_runs: 0, warning: null }),
    shoe({ id: "c", name: "Old racer", shoe_type: "race", retired: true, warn_at_km: null, km: 640, runs: 12,
           no_distance_runs: 0, warning: null }),
  ],
  unassigned_km: 23.4, unassigned_runs: 3, unassigned_no_distance_runs: 0, possible_double_runs: 1, types: TYPES,
  ...over,
});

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
const button = (label) => [...target.querySelectorAll("button")].find((b) => text(b) === label);
function type(input, value) {
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

describe("Profile's Shoes card", () => {
  it("lists each active shoe with whole km, its runs and its warning, and no delete control", () => {
    vi.stubGlobal("fetch", vi.fn());
    app = mount(ShoesCard, { target, props: { card: card() } });
    const rows = [...target.querySelectorAll(".shoes")[0].querySelectorAll(".shoe")];
    expect(rows.map((r) => text(r.querySelector(".name")))).toEqual(["Soft pair", "Grey pair"]);
    expect(text(rows[0].querySelector(".km"))).toBe("821km");
    // The warning says the limit, so the line above it does not say it again (the audit of 12-03).
    expect(text(rows[0].querySelector(".counts"))).toBe("3 runs · 1 with no distance, counted as 0 km");
    expect(text(rows[0].querySelector(".warn"))).toBe("Soft pair has reached 800 km, the limit you set.");
    // A neutral marker, never the hazard triangle (the science post-review of #799).
    expect(rows[0].querySelector(".warn svg").innerHTML).not.toContain("M12 4 2.5 20h19z");
    expect(rows[0].querySelector(".warn svg path")).not.toBeNull();
    expect(text(rows[1].querySelector(".meta"))).toBe("Daily shoe · First choice");
    // The card carries its own title (DESIGN.md, principle 5), and no line restates what its figures say.
    expect(target.querySelector("section.card > .sh h2").textContent).toBe("Shoes");
    expect(text(target)).not.toContain("How far each of your running shoes has run.");
    expect([...target.querySelectorAll("button")].some((b) => /delete|remove/i.test(text(b)))).toBe(false);
    expect(fetch).not.toHaveBeenCalled(); // nothing is read on a first load
  });

  it("names a shoe's limit until it is reached, and then only the warning says it", () => {
    vi.stubGlobal("fetch", vi.fn());
    app = mount(ShoesCard, { target, props: { card: { ...card(), shoes: [
      shoe({ id: "a", km: 612, runs: 3, no_distance_runs: 0, warning: null }),
      shoe({ id: "e", name: "Old pair", km: 812, runs: 9, no_distance_runs: 0 }),
    ] } } });
    const rows = [...target.querySelectorAll(".shoes")[0].querySelectorAll(".shoe")];
    expect(rows.map((r) => text(r.querySelector(".counts")))).toEqual(["3 runs · warn at 800 km", "9 runs"]);
    expect(rows.map((r) => !!r.querySelector(".warn"))).toEqual([false, true]);
  });

  // Three buttons wrapped on a phone (round 25): a shoe's row offers Edit and the first choice, and retiring,
  // the rarer change, waits in the edit, which closes once it lands.
  it("retires a shoe from its edit, and its row offers no Retire of its own", async () => {
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      init?.method === "PATCH" ? json(shoe({ retired: true })) : json(card()),
    )));
    app = mount(ShoesCard, { target, props: { card: card() } });
    const row = target.querySelectorAll(".shoes")[0].querySelector(".shoe");
    expect([...row.querySelectorAll("button")].map(text)).toEqual(["Edit", "Make first choice"]);
    button("Edit").click();
    flushSync();
    expect(row.querySelector("form")).not.toBeNull();
    row.querySelector('button[aria-label="Retire Soft pair"]').click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    const [url, init] = fetch.mock.calls[0];
    expect([url, init.method, JSON.parse(init.body)]).toEqual(["/api/shoes/a", "PATCH", { retired: true }]);
    await vi.waitFor(() => expect(target.querySelector("form")).toBeNull());
  });

  it("keeps the retired shoes apart and folded, and brings one back", async () => {
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      init?.method === "PATCH" ? json(shoe({ id: "c", retired: false })) : json(card()),
    )));
    app = mount(ShoesCard, { target, props: { card: card() } });
    const fold = button("Retired shoes (1)");
    const list = target.querySelector(`#${fold.getAttribute("aria-controls")}`);
    expect([fold.getAttribute("aria-expanded"), list.hidden]).toEqual(["false", true]);
    fold.click();
    flushSync();
    expect([fold.getAttribute("aria-expanded"), list.hidden]).toEqual(["true", false]);
    button("Bring back").click();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    const [url, init] = fetch.mock.calls[0];
    expect([url, init.method, JSON.parse(init.body)]).toEqual(["/api/shoes/c", "PATCH", { retired: false }]);
  });

  it("opens the add form with warn-at empty, saying traen suggests no number, and sends null", async () => {
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      init?.method === "POST" ? json(shoe({ id: "d", name: "Track pair" }), 201) : json(card()),
    )));
    app = mount(ShoesCard, { target, props: { card: card() } });
    button("Add a shoe").click();
    flushSync();
    const form = target.querySelector("form");
    const [name, starting, warn] = form.querySelectorAll("input:not([type=checkbox])");
    expect(warn.value).toBe("");
    expect(text(form)).toContain("Optional. traen suggests no number.");
    // The seven types, each with its one line.
    const select = form.querySelector("select");
    expect(select.options).toHaveLength(7);
    select.value = "track_spikes";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    flushSync();
    expect(text(form.querySelector(".help"))).toBe("Track sessions only.");
    type(name, "Track pair");
    type(starting, "42.5");
    flushSync();
    form.querySelector("button[type=submit]").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([, i]) => i?.method === "POST")).toBe(true));
    const [, init] = fetch.mock.calls.find(([, i]) => i?.method === "POST");
    expect(JSON.parse(init.body)).toEqual({ name: "Track pair", shoe_type: "track_spikes", starting_km: 42.5,
                                            warn_at_km: null, first_choice: false });
    await vi.waitFor(() => expect(target.querySelector("form")).toBeNull());
  });

  it("refuses a fractional warn-at before sending it", async () => {
    vi.stubGlobal("fetch", vi.fn());
    app = mount(ShoesCard, { target, props: { card: card() } });
    button("Add a shoe").click();
    flushSync();
    const form = target.querySelector("form");
    const [name, , warn] = form.querySelectorAll("input:not([type=checkbox])");
    type(name, "Grey pair");
    type(warn, "499.6");
    flushSync();
    form.querySelector("button[type=submit]").click();
    await tick();
    expect(text(form.querySelector(".err"))).toBe("Warn at is a whole number of km, or empty.");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("marks a first choice at once and takes it back, with the reason, when refused", async () => {
    let answer;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { answer = resolve; })));
    app = mount(ShoesCard, { target, props: { card: card({ shoes: [
      shoe({ warning: null, warn_at_km: null }),
      shoe({ id: "b", name: "Easy pair", first_choice: true, warning: null, warn_at_km: null }),
    ] }) } });
    button("Make first choice").click();
    flushSync();
    const metas = () => [...target.querySelectorAll(".meta")].map((m) => text(m));
    expect(metas()).toEqual(["Max-cushion shoe · First choice", "Max-cushion shoe"]);
    answer(json({ detail: "You have no such shoe." }, 404));
    await vi.waitFor(() => expect(text(target.querySelector(".err"))).toBe("You have no such shoe."));
    expect(metas()).toEqual(["Max-cushion shoe", "Max-cushion shoe · First choice"]);
  });

  it("edits a shoe in place: the form holds its values and clears the limit with null", async () => {
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      init?.method === "PATCH" ? json(shoe({ warn_at_km: null, warning: null })) : json(card()),
    )));
    app = mount(ShoesCard, { target, props: { card: card() } });
    target.querySelector('button[aria-label="Edit Soft pair"]').click();
    flushSync();
    const form = target.querySelector("form");
    const [name, starting, warn] = form.querySelectorAll("input");
    expect([name.value, starting.value, warn.value]).toEqual(["Soft pair", "812", "800"]);
    expect(form.querySelector("input[type=checkbox]")).toBeNull();
    type(warn, "");
    flushSync();
    form.querySelector("button[type=submit]").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([, i]) => i?.method === "PATCH")).toBe(true));
    const [url, init] = fetch.mock.calls.find(([, i]) => i?.method === "PATCH");
    expect(url).toBe("/api/shoes/a");
    expect(JSON.parse(init.body)).toEqual({ name: "Soft pair", shoe_type: "max_cushion", starting_km: 812, warn_at_km: null });
  });

  it("shows the km in runs with no shoe and reads those runs only when asked, to put a shoe on each", async () => {
    const runs = { runs: [
      { activity_key: "7300009001", day: "2026-10-13", title: "Morning run", distance_km: 9.0 },
      { activity_key: "7300009002", day: "2026-10-12", title: null, distance_km: null },
    ], options: [
      { id: "a", name: "Soft pair", shoe_type: "max_cushion", word: "max-cushion shoe", retired: false },
      { id: "c", name: "Old racer", shoe_type: "race", word: "race shoe", retired: true },
    ] };
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      url === "/api/shoes/unassigned" ? json(runs)
        : init?.method === "PUT" ? json({ activity_key: "7300009001", shoe_id: "c" }) : json(card()),
    )));
    app = mount(ShoesCard, { target, props: { card: card() } });
    expect(text(target.querySelector(".nofoot .line"))).toBe("23 km in runs with no shoe (3 runs)");
    expect(text(target.querySelector(".doubles"))).toBe("1 run may be counted twice: a run you reported "
      + "yourself is kept beside a watch recording of the same sport it overlaps. Only the recording counts "
      + "here until you confirm the two are separate runs (tell your Claude they are separate).");
    expect(fetch).not.toHaveBeenCalled();

    button("Show the runs and put a shoe on each").click();
    await vi.waitFor(() => expect(target.querySelectorAll(".run")).toHaveLength(2));
    expect(fetch.mock.calls[0][0]).toBe("/api/shoes/unassigned");
    const first = target.querySelector(".run");
    expect(text(first.querySelector(".runlink"))).toBe("Tue 13 Oct Morning run 9.0 km");
    expect(text(target.querySelectorAll(".run")[1].querySelector(".rkm"))).toBe("No distance");
    const select = first.querySelector("select");
    expect(select.getAttribute("aria-label")).toBe("Shoe for the run on Tue 13 Oct");
    select.value = "c";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    flushSync();
    expect(target.querySelectorAll(".run")).toHaveLength(1); // at once
    const [url, init] = fetch.mock.calls.find(([, i]) => i?.method === "PUT");
    expect([url, JSON.parse(init.body)]).toEqual(["/api/activities/7300009001/shoe", { shoe_id: "c" }]);
  });

  it("offers a retry when the runs with no shoe cannot be read", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ detail: "boom" }, 500))));
    app = mount(ShoesCard, { target, props: { card: card() } });
    button("Show the runs and put a shoe on each").click();
    await vi.waitFor(() => expect(button("Try again")).toBeTruthy());
    const error = target.querySelector("[role=alert]");
    expect(text(error.querySelector("h2"))).toBe("Couldn’t load the runs with no shoe");
    expect(text(error)).toContain("boom");
    expect(text(error)).toContain("The server didn’t answer as it should");  // a 500 is not the connection
  });

  it("reads the open runs again after a shoe is added, so their shoe controls offer it", async () => {
    let options = [{ id: "a", name: "Soft pair", shoe_type: "max_cushion", word: "max-cushion shoe", retired: false }];
    const runs = () => ({ runs: [{ activity_key: "7300009001", day: "2026-10-13", title: "Morning run", distance_km: 9 }],
                          options });
    vi.stubGlobal("fetch", vi.fn((url, init) => {
      if (url === "/api/shoes/unassigned") return Promise.resolve(json(runs()));
      if (init?.method === "POST") {
        options = [...options, { id: "d", name: "Track pair", shoe_type: "track_spikes", word: "track spikes", retired: false }];
        return Promise.resolve(json(shoe({ id: "d", name: "Track pair" }), 201));
      }
      return Promise.resolve(json(card()));
    }));
    app = mount(ShoesCard, { target, props: { card: card() } });
    button("Show the runs and put a shoe on each").click();
    await vi.waitFor(() => expect(target.querySelectorAll(".run")).toHaveLength(1));
    const offered = () => [...target.querySelectorAll(".run option")].map((o) => o.textContent);
    expect(offered()).toEqual(["Pick a shoe", "Soft pair (max-cushion shoe)"]);

    button("Add a shoe").click();
    flushSync();
    const form = target.querySelector("form");
    type(form.querySelector("input[type=text]"), "Track pair");
    flushSync();
    form.querySelector("button[type=submit]").click();
    await vi.waitFor(() => expect(offered()).toContain("Track pair (track spikes)"));
  });

  it("says so when the page carries no shoes, and invites the first one", () => {
    app = mount(ShoesCard, { target, props: { card: card({ shoes: [], unassigned_km: 0, unassigned_runs: 0,
                                                             possible_double_runs: 0 }) } });
    expect(text(target.querySelector(".quiet"))).toBe(
      "No shoes yet. Add the shoes you run in; a run's distance counts on its shoe from the day you add it.");
    expect(button("Add a shoe")).toBeTruthy();
  });
});
