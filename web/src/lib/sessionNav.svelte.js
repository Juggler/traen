// web/src/lib/sessionNav.svelte.js
// Shared, cross-component navigation state for the reusable session-detail view.
// Any tab calls openSession(id); App.svelte renders SessionDetail full-screen.
export const sessionNav = $state({ openId: null });

export function openSession(id) {
  sessionNav.openId = id;
}

export function closeSession() {
  sessionNav.openId = null;
}
