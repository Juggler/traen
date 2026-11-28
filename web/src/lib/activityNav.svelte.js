// Cross-component nav state for the activity detail/index (mirrors sessionNav).
// The hashes are routes.js's.
export const activityNav = $state({ openKey: null });
export function openActivity(key) { activityNav.openKey = key; }
export function closeActivity() { activityNav.openKey = null; }
