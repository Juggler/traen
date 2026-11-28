// The "this app was actually OPENED" beacon behind users.last_seen_at — the
// operator's "has this person been here lately?" (it gates nothing since the
// idle auto-pause was removed 2026-09-15).
//
// GET traffic deliberately doesn't count as engagement server-side: the SPA
// refetches on the midnight rollover (App.svelte), so an abandoned open tab
// would look alive forever and the number would stop meaning anything. A
// read-only visit therefore announces itself with one explicit POST /api/seen —
// sent when the signed-in app mounts and when the user comes back to a visible
// tab, throttled so tab flips don't chatter. (The server throttles too; this
// keeps the network quiet, it isn't what makes the stamp correct.)
import { apiFetch } from "./api.js";

export const SEEN_TTL_MS = 10 * 60_000;

// Pure throttle gate — unit-tested. `lastAt` null/undefined = never posted.
export function shouldPost(lastAt, now, ttl = SEEN_TTL_MS) {
  return lastAt == null || now - lastAt >= ttl;
}

let lastAt = null;

// Fire-and-forget: the beacon is telemetry, a failure must never surface. A
// real 401 still signs the app out via apiFetch's global handler. keepalive so
// a post racing a navigation/reload still reaches the server.
export function postSeen(now = Date.now()) {
  if (!shouldPost(lastAt, now)) return false;
  lastAt = now;
  apiFetch("/api/seen", { method: "POST", keepalive: true }).catch(() => {});
  return true;
}

// Wire the "user came back" signals — the same set refresh.svelte.js watches.
// `enabled` gates on auth so a signed-out tab never posts. Returns the cleanup,
// for mounting in an $effect.
export function wireSeenBeacon(enabled) {
  const onWake = () => {
    if (document.visibilityState === "visible" && enabled()) postSeen();
  };
  document.addEventListener("visibilitychange", onWake);
  window.addEventListener("focus", onWake);
  window.addEventListener("pageshow", onWake);
  return () => {
    document.removeEventListener("visibilitychange", onWake);
    window.removeEventListener("focus", onWake);
    window.removeEventListener("pageshow", onWake);
  };
}
