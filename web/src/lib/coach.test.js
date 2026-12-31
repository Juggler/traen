import { describe, expect, it } from "vitest";
import {
  applyEvent, applyTurn, compareMessages, createThread, dayLabel, groupParts, latestSeq, localMessage,
  conversationStart, lookName, messageText, oldestSeq, refusalOf, threadRows, timeLabel, toolsSummary, upsertMessage,
} from "./coach.js";

// The Coach screen's thread as plain data (coach.js). Invented messages throughout.
const at = "2026-12-19T09:00:00Z";
const athlete = (id, seq, text, extra = {}) => ({
  id, seq, role: "athlete", created_at: at, turn_id: null, state: "complete", parts: [{ type: "text", text }], ...extra,
});
const coachMsg = (id, seq, parts, extra = {}) => ({
  id, seq, role: "coach", created_at: at, turn_id: "t1", state: "complete", parts, ...extra,
});
const ids = (thread) => thread.messages.map((m) => m.id);

describe("the thread's order and its one entry per id", () => {
  it("orders by seq, a message with no seq last in the order it came", () => {
    const thread = createThread();
    upsertMessage(thread, coachMsg("c9", null, [], { state: "streaming" }));
    upsertMessage(thread, athlete("a3", 3, "third"));
    upsertMessage(thread, athlete("a1", 1, "first"));
    upsertMessage(thread, athlete("a2", 2, "second"));
    expect(ids(thread)).toEqual(["a1", "a2", "a3", "c9"]);
    expect(compareMessages({ seq: null }, { seq: 1 })).toBeGreaterThan(0);
    expect(oldestSeq(thread)).toBe(1);
    expect(latestSeq(thread)).toBe(3);
  });

  it("replaces a message by its id, and moves it when its seq arrives", () => {
    const thread = createThread();
    upsertMessage(thread, coachMsg("c1", null, [{ type: "text", text: "Hel" }], { state: "streaming" }));
    upsertMessage(thread, athlete("a5", 5, "later"));
    expect(ids(thread)).toEqual(["a5", "c1"]);
    upsertMessage(thread, coachMsg("c1", 4, [{ type: "text", text: "Hello" }]));
    expect(ids(thread)).toEqual(["c1", "a5"]);
    expect(thread.messages[0].parts[0].text).toBe("Hello");
    expect(thread.messages).toHaveLength(2);
  });

  it("never puts a finished message back to a streaming copy of it (a late snapshot on reconnect)", () => {
    const thread = createThread();
    upsertMessage(thread, coachMsg("c1", 4, [{ type: "text", text: "Whole answer" }]));
    expect(upsertMessage(thread, coachMsg("c1", null, [{ type: "text", text: "Who" }], { state: "streaming" }))).toBe(false);
    expect(thread.messages[0].parts[0].text).toBe("Whole answer");
  });

  it("takes the server's copy of the athlete's message in place of the local one drawn at send", () => {
    const thread = createThread();
    upsertMessage(thread, athlete("a1", 1, "earlier"));
    const local = localMessage("How did the long run go?");
    upsertMessage(thread, local);
    expect(ids(thread)).toEqual(["a1", local.id]);
    upsertMessage(thread, athlete("a2", 2, "How did the long run go?"));
    expect(ids(thread)).toEqual(["a1", "a2"]);
  });
});

describe("the stream's events", () => {
  it("appends a delta to its text part, making the message and the part when they are new", () => {
    const thread = createThread();
    applyEvent(thread, "delta", { turn_id: "t1", message_id: "c1", part_index: 0, text: "Your " });
    applyEvent(thread, "delta", { turn_id: "t1", message_id: "c1", part_index: 0, text: "week" });
    expect(thread.messages).toHaveLength(1);
    expect(thread.messages[0]).toMatchObject({ id: "c1", role: "coach", state: "streaming", seq: null, turn_id: "t1" });
    expect(messageText(thread.messages[0])).toBe("Your week");
  });

  it("creates and updates a tool part in its place, between the text around it", () => {
    const thread = createThread();
    applyEvent(thread, "delta", { turn_id: "t1", message_id: "c1", part_index: 0, text: "Let me look." });
    applyEvent(thread, "tool", { turn_id: "t1", message_id: "c1", part_index: 1, name: "week_review", label: "Reading your week", status: "running" });
    applyEvent(thread, "tool", { turn_id: "t1", message_id: "c1", part_index: 1, name: "week_review", label: "Read your week", status: "done" });
    applyEvent(thread, "delta", { turn_id: "t1", message_id: "c1", part_index: 2, text: "It went well." });
    expect(thread.messages[0].parts).toEqual([
      { type: "text", text: "Let me look." },
      { type: "tool", name: "week_review", label: "Read your week", status: "done" },
      { type: "text", text: "It went well." },
    ]);
  });

  it("fills a gap with empty text a later event replaces, and ignores a delta to a finished message", () => {
    const thread = createThread();
    applyEvent(thread, "tool", { turn_id: "t1", message_id: "c1", part_index: 1, name: "x", label: "Reading", status: "running" });
    expect(thread.messages[0].parts.map((p) => p.type)).toEqual(["text", "tool"]);
    upsertMessage(thread, coachMsg("c1", 7, [{ type: "text", text: "Done." }]));
    expect(applyEvent(thread, "delta", { turn_id: "t1", message_id: "c1", part_index: 0, text: " more" })).toBe(false);
    expect(messageText(thread.messages[0])).toBe("Done.");
  });

  it("dedupes a message event by id", () => {
    const thread = createThread();
    const echo = athlete("a1", 1, "Hello");
    applyEvent(thread, "message", { message: echo });
    applyEvent(thread, "message", { message: echo });
    expect(thread.messages).toHaveLength(1);
  });

  it("keeps the latest note, and clears it when its turn ends", () => {
    const thread = createThread();
    applyTurn(thread, { id: "t1", status: "running", error: null });
    applyEvent(thread, "note", { turn_id: "t1", text: "Looking at last week" });
    expect(thread.note).toEqual({ turnId: "t1", text: "Looking at last week" });
    applyEvent(thread, "turn", { id: "t1", status: "done", error: null });
    expect(thread.note).toBeNull();
  });

  it("ends a streaming coach message with its turn: done, stopped or failed", () => {
    for (const [status, state] of [["done", "complete"], ["stopped", "stopped"], ["failed", "failed"]]) {
      const thread = createThread();
      applyTurn(thread, { id: "t1", status: "running" });
      applyEvent(thread, "delta", { turn_id: "t1", message_id: "c1", part_index: 0, text: "Part" });
      applyEvent(thread, "turn", { id: "t1", status, error: null });
      expect(thread.messages[0].state).toBe(state);
      expect(thread.turn.status).toBe(status);
    }
  });

  it("never steps a turn back: the send's answer landing after the stream said it ended", () => {
    const thread = createThread();
    applyTurn(thread, { id: "t1", status: "running" });
    applyTurn(thread, { id: "t1", status: "done" });
    applyTurn(thread, { id: "t1", status: "queued" });
    expect(thread.turn.status).toBe("done");
    applyTurn(thread, { id: "t2", status: "failed" });
    applyTurn(thread, { id: "t2", status: "queued" });
    expect(thread.turn.status).toBe("failed");
    applyTurn(thread, { id: "t2", status: "queued" }, { retried: true });
    expect(thread.turn.status).toBe("queued");
  });

  it("does not let a late word on an earlier turn replace the running one", () => {
    const thread = createThread();
    applyTurn(thread, { id: "t2", status: "running" });
    applyTurn(thread, { id: "t1", status: "done" });
    expect(thread.turn.id).toBe("t2");
  });

  it("ignores an event it cannot read", () => {
    const thread = createThread();
    expect(applyEvent(thread, "delta", null)).toBe(false);
    expect(applyEvent(thread, "delta", { message_id: "c1", part_index: "0", text: "x" })).toBe(false);
    expect(applyEvent(thread, "ping", {})).toBe(false);
    expect(thread.messages).toEqual([]);
  });
});

describe("the rows the screen draws", () => {
  const now = new Date("2026-12-19T12:00:00");

  it("puts a day's separator before its first message", () => {
    const thread = createThread();
    upsertMessage(thread, athlete("a1", 1, "one", { created_at: new Date("2026-12-17T08:00:00").toISOString() }));
    upsertMessage(thread, athlete("a2", 2, "two", { created_at: new Date("2026-12-18T08:00:00").toISOString() }));
    upsertMessage(thread, athlete("a3", 3, "three", { created_at: new Date("2026-12-19T08:00:00").toISOString() }));
    upsertMessage(thread, athlete("a4", 4, "four", { created_at: new Date("2026-12-19T09:00:00").toISOString() }));
    expect(threadRows(thread, { now }).map((r) => (r.kind === "day" ? r.label : r.key))).toEqual(
      ["Thu 17 Dec", "a1", "Yesterday", "a2", "Today", "a3", "a4"]);
  });

  it("starts a new conversation after more than an hour's quiet, or on opening an hour after the last message", () => {
    const local = (hhmm) => new Date(`2026-12-19T${hhmm}:00`).toISOString();
    const thread = createThread();
    for (const [i, hhmm] of ["08:00", "08:10", "09:10", "10:30", "10:35"].entries()) {
      upsertMessage(thread, athlete(`a${i + 1}`, i + 1, "x", { created_at: local(hhmm) }));
    }
    const opened = (hhmm) => Date.parse(local(hhmm));
    expect(conversationStart(thread.messages, opened("10:40"))).toBe(3); // 09:10 is an hour on: no new one
    expect(conversationStart(thread.messages, opened("11:36"))).toBe(5); // all earlier: a fresh start
    expect(conversationStart([], opened("10:40"))).toBe(0);
    expect(conversationStart(thread.messages, opened("11:36"), { live: true })).toBe(3); // the coach is answering
    const late = createThread(); // an answer that came late (a retry) stays with its question
    upsertMessage(late, athlete("a1", 1, "x", { created_at: local("08:00") }));
    upsertMessage(late, coachMsg("c1", 2, [], { created_at: local("09:30") }));
    expect(conversationStart(late.messages, opened("09:40"))).toBe(0);
    const rows = threadRows(thread, { now, from: 3 }).map((r) => (r.kind === "day" ? r.label : r.key));
    expect(rows).toEqual(["Today", "a4", "a5"]);
    expect(threadRows(thread, { now }).map((r) => (r.kind === "day" ? r.label : r.key)))
      .toEqual(["Today", "a1", "a2", "a3", "10:30", "a4", "a5"]); // opened, the break shows its time
  });

  it("keeps the weekly review open until the athlete writes after it, and draws it as its own row", () => {
    const local = (day, hhmm) => new Date(`2026-12-${day}T${hhmm}:00`).toISOString();
    const review = (id, seq, created_at) => ({ id, seq, role: "review", created_at, turn_id: "t2", state: "complete",
                                               parts: [] });
    const thread = createThread();
    upsertMessage(thread, athlete("a1", 1, "x", { created_at: local("20", "18:00") }));
    upsertMessage(thread, coachMsg("c1", 2, [], { created_at: local("20", "18:01") }));
    upsertMessage(thread, review("r1", 3, local("21", "03:05")));
    upsertMessage(thread, coachMsg("c2", 4, [], { created_at: local("21", "03:12"), turn_id: "t2" }));
    const opened = Date.parse(local("21", "07:30"));
    expect(conversationStart(thread.messages, opened)).toBe(2); // the review waits, what came before is folded
    const rows = threadRows(thread, { now: new Date(local("21", "07:30")), from: 2 });
    expect(rows.map((r) => [r.kind, r.label ?? r.key])).toEqual(
      [["day", "Today"], ["review", "03:05"], ["message", "c2"]]);
    upsertMessage(thread, athlete("a2", 5, "Thanks", { created_at: local("21", "07:31") }));
    expect(conversationStart(thread.messages, Date.parse(local("21", "07:35")))).toBe(2); // the reply joins it
    expect(conversationStart(thread.messages, Date.parse(local("21", "09:00")))).toBe(5); // answered: folds as any
  });

  it("keeps the check of a review in the review's conversation, however late it comes, as a row of its own", () => {
    const local = (hhmm) => new Date(`2026-12-21T${hhmm}:00`).toISOString();
    const sent = (role, id, seq, hhmm) => ({ id, seq, role, created_at: local(hhmm), turn_id: `t-${id}`,
                                             state: "complete", parts: [] });
    const thread = createThread();
    upsertMessage(thread, sent("review", "r1", 1, "03:05"));
    upsertMessage(thread, coachMsg("c1", 2, [], { created_at: local("03:12"), turn_id: "t-r1" }));
    upsertMessage(thread, sent("check", "k1", 3, "05:20"));
    upsertMessage(thread, coachMsg("c2", 4, [], { created_at: local("05:24"), turn_id: "t-k1" }));
    expect(conversationStart(thread.messages, Date.parse(local("07:30")))).toBe(0); // the review still waits
    const rows = threadRows(thread, { now: new Date(local("07:30")) });
    expect(rows.map((r) => [r.kind, r.label ?? r.key])).toEqual(
      [["day", "Today"], ["review", "03:05"], ["message", "c1"], ["check", "05:20"], ["message", "c2"]]);
    upsertMessage(thread, athlete("a1", 5, "Thanks", { created_at: local("07:31") }));
    expect(conversationStart(thread.messages, Date.parse(local("07:35")))).toBe(0); // the reply joins it
    expect(conversationStart(thread.messages, Date.parse(local("09:00")))).toBe(5); // answered: folds as any
  });

  describe("a look between two reviews", () => {
    const local = (day, hhmm) => new Date(`2026-12-${day}T${hhmm}:00`).toISOString();
    const look = (id, seq, created_at, extra = {}) => ({ id, seq, role: "look", created_at, turn_id: `t-${id}`,
      state: "complete", parts: [], about: ["your test"], quiet: null, ...extra });
    const answer = (id, seq, of, created_at) => coachMsg(id, seq, [{ type: "text", text: "Fine." }],
                                                         { turn_id: `t-${of}`, created_at });
    function talked() {
      const thread = createThread();
      upsertMessage(thread, athlete("a1", 1, "x", { created_at: local("16", "09:00") }));
      upsertMessage(thread, coachMsg("c1", 2, [], { created_at: local("16", "09:01") }));
      return thread;
    }

    it("is named by what it was about, and folds its answer when it changed and asks nothing", () => {
      expect(lookName(look("l1", 1, ""))).toBe("Looking at your test");
      expect(lookName(look("l1", 1, "", { quiet: false, about: ["a", "b", "c"] }))).toBe("Looked at a, b and c");
      const thread = talked();
      upsertMessage(thread, look("l1", 3, local("16", "15:00")));
      upsertMessage(thread, answer("c2", 4, "l1", local("16", "15:02")));
      const rows = (options) => threadRows(thread, { now: new Date(local("16", "15:10")), ...options }).slice(3);
      expect(rows().map((r) => [r.kind, r.name ?? r.key])).toEqual([["look", "Looking at your test"], ["message", "c2"]]);
      upsertMessage(thread, look("l1", 3, local("16", "15:00"), { quiet: true }));
      expect(rows()).toEqual([{ kind: "look", key: "l1", label: "15:00", name: "Looked at your test, no change",
                                folds: true, open: false }]);
      expect(rows({ looksOpen: { l1: true } }).map((r) => r.key)).toEqual(["l1", "c2"]);
      expect(conversationStart(thread.messages, Date.parse(local("16", "15:10")))).toBe(0); // it starts nothing
      expect(conversationStart(thread.messages, Date.parse(local("16", "18:00")))).toBe(4); // and holds nothing open
    });

    it("waits for the athlete when it changed or asks something, in the review's conversation while that waits", () => {
      const thread = talked();
      upsertMessage(thread, look("l1", 3, local("16", "09:58"), { quiet: false }));
      upsertMessage(thread, answer("c2", 4, "l1", local("16", "10:00")));
      upsertMessage(thread, look("l2", 5, local("17", "10:00"), { quiet: false }));
      upsertMessage(thread, answer("c3", 6, "l2", local("17", "10:02")));
      const opened = Date.parse(local("17", "18:00"));
      expect(conversationStart(thread.messages, opened)).toBe(2); // within the hour of the coach's last words too
      upsertMessage(thread, { ...look("r1", 7, local("21", "03:05")), role: "review" });
      upsertMessage(thread, look("l3", 8, local("22", "10:00"), { quiet: false }));
      expect(conversationStart(thread.messages, Date.parse(local("22", "18:00")))).toBe(6);
      upsertMessage(thread, athlete("a2", 9, "Yes", { created_at: local("22", "18:01") }));
      expect(conversationStart(thread.messages, Date.parse(local("22", "18:05")))).toBe(6);
      expect(conversationStart(thread.messages, Date.parse(local("22", "20:00")))).toBe(9);
    });

    it("leaves no trace when it failed and changed nothing", () => {
      const thread = talked();
      upsertMessage(thread, look("l1", 3, local("16", "15:00")));
      applyTurn(thread, { id: "t-l1", status: "running" });
      applyEvent(thread, "delta", { turn_id: "t-l1", message_id: "c2", part_index: 0, text: "Hm" });
      applyTurn(thread, { id: "t-l1", status: "failed", hidden: true });
      expect(thread.messages.map((m) => m.id)).toEqual(["a1", "c1"]);
      expect(threadRows(thread, { now }).some((r) => r.kind === "failed")).toBe(false);
    });
  });

  it("leaves a folded turn's failure out with its messages", () => {
    const thread = createThread();
    upsertMessage(thread, athlete("a1", 1, "Question"));
    applyTurn(thread, { id: "t1", status: "failed" });
    expect(threadRows(thread, { now, from: 1 })).toEqual([]);
  });

  it("shows the waiting row from the send until the coach writes, and after a failed answer while it is retried", () => {
    const thread = createThread();
    upsertMessage(thread, athlete("a1", 1, "Question"));
    expect(threadRows(thread, { now, sending: true }).at(-1).kind).toBe("waiting");
    applyTurn(thread, { id: "t1", status: "queued" });
    expect(threadRows(thread, { now }).at(-1).kind).toBe("waiting");
    applyEvent(thread, "delta", { turn_id: "t1", message_id: "c1", part_index: 0, text: "Hi" });
    expect(threadRows(thread, { now }).at(-1).kind).toBe("message");
    applyTurn(thread, { id: "t1", status: "failed" });
    expect(threadRows(thread, { now }).at(-1).kind).toBe("message");
    applyTurn(thread, { id: "t1", status: "queued" }, { retried: true });
    expect(threadRows(thread, { now }).at(-1).kind).toBe("waiting");
  });

  it("ends on a failure or a stop the coach wrote nothing for", () => {
    const thread = createThread();
    upsertMessage(thread, athlete("a1", 1, "Question"));
    applyTurn(thread, { id: "t1", status: "failed" });
    expect(threadRows(thread, { now }).at(-1)).toMatchObject({ kind: "failed", turnId: "t1" });
    applyTurn(thread, { id: "t2", status: "stopped" });
    expect(threadRows(thread, { now }).at(-1).kind).toBe("stopped");
  });

  it("groups a run of tool calls into one, and leaves empty text out", () => {
    const tool = (label) => ({ type: "tool", name: "x", label, status: "done" });
    const groups = groupParts([{ type: "text", text: "" }, tool("a"), tool("b"), { type: "text", text: "So" }, tool("c")]);
    expect(groups.map((g) => [g.kind, g.kind === "tools" ? g.tools.length : g.text])).toEqual(
      [["tools", 2], ["text", "So"], ["tools", 1]]);
    expect(toolsSummary([1])).toBe("Used 1 tool");
    expect(toolsSummary([1, 2, 3])).toBe("Used 3 tools");
  });
});

describe("a subagent's call", () => {
  const event = { turn_id: "t1", message_id: "c1", part_index: 1, name: "run_subagent" };

  it("keeps the brief and the report the stream brings", () => {
    const thread = createThread();
    applyEvent(thread, "tool", { ...event, label: "Research", status: "running" });
    expect(thread.messages[0].parts[1]).toEqual({ type: "tool", name: "run_subagent", label: "Research", status: "running" });
    applyEvent(thread, "tool", { ...event, label: "Research: Drift", status: "done", brief: "Look.", report: "Less." });
    expect(thread.messages[0].parts[1]).toMatchObject({ label: "Research: Drift", brief: "Look.", report: "Less." });
  });

  it("stands as a line of its own between the other calls", () => {
    const call = (name) => ({ type: "tool", name, label: name, status: "done" });
    const groups = groupParts(["a", "b", "run_subagent", "run_subagent", "c", "d"].map(call));
    expect(groups.map((g) => g.tools.map((t) => t.name))).toEqual([["a", "b"], ["run_subagent"], ["run_subagent"], ["c", "d"]]);
  });
});

describe("the words for days, times and refusals", () => {
  it("names a day as today, yesterday or its date, with the year when it is another", () => {
    const now = new Date("2026-12-19T12:00:00");
    expect(dayLabel(new Date("2026-12-19T00:10:00").toISOString(), now)).toBe("Today");
    expect(dayLabel(new Date("2026-12-18T23:50:00").toISOString(), now)).toBe("Yesterday");
    expect(dayLabel(new Date("2026-12-02T10:00:00").toISOString(), now)).toBe("Wed 2 Dec");
    expect(dayLabel(new Date("2025-12-02T10:00:00").toISOString(), now)).toBe("Tue 2 Dec 2025");
  });

  it("writes a time in 24 hours, in the athlete's zone", () => {
    expect(timeLabel(new Date("2026-12-19T07:05:00").toISOString())).toBe("07:05");
    expect(timeLabel("nope")).toBe("");
  });

  it("reads a refusal's code and sentence from either body the app answers", () => {
    expect(refusalOf({ data: { detail: { code: "COACH_CAP_REACHED", message: "Used up." } } }))
      .toEqual({ code: "COACH_CAP_REACHED", message: "Used up." });
    expect(refusalOf({ data: { detail: "Used up.", code: "COACH_CAP_REACHED" } }))
      .toEqual({ code: "COACH_CAP_REACHED", message: "Used up." });
    expect(refusalOf(new Error("x"))).toEqual({ code: null, message: null });
  });
});
