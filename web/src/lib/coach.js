// The Coach screen's thread, as plain data and pure steps, so every rule here is tested without a
// component: the messages in their order, the turn that is running, and what each stream event does
// to them. The store (coachStore.svelte.js) holds one thread in a rune and calls these on it; they
// mutate the thread they are given, which a rune's proxy turns into the screen's updates.
//
// The server's contract (GET /api/coach, the stream at /api/coach/stream): a message is
// {id, seq, role: "athlete" | "review" | "check" | "look" | "coach", created_at, turn_id, state, parts}; a coach message's
// parts are text ({type: "text", text}) and tool calls ({type: "tool", name, label, status}), in order; a subagent's
// call (traen/chat/subagent.py) also holds the coach's `brief` and, once it has reported, the `report`. A review is
// the weekly review traen sends in the night after Sunday (traen/chat/review.py), a check what traen sends when a
// check of that review found something (traen/chat/check.py): no parts, the screen names them. A look is what traen
// sends between two reviews when something happened (traen/chat/looks.py): no parts, `about` (what it was, in the
// athlete's words) and `quiet` (true once it changed nothing and asks nothing, so its answer folds; null while it
// runs). A message being written is `state: "streaming"` and may have no seq until it is stored. A turn is
// {id, status: "queued" | "running" | "done" | "failed" | "stopped", error}, and `hidden` when it was a look that
// failed and changed nothing: the screen leaves it out, since traen looks again.
//
// Order is by seq, a message with none after every stored one (in the order it came). A message is
// one entry by its id: an event that carries it again replaces it, except that a finished message is
// never put back to a streaming copy of itself (a late snapshot on reconnect). The athlete's own
// message is drawn the moment it is sent, under a local id; the server's copy, from the stream's echo
// or the send's answer, whichever comes first, takes its place and keeps its `key`, the one the screen
// draws it by, so the bubble stays where it is. A failed coach message stays where it
// is; while its turn runs again (a retry) it is not the answer, so the thinking line follows it.
import { DOW, MON, localToday } from "./dates.js";

/** The turn statuses during which the coach is answering. */
export const ACTIVE = new Set(["queued", "running"]);
export const isActive = (turn) => !!turn && ACTIVE.has(turn.status);

/** A thread with nothing in it yet. `note` is the latest progress note of the running turn. */
export function createThread() {
  return { messages: [], hasMore: false, turn: null, note: null };
}

/** Before (negative) or after (positive): by seq, a message with no seq last. */
export function compareMessages(a, b) {
  const sa = a.seq ?? null;
  const sb = b.seq ?? null;
  if (sa === null && sb === null) return 0;
  if (sa === null) return 1;
  if (sb === null) return -1;
  return sa - sb;
}

const textOf = (message) => (message.parts ?? []).filter((p) => p?.type === "text").map((p) => p.text).join("\n\n");

/** A message's words: its text parts, joined as paragraphs (what Copy copies). */
export const messageText = textOf;

/** The stored seqs at either end of the thread, or null. */
export function oldestSeq(thread) {
  return thread.messages.find((m) => m.seq != null)?.seq ?? null;
}
export function latestSeq(thread) {
  for (let i = thread.messages.length - 1; i >= 0; i--) if (thread.messages[i].seq != null) return thread.messages[i].seq;
  return null;
}

function place(thread, message) {
  const list = thread.messages;
  // Most messages arrive at the end; walk back to the first that sorts before this one.
  let at = list.length;
  while (at > 0 && compareMessages(list[at - 1], message) > 0) at -= 1;
  list.splice(at, 0, message);
}

/** A copy of `message` with parts that are whole objects (the stream may send a sparse list). */
function normalised(message) {
  return { ...message, parts: (message.parts ?? []).filter(Boolean).map((p) => ({ ...p })) };
}

/**
 * Insert `message`, or replace the one with its id. The athlete's own message from the server takes
 * the place of the local copy drawn when it was sent (the first with the same words).
 * @returns {boolean} whether the thread changed
 */
export function upsertMessage(thread, message) {
  if (!message?.id) return false;
  const list = thread.messages;
  const at = list.findIndex((m) => m.id === message.id);
  if (at !== -1) {
    const current = list[at];
    // A finished message never goes back to a streaming copy of itself; a failed one does, retried.
    if ((current.state === "complete" || current.state === "stopped") && message.state === "streaming") return false;
    const next = normalised(message);
    if (current.key) next.key = current.key;
    if ((current.seq ?? null) === (next.seq ?? null)) {
      list[at] = next;
    } else {
      list.splice(at, 1);
      place(thread, next);
    }
    return true;
  }
  const next = normalised(message);
  if (message.role === "athlete") {
    const local = list.findIndex((m) => m.local && textOf(m) === textOf(message));
    // The server's copy keeps the local one's key, so the screen keeps the bubble it drew.
    if (local !== -1) next.key = list.splice(local, 1)[0].key;
  }
  place(thread, next);
  return true;
}

/** Take a local message away (its send failed, or the server's copy is in). */
export function removeMessage(thread, id) {
  const at = thread.messages.findIndex((m) => m.id === id);
  if (at !== -1) thread.messages.splice(at, 1);
}

let localCount = 0;
/** The athlete's message as it is drawn the moment it is sent, before the server has it. */
export function localMessage(text, now = new Date()) {
  localCount += 1;
  return {
    id: `local:${localCount}`, key: `local:${localCount}`, seq: null, role: "athlete", created_at: now.toISOString(),
    turn_id: null, state: "complete", parts: [{ type: "text", text }], local: true,
  };
}

/** Merge a page of messages (a read, or a reconnect's replay). */
export function mergeMessages(thread, messages) {
  for (const message of messages ?? []) upsertMessage(thread, message);
}

/** The coach message an event names, made as an empty streaming one when it is not here yet. */
function coachMessage(thread, { message_id: id, turn_id: turnId }, now) {
  let message = thread.messages.find((m) => m.id === id);
  if (!message) {
    message = { id, seq: null, role: "coach", created_at: now.toISOString(), turn_id: turnId ?? null,
                state: "streaming", parts: [] };
    place(thread, message);
    message = thread.messages.find((m) => m.id === id);
  }
  return message;
}

/** The part at `index`, the gaps before it filled with empty text that a later event can replace. */
function partAt(message, index) {
  while (message.parts.length <= index) message.parts.push({ type: "text", text: "" });
  return message.parts[index];
}

const FINAL_STATE = { done: "complete", failed: "failed", stopped: "stopped" };
// A turn only moves on: queued, then running, then its end. The send's answer can land after the stream
// has said the turn ran or even ended, and must not put it back.
const STAGE = { queued: 0, running: 1, done: 2, failed: 2, stopped: 2 };

/**
 * A turn's new status: the latest turn wins, a turn never steps back, and a finished turn finishes its
 * coach message. `retried`: the retry's own answer, which takes a failed turn back to queued.
 */
export function applyTurn(thread, turn, { retried = false } = {}) {
  if (!turn?.id) return;
  const current = thread.turn;
  // A late word on an earlier turn does not replace the one that is running now.
  if (current && current.id !== turn.id && isActive(current) && !isActive(turn)) return;
  if (current?.id === turn.id && (STAGE[turn.status] ?? 0) < (STAGE[current.status] ?? 0)
      && !(retried && current.status === "failed")) return;
  thread.turn = { ...turn };
  if (isActive(turn)) return;
  if (thread.note?.turnId === turn.id) thread.note = null;
  if (turn.hidden) {
    for (const { id } of thread.messages.filter((m) => m.turn_id === turn.id)) removeMessage(thread, id);
    return;
  }
  for (const m of thread.messages) {
    if (m.role === "coach" && m.turn_id === turn.id && m.state === "streaming") m.state = FINAL_STATE[turn.status] ?? "complete";
  }
}

/**
 * Apply one stream event to the thread. `name` is the event's name, `data` its parsed JSON.
 * @returns {boolean} whether the thread changed
 */
export function applyEvent(thread, name, data, now = new Date()) {
  if (!data || typeof data !== "object") return false;
  switch (name) {
    case "message":
      return upsertMessage(thread, data.message);
    case "turn":
      applyTurn(thread, data);
      return true;
    case "delta": {
      if (!data.message_id || !Number.isInteger(data.part_index)) return false;
      const message = coachMessage(thread, data, now);
      if (message.state !== "streaming") return false;
      const part = partAt(message, data.part_index);
      if (part.type !== "text") message.parts[data.part_index] = { type: "text", text: data.text ?? "" };
      else part.text += data.text ?? "";
      return true;
    }
    case "tool": {
      if (!data.message_id || !Number.isInteger(data.part_index)) return false;
      const message = coachMessage(thread, data, now);
      if (message.state !== "streaming") return false;
      partAt(message, data.part_index);
      const { name, label, status, brief, report } = data;
      message.parts[data.part_index] = { type: "tool", name, label, status, ...(brief && { brief }), ...(report && { report }) };
      return true;
    }
    case "note":
      if (!data.text) return false;
      thread.note = { turnId: data.turn_id ?? null, text: data.text };
      return true;
    default:
      return false;
  }
}

// The call that starts a subagent: a line of its own, never folded among others, since the athlete can open it.
const SUBAGENT = "run_subagent";

/** A coach message's parts as the screen draws them: each text, each run of tool calls as one group, and each
 * subagent's call as a group of its own. */
export function groupParts(parts) {
  const out = [];
  (parts ?? []).forEach((part, index) => {
    if (part?.type === "tool") {
      const last = out[out.length - 1];
      const joins = last?.kind === "tools" && ![part, last.tools[0]].some((t) => t.name === SUBAGENT);
      if (joins) last.tools.push(part);
      else out.push({ kind: "tools", key: `t${index}`, tools: [part] });
    } else if (part?.type === "text" && part.text) {
      out.push({ kind: "text", key: `x${index}`, text: part.text });
    }
  });
  return out;
}

/** "Used 3 tools", the line a finished group of tool calls folds into. */
export function toolsSummary(tools) {
  return tools.length === 1 ? "Used 1 tool" : `Used ${tools.length} tools`;
}

/** "Today", "Yesterday", else "Tue 3 Dec" (with the year when it is not this one): the day an instant fell on, here. */
export function dayLabel(iso, now = new Date()) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const day = localToday(d);
  if (day === localToday(now)) return "Today";
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  if (day === localToday(yesterday)) return "Yesterday";
  const year = d.getFullYear() === now.getFullYear() ? "" : ` ${d.getFullYear()}`;
  return `${DOW[d.getDay()]} ${d.getDate()} ${MON[d.getMonth()]}${year}`;
}

/** "07:42": an instant's time of day, here. */
export function timeLabel(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** After this long without a message, the next one starts a new conversation (the owner, 2026-12-20). */
export const NEW_CONVERSATION_MS = 60 * 60 * 1000;

// A look that changed something or asks: like a weekly review, it waits for the athlete.
const tells = (message) => message.role === "look" && message.quiet === false;
// Only the athlete, or the weekly review, starts a conversation after a gap: an answer that comes late (a retry) stays
// with its question, a check with its review, and a quiet look with what came before it. A look that tells starts one
// whatever the gap: traen makes it only once the athlete has been quiet for an hour.
const opens = (message) => message.role === "athlete" || message.role === "review";
const startsAfterGap = (messages, i) => i > 0 && (tells(messages[i]) || (opens(messages[i])
  && Date.parse(messages[i].created_at) - Date.parse(messages[i - 1].created_at) > NEW_CONVERSATION_MS));

/**
 * Where the conversation the athlete is in begins: the index in `messages` of its first message. An
 * athlete message (or a weekly review) more than an hour after the one before it starts a new one, and so
 * does a look that tells them something, and opening the screen (at `opened`, ms) more than an hour after
 * the last message, unless the coach is answering (`live`) or the conversation is a review or a look the
 * athlete has not written in yet (it waits for them, and their first words after it, or a look, join it):
 * then every message is earlier and the index is their count. The screen folds what lies before it under
 * one row that opens it again.
 */
export function conversationStart(messages, opened = Date.now(), { live = false } = {}) {
  let start = 0;
  for (let i = 1; i < messages.length; i += 1) {
    // The athlete's first words after a review answer it, however late: they join its conversation, and so does a look.
    if (startsAfterGap(messages, i) && !(messages[i].role !== "review" && awaitsAthlete(messages, start, i))) start = i;
  }
  const last = messages.at(-1);
  if (last && !live && !awaitsAthlete(messages, start, messages.length)
      && opened - Date.parse(last.created_at) > NEW_CONVERSATION_MS) start = messages.length;
  return start;
}

// Whether the conversation from `start` is a review, or a look that tells, the athlete has not written in before `end`.
const awaitsAthlete = (messages, start, end) => !!messages[start]
  && (messages[start].role === "review" || tells(messages[start]))
  && !messages.slice(start, end).some((m) => m.role === "athlete");

/** A look's name on the screen: "Looked at your comment and your test", with ", no change" when it is quiet. */
export function lookName({ about = [], quiet = null }) {
  const things = about.length > 1 ? `${about.slice(0, -1).join(", ")} and ${about.at(-1)}` : about[0] ?? "your training";
  return `${quiet === null ? "Looking at" : "Looked at"} ${things}${quiet ? ", no change" : ""}`;
}

/**
 * The thread as the screen lays it out, in order: a day's separator before its first message (and the
 * time before a message that starts a new conversation the same day), each message (a weekly review, a
 * check of one and a look between two as its own row, which carries its time), and, while the
 * coach is answering and has written nothing yet, its waiting row (the thinking line); a failed or
 * stopped turn the coach wrote nothing for ends on a row that says so. A quiet look's answer is folded
 * under its row (`folds`) unless `looksOpen` holds the look's id. `sending` is a send on its way
 * (the turn is not known yet); `from` leaves out the messages before it (folded). Each row has a
 * stable `key`.
 */
export function threadRows(thread, { now = new Date(), sending = false, from = 0, looksOpen = {} } = {}) {
  const rows = [];
  const foldedTurns = new Set();
  const answers = (turnId) => thread.messages.some((m) => m.role === "coach" && m.turn_id === turnId);
  let day = null;
  thread.messages.forEach((message, i) => {
    if (i < from || (message.role === "coach" && foldedTurns.has(message.turn_id))) return;
    const d = localToday(new Date(message.created_at));
    if (d !== day) {
      day = d;
      rows.push({ kind: "day", key: `day:${d}`, label: dayLabel(message.created_at, now) });
    } else if (startsAfterGap(thread.messages, i) && message.role === "athlete") {
      rows.push({ kind: "day", key: `gap:${message.id}`, label: timeLabel(message.created_at) });
    }
    if (message.role === "review" || message.role === "check") {
      rows.push({ kind: message.role, key: message.id, label: timeLabel(message.created_at) });
    } else if (message.role === "look") {
      const folds = message.quiet === true && answers(message.turn_id);
      const open = folds && !!looksOpen[message.id];
      if (folds && !open) foldedTurns.add(message.turn_id);
      rows.push({ kind: "look", key: message.id, label: timeLabel(message.created_at), name: lookName(message), folds, open });
    } else rows.push({ kind: "message", key: message.id, message });
  });
  if (from > 0 && from >= thread.messages.length && !sending) return rows; // the last turn is folded with its messages
  const turn = thread.turn;
  const answered = turn && thread.messages.some((m) => m.role === "coach" && m.turn_id === turn.id
    && !(m.state === "failed" && isActive(turn)));
  if ((sending || isActive(turn)) && !answered) rows.push({ kind: "waiting", key: `waiting:${turn?.id ?? "send"}` });
  else if (turn?.status === "failed" && !answered && !turn.hidden) rows.push({ kind: "failed", key: `failed:${turn.id}`, turnId: turn.id });
  else if (turn?.status === "stopped" && !answered) rows.push({ kind: "stopped", key: `stopped:${turn.id}` });
  return rows;
}

/** The refusal an error carries: its code and its one sentence, from either body shape the app answers. */
export function refusalOf(error) {
  const data = error?.data ?? {};
  const detail = data.detail;
  const code = data.code ?? (detail && typeof detail === "object" ? detail.code : null) ?? null;
  const message = typeof detail === "string" ? detail : (detail && typeof detail === "object" ? detail.message : null) ?? null;
  return { code, message };
}
