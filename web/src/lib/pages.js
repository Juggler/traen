// The dashboard's page reads, one per stored page. `/api/today` is the opening summary and
// identity; `/api/snapshot` is the Stats and Profile read: every view, rebuilt when its stored
// page is stale, several times slower. The Calendar's week (or, on a wide screen, its grid of four
// weeks), a session and the Plan screen each have their own read, stored by the server until the athlete's data changes.
import { fetchJson } from "./api.js";
import { isoWeekLabel, mondayOf } from "./dates.js";
import { todayRequested, todayReceived } from "./todayTiming.js";

export async function loadToday() {
  todayRequested();
  const data = await fetchJson("/api/today", { cache: "no-store", timeout: 60000 });
  todayReceived();
  return data;
}

export async function loadSnapshot() {
  return fetchJson("/api/snapshot", { cache: "no-store", timeout: 60000 });
}

/** One Calendar week, by any day in it. */
export function loadCalendarWeek(monday, signal) {
  const query = monday ? `?weeks=${encodeURIComponent(isoWeekLabel(mondayOf(monday)))}` : "";
  return fetchJson(`/api/plan/weeks${query}`, { cache: "no-store", timeout: 60000, signal });
}

/**
 * The Calendar's wide-screen grid (`/api/plan/grid`): four weeks, the one before the focus week first,
 * by the focus week's Monday (any day in it); none is this week, which the server knows.
 */
export function loadCalendarGrid(focusMonday, signal) {
  const query = focusMonday ? `?week=${encodeURIComponent(isoWeekLabel(mondayOf(focusMonday)))}` : "";
  return fetchJson(`/api/plan/grid${query}`, { cache: "no-store", timeout: 60000, signal });
}

export function loadSession(id, signal) {
  return fetchJson(`/api/plan/sessions/${encodeURIComponent(id)}`, { cache: "no-store", timeout: 60000, signal });
}

/** What the coach made of a done session, and the facts of its key part (SessionAssessment). */
export function loadAssessment(id, signal) {
  return fetchJson(`/api/plan/sessions/${encodeURIComponent(id)}/assessment`, { cache: "no-store", timeout: 60000, signal });
}

/** Today's question about a hard session, if there is one (EffortAsk): `/api/effort-ask`. */
export function loadEffortAsk(signal) {
  return fetchJson("/api/effort-ask", { cache: "no-store", timeout: 60000, signal });
}

/** The Plan screen's read: `/api/plan`. */
export function loadPlan(signal) {
  return fetchJson("/api/plan", { cache: "no-store", timeout: 60000, signal });
}

/** Memory's read: `/api/memory`, everything the coach keeps about the athlete. */
export function loadMemory(signal) {
  return fetchJson("/api/memory", { cache: "no-store", timeout: 60000, signal });
}

/** The Strength screen's read: `/api/strength`, every exercise done. */
export function loadStrength(signal) {
  return fetchJson("/api/strength", { cache: "no-store", timeout: 60000, signal });
}

// True unless the read threw or answered false (the loaders' "it failed" convention).
const succeeded = (read) => Promise.resolve().then(read).then((ok) => ok !== false, () => false);

// Only the visible route's dependencies. Independent pages (Calendar, Plan, session,
// activity, the suggestion form) never calculate Stats. The dashboard state
// (comments, check-ins, timers) follows the primary read; the Plan screen reads it
// for the check-ins that wait on the athlete (never its own page: trap 6).
export async function loadInOrder(screen, { readToday, readSnapshot, readState, current = () => true }) {
  let ok = true;
  const run = async (read) => {
    if (current() && read) ok = (await succeeded(read)) && ok;
  };
  if (screen === "stats" || screen === "profile") await run(readSnapshot);
  if (screen === "today") await run(readToday);
  if (!current()) return ok;
  if (["today", "session", "calendar", "plan"].includes(screen) && readState) ok = (await succeeded(readState)) && ok;
  return ok;
}
