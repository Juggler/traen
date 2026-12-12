// Runes store driving the header Sync-now control (see SyncButton.svelte).
// startSync() → POST /api/sync; the app pulls this athlete's Garmin data inside
// the request (typically seconds, worst case ~a minute) and the response is the
// outcome. On success `completedAt` bumps — App.svelte watches it and refetches
// the snapshot so the new data (and the freshness stamp) appear without a reload.
import { apiFetch } from "./api.js";
import { count } from "./words.js";

// Interpret the response of POST /api/sync.
export function syncOutcome(httpStatus, body) {
  if (httpStatus === 200) return { kind: "done", stats: body ?? {} };
  if (httpStatus === 401) return { kind: "error", message: "Sign-in required" };
  if (httpStatus === 409) return { kind: "error", message: "Garmin not connected" };
  // Another pull for this athlete (a second tab, their Claude's sync_now) holds the pull lock.
  if (httpStatus === 423) return { kind: "error", message: "Sync already running" };
  if (httpStatus === 502) return { kind: "error", message: "Garmin error" };
  return { kind: "error", message: `HTTP ${httpStatus}` };
}

// Header label after a successful sync, from the stats dict the app returns (SyncService.sync:
// {new_activities, wellness_days, transformed, transform_failed, fit_failures, ...}). A degraded
// sync says so, never "Up to date": a failed transform leaves an activity out, and a FIT file
// that did not download leaves one without its recording until a later sync fetches it.
export function doneLabel(stats) {
  if (stats?.transform_failed) return "Synced (check logs)";
  if (stats?.fit_failures) return `Synced (${count(stats.fit_failures, "file")} missing)`;
  const n = stats?.new_activities ?? 0;
  if (!n) return "Up to date";
  return count(n, "new activity", "new activities");
}

export const sync = $state({
  phase: "idle", // idle | running | done | error
  label: "",
  completedAt: 0,
});

const RESET_MS = 4000;
const UNREAD = Symbol("unread"); // a body that stalled or was cut off
let resetTimer = null;

function settle(phase, label) {
  sync.phase = phase;
  sync.label = label;
  clearTimeout(resetTimer);
  resetTimer = setTimeout(() => {
    sync.phase = "idle";
    sync.label = "";
  }, RESET_MS);
}

export async function startSync() {
  if (sync.phase === "running") return;
  clearTimeout(resetTimer);
  sync.phase = "running";
  sync.label = "Syncing…";
  let res;
  let body = null;
  try {
    // The body is read under the request's deadline (apiFetch's `read`): a stalled one ends.
    body = await apiFetch("/api/sync", { method: "POST", timeout: 180000,
      read: (r) => { res = r; return r.json().catch(() => UNREAD); } });
  } catch {
    if (!res) { settle("error", "Sync failed"); return; }
    body = UNREAD; // the status came, and it still says what happened
  }
  const out = syncOutcome(res.status, body === UNREAD ? null : body);
  if (out.kind === "done") {
    sync.completedAt = Date.now();
    // A 2xx is a sync the server ran even when its body could not be read, as a write's is
    // (api.js, fetchJson); its counts are then unknown.
    settle("done", body === UNREAD ? "Synced" : doneLabel(out.stats));
    return;
  }
  settle("error", out.message);
}
