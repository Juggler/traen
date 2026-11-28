// The dashboard's page reads, one per stored page. `/api/today` is the opening summary and
// identity; `/api/snapshot` is the Stats and Profile read: every view, rebuilt when its stored
// page is stale, several times slower. The Calendar's week, a session and the Plan screen each
// have their own read, stored by the server until the athlete's data changes.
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

export function loadSession(id, signal) {
  return fetchJson(`/api/plan/sessions/${encodeURIComponent(id)}`, { cache: "no-store", timeout: 60000, signal });
}

/** The Plan screen's read: `/api/plan`. */
export function loadPlan(signal) {
  return fetchJson("/api/plan", { cache: "no-store", timeout: 60000, signal });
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
