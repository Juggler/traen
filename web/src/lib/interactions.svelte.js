// Live interaction overlay, separate from the snapshot. Comments, check-ins and
// timers load with the dashboard state (`/api/state`). `completions` is now a
// purely OPTIMISTIC overlay: marking a session done creates a real manual activity
// row server-side (same table as Garmin), so the durable truth lives in the
// snapshot — the overlay only bridges the moment between the click and a page
// read issued after the write was acknowledged (`completionsFor`).
import { fetchJson } from "./api.js";
import { auth } from "./auth.svelte.js";
import { loadSession } from "./pages.js";
import { checkInsFailed, receiveCheckIns } from "./inbox.svelte.js";
import { rowKey } from "./strength.js";
import { elapsedSeconds } from "./timer.js";

export const interactions = $state({
  completions: {}, comments: {}, planVersion: 0,
  // A comment, completion tick, stopwatch or strength log write that did not land, by its control:
  // "comment:<id>", "done:<id>" (the tick, on Today and the session), "timer:<id>" (the stopwatch),
  // "strength:<id>" (the log's save) → the sentence the control shows beside itself (WRITE_FAILED),
  // once the write's optimistic change is taken back. Its next try clears it.
  writeErrors: {},
  // A state read is in flight (the check-ins card's retry waits on it).
  loading: false,
  strengthSaving: {}, strengthSavedAt: {}, timers: {},
  // The sets a tick brought back from a kept log and what duration it wrote, keyed by session id,
  // until that session's form takes them in (`takeRestoredSets`): it saves a whole log.
  strengthRestored: {},
  // Swim reports, keyed by session id. `swimJobs` is the server's parse JOB
  // for the session — queued/running while the model reads it, then a draft
  // awaiting an answer or a failure with the text to reword (a written job is
  // dropped here: the snapshot renders it). `swimSending` is a request of ours
  // in flight (never let a second press start a second parse), `swimErrors` a
  // request that failed to reach the server, `swimPollTrouble` a poll that
  // keeps failing while the job itself carries on.
  swimJobs: {}, swimSending: {}, swimErrors: {}, swimPollTrouble: {},
});

let activeLoads = 0;
// State reads in the order they were issued: one that lands after a later one was taken is older
// than the state on screen, and is dropped (the screen already holds a newer read).
let readsIssued = 0;
let readTaken = 0;
// Session id → how many writes of its clock have landed (the per-key count the session reports'
// saves keep), and how many are on their way: a state read issued before one landed, or that lands
// while one is on its way, keeps the clock on screen (a discard's DELETE in flight keeps it gone).
const timerWrites = new Map();
const timerPending = new Map();

// What a control says when its write did not land (`writeErrors`), by the step that failed. A strength
// log's save says whether the server refused the sets (a 4xx: sending the same again is refused again)
// or was not reached; the server's own words are not written for the athlete.
const WRITE_FAILED = {
  add: "Couldn’t save your note. Try again.",
  mark: "Couldn’t mark it completed. Try again.",
  unmark: "Couldn’t unmark it. Try again.",
  start: "Couldn’t start the clock. Try again.",
  stop: "Couldn’t stop the clock. Try again.",
  discard: "Couldn’t discard the clock. Try again.",
  save: "Couldn’t save these sets. Try again.",
  refused: "The server refused these sets, so they are not saved.",
};

// The server answered, and refused the request: a 4xx status (api.js's HttpError), judged by its status.
const refused = (e) => Number(e?.status) >= 400 && Number(e.status) < 500;

/** Whether the server refused a session's last save of its log: sending the same again is refused again. */
export const strengthRefused = (id) => interactions.writeErrors[`strength:${id}`] === WRITE_FAILED.refused;

// `step` null clears the control's error, at its next try.
function setWriteError(key, step) {
  if (!step && !(key in interactions.writeErrors)) return;
  const next = { ...interactions.writeErrors };
  if (step) next[key] = WRITE_FAILED[step];
  else delete next[key];
  interactions.writeErrors = next; // new ref → reactivity
}

async function writeTimer(id, path, method) {
  timerPending.set(id, (timerPending.get(id) ?? 0) + 1);
  try {
    const answer = await fetchJson(path, { method });
    timerWrites.set(id, (timerWrites.get(id) ?? 0) + 1);
    return answer;
  } finally {
    const left = timerPending.get(id) - 1;
    if (left) timerPending.set(id, left);
    else timerPending.delete(id);
  }
}

export async function loadInteractions(current = () => true) {
  const version = auth.version;
  const issued = ++readsIssued;
  const written = new Map(timerWrites);
  activeLoads += 1;
  interactions.loading = true;
  try {
    // No date: the server reads the check-ins on the ATHLETE's day, the day Today's plan
    // and Claude's own check-in reads are keyed to, and says which day that was.
    const data = await fetchJson("/api/state", { cache: "no-store" });
    if (version !== auth.version || !current()) return false;
    if (issued < readTaken) return true;
    readTaken = issued;
    interactions.comments = data.comments ?? {};
    // The day's check-ins, for the card on Today (inbox.svelte.js).
    receiveCheckIns(data.due_questions, data.date ?? null);
    // Session stopwatches. A clock started before a reload (or before the tab
    // died mid-session) comes back from the row, not from anything held here.
    const timers = Object.fromEntries(Object.entries(data.timers ?? {}).map(([id, timer]) => [id, stamp(timer)]));
    for (const id of new Set([...timerWrites.keys(), ...timerPending.keys()])) {
      if (!timerPending.has(id) && (written.get(id) ?? 0) === timerWrites.get(id)) continue;
      if (interactions.timers[id]) timers[id] = interactions.timers[id];
      else delete timers[id];
    }
    interactions.timers = timers;
    return true;
  } catch (e) {
    if (version !== auth.version || !current()) return false;
    if (issued < readTaken) return true;
    checkInsFailed(e); // non-fatal: graphs/plan still render from the snapshot
    return false;
  } finally {
    activeLoads -= 1;
    interactions.loading = activeLoads > 0;
  }
}

/** The check-ins card's "Try again": one more state read, unless one is already on
 *  its way. */
export function retryInteractions() {
  if (activeLoads) return undefined;
  return loadInteractions();
}

// ── session stopwatch ────────────────────────────────────────────────────────
// The server stamps the start and computes the elapsed total; `received_at`
// records when its reading reached us, so the running display advances on the
// browser's own elapsed time rather than on a comparison of two clocks.

const stamp = (timer) => ({ ...timer, received_at: Date.now() });

function rememberTimer(id, timer) {
  interactions.timers = { ...interactions.timers, [id]: stamp(timer) };
}

// A 2xx whose answer could not be read carries no reading (api.js): the state is read for it.
const isReading = (timer) => typeof timer?.running === "boolean";

export async function startSessionTimer(id) {
  setWriteError(`timer:${id}`, null);
  try {
    const timer = await writeTimer(id, `/api/sessions/${id}/timer/start`, "POST");
    if (isReading(timer)) rememberTimer(id, timer);
    else await loadInteractions();
    return true;
  } catch {
    setWriteError(`timer:${id}`, "start");
    return false; // nothing started — the button stays a start button
  }
}

// Returns the stopped reading, or null if the stop didn't land: the caller then
// falls back to the clock it was already showing rather than losing the total.
export async function stopSessionTimer(id) {
  if (!interactions.timers[id]) return null;
  setWriteError(`timer:${id}`, null);
  try {
    const stopped = await writeTimer(id, `/api/sessions/${id}/timer/stop`, "POST");
    if (!isReading(stopped)) { await loadInteractions(); return null; }
    rememberTimer(id, stopped);
    return stopped;
  } catch {
    setWriteError(`timer:${id}`, "stop");
    return null;
  }
}

export async function discardSessionTimer(id) {
  const previous = interactions.timers[id];
  const next = { ...interactions.timers };
  delete next[id];
  interactions.timers = next; // optimistic (new ref → reactivity)
  setWriteError(`timer:${id}`, null);
  try {
    await writeTimer(id, `/api/sessions/${id}/timer`, "DELETE");
  } catch {
    // Restore the reading untouched — a re-stamp would reset the count.
    if (previous) interactions.timers = { ...interactions.timers, [id]: previous };
    setWriteError(`timer:${id}`, "discard");
  }
}

// `sent`: for a session read again after an unread answer, the sets each form's saves sent, by form.
function rememberRestoredSets(id, activity, sent = undefined) {
  if (!activity?.restored_sets?.length) return;
  interactions.strengthRestored = {
    ...interactions.strengthRestored,
    [id]: { sets: activity.restored_sets, duration_minutes: activity.duration_minutes, sent },
  };
}

// Sessions whose strength save was taken but its answer unread: which sets that save brought back is
// unknown until the session is read again, and the open form saves a whole log. Each holds, by the form
// that sent them (its draft), the coordinates of the sets those saves sent (`rowKey`): they are that
// form's own, which it never takes back, and every other form's to take in.
const owedLogReads = new Map();

function oweLogRead(id, sent, form) {
  const forms = owedLogReads.get(id) ?? new Map();
  const keys = forms.get(form) ?? new Set();
  for (const set of sent ?? []) keys.add(rowKey(set));
  forms.set(form, keys);
  owedLogReads.set(id, forms);
}

/** Read the session again for such a save, and keep the logged sets for its form as that answer would
 *  have named them (`takeRestoredSets`). True when nothing is owed; else a promise of whether the read
 *  landed. The form's save queue waits on it (StrengthSetTable), so no save goes out before it. */
export function settleStrengthLog(id) {
  if (!owedLogReads.has(id)) return true;
  return (async () => {
    try {
      const fresh = await loadSession(id);
      const sent = owedLogReads.get(id) ?? new Map();
      owedLogReads.delete(id);
      const sets = (fresh.structure?.blocks ?? []).flatMap((block) => (block.items ?? [])
        .flatMap((item) => (item.sets ?? []).map((set) => set.actual).filter(Boolean)));
      rememberRestoredSets(id, { restored_sets: sets, duration_minutes: fresh.execution?.strength?.duration_minutes ?? null }, sent);
      return true;
    } catch {
      return false;
    }
  })();
}

/** Hand a session's form (its draft, as it saves with `saveStrengthCompletion`) the sets a tick brought
 *  back, once. The form that sent a save whose answer was unread skips the sets it sent, so a row it
 *  cleared while the save was on its way stays clear; a form opened since takes them all, as it never
 *  knew them. Undefined when there are none. */
export function takeRestoredSets(id, form = null) {
  const restored = interactions.strengthRestored[id];
  if (!restored) return undefined;
  const rest = { ...interactions.strengthRestored };
  delete rest[id];
  interactions.strengthRestored = rest;
  const own = restored.sent?.get(form);
  const sets = own ? restored.sets.filter((set) => !own.has(rowKey(set))) : restored.sets;
  return sets.length ? { sets, duration_minutes: restored.duration_minutes } : undefined;
}

// ── the completion overlay ───────────────────────────────────────────────────
// A mark holds until the page on screen states it. A page read takes a stamp when it is issued
// (`pageReadStamp`), a write's acknowledgement one when it lands: a page read issued after the
// acknowledgement holds the write, so on that page the server's status wins (`completionsFor`).
// A write in flight, or a page read issued before its acknowledgement, keeps the mark. Each page
// is judged by its own stamp, so a fresh Session page does not unmark Today's older copy.
//
// Per session, while writes are on their way: the mark the server confirmed last (as the overlay
// held it when the first of them went out, then each write that lands) and the writes still in
// flight, oldest first. The mark shown is the newest in-flight write's, else the confirmed one. A
// write that lands confirms its mark and settles every older write with it; a write that fails
// drops out, and once none is left the confirmed mark is back.
let clock = 0;
const acked = {};      // session id → the stamp of the acknowledgement behind the mark shown
const confirmed = {};  // session id → { done, ack }: the confirmed mark (done undefined: none) and its stamp
const inFlight = {};   // session id → its writes on their way, oldest first
const latest = {};     // session id → the athlete's latest write, the one whose failure its control reports

/** A page read's stamp, taken when the read is issued. */
export const pageReadStamp = () => ++clock;

/** A clock left running this long is one forgotten, not a session under way. */
const LONGEST_SESSION_S = 4 * 3600;

/** Whether a session is under way: its clock runs. */
export function underWay(id) {
  const timer = interactions.timers[id];
  return !!timer?.running && elapsedSeconds(timer, Date.now()) < LONGEST_SESSION_S;
}

/** The marks that still apply to the page a read issued at `stamp` returned, and "live" for a session under way. */
export function completionsFor(stamp = 0) {
  const out = {};
  for (const id of Object.keys(interactions.timers)) if (underWay(id)) out[id] = "live";
  for (const [id, done] of Object.entries(interactions.completions)) {
    if (!(id in out) && (!(id in acked) || acked[id] > stamp)) out[id] = done;
  }
  return out;
}

// Put the session's mark on screen: the newest write in flight, for every page; else the confirmed one,
// and the session's writes are settled.
function showMark(id) {
  const writes = inFlight[id];
  const next = { ...interactions.completions };
  if (writes.length) {
    next[id] = writes[writes.length - 1].done;
    delete acked[id];
  } else {
    const { done, ack } = confirmed[id];
    if (done === undefined) delete next[id];
    else next[id] = done;
    if (ack === undefined) delete acked[id];
    else acked[id] = ack;
    delete inFlight[id];
    delete confirmed[id];
  }
  interactions.completions = next; // optimistic (new ref → reactivity)
}

function mark(id, done) {
  if (!inFlight[id]) {
    confirmed[id] = { done: interactions.completions[id], ack: acked[id] };
    inFlight[id] = [];
  }
  const write = { id, done };
  inFlight[id].push(write);
  latest[id] = write;
  showMark(id);
  return write;
}

/** A write landed: its mark is confirmed, and every older write still on its way is settled with it.
 *  False for an answer to a write a newer one already settled, which changes nothing (nor may its
 *  caller act on it). */
function acknowledge(write) {
  const at = inFlight[write.id]?.indexOf(write) ?? -1;
  if (at < 0) return false;
  confirmed[write.id] = { done: write.done, ack: ++clock };
  inFlight[write.id].splice(0, at + 1);
  showMark(write.id);
  return true;
}

/** A write failed: it drops out, and the mark shown is the newest write still on its way, else the
 *  confirmed one. True when it was the athlete's latest write, whose control then says so; an older
 *  one's failure is the newer one's to settle, and never speaks over it. */
function rollBack(write) {
  const writes = inFlight[write.id];
  const at = writes?.indexOf(write) ?? -1;
  if (at < 0) return false;
  writes.splice(at, 1);
  showMark(write.id);
  return latest[write.id] === write;
}

// `current` is the session's effective done-state (the caller derives it from
// session.status) — the overlay starts empty, so it can't be the toggle source.
export async function toggleCompletion(id, current) {
  const next = current === undefined ? !interactions.completions[id] : !current;
  const write = mark(id, next);
  setWriteError(`done:${id}`, null);
  try {
    const answer = await fetchJson(`/api/sessions/${id}/completion`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ completed: next }),
      retry: true, // idempotent: the handler sets a target state, never appends
    });
    // Taken back: what no form took in went back with it, and must not fill a form opened later. A
    // newer tap that already landed has the last word on the sets too.
    if (acknowledge(write)) {
      if (next) rememberRestoredSets(id, answer?.activity);
      else takeRestoredSets(id);
    }
    // Ticked, the session is over: a clock left running would go on saying it is under way.
    if (next && interactions.timers[id]?.running) await stopSessionTimer(id);
    // The mark is a real activity row now — plan status AND the load/stats
    // views changed. Signal App to refetch the snapshot.
    interactions.planVersion += 1;
    return true;
  } catch {
    if (rollBack(write)) setWriteError(`done:${id}`, next ? "mark" : "unmark");
    return false;
  }
}

/** Save a strength session's whole log. `form` is the form that sends it (its draft), which
 *  `takeRestoredSets` knows by it. */
export async function saveStrengthCompletion(id, strength, form = null) {
  const write = mark(id, true);
  interactions.strengthSaving = { ...interactions.strengthSaving, [id]: true };
  setWriteError(`strength:${id}`, null);
  try {
    const answer = await fetchJson(`/api/sessions/${id}/completion`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ completed: true, strength }),
      retry: true, // idempotent: the handler sets a target state, never appends
    });
    const fresh = acknowledge(write); // stale once a newer tap landed: its sets are not the form's to fill
    if (answer?.activity) { if (fresh) rememberRestoredSets(id, answer.activity); }
    else { oweLogRead(id, strength?.sets, form); await settleStrengthLog(id); } // taken, its answer unread
    interactions.strengthSavedAt = {
      ...interactions.strengthSavedAt,
      [id]: new Date().toISOString(),
    };
    setWriteError(`strength:${id}`, null);
    interactions.planVersion += 1;
    return true;
  } catch (e) {
    rollBack(write);
    setWriteError(`strength:${id}`, refused(e) ? "refused" : "save");
    return false;
  } finally {
    interactions.strengthSaving = { ...interactions.strengthSaving, [id]: false };
  }
}

/** Add a comment to a session, shown at once. True once the server took it; false when it did not (the
 *  comment is taken back off the list and `writeErrors["comment:<id>"]` says so), so the caller keeps
 *  the athlete's text to send again. */
export async function addComment(id, raw) {
  const text = (raw ?? "").trim();
  if (!text) return false;
  setWriteError(`comment:${id}`, null);
  const temp = { id: `tmp-${Date.now()}`, body: text, created_at: new Date().toISOString() };
  const prev = interactions.comments[id] ?? [];
  interactions.comments = { ...interactions.comments, [id]: [...prev, temp] }; // optimistic (new refs)
  try {
    const saved = await fetchJson(`/api/sessions/${id}/comments`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ body: text }),
    });
    interactions.comments = {
      ...interactions.comments,
      // An answer that could not be read keeps the comment as sent, until the next read.
      [id]: (interactions.comments[id] ?? []).map((c) => (c.id === temp.id && saved?.id ? saved : c)),
    };
    return true;
  } catch {
    interactions.comments = {
      ...interactions.comments,
      [id]: (interactions.comments[id] ?? []).filter((c) => c.id !== temp.id),
    };
    setWriteError(`comment:${id}`, "add");
    return false;
  }
}


// ── swim reports ─────────────────────────────────────────────────────────────
//
// A parse is a JOB the server runs off the request's back: Send creates it and
// answers at once, and this store polls the job until it settles. The job
// outlives the tab — a composer that mounts later asks for the latest job and
// picks up where the poll left off — and the athlete's words live on the row,
// so nothing typed is ever lost to a timeout. Polling never gives up on its
// own: a poll that fails is a poll that failed, not a parse that did.

export const SWIM_POLL_MS = 2500;
const SWIM_ACTIVE = new Set(["queued", "running"]);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
// session id → the running poll's control record. One poll per session,
// whoever asked for it; a composer unmounting does not stop it.
const swimPolls = new Map();

function setSwimJob(id, job) {
  const rest = { ...interactions.swimJobs };
  if (job == null) delete rest[id];
  else rest[id] = job;
  interactions.swimJobs = rest;
}

function stopSwimPoll(id) {
  const poll = swimPolls.get(id);
  if (poll) poll.stopped = true;
  swimPolls.delete(id);
}

/**
 * Route a job view into the per-session state and keep the poll in step.
 *
 * A `written` job means the swim is recorded: the settled table renders from
 * the snapshot, so the job is dropped here and the snapshot refetched — but
 * only when WE watched it get written. A written job found on mount is old
 * news the snapshot already shows, and bumping planVersion for it would
 * refetch on every visit to the session.
 */
function adoptSwimJob(id, job) {
  const previous = interactions.swimJobs[id]?.status ?? null;
  if (job == null || job.status === "cancelled") {
    stopSwimPoll(id);
    setSwimJob(id, null);
    return;
  }
  if (job.status === "written") {
    stopSwimPoll(id);
    setSwimJob(id, null);
    if (previous !== null && SWIM_ACTIVE.has(previous)) {
      acknowledge(mark(id, true));
      interactions.planVersion += 1;
    }
    return;
  }
  setSwimJob(id, job);
  if (SWIM_ACTIVE.has(job.status)) pollSwimJob(id);
  else stopSwimPoll(id);
}

async function pollSwimJob(id) {
  if (swimPolls.has(id)) return;
  const poll = { stopped: false };
  swimPolls.set(id, poll);
  let misses = 0;
  try {
    while (!poll.stopped) {
      await sleep(SWIM_POLL_MS);
      if (poll.stopped) return;
      let data;
      try {
        data = await fetchJson(`/api/sessions/${id}/swim-report/job`, { cache: "no-store" });
      } catch {
        // The job is on the server, not on this connection. Keep asking; say
        // so after a few misses so a long quiet reads as "reconnecting", not
        // as a parse that hung.
        misses += 1;
        interactions.swimPollTrouble = { ...interactions.swimPollTrouble, [id]: misses >= 3 };
        continue;
      }
      if (poll.stopped) return;
      misses = 0;
      interactions.swimPollTrouble = { ...interactions.swimPollTrouble, [id]: false };
      const job = data.job;
      if (job == null || !SWIM_ACTIVE.has(job.status)) {
        swimPolls.delete(id);
        adoptSwimJob(id, job);
        return;
      }
      setSwimJob(id, job);
    }
  } finally {
    if (swimPolls.get(id) === poll) swimPolls.delete(id);
  }
}

async function swimRequest(id, path, init) {
  interactions.swimSending = { ...interactions.swimSending, [id]: true };
  interactions.swimErrors = { ...interactions.swimErrors, [id]: null };
  try {
    return await fetchJson(`/api/sessions/${id}/swim-report${path}`, init);
  } catch (e) {
    interactions.swimErrors = { ...interactions.swimErrors, [id]: String(e) };
    return null;
  } finally {
    interactions.swimSending = { ...interactions.swimSending, [id]: false };
  }
}

/**
 * Send the athlete's description. Answers with the job (queued, or already
 * written when the exact words are on record) and starts following it.
 */
export async function submitSwimReport(id, text) {
  const data = await swimRequest(id, "", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!data) return null;
  // Taken but unread (no `job`): follow the job the server holds, as a press watched.
  if (data.job === undefined) {
    adoptSwimJob(id, { status: "running" });
    return interactions.swimJobs[id];
  }
  // Mark the press as watched: a `written` answer to it is news, not a reload.
  if (data.job?.status === "written") setSwimJob(id, { ...data.job, status: "running" });
  adoptSwimJob(id, data.job);
  return data.job;
}

/**
 * Record a draft the athlete resolved. No model call server-side.
 *
 * `answers` maps set order → the option string exactly as it was offered. The
 * server applies them, so what gets stored is a report this app assembled and
 * re-gated, never a structure the browser edited.
 */
export async function confirmSwimReport(id, report, answers = {}) {
  const answer = await swimRequest(id, "/confirm", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ report, answers }),
  });
  // Every 2xx confirm is a write, so one whose answer could not be read is one too.
  const data = answer && { ...answer, written: true };
  if (data?.written) {
    stopSwimPoll(id);
    setSwimJob(id, null);
    acknowledge(mark(id, true));
    interactions.planVersion += 1;
  }
  return data;
}

/**
 * Withdraw the session's job: cancel a running parse, or dismiss a settled
 * read-back (Discard on a draft, closing a failure). The words stay in the
 * box — the server keeps them on the row too. A Cancel that came after the
 * parse recorded the swim answers `written`: that is the swim recorded, as a
 * poll would have seen it, not a cancel.
 */
export async function dropSwimJob(id) {
  stopSwimPoll(id);
  const data = await swimRequest(id, "/job", { method: "DELETE" });
  if (data?.job?.status === "written") {
    setSwimJob(id, null);
    acknowledge(mark(id, true));
    interactions.planVersion += 1;
    return data.job;
  }
  // Cleared locally either way: a failed request leaves the error to read,
  // and the next mount asks the server again.
  setSwimJob(id, null);
  return data?.job ?? null;
}

/**
 * On mount: pick up a parse started before a reload (or on another device),
 * an unanswered draft, or a failure with the text to reword. Silent when there
 * is nothing — an ordinary session has no job.
 */
export async function resumeSwimJob(id) {
  if (swimPolls.has(id)) return interactions.swimJobs[id] ?? null;
  let data;
  try {
    data = await fetchJson(`/api/sessions/${id}/swim-report/job`, { cache: "no-store" });
  } catch {
    return interactions.swimJobs[id] ?? null; // keep what we had; the next mount asks again
  }
  adoptSwimJob(id, data.job);
  return interactions.swimJobs[id] ?? null;
}

/** Test seam: forget every poll (the module is shared across tests). */
export function _resetSwimPolls() {
  for (const poll of swimPolls.values()) poll.stopped = true;
  swimPolls.clear();
}

// ── the post-session record (gap 9/12/15) ────────────────────────────────────
// Keyed by ACTIVITY key (provider_activity_id), not session id: the record
// attaches to an activity, which is the only handle that survives a retransform,
// and it exists on device-synced sessions that no plan session points at.

// `epoch` moves on each dashboard refresh (`invalidateSessionReports`): a record read in an
// earlier epoch is read again by the next load, while the card keeps showing it meanwhile. The
// callers' effects track it, so a record on screen is re-read by the refresh itself.
// `watch` holds, per key, the watch's answers the same read hands over (null when none; D213).
export const sessionReports = $state({ byKey: {}, watch: {}, errors: {}, epoch: 0 });
const readIn = new Map();  // key → the epoch its held record was read (or saved) in
const saves = new Map();   // key → how many saves of it have landed: a read issued before one is dropped

export function invalidateSessionReports() {
  sessionReports.epoch += 1;
}

// Keys with a GET in flight, and the epoch it was issued in. The store guard above cannot cover the
// window before the response lands — `byKey[key]` is still `undefined` throughout it —
// so without this a second call for the same key starts a second request.
// Callers reach this function from an $effect, where "a second call" can mean a
// thousand of them inside one flush.
const loading = new Map();

/** Load one activity's record into the store. `null` means none exists yet.
 *
 * A FAILED load must be terminal and retryable, not silently indistinguishable
 * from a slow one. It left `byKey[key]` at `undefined`, so the card sat on
 * "Loading…" with its controls disabled forever: the parent key never changes on
 * its own, so nothing ever asked again, and the athlete had no way to record the
 * session they had just finished. The error is recorded and `force` re-arms the
 * request the guard would otherwise skip.
 */
export async function loadSessionReport(activityKey, { force = false } = {}) {
  if (!activityKey) return;
  const epoch = sessionReports.epoch;
  if (!force && sessionReports.byKey[activityKey] !== undefined && readIn.get(activityKey) === epoch) return;
  if (loading.get(activityKey) === epoch) return;
  loading.set(activityKey, epoch);
  // Clearing the error up front is what lets a retry leave the terminal state
  // immediately, so it has to happen here rather than after the await. Note the
  // spread READS `sessionReports.errors` one expression before writing it: under
  // an $effect's tracking that pair is a self-invalidating loop, which is why
  // both callers wrap this in untrack and why the in-flight guard above exists.
  sessionReports.errors = { ...sessionReports.errors, [activityKey]: null };
  const saved = saves.get(activityKey) ?? 0;
  try {
    const data = await fetchJson(`/api/activities/${encodeURIComponent(activityKey)}/report`);
    // A read from an earlier epoch than the record held (a later read landed first), or issued
    // before a save that has landed since, is dropped.
    if ((readIn.get(activityKey) ?? -1) <= epoch && (saves.get(activityKey) ?? 0) === saved) {
      sessionReports.byKey = { ...sessionReports.byKey, [activityKey]: data.report };
      sessionReports.watch = { ...sessionReports.watch, [activityKey]: data.watch ?? null };
      readIn.set(activityKey, epoch);
    }
  } catch (e) {
    sessionReports.errors = { ...sessionReports.errors, [activityKey]: String(e) };
  } finally {
    if (loading.get(activityKey) === epoch) loading.delete(activityKey);
  }
}

/** Ask again after a failed load. Clears the error first so the card leaves its
 *  terminal state even if the retry also fails slowly. */
export function retrySessionReport(activityKey) {
  return loadSessionReport(activityKey, { force: true });
}

/**
 * Upsert a record. The body is a PATCH: a field it omits is left alone and an
 * explicit null clears, so the caller must send exactly what the athlete
 * touched. An empty body writes nothing at all — the server returns null rather
 * than minting a blank record for a form that was merely opened.
 */
export async function saveSessionReport(activityKey, body) {
  const data = await fetchJson(`/api/activities/${encodeURIComponent(activityKey)}/report`, {
    method: "PUT",
    retry: true, // idempotent upsert of the same fields onto the same record
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  saves.set(activityKey, (saves.get(activityKey) ?? 0) + 1);
  sessionReports.errors = { ...sessionReports.errors, [activityKey]: null };
  // Taken but unread (no `report`): the held record stays on screen and the next load reads it.
  if (data.report === undefined) {
    readIn.delete(activityKey);
    return sessionReports.byKey[activityKey];
  }
  sessionReports.byKey = { ...sessionReports.byKey, [activityKey]: data.report };
  readIn.set(activityKey, sessionReports.epoch);
  return data.report;
}
