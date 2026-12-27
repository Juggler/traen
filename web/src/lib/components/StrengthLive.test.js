// The log one set at a time (StrengthLive), over the list whose log it is.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import StrengthLive from "./StrengthLive.svelte";
import StrengthSetTable from "./StrengthSetTable.svelte";
import { interactions } from "../interactions.svelte.js";
import { readPlace } from "../strengthPlace.js";

const row = (item, set, given = {}) => ({
  block_index: 0, item_index: item, set_index: set, title: ["Back squat", "Pull-up", "Bench press"][item], program_exercise_id: `x${item}`,
  prescription_id: `p${item}`, mode: "reps", target_reps_min: 5, target_reps_max: 5, target_load_min: 80, target_load_max: 80,
  load_unit: "kg", load_semantics: "external", side: "bilateral", outcome: "pending", actual: null, required: true, ...given,
});
const start = (set_index, reps, load) => ({ set_index, reps, seconds: null, load });
const BODY = { target_load_min: null, target_load_max: null, load_unit: "bodyweight", load_semantics: "bodyweight" };
/** Two sets of squats with 150 s of rest, a pull-up, and an optional bench press. */
const session = () => ({
  id: "s_live000042", title: "Strength A - squat (28 min)", duration_min: 28, status: "today", execution: null,
  structure: { kind: "strength", blocks: [{ block_type: "main", title: "Main", items: [
    { kind: "exercise", title: "Back squat", rest_seconds: 150, rep_max: true, sets: [row(0, 1), row(0, 2)], starts: [start(1, 5, 80), start(2, 5, 80)] },
    { kind: "exercise", title: "Pull-up", rest_seconds: 90, sets: [row(1, 1, BODY)], starts: [start(1, 5, null)] },
    { kind: "exercise", title: "Bench press", priority: "nice_to_have", sets: [row(2, 1, { required: false })], starts: [start(1, 5, 80)] },
  ] }] },
});

let list;
let view;
let log = null;
let closed;
let at;

const live = () => document.querySelector("[role=dialog]");
const heading = () => live().querySelector("section h2").textContent;
const button = (name) => [...live().querySelectorAll("button")].find((b) => name.test(b.getAttribute("aria-label") ?? b.textContent.trim()));
/** A tap, `after` ms from the last one. */
const tap = (name, after = 1000) => {
  at += after;
  vi.setSystemTime(at);
  button(name).click();
  flushSync();
};
const field = (label) => [...live().querySelectorAll(".stepper")].find((s) => s.textContent.includes(label)).querySelector("input");
const type = (element, value) => { element.value = value; element.dispatchEvent(new Event("input", { bubbles: true })); flushSync(); };
const done = () => log.draft.rows.map((one) => [one.status, one.actual_reps, one.actual_load]);

function open(given = session()) {
  list = mount(StrengthSetTable, { target: document.querySelector("#list"), props: {
    session: given, get log() { return log; }, set log(value) { log = value; } } });
  flushSync();
  closed = vi.fn();
  view = mount(StrengthLive, { target: document.querySelector("#view"), props: { session: given, log, onclose: closed } });
  flushSync();
}
async function close() {
  if (view) await unmount(view);
  if (list) await unmount(list);
  view = list = null;
  log = null;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval", "setTimeout", "clearTimeout"] });
  at = Date.UTC(2026, 9, 7, 16);
  vi.setSystemTime(at);
  document.body.innerHTML = '<div id="list"></div><div id="view"></div>';
  localStorage.clear();
  Object.assign(interactions, { strengthRestored: {}, completions: {}, timers: {}, strengthSavedAt: {}, writeErrors: {} });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ completed: true, activity: { restored_sets: null, duration_minutes: 28 } }))));
});
afterEach(async () => {
  await close();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a set", () => {
  it("done as planned is one tap, and its rest counts down into the next", () => {
    open();
    expect(heading()).toBe("Back squat");
    expect(live().textContent).toContain("Plan: 5 reps · 80 kg");
    tap(/^Log 80 kg × 5$/);
    expect(done()[0]).toEqual(["as_prescribed", null, null]);
    expect(heading()).toBe("Rest");
    expect(live().querySelector(".count").textContent).toBe("2:30");
    expect(live().querySelector(".next").textContent).toContain("Set 2 of 2 · 80 kg × 5");
    vi.advanceTimersByTime(105_000);
    flushSync();
    expect(live().querySelector(".count").textContent).toBe("0:45");
    vi.advanceTimersByTime(45_500);
    flushSync();
    expect(heading()).toBe("Back squat"); // it ends by itself
    expect(live().textContent).toContain("Set 2 of 2");
  });

  it("a rep short is two taps, and the next still proposes the plan", () => {
    open();
    tap(/One rep less/);
    tap(/^Log 80 kg × 4$/);
    expect(done()[0]).toEqual(["done", 4, 80]);
    tap(/Skip rest/);
    expect(field("Reps").value).toBe("5");
  });

  it("tapped twice is logged once: the second tap is the same one, not the next set or its rest", () => {
    open();
    tap(/^Log 80/);
    tap(/Skip rest/, 200);
    expect(heading()).toBe("Rest");
    tap(/Skip rest/);
    tap(/^Log 80/);
    expect(done().map(([status]) => status)).toEqual(["as_prescribed", "as_prescribed", "pending", "pending"]);
  });

  it("carries a changed load on, takes a comma, and steps by what is on the bar", () => {
    open();
    type(field("Load"), "77,5");
    tap(/^Log 77.5 kg × 5$/);
    tap(/Skip rest/);
    expect(field("Load").value).toBe("77.5");
    tap(/More load/);
    expect(field("Load").value).toBe("80");
  });

  it("without its reps says what it needs and takes the cursor there; its button is never dead", () => {
    open();
    type(field("Reps"), "");
    tap(/^Log set$/);
    expect(done()[0][0]).toBe("pending");
    expect(live().querySelector("[role=alert]").textContent).toBe("How many reps did you do?");
    expect(document.activeElement).toBe(field("Reps"));
  });

  it("skipped starts no rest", () => {
    open();
    tap(/^Skip set$/);
    expect(done()[0][0]).toBe("skipped");
    expect(heading()).toBe("Back squat");
    expect(live().querySelector(".receipt").textContent).toContain("Skipped");
  });
});

describe("a tap taken back", () => {
  it("puts the set on the form as it was logged, and ends its rest", () => {
    open();
    tap(/One rep less/);
    tap(/^Log/);
    tap(/^Undo$/);
    expect(done()[0]).toEqual(["pending", null, null]);
    expect(heading()).toBe("Back squat");
    expect(field("Reps").value).toBe("4");
    expect(live().querySelector(".receipt")).toBeNull();
  });

  it("works after a reload in the middle of the rest, which goes on from the clock", async () => {
    open();
    tap(/^Log/);
    await close();
    at += 45_000;
    vi.setSystemTime(at);
    // The page is read again: the set is on the server by now.
    const again = session();
    again.structure.blocks[0].items[0].sets[0].actual = { ...row(0, 1), status: "as_prescribed", actual_reps: null, actual_load: null };
    open(again);
    expect(heading()).toBe("Rest");
    expect(live().querySelector(".count").textContent).toBe("1:45");
    tap(/^Undo$/);
    expect(done()[0][0]).toBe("pending");
  });

  it("of a skipped exercise takes all of its sets back", () => {
    open();
    tap(/^Skip exercise$/);
    expect(done().map(([status]) => status)).toEqual(["skipped", "skipped", "pending", "pending"]);
    expect(live().querySelector(".receipt").textContent).toContain("Skipped 2 sets");
    tap(/^Undo$/);
    expect(done().every(([status]) => status === "pending")).toBe(true);
  });
});

describe("a set already logged", () => {
  it("keeps what it holds until the correction is saved, and starts no rest", () => {
    open();
    tap(/^Log/);
    tap(/^All sets$/);
    [...document.querySelectorAll("button.pick")][0].click();
    flushSync();
    type(field("Reps"), "3");
    expect(done()[0]).toEqual(["as_prescribed", null, null]);
    tap(/^Leave it as it was$/);
    expect(done()[0]).toEqual(["as_prescribed", null, null]);
    tap(/^All sets$/);
    [...document.querySelectorAll("button.pick")][0].click();
    flushSync();
    type(field("Reps"), "3");
    const until = log.rest?.until;
    tap(/^Save 80 kg × 3$/);
    expect(done()[0]).toEqual(["done", 3, 80]);
    expect(log.rest?.until).toBe(until);
  });
});

describe("the end", () => {
  const required = () => { tap(/^Log/); tap(/Skip rest/); tap(/^Log/); tap(/Skip rest/); tap(/^Log 5 reps$/); };

  it("asks the last heavy set's reps left in its receipt", () => {
    open();
    tap(/^Log/);
    expect(live().querySelector(".left")).toBeNull();
    tap(/Skip rest/);
    tap(/^Log/);
    tap(/^2$/);
    expect(log.draft.rows[1].effort).toEqual({ mode: "rir", value: 2 });
  });

  it("comes with the required sets: the optional ones are offered, never next by themselves", () => {
    open();
    required();
    expect(heading()).toBe("All required sets done");
    expect(live().querySelector(".gap").textContent.replace(/\s+/g, " ")).toBe("Bench press 1 set not done, optional");
    tap(/^Start bench press, optional$/);
    if (heading() === "Rest") tap(/Skip rest/);
    expect(heading()).toBe("Bench press");
    tap(/^Log/);
    expect(heading()).toBe("All required sets done");
    expect(live().querySelector(".gap")).toBeNull();
  });

  it("finishing early logs nothing that was not done, stops the clock and saves its total", async () => {
    interactions.timers = { s_live000042: { running: true, elapsed_seconds: 600, received_at: at } };
    open();
    tap(/^Log/);
    tap(/^All sets$/);
    [...document.querySelectorAll("[role=dialog] button")].findLast((b) => b.textContent.trim() === "Finish the session").click();
    flushSync();
    expect(heading()).toBe("Finish here?");
    expect(button(/^Go on with back squat$/)).toBeTruthy();
    fetch.mockImplementation(async (url) => new Response(JSON.stringify(String(url).includes("/timer")
      ? { running: false, elapsed_seconds: 900 } : { completed: true, activity: { restored_sets: null, duration_minutes: 15 } })));
    fetch.mockClear();
    tap(/^Finish session$/);
    await vi.waitFor(() => expect(closed).toHaveBeenCalledOnce());
    const last = JSON.parse(fetch.mock.calls.at(-1)[1].body).strength;
    expect(last.sets.map((one) => [one.set_index, one.status])).toEqual([[1, "as_prescribed"]]);
    expect(last.duration_minutes).toBe(15);
  });

  it("with nothing logged leaves no session behind: its clock goes, on the athlete's word", () => {
    vi.stubGlobal("confirm", () => true);
    interactions.timers = { s_live000042: { running: true, elapsed_seconds: 20, received_at: at } };
    open();
    log.reviewing = true;
    flushSync();
    expect(heading()).toBe("Nothing logged yet");
    tap(/^Leave without logging$/);
    expect(interactions.timers.s_live000042).toBeUndefined();
    expect(closed).toHaveBeenCalledOnce();
    expect(fetch.mock.calls.every(([url]) => String(url).includes("/timer"))).toBe(true);
  });
});

// The independent review of 2026-12-27, each on what it lost or logged.
describe("the log behind it", () => {
  const ID = "s_live000042";
  const running = (seconds) => ({ [ID]: { running: true, elapsed_seconds: seconds, received_at: at } });
  const saves = () => fetch.mock.calls.filter(([url]) => String(url).endsWith("/completion")).map(([, init]) => JSON.parse(init.body));
  const saved = () => new Response(JSON.stringify({ completed: true, activity: { restored_sets: null, duration_minutes: 28 } }));
  const inList = (label) => { document.querySelector(`#list button[aria-label="${label}"]`).click(); flushSync(); };
  const later = async (ms) => { await vi.advanceTimersByTimeAsync(ms); at = Date.now(); flushSync(); };

  it("keeps a set logged while an earlier save is on its way, should its own not get through", async () => {
    open();
    let land;
    fetch.mockImplementationOnce(() => new Promise((resolve) => { land = resolve; }));
    fetch.mockImplementation(() => Promise.reject(new TypeError("offline")));
    tap(/^Log/);
    await later(700); // the first save is on its way
    tap(/Skip rest/);
    tap(/^Log/);
    land(saved());
    await later(3000);
    expect(log.saveState).toBe("error");
    expect(readPlace(ID).unsent.sets.map((one) => one.set_index)).toEqual([1, 2]);
  });

  it("keeps what Log all logged until the server holds it", async () => {
    open();
    fetch.mockImplementationOnce(async () => saved());
    fetch.mockImplementation(() => Promise.reject(new TypeError("offline")));
    void log.logAll();
    await later(3000);
    expect(readPlace(ID).unsent.sets).toHaveLength(3);
  });

  it("its only set undone, the session is not done: nothing is sent, or the mark is taken back", async () => {
    open();
    tap(/^Log/);
    tap(/^Undo$/, 100);
    await later(3000);
    expect(saves()).toEqual([]);
    tap(/^Log/);
    await later(3000);
    tap(/^Undo$/);
    await later(3000);
    expect(saves().map((one) => [one.completed, one.strength?.sets.length])).toEqual([[true, 1], [true, 0], [false, undefined]]);
    expect(log.marked).toBe(false);
  });

  it("a clock left running ends at the last set done, in either view, and not at a skip", async () => {
    interactions.timers = running(0);
    open();
    tap(/^Log/);
    await later(20 * 60_000);
    inList("Set 2 as prescribed");
    await later(60_000);
    log.skip(log.draft.rows[2]);
    flushSync();
    expect(log.draft.duration_minutes).toBe(21);
    await later(2 * 3600_000);
    expect(log.draft.duration_minutes).toBe(20);
  });

  it("a set logged after the session was finished starts its clock again", () => {
    interactions.timers = { [ID]: { running: false, elapsed_seconds: 1200, received_at: at } };
    open();
    tap(/^Log/);
    expect(fetch.mock.calls.map(([url]) => String(url))).toEqual([expect.stringContaining("/timer/start")]);
  });

  it("the review stays while the finish is saved, so no set's button comes under the thumb", async () => {
    open();
    tap(/^Log/);
    log.reviewing = true;
    flushSync();
    fetch.mockImplementation(() => Promise.reject(new TypeError("offline")));
    tap(/^Finish session$/);
    expect(heading()).toBe("Finish here?");
    await later(3000);
    expect(heading()).toBe("Finish here?");
    expect(live().textContent).toContain("Waiting to sync");
    expect(closed).not.toHaveBeenCalled();
  });

  it("a clock that did not start can be started from the view", async () => {
    open();
    fetch.mockImplementation(async () => new Response("{}", { status: 500 }));
    await log.startClock();
    flushSync();
    fetch.mockClear();
    tap(/^Start the clock$/);
    expect(String(fetch.mock.calls[0][0])).toContain("/timer/start");
  });
});
