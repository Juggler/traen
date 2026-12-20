import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createCoach, DRAFT_KEY, MAX_TEXT, RECONNECTING_AFTER_MS, STALE_AFTER_MS } from "./coachStore.svelte.js";
import { json, memoryStorage } from "./testing.js";

// The Coach screen's store (coachStore.svelte.js) against a fake server: `fetch` answers from `routes`,
// and `FakeSource` stands in for the browser's EventSource. Invented messages throughout.
const at = "2026-12-19T09:00:00Z";
const athlete = (id, seq, text) => ({ id, seq, role: "athlete", created_at: at, turn_id: null, state: "complete",
                                     parts: [{ type: "text", text }] });
const coachMsg = (id, seq, text, extra = {}) => ({ id, seq, role: "coach", created_at: at, turn_id: "t1",
                                                  state: "complete", parts: [{ type: "text", text }], ...extra });
const turn = (status, id = "t1") => ({ id, status, error: null });

class FakeSource {
  static all = [];
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.listeners = {};
    this.closed = false;
    FakeSource.all.push(this);
  }
  addEventListener(name, fn) { (this.listeners[name] ??= []).push(fn); }
  close() { this.closed = true; this.readyState = 2; }
  open() { this.readyState = 1; this.onopen?.(); }
  emit(name, data, id = "") {
    for (const fn of this.listeners[name] ?? []) fn({ data: JSON.stringify(data), lastEventId: id });
  }
  fail(closed = false) { this.readyState = closed ? 2 : 0; this.onerror?.(); }
}
const latestSource = () => FakeSource.all.at(-1);

let routes;
let calls;
let storage;
function server() {
  return vi.fn(async (url, init = {}) => {
    calls.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(init.body) : null });
    const route = routes[`${init.method ?? "GET"} ${url}`];
    if (!route) return json({ detail: "Not found" }, 404);
    // A Response is read once: each call gets its own copy.
    return typeof route === "function" ? route(init) : route.clone();
  });
}
function store() {
  return createCoach({ storage, eventSource: () => FakeSource, clock: () => new Date(at) });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(at));
  FakeSource.all = [];
  calls = [];
  storage = memoryStorage();
  routes = {
    "GET /api/coach": json({ messages: [athlete("a1", 1, "Hello"), coachMsg("c1", 2, "Hi.")], has_more: true, turn: null }),
  };
  vi.stubGlobal("fetch", server());
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("reading the thread", () => {
  it("loads the latest messages, and pages back before the oldest", async () => {
    routes["GET /api/coach/messages?before=1&limit=40"] = json({ messages: [athlete("a0", 0, "Earlier")], has_more: false });
    const coach = store();
    expect(await coach.load()).toBe(true);
    expect(coach.view.status).toBe("ready");
    expect(coach.thread.messages.map((m) => m.id)).toEqual(["a1", "c1"]);
    expect(coach.thread.hasMore).toBe(true);
    const marked = vi.fn();
    expect(await coach.loadOlder(marked)).toBe(true);
    expect(marked).toHaveBeenCalledOnce();
    expect(coach.thread.messages.map((m) => m.id)).toEqual(["a0", "a1", "c1"]);
    expect(coach.thread.hasMore).toBe(false);
    expect(await coach.loadOlder()).toBe(false);
  });

  it("says the first read failed, and keeps what it holds when a resync fails", async () => {
    routes["GET /api/coach"] = json({ detail: "down" }, 500);
    const coach = store();
    expect(await coach.load()).toBe(false);
    expect(coach.view.status).toBe("error");
    routes["GET /api/coach"] = json({ messages: [athlete("a1", 1, "Hello")], has_more: false, turn: null });
    await coach.load();
    routes["GET /api/coach"] = json({ detail: "down" }, 500);
    await coach.load();
    expect(coach.view.status).toBe("ready");
    expect(coach.thread.messages).toHaveLength(1);
  });

  it("picks up the turn that is running when the screen opens", async () => {
    routes["GET /api/coach"] = json({ messages: [athlete("a1", 1, "Hello")], has_more: false, turn: turn("running") });
    const coach = store();
    await coach.load();
    expect(coach.busy()).toBe(true);
  });
});

describe("sending", () => {
  it("draws the message at once, clears the draft, and takes the server's copy and the turn", async () => {
    routes["POST /api/coach/messages"] = json({ message: athlete("a3", 3, "How was my week?"), turn: turn("queued", "t2") }, 202);
    const coach = store();
    await coach.load();
    coach.setDraft("  How was my week?  ");
    const sent = coach.send();
    expect(coach.thread.messages.at(-1)).toMatchObject({ local: true, parts: [{ text: "How was my week?" }] });
    expect(coach.view.draft).toBe("");
    expect(coach.busy()).toBe(true);
    expect(await sent).toBe("sent");
    expect(calls.at(-1)).toEqual({ url: "/api/coach/messages", method: "POST", body: { text: "How was my week?" } });
    expect(coach.thread.messages.map((m) => m.id)).toEqual(["a1", "c1", "a3"]);
    expect(coach.thread.turn).toMatchObject({ id: "t2", status: "queued" });
  });

  it("sends nothing for an empty draft, nor while a turn runs", async () => {
    const coach = store();
    await coach.load();
    coach.setDraft("   ");
    expect(await coach.send()).toBe("empty");
    coach.thread.turn = turn("running");
    coach.setDraft("Next question");
    expect(await coach.send()).toBe("busy");
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
    expect(coach.view.draft).toBe("Next question");
  });

  it("puts the words back and says the budget is used up, in the server's sentence", async () => {
    routes["POST /api/coach/messages"] = json({ detail: { code: "COACH_CAP_REACHED", message: "This month’s coach budget is used up. It renews on 1 Jan." } }, 429);
    const coach = store();
    await coach.load();
    coach.setDraft("One more thing");
    expect(await coach.send()).toBe("failed");
    expect(coach.view.draft).toBe("One more thing");
    expect(coach.view.notice).toEqual({ kind: "cap", text: "This month’s coach budget is used up. It renews on 1 Jan." });
    expect(coach.thread.messages.map((m) => m.id)).toEqual(["a1", "c1"]);
  });

  it("resyncs on a turn already running and keeps the words", async () => {
    routes["POST /api/coach/messages"] = json({ detail: { code: "TURN_RUNNING", message: "A turn is running." } }, 409);
    const coach = store();
    await coach.load();
    routes["GET /api/coach"] = json({ messages: [athlete("a1", 1, "Hello")], has_more: false, turn: turn("running", "t9") });
    coach.setDraft("Again");
    expect(await coach.send()).toBe("busy");
    expect(coach.view.draft).toBe("Again");
    expect(coach.view.notice).toBeNull();
    expect(coach.thread.turn.id).toBe("t9");
  });

  it("does not hand the words back when the stream's echo shows the server has them", async () => {
    let release;
    routes["POST /api/coach/messages"] = () => new Promise((resolve) => { release = () => resolve(json({ detail: "gone" }, 502)); });
    const coach = store();
    await coach.load();
    coach.connect();
    coach.setDraft("Stored anyway");
    const sent = coach.send();
    latestSource().emit("message", { message: athlete("a3", 3, "Stored anyway") }, "3");
    await vi.waitFor(() => expect(release).toBeTypeOf("function"));
    release();
    await vi.advanceTimersByTimeAsync(500);
    expect(await sent).toBe("sent");
    expect(coach.view.draft).toBe("");
    expect(coach.thread.messages.filter((m) => m.role === "athlete").map((m) => m.id)).toEqual(["a1", "a3"]);
  });

  it("sends a message of 25,000 characters and keeps one longer, with the limit in words", async () => {
    expect(MAX_TEXT).toBe(25000); // the owner's limit (12-20), the server's too (traen/chat/runtime.py)
    routes["POST /api/coach/messages"] = json({ message: athlete("a3", 3, "x"), turn: turn("queued", "t2") }, 202);
    const coach = store();
    await coach.load();
    coach.setDraft("x".repeat(MAX_TEXT + 1));
    expect(await coach.send()).toBe("failed");
    expect(coach.view.notice).toEqual({ kind: "refused", text: "A message holds 25,000 characters at most." });
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
    coach.setDraft("x".repeat(MAX_TEXT));
    expect(await coach.send()).toBe("sent");
  });

  it("keeps the draft in the tab's storage, and reads it back", () => {
    const coach = store();
    coach.setDraft("Half a thought");
    expect(storage.getItem(DRAFT_KEY)).toBe("Half a thought");
    expect(store().view.draft).toBe("Half a thought");
    coach.setDraft("");
    expect(storage.getItem(DRAFT_KEY)).toBeNull();
  });
});

describe("stopping and retrying", () => {
  it("stops the running turn", async () => {
    routes["GET /api/coach"] = json({ messages: [], has_more: false, turn: turn("running") });
    routes["POST /api/coach/turns/t1/stop"] = json(turn("stopped"));
    const coach = store();
    await coach.load();
    await coach.stop();
    expect(coach.thread.turn.status).toBe("stopped");
    expect(coach.busy()).toBe(false);
  });

  it("stops the turn a send starts when Stop came while the send was on its way", async () => {
    routes["POST /api/coach/messages"] = json({ message: athlete("a3", 3, "Hi"), turn: turn("queued", "t2") }, 202);
    routes["POST /api/coach/turns/t2/stop"] = json(turn("stopped", "t2"));
    const coach = store();
    await coach.load();
    coach.setDraft("Hi");
    const sent = coach.send();
    await coach.stop();
    expect(coach.view.stopping).toBe(true);
    await sent;
    await vi.waitFor(() => expect(coach.thread.turn.status).toBe("stopped"));
    expect(calls.map((c) => c.url)).toContain("/api/coach/turns/t2/stop");
  });

  it("retries a failed turn", async () => {
    routes["POST /api/coach/turns/t1/retry"] = json(turn("queued"), 202);
    const coach = store();
    await coach.load();
    coach.thread.turn = turn("failed");
    await coach.retry("t1");
    expect(coach.thread.turn.status).toBe("queued");
  });
});

describe("the stream", () => {
  it("opens after the seq it holds, and applies its events", async () => {
    const coach = store();
    await coach.load();
    coach.connect();
    const es = latestSource();
    expect(es.url).toBe("/api/coach/stream?last_event_id=2");
    es.open();
    es.emit("message", { message: athlete("a3", 3, "Plan for tomorrow?") }, "3");
    es.emit("turn", turn("running", "t2"));
    es.emit("note", { turn_id: "t2", text: "Looking at tomorrow" });
    es.emit("delta", { turn_id: "t2", message_id: "c4", part_index: 0, text: "Tomorrow is " });
    es.emit("tool", { turn_id: "t2", message_id: "c4", part_index: 1, name: "plan_week", label: "Reading your plan", status: "running" });
    expect(coach.thread.messages.map((m) => m.id)).toEqual(["a1", "c1", "a3", "c4"]);
    expect(coach.thread.note.text).toBe("Looking at tomorrow");
    es.emit("message", { message: { ...coachMsg("c4", 4, "Tomorrow is easy."), turn_id: "t2" } }, "4");
    es.emit("turn", turn("done", "t2"));
    expect(coach.thread.messages.at(-1)).toMatchObject({ seq: 4, state: "complete" });
    expect(coach.busy()).toBe(false);
  });

  it("says nothing of a blip, and Reconnecting once the stream has been lost a while", async () => {
    const coach = store();
    await coach.load();
    coach.connect();
    const es = latestSource();
    es.open();
    es.fail();
    expect(coach.view.stream).toBe("lost");
    expect(coach.view.reconnecting).toBe(false);
    es.open();
    vi.advanceTimersByTime(RECONNECTING_AFTER_MS + 10);
    expect(coach.view.reconnecting).toBe(false);
    es.fail();
    vi.advanceTimersByTime(RECONNECTING_AFTER_MS + 10);
    expect(coach.view.reconnecting).toBe(true);
    es.open();
    expect(coach.view.reconnecting).toBe(false);
  });

  it("resyncs and opens a new stream, after the last id it saw, when the browser gives up", async () => {
    const coach = store();
    await coach.load();
    coach.connect();
    const first = latestSource();
    first.open();
    first.emit("message", { message: athlete("a3", 3, "Hello again") }, "3");
    first.fail(true);
    expect(first.closed).toBe(true);
    const reads = calls.filter((c) => c.url === "/api/coach").length;
    await vi.advanceTimersByTimeAsync(1100);
    expect(calls.filter((c) => c.url === "/api/coach").length).toBe(reads + 1);
    expect(FakeSource.all).toHaveLength(2);
    expect(latestSource().url).toBe("/api/coach/stream?last_event_id=3");
  });

  it("treats a stream with nothing on it, not even a ping, as lost", async () => {
    const coach = store();
    await coach.load();
    coach.connect();
    const es = latestSource();
    es.open();
    vi.advanceTimersByTime(STALE_AFTER_MS - 1000);
    es.emit("ping", {});
    vi.advanceTimersByTime(STALE_AFTER_MS - 1000);
    expect(es.closed).toBe(false);
    await vi.advanceTimersByTimeAsync(2000);
    expect(es.closed).toBe(true);
    await vi.advanceTimersByTimeAsync(1100);
    expect(FakeSource.all).toHaveLength(2);
  });

  it("closes when the screen is left, and opens once when asked twice", async () => {
    const coach = store();
    await coach.load();
    coach.connect();
    coach.connect();
    expect(FakeSource.all).toHaveLength(1);
    coach.disconnect();
    expect(latestSource().closed).toBe(true);
    expect(coach.view.stream).toBe("closed");
    latestSource().emit("message", { message: athlete("a9", 9, "late") }, "9");
    expect(coach.thread.messages.map((m) => m.id)).not.toContain("a9");
  });

  it("drops, on a resync with no turn running, a streaming message the server never stored", async () => {
    const coach = store();
    await coach.load();
    coach.connect();
    latestSource().emit("delta", { turn_id: "t2", message_id: "c9", part_index: 0, text: "Half" });
    await coach.load();
    expect(coach.thread.messages.map((m) => m.id)).toEqual(["a1", "c1"]);
  });
});
