// web/src/lib/sessionNav.svelte.js
// Shared, cross-component navigation state for the reusable session-detail view.
// Any tab calls openSession(id); App.svelte renders SessionDetail full-screen, and with `log` a strength
// session's log one set at a time over it (StrengthLive).
export const sessionNav = $state({ openId: null, log: false });

export function openSession(id, { log = false } = {}) {
  sessionNav.openId = id;
  sessionNav.log = log;
}

export function closeSession() {
  openSession(null);
}

/** Put the one-set view away, back to its session's screen. */
export function closeLog() {
  sessionNav.log = false;
}
