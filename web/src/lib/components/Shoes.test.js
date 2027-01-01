import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, tick, unmount } from "svelte";
import Shoes from "./Shoes.svelte";
import { resetShoeWrites } from "../shoes.svelte.js";
import { json } from "../testing.js";

// Profile's shoes as the snapshot carries them (traen/schemas/shoes.py ShoesCard).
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
// A shoe's row: one control that opens its edit, named "Edit <shoe>" first for a screen reader.
const shoeRow = (name) => [...target.querySelectorAll("button.shead")].find((b) => text(b).startsWith(`Edit ${name} `));
function type(input, value) {
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

/** The shoes, their row opened by a tap. */
function show(card) {
  app = mount(Shoes, { target, props: { card } });
  flushSync();
  target.querySelector("li > button").click();
  flushSync();
}

// The sketch the owner approved (2027-01-01): the shoes are a row of Profile's Equipment that opens in place.
describe("Profile's Shoes row", () => {
  const row = () => target.querySelector("li > button");
  const opened = () => document.getElementById(row().getAttribute("aria-controls"));

  it("names the shoes in use and says a warning while shut, and keeps what it opens to", async () => {
    vi.stubGlobal("fetch", vi.fn());
    app = mount(Shoes, { target, props: { card: card() } });
    flushSync();
    expect([text(row()), row().getAttribute("aria-expanded"), opened().hidden]).toEqual(["Shoes Soft pair, Grey pair", "false", true]);
    expect([...target.querySelectorAll("li > .warned .warn")].map(text)).toEqual(["Soft pair has reached 800 km, the limit you set."]);
    row().click();
    flushSync();
    // Open, each shoe says it all itself.
    expect([text(row()), row().getAttribute("aria-expanded"), opened().hidden]).toEqual(["Shoes", "true", false]);
    expect(target.querySelector(".warned")).toBeNull();
    button("Retired shoes (1)").click();
    flushSync();
    row().click();
    row().click();
    flushSync();
    expect(button("Retired shoes (1)").getAttribute("aria-expanded")).toBe("true");
  });

  it("with no shoe says so, and with a page that has no shoes says they could not be read", async () => {
    app = mount(Shoes, { target, props: { card: card({ shoes: [] }) } });
    flushSync();
    expect(text(row())).toBe("Shoes None yet");
    await unmount(app);
    app = mount(Shoes, { target, props: {} });
    flushSync();
    expect([text(), row()]).toEqual(["Your shoes could not be read with this page. Pull to refresh.", null]);
  });

  it("lists each active shoe with whole km, its runs and its warning, and no delete control", () => {
    vi.stubGlobal("fetch", vi.fn());
    show(card());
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
    expect([...target.querySelectorAll("button")].some((b) => /delete|remove/i.test(text(b)))).toBe(false);
    expect(fetch).not.toHaveBeenCalled(); // nothing is read on a first load
  });

  it("names a shoe's limit until it is reached, and then only the warning says it", () => {
    vi.stubGlobal("fetch", vi.fn());
    show({ ...card(), shoes: [
      shoe({ id: "a", km: 612, runs: 3, no_distance_runs: 0, warning: null }),
      shoe({ id: "e", name: "Old pair", km: 812, runs: 9, no_distance_runs: 0 }),
    ] });
    const rows = [...target.querySelectorAll(".shoes")[0].querySelectorAll(".shoe")];
    expect(rows.map((r) => text(r.querySelector(".counts")))).toEqual(["3 runs · warn at 800 km", "9 runs"]);
    expect(rows.map((r) => !!r.querySelector(".warn"))).toEqual([false, true]);
  });

  // "0 runs" beside a shoe's 812 km (its distance already run) read as a contradiction: what is absent is not
  // drawn (the critic of round 28; DESIGN.md principle 7), and a line with nothing to say is left out.
  it("draws no count of none, and no counts line with nothing in it", () => {
    vi.stubGlobal("fetch", vi.fn());
    show({ ...card(), shoes: [
      shoe({ id: "a", km: 812, runs: 0, no_distance_runs: 0 }),
      shoe({ id: "f", name: "New pair", km: 0, runs: 0, no_distance_runs: 0, warn_at_km: 700, warning: null }),
    ] });
    const rows = [...target.querySelectorAll(".shoes")[0].querySelectorAll(".shoe")];
    expect(rows.map((r) => r.querySelector(".counts") && text(r.querySelector(".counts")))).toEqual([null, "warn at 700 km"]);
    expect(text(target)).not.toContain("0 runs");
  });

  // A row of Edit and Make first choice stood under every shoe (the audit of 12-03): the row itself opens the
  // edit, as a kind's row opens its choice, and the edit holds the first choice and retiring, which closes it.
  it("opens a shoe's edit from its row, the row's one control, and retires the shoe from there", async () => {
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      init?.method === "PATCH" ? json(shoe({ retired: true })) : json(card()),
    )));
    show(card());
    const row = target.querySelectorAll(".shoes")[0].querySelector(".shoe");
    const head = shoeRow("Soft pair");
    expect([row.querySelectorAll("button").length, head.getAttribute("aria-expanded")]).toEqual([1, "false"]);
    head.click();
    flushSync();
    const form = row.querySelector("form");
    expect([head.getAttribute("aria-expanded"), form?.id]).toEqual(["true", head.getAttribute("aria-controls")]);
    head.click();
    flushSync();
    expect(row.querySelector("form")).toBeNull();
    head.click();
    flushSync();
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
    show(card());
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
    show(card());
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
    show(card());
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

  it("marks a first choice from the edit at once and takes it back, with the reason, when refused", async () => {
    let answer;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { answer = resolve; })));
    show(card({ shoes: [
      shoe({ warning: null, warn_at_km: null }),
      shoe({ id: "b", name: "Easy pair", first_choice: true, warning: null, warn_at_km: null }),
    ] }));
    shoeRow("Soft pair").click();
    flushSync();
    const check = target.querySelector("form input[type=checkbox]");
    expect(check.checked).toBe(false);
    check.click();
    flushSync();
    target.querySelector("form button[type=submit]").click();
    flushSync();
    expect(JSON.parse(fetch.mock.calls[0][1].body).first_choice).toBe(true);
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
    show(card());
    shoeRow("Soft pair").click();
    flushSync();
    const form = target.querySelector("form");
    const [name, starting, warn] = form.querySelectorAll("input");
    expect([name.value, starting.value, warn.value]).toEqual(["Soft pair", "812", "800"]);
    expect(form.querySelector("input[type=checkbox]").checked).toBe(false);
    type(warn, "");
    flushSync();
    form.querySelector("button[type=submit]").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([, i]) => i?.method === "PATCH")).toBe(true));
    const [url, init] = fetch.mock.calls.find(([, i]) => i?.method === "PATCH");
    expect(url).toBe("/api/shoes/a");
    expect(JSON.parse(init.body)).toEqual({ name: "Soft pair", shoe_type: "max_cushion", starting_km: 812, warn_at_km: null,
                                            first_choice: false });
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
    show(card());
    expect(text(target.querySelector(".nofoot .line"))).toBe("23 km in runs with no shoe (3 runs)");
    expect(text(target.querySelector(".doubles"))).toBe("1 run may be counted twice: a run you reported "
      + "yourself overlaps a watch recording of the same sport, and only the recording counts here. If they "
      + "were two runs, tell your Claude.");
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
    show(card());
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
    show(card());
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
    show(card({ shoes: [], unassigned_km: 0, unassigned_runs: 0,
                                                             possible_double_runs: 0 }));
    expect(text(target.querySelector(".quiet"))).toBe(
      "No shoes yet. Add the shoes you run in; a run's distance counts on its shoe from the day you add it.");
    expect(button("Add a shoe")).toBeTruthy();
  });
});
