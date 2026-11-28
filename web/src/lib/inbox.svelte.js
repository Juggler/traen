// The athlete's check-ins — the daily questions their Claude schedules with
// create_check_in, shown on Today and answered in place.
//
// They arrive with the dashboard state: interactions.svelte.js reads `/api/state`
// and hands its `due_questions` here (`receiveCheckIns`), so the card costs no read
// of its own. The server sends exactly the ones asked on that day
// (`traen.interactions.schedule`), so nothing here decides it again.
//
// Answering is optimistic per item: the row flips to its answered state at once
// and rolls back if the POST didn't land. A reload is always the truth.
//
// The reconcile rule below exists because of a measured production defect, recorded
// in b5ff3d60:wiki/overall-project/app-performance.md as root cause A. The questions' read
// (then `/api/inbox`) answered in 7–14 s and every return-to-app fired one, so an
// athlete who answered a card mid-flight watched it reopen blank: the response had
// been assembled BEFORE their answer committed, so it carried `answered: false`, and
// the store assigned it wholesale over the confirmed state. The answer was in the
// database the whole time — a UI-truth defect that, from the athlete's chair, is
// indistinguishable from losing the answer. They did not file the rest of that
// check-in. `/api/state` can race an answer the same way.
//
// Making the request faster narrows the window. Only reconciling closes it.
import { fetchJson } from "./api.js";

/** The check-ins in `/api/state`'s `due_questions`, as the card renders them: each
 *  with the day's answer (null until given).
 *  A question's id is the item's id: it is what the answer is posted to. */
export function checkInItems(dueQuestions) {
  return (dueQuestions ?? [])
    .map((q) => ({
      id: q.id,
      kind: q.kind,
      title: q.prompt,
      body: q.why ?? null,
      answer: q.answer ?? null,
      answered: !!String(q.answer ?? "").trim(),
    }));
}

/** Merge a freshly-fetched list over the answers this client has already sent.
 *
 *  `pending` maps item id → `{ fields: {...} }`: an answer committed here; overlay it
 *  until the server says so itself.
 *
 *  Returns the merged list plus the ids whose pending write is `settled` — the
 *  server's own payload now agrees, or no longer carries the item at all. The
 *  caller retires those, which is what stops an overlay outliving the truth it
 *  was protecting: a one-request lie, never a permanent one.
 */
export function reconcileItems(incoming, pending) {
  const writes = pending ?? {};
  const items = [];
  const settled = [];
  const seen = new Set();

  for (const item of incoming ?? []) {
    const write = writes[item.id];
    if (!write) {
      items.push(item);
      continue;
    }
    seen.add(item.id);
    if (item.answered) {
      // The payload carries the answer: the write has landed and the overlay has
      // nothing left to protect.
      settled.push(item.id);
      items.push(item);
      continue;
    }
    items.push({ ...item, ...write.fields });
  }

  // A pending write for an item the payload no longer carries is settled too —
  // there is nothing left to overlay it onto.
  for (const id of Object.keys(writes)) if (!seen.has(id)) settled.push(id);

  return { items, settled };
}

// `date` is the day the items were read for (the athlete's, as the server says): an
// answer is posted for that day, so the card and the write agree on which day's
// answer it is.
//
// `errors` holds a failed answer per item; `refused` the reason when the failure was the
// server refusing it (409: a day outside the check-in's window or after the athlete's
// today, a value that does not fit its kind; the same gates answer_check_in meets), so
// the card says why instead of blaming the connection.
export const inbox = $state({ items: [], date: null, answering: {}, errors: {}, refused: {}, error: null });

/** The server's reason when it refused the answer, else null. Only a 409 carries one the
 *  card may show: any other failure's text is not written for the athlete. */
function refusalReason(e) {
  return e?.status === 409 && typeof e.data?.detail === "string" ? e.data.detail : null;
}

// Answers this client has sent that the server has not echoed back yet, each with
// the day it answered. NOT $state: nothing renders it — it exists so a slow in-flight
// read cannot land an older truth on top of a newer one (the reconcile rule above
// carries the why). Retired per item as soon as the server's own payload agrees, or a read is for
// another day: a check-in asks again each day, so yesterday's answer is never today's.
let pending = {};

/** Test seam — the module holds cross-call state, so a test needs a clean slate. */
export function _resetPending() {
  pending = {};
}

/** Take in the check-ins of a fresh `/api/state` read for `date`. NOT a wholesale
 *  assignment: the read may have been assembled before an answer that has since
 *  committed here. */
export function receiveCheckIns(dueQuestions, date) {
  for (const [id, write] of Object.entries(pending)) if (write.day !== date) delete pending[id];
  const { items, settled } = reconcileItems(checkInItems(dueQuestions), pending);
  inbox.items = items;
  inbox.date = date;
  for (const id of settled) delete pending[id];
  inbox.error = null;
}

/** The state read failed. Non-fatal by design: the card says so beside whatever it
 *  already shows, and offers a retry. */
export function checkInsFailed(error) {
  inbox.error = String(error);
}

/** Patch one item in place, preserving array identity semantics for reactivity. */
function patch(id, fields) {
  inbox.items = inbox.items.map((i) => (i.id === id ? { ...i, ...fields } : i));
}

export async function answerItem(item, value) {
  const text = String(value ?? "").trim();
  if (!text || inbox.answering[item.id]) return false;
  // Rollback restores THIS item's prior fields, not the whole array. Capturing
  // the array would make a failed answer revert a list a concurrent read had
  // legitimately refreshed in the meantime — the same clobber this module exists
  // to prevent, arriving by the error path.
  const before = inbox.items.find((i) => i.id === item.id);
  const restore = { answered: before?.answered ?? false, answer: before?.answer ?? null };
  inbox.answering = { ...inbox.answering, [item.id]: true };
  const { [item.id]: _cleared, ...restErrors } = inbox.errors;
  inbox.errors = restErrors;
  const { [item.id]: _unrefused, ...restRefused } = inbox.refused;
  inbox.refused = restRefused;
  const fields = { answered: true, answer: text };
  const day = inbox.date;
  // Registered BEFORE the await, because the read that will overwrite this may
  // already be in flight — that is exactly the 2026-09-01 defect.
  pending[item.id] = { fields, day };
  patch(item.id, fields);
  try {
    await fetchJson(`/api/questions/${encodeURIComponent(item.id)}/answers`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(day ? { value: text, date: day } : { value: text }),
    });
    return true;
  } catch (e) {
    delete pending[item.id];
    patch(item.id, restore); // rollback, this item only
    inbox.errors = { ...inbox.errors, [item.id]: String(e) };
    const reason = refusalReason(e);
    if (reason) inbox.refused = { ...inbox.refused, [item.id]: reason };
    return false;
  } finally {
    const { [item.id]: _done, ...rest } = inbox.answering;
    inbox.answering = rest;
  }
}
