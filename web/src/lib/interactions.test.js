import { beforeEach, describe, expect, it, vi } from "vitest";

const fetchJson = vi.fn();
vi.mock("./api.js", () => ({ fetchJson: (...args) => fetchJson(...args), setUnauthorizedHandler: vi.fn() }));
const {
  addComment, completionsFor, interactions, loadInteractions, loadSessionReport, pageReadStamp, saveSessionReport,
  saveStrengthCompletion, sessionReports, settleStrengthLog, startSessionTimer, stopSessionTimer, takeRestoredSets,
  toggleCompletion, discardSessionTimer,
} = await import("./interactions.svelte.js");
const { auth } = await import("./auth.svelte.js");
const { inbox } = await import("./inbox.svelte.js");

beforeEach(() => { fetchJson.mockReset(); });

it("does not publish a state response fetched for a signed-out account", async () => {
  let resolve;
  fetchJson.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
  interactions.comments = {};
  const pending = loadInteractions();
  auth.version += 1;
  resolve({ comments: { private_session: ["Old account"] } });
  expect(await pending).toBe(false);
  expect(interactions.comments).toEqual({});
});

it("does not replace state from a read invalidated by a write", async () => {
  fetchJson.mockResolvedValueOnce({ comments: { s1: ["Stale"] } });
  interactions.comments = { s1: ["Fresh"] };
  expect(await loadInteractions(() => false)).toBe(false);
  expect(interactions.comments).toEqual({ s1: ["Fresh"] });
});

it("reports a failed state refresh and recovers without hiding the existing state", async () => {
  interactions.comments = { s1: ["existing"] };
  fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
  expect(await loadInteractions()).toBe(false);
  expect(interactions.comments).toEqual({ s1: ["existing"] });
  expect(inbox.error).toContain("500"); // the check-ins card says so, with its retry
  expect(interactions.loading).toBe(false);
  fetchJson.mockResolvedValueOnce({ comments: { s1: ["fresh"] }, due_questions: [], timers: {} });
  expect(await loadInteractions()).toBe(true);
  expect(inbox.error).toBeNull();
  expect(interactions.comments).toEqual({ s1: ["fresh"] });
});

describe("a write that did not land says so beside its control, and its next try clears it", () => {
  beforeEach(() => {
    interactions.writeErrors = {}; interactions.comments = {}; interactions.completions = {}; interactions.timers = {};
  });

  it("a comment: taken back off the list, and false, so the caller keeps the text", async () => {
    fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
    expect(await addComment("s9", "three lines of notes")).toBe(false);
    expect(interactions.comments.s9).toEqual([]);
    expect(interactions.writeErrors).toEqual({ "comment:s9": "Couldn’t save your note. Try again." });
    fetchJson.mockResolvedValueOnce({ id: "c1", body: "three lines of notes", created_at: "2026-11-28T08:00:00Z" });
    expect(await addComment("s9", "three lines of notes")).toBe(true);
    expect(interactions.comments.s9.map((c) => c.id)).toEqual(["c1"]);
    expect(interactions.writeErrors).toEqual({});
  });

  it("a tick: rolled back, and the step that failed named", async () => {
    fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
    await toggleCompletion("s1", false);
    expect(interactions.completions).toEqual({});
    expect(interactions.writeErrors).toEqual({ "done:s1": "Couldn’t mark it completed. Try again." });
    fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
    await toggleCompletion("s1", true);
    expect(interactions.writeErrors).toEqual({ "done:s1": "Couldn’t unmark it. Try again." });
    fetchJson.mockResolvedValueOnce({ session_id: "s1", completed: true, activity: {} });
    await toggleCompletion("s1", false);
    expect(interactions.writeErrors).toEqual({});
  });

  it.each([
    ["the server refused the sets (a 4xx)", Object.assign(new Error("this session is planned for 2026-12-01"), { status: 409 }),
     "The server refused these sets, so they are not saved."],
    ["the server failed (a 5xx)", Object.assign(new Error("Internal Server Error"), { status: 500 }),
     "Couldn’t save these sets. Try again."],
    ["it was not reached", new Error("could not reach the server — it may be restarting"),
     "Couldn’t save these sets. Try again."],
  ])("a strength log's save, when %s: a sentence of its own, never the error's text", async (_, error, sentence) => {
    fetchJson.mockRejectedValueOnce(error);
    expect(await saveStrengthCompletion("s3", { sets: [] })).toBe(false);
    expect(interactions.writeErrors).toEqual({ "strength:s3": sentence });
    fetchJson.mockResolvedValueOnce({ session_id: "s3", completed: true, activity: { restored_sets: null } });
    expect(await saveStrengthCompletion("s3", { sets: [] })).toBe(true);
    expect(interactions.writeErrors).toEqual({});
  });

  it("the stopwatch: a start, a stop and a discard", async () => {
    fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
    expect(await startSessionTimer("s9")).toBe(false);
    expect(interactions.writeErrors).toEqual({ "timer:s9": "Couldn’t start the clock. Try again." });
    fetchJson.mockResolvedValueOnce({ running: true, elapsed_seconds: 0 });
    expect(await startSessionTimer("s9")).toBe(true);
    expect(interactions.writeErrors).toEqual({});
    fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
    expect(await stopSessionTimer("s9")).toBeNull();
    expect(interactions.timers.s9.running).toBe(true); // the clock on screen stays
    expect(interactions.writeErrors).toEqual({ "timer:s9": "Couldn’t stop the clock. Try again." });
    fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
    await discardSessionTimer("s9");
    expect(interactions.timers.s9.running).toBe(true); // put back
    expect(interactions.writeErrors).toEqual({ "timer:s9": "Couldn’t discard the clock. Try again." });
  });
});

it("names no day: the server reads the state on the athlete's day", async () => {
  fetchJson.mockResolvedValueOnce({ date: "2026-10-29", comments: {}, due_questions: [], timers: {} });
  await loadInteractions();
  expect(fetchJson.mock.calls[0][0]).toBe("/api/state");
});

describe("a tick's answer names the sets a kept log brought back", () => {
  const restored = [{ block_index: 0, item_index: 0, set_index: 1, status: "as_prescribed" }];
  const answer = (activity) => ({ session_id: "s1", completed: true, activity });
  const body = () => JSON.parse(fetchJson.mock.calls[0][1].body);

  beforeEach(() => { interactions.strengthRestored = {}; interactions.completions = {}; });

  it("keeps them where the session's form finds them, after a plain tick", async () => {
    fetchJson.mockResolvedValueOnce(answer({ restored_sets: restored, duration_minutes: 33 }));
    await toggleCompletion("s1", false);
    expect(body()).toEqual({ completed: true });
    expect(interactions.strengthRestored).toEqual({ s1: { sets: restored, duration_minutes: 33 } });
  });

  it("keeps them after a save of the form", async () => {
    fetchJson.mockResolvedValueOnce(answer({ restored_sets: restored, duration_minutes: 20 }));
    expect(await saveStrengthCompletion("s1", { sets: [] })).toBe(true);
    expect(interactions.strengthRestored.s1).toEqual({ sets: restored, duration_minutes: 20 });
  });

  it.each([
    ["none", { restored_sets: null, duration_minutes: 33 }],
    ["an empty list", { restored_sets: [], duration_minutes: 33 }],
    ["an answer with no such field", { duration_minutes: 33 }],
  ])("keeps nothing for %s", async (_, activity) => {
    fetchJson.mockResolvedValueOnce(answer(activity));
    await toggleCompletion("s1", false);
    fetchJson.mockResolvedValueOnce(answer(activity));
    await saveStrengthCompletion("s1", { sets: [] });
    expect(interactions.strengthRestored).toEqual({});
  });

  it("keeps nothing for a refused tick", async () => {
    fetchJson.mockRejectedValueOnce(new Error("HTTP 409"));
    await toggleCompletion("s1", false);
    fetchJson.mockRejectedValueOnce(new Error("HTTP 409"));
    expect(await saveStrengthCompletion("s1", { sets: [] })).toBe(false);
    expect(interactions.strengthRestored).toEqual({});
  });

  it("hands them over once, and each session's its own", () => {
    interactions.strengthRestored = { s1: { sets: restored, duration_minutes: 33 }, s2: { sets: [], duration_minutes: 1 } };
    expect(takeRestoredSets("s1")).toEqual({ sets: restored, duration_minutes: 33 });
    expect(takeRestoredSets("s1")).toBeUndefined();
    expect(Object.keys(interactions.strengthRestored)).toEqual(["s2"]);
  });

  it("keeps nothing from a tick whose answer lands after a later un-tick already landed", async () => {
    let answerMark;
    fetchJson.mockReturnValueOnce(new Promise((resolve) => { answerMark = resolve; }));
    fetchJson.mockResolvedValueOnce({ session_id: "s1", completed: false, removed: null });
    const marking = toggleCompletion("s1", false);
    await toggleCompletion("s1", true);
    answerMark(answer({ restored_sets: restored, duration_minutes: 33 }));
    await marking;
    expect(interactions.completions).toEqual({ s1: false });
    expect(interactions.strengthRestored).toEqual({});
  });

  it("forgets what nobody took when the session is un-ticked: those sets went back", async () => {
    interactions.strengthRestored = { s1: { sets: restored, duration_minutes: 33 } };
    fetchJson.mockResolvedValueOnce({ session_id: "s1", completed: false, removed: { activity_key: "man_1" } });
    await toggleCompletion("s1", true);
    expect(body()).toEqual({ completed: false });
    expect(interactions.strengthRestored).toEqual({});
  });
});

describe("a mark gives way to a page read issued after its write was acknowledged", () => {
  const ack = (completed) => ({ session_id: "s1", completed, activity: {} });
  const deferred = () => {
    let resolve, reject;
    const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
    return { promise, resolve, reject };
  };
  beforeEach(() => { interactions.completions = {}; });

  it("a read issued after the acknowledgement holds the write: its page wins", async () => {
    fetchJson.mockResolvedValueOnce(ack(true));
    await toggleCompletion("s1", false);
    const fresh = pageReadStamp();
    expect(completionsFor(fresh)).toEqual({});
  });

  it("a read issued before the acknowledgement keeps the mark, even when it lands after it", async () => {
    const write = deferred();
    fetchJson.mockReturnValueOnce(write.promise);
    const before = pageReadStamp();
    const ticking = toggleCompletion("s1", false);
    const during = pageReadStamp();
    write.resolve(ack(true));
    await ticking;
    expect(completionsFor(before)).toEqual({ s1: true });
    expect(completionsFor(during)).toEqual({ s1: true });
    expect(completionsFor(pageReadStamp())).toEqual({});
  });

  it("a write still in flight keeps its mark over any read", () => {
    fetchJson.mockReturnValueOnce(new Promise(() => {}));
    void toggleCompletion("s1", false);
    expect(completionsFor(pageReadStamp())).toEqual({ s1: true });
  });

  it("a second mark in flight is not given away by the first one's acknowledgement", async () => {
    const first = deferred();
    fetchJson.mockReturnValueOnce(first.promise).mockReturnValueOnce(new Promise(() => {}));
    const ticking = toggleCompletion("s1", false);
    void toggleCompletion("s1", true);
    first.resolve(ack(true));
    await ticking;
    expect(completionsFor(pageReadStamp())).toEqual({ s1: false });
  });

  // Taps on one session whose writes are all on their way at once, each answered by hand. Each test has
  // its own session: a write a test leaves on its way would stay in that session's run.
  const taps = (id, n) => {
    const answers = Array.from({ length: n }, deferred);
    for (const a of answers) fetchJson.mockReturnValueOnce(a.promise);
    let done = false;
    const writes = answers.map(() => { done = !done; return toggleCompletion(id, !done); }); // mark, unmark, mark…
    return { answers, writes };
  };
  const fail = async ({ answers, writes }, i) => { answers[i].reject(new Error("HTTP 500")); await writes[i]; };

  it("a single failed tick goes back to the session's status and says so", async () => {
    interactions.writeErrors = {};
    const run = taps("r1", 1);
    expect(interactions.completions).toEqual({ r1: true });
    await fail(run, 0);
    expect(interactions.completions).toEqual({});
    expect(interactions.writeErrors).toEqual({ "done:r1": "Couldn’t mark it completed. Try again." });
  });

  it("an older write that fails leaves the newer write's mark, and says nothing", async () => {
    interactions.writeErrors = {};
    const run = taps("r2", 2);
    await fail(run, 0);
    expect(interactions.completions).toEqual({ r2: false });
    expect(interactions.writeErrors).toEqual({});
    run.answers[1].resolve({ session_id: "r2", completed: false, removed: null });
    await run.writes[1];
    expect(interactions.completions).toEqual({ r2: false });
    expect(completionsFor(pageReadStamp())).toEqual({}); // acknowledged: a fresh page's status wins
  });

  it("the newer write failing first, then the older: back to what the server holds, and the latest tap said", async () => {
    interactions.writeErrors = {};
    const run = taps("r3", 2);
    await fail(run, 1);
    expect(interactions.completions).toEqual({ r3: true }); // the older mark, still on its way
    expect(interactions.writeErrors).toEqual({ "done:r3": "Couldn’t unmark it. Try again." });
    await fail(run, 0);
    expect(interactions.completions).toEqual({}); // the server holds no completion
    expect(completionsFor(pageReadStamp())).toEqual({});
    // The older tap's failure never speaks over the athlete's latest one.
    expect(interactions.writeErrors).toEqual({ "done:r3": "Couldn’t unmark it. Try again." });
  });

  it("three taps that all fail leave the session as the server holds it", async () => {
    const run = taps("r4", 3);
    expect(interactions.completions).toEqual({ r4: true });
    await fail(run, 0);
    await fail(run, 1);
    await fail(run, 2);
    expect(interactions.completions).toEqual({});
  });

  it("a write that lands settles the older ones still on their way, whatever they answer later", async () => {
    const run = taps("r5", 2);
    run.answers[1].resolve({ session_id: "r5", completed: false, removed: null });
    await run.writes[1];
    await fail(run, 0);
    expect(interactions.completions).toEqual({ r5: false });
    expect(completionsFor(pageReadStamp())).toEqual({});
  });

  it("a refused mark rolls back to the acknowledged one before it", async () => {
    fetchJson.mockResolvedValueOnce(ack(true));
    await toggleCompletion("s1", false);
    const held = pageReadStamp();
    fetchJson.mockRejectedValueOnce(new Error("HTTP 409"));
    await toggleCompletion("s1", true);
    expect(interactions.completions).toEqual({ s1: true });
    expect(completionsFor(held)).toEqual({});
  });
});

describe("a session whose clock runs", () => {
  it("is live on every page, until the clock is one forgotten", () => {
    const clock = (elapsed_seconds, running = true) => ({ running, elapsed_seconds, received_at: Date.now() });
    interactions.timers = { s1: clock(600), s2: clock(5 * 3600), s3: clock(600, false) };
    interactions.completions = { s1: true };
    expect(completionsFor(pageReadStamp())).toEqual({ s1: "live" });
    interactions.timers = {};
  });

  it("is over once it is ticked: a short session's box on Today stayed empty while its clock ran on", async () => {
    interactions.timers = { s1: { running: true, elapsed_seconds: 600, received_at: Date.now() } };
    fetchJson.mockResolvedValueOnce({ session_id: "s1", completed: true, activity: {} });
    fetchJson.mockResolvedValueOnce({ running: false, elapsed_seconds: 605 });
    await toggleCompletion("s1", false);
    expect(completionsFor(0)).toEqual({ s1: true });
    interactions.timers = {};
  });
});

describe("a session report read never puts back a record older than a save that landed", () => {
  const deferred = () => { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; };

  it("drops a read issued before a save that lands first", async () => {
    const read = deferred();
    fetchJson.mockReturnValueOnce(read.promise);
    const loading = loadSessionReport("race_a", { force: true });
    fetchJson.mockResolvedValueOnce({ report: { notes: "mine" } });
    await saveSessionReport("race_a", { notes: "mine" });
    read.resolve({ report: { notes: "old" } });
    await loading;
    expect(sessionReports.byKey.race_a).toEqual({ notes: "mine" });
  });

  it("keeps a read issued after the save", async () => {
    fetchJson.mockResolvedValueOnce({ report: { notes: "mine" } });
    await saveSessionReport("race_b", { notes: "mine" });
    fetchJson.mockResolvedValueOnce({ report: { notes: "theirs" } });
    await loadSessionReport("race_b", { force: true });
    expect(sessionReports.byKey.race_b).toEqual({ notes: "theirs" });
  });

  it("a save whose answer could not be read keeps the held record and reads it again", async () => {
    fetchJson.mockResolvedValueOnce({ report: { notes: "held" } });
    await loadSessionReport("race_c");
    fetchJson.mockResolvedValueOnce({});
    await saveSessionReport("race_c", { notes: "typed" });
    expect(sessionReports.byKey.race_c).toEqual({ notes: "held" });
    fetchJson.mockResolvedValueOnce({ report: { notes: "typed" } });
    await loadSessionReport("race_c");
    expect(sessionReports.byKey.race_c).toEqual({ notes: "typed" });
  });

  it("keeps the watch's answers the read hands over beside the record", async () => {
    fetchJson.mockResolvedValueOnce({ report: null, watch: { session_rpe: 7, feel: 4 } });
    await loadSessionReport("watch_a", { force: true });
    expect(sessionReports.byKey.watch_a).toBeNull();
    expect(sessionReports.watch.watch_a).toEqual({ session_rpe: 7, feel: 4 });
    fetchJson.mockResolvedValueOnce({ report: null });
    await loadSessionReport("watch_b", { force: true });
    expect(sessionReports.watch.watch_b).toBeNull();
  });
});

describe("a write the server took but whose answer could not be read", () => {
  it("keeps the comment as sent", async () => {
    interactions.comments = {};
    fetchJson.mockResolvedValueOnce({});
    await addComment("s9", "felt fine");
    expect(interactions.comments.s9.map((c) => c.body)).toEqual(["felt fine"]);
  });

  it("starts the clock from a fresh read of the state", async () => {
    interactions.timers = {};
    fetchJson.mockResolvedValueOnce({});
    fetchJson.mockResolvedValueOnce({ comments: {}, due_questions: [], timers: { s9: { running: true, elapsed_seconds: 2 } } });
    expect(await startSessionTimer("s9")).toBe(true);
    expect(fetchJson.mock.calls[1][0]).toBe("/api/state");
    expect(interactions.timers.s9.running).toBe(true);
  });

  it("stops the clock and reads the state for its total", async () => {
    interactions.timers = { s9: { running: true, elapsed_seconds: 60, received_at: Date.now() } };
    fetchJson.mockResolvedValueOnce({});
    fetchJson.mockResolvedValueOnce({ comments: {}, due_questions: [], timers: { s9: { running: false, elapsed_seconds: 90 } } });
    expect(await stopSessionTimer("s9")).toBeNull();
    expect(interactions.timers.s9).toMatchObject({ running: false, elapsed_seconds: 90 });
  });
});

describe("a strength save taken but whose answer could not be read", () => {
  const actual = (setIndex) => ({ block_index: 0, item_index: 0, set_index: setIndex, status: "as_prescribed" });
  const session = (sets) => ({
    id: "s1", execution: { strength: { duration_minutes: 30 } },
    structure: { blocks: [{ items: [{ sets: sets.map((a, i) => ({ block_index: 0, item_index: 0, set_index: i + 1, actual: a })) }] }] },
  });
  // Two forms of the session: the one that saves, and one opened since (its draft from a page read
  // that raced the save), which never learned what that save sent.
  const form = {};
  const later = {};
  beforeEach(() => { interactions.strengthRestored = {}; interactions.completions = {}; });

  it("reads the session again and hands the form the logged sets it did not send, before it returns", async () => {
    fetchJson.mockResolvedValueOnce({});
    fetchJson.mockResolvedValueOnce(session([actual(1), actual(2)]));
    expect(await saveStrengthCompletion("s1", { sets: [actual(2)] }, form)).toBe(true);
    expect(fetchJson.mock.calls[1][0]).toBe("/api/plan/sessions/s1");
    // Set 2 is the form's own: a row the athlete cleared while the save was on its way stays clear.
    expect(takeRestoredSets("s1", form)).toEqual({ sets: [actual(1)], duration_minutes: 30 });
    expect(takeRestoredSets("s1", form)).toBeUndefined();
  });

  it("hands a form opened since every logged set, the save's own too", async () => {
    fetchJson.mockResolvedValueOnce({});
    fetchJson.mockResolvedValueOnce(session([actual(1), actual(2)]));
    expect(await saveStrengthCompletion("s1", { sets: [actual(2)] }, form)).toBe(true);
    expect(takeRestoredSets("s1", later)).toEqual({ sets: [actual(1), actual(2)], duration_minutes: 30 });
  });

  it("hands the form that sent them nothing back when every logged set is one its saves sent", async () => {
    fetchJson.mockResolvedValueOnce({});
    fetchJson.mockResolvedValueOnce(session([actual(1), actual(2)]));
    expect(await saveStrengthCompletion("s1", { sets: [actual(1), actual(2)] }, form)).toBe(true);
    expect(takeRestoredSets("s1", form)).toBeUndefined();
  });

  it("leaves out what any owed save of the form sent, when the read is settled later", async () => {
    fetchJson.mockResolvedValueOnce({});
    fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
    expect(await saveStrengthCompletion("s1", { sets: [actual(2)] }, form)).toBe(true);
    fetchJson.mockResolvedValueOnce(session([actual(1), actual(2), actual(3)]));
    expect(await settleStrengthLog("s1")).toBe(true);
    expect(takeRestoredSets("s1", form).sets).toEqual([actual(1), actual(3)]);
  });

  it("owes the read when it fails, and settles it on the next try", async () => {
    fetchJson.mockResolvedValueOnce({});
    fetchJson.mockRejectedValueOnce(new Error("HTTP 500"));
    expect(await saveStrengthCompletion("s1", { sets: [] }, form)).toBe(true);
    expect(interactions.strengthRestored.s1).toBeUndefined();
    fetchJson.mockResolvedValueOnce(session([actual(1)]));
    expect(await settleStrengthLog("s1")).toBe(true);
    expect(takeRestoredSets("s1", form).sets).toEqual([actual(1)]);
    expect(settleStrengthLog("s1")).toBe(true);
  });
});


describe("a state read never takes back a clock written after it was issued", () => {
  const deferred = () => { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; };
  const state = (timers = {}) => ({ comments: {}, due_questions: [], timers });
  beforeEach(() => { interactions.timers = {}; });

  it("drops a read issued before a start whose answer was unread, when it lands after the read again", async () => {
    const older = deferred();
    fetchJson.mockReturnValueOnce(older.promise);
    const reading = loadInteractions();
    fetchJson.mockResolvedValueOnce({});
    fetchJson.mockResolvedValueOnce(state({ s9: { running: true, elapsed_seconds: 2 } }));
    expect(await startSessionTimer("s9")).toBe(true);
    older.resolve(state());
    expect(await reading).toBe(true);
    expect(interactions.timers.s9?.running).toBe(true);
  });

  it("keeps a clock a start answered after the read was issued", async () => {
    const older = deferred();
    fetchJson.mockReturnValueOnce(older.promise);
    const reading = loadInteractions();
    fetchJson.mockResolvedValueOnce({ running: true, elapsed_seconds: 0 });
    expect(await startSessionTimer("s9")).toBe(true);
    older.resolve(state({ s8: { running: false, elapsed_seconds: 30 } }));
    await reading;
    expect(interactions.timers.s9?.running).toBe(true);
    expect(interactions.timers.s8).toMatchObject({ running: false, elapsed_seconds: 30 });
  });

  it("keeps a discarded clock gone when a read lands while the discard is on its way", async () => {
    interactions.timers = { s6: { running: true, elapsed_seconds: 60, received_at: Date.now() } };
    const older = deferred();
    fetchJson.mockReturnValueOnce(older.promise);
    const reading = loadInteractions();
    const deleting = deferred();
    fetchJson.mockReturnValueOnce(deleting.promise);
    const discard = discardSessionTimer("s6");
    expect(interactions.timers.s6).toBeUndefined();
    older.resolve(state({ s6: { running: true, elapsed_seconds: 61 } }));
    await reading;
    expect(interactions.timers.s6).toBeUndefined();
    deleting.resolve({});
    await discard;
    expect(interactions.timers.s6).toBeUndefined();
  });

  it("takes a read issued after the write", async () => {
    fetchJson.mockResolvedValueOnce({ running: true, elapsed_seconds: 0 });
    await startSessionTimer("s7");
    fetchJson.mockResolvedValueOnce(state());
    await loadInteractions();
    expect(interactions.timers.s7).toBeUndefined();
  });
});
