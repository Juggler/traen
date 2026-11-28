import { CATEGORIES, VIEWS } from "../views.js";

// The cards in the order the screen shows them, from the set of view ids present in the snapshot:
// by chapter and registry order, or the athlete's own flat sequence once they choose one.
export function buildRibbon(built, preferences = null) {
  if (preferences?.order) {
    const byId = new Map(VIEWS.map((v) => [v.id, v]));
    const hidden = preferences.hidden ?? new Set();
    return preferences.order
      .filter((id) => byId.has(id) && built.has(id) && !hidden.has(id))
      .map((id) => byId.get(id));
  }
  return CATEGORIES.flatMap((cat) => VIEWS.filter((v) => v.cat === cat && built.has(v.id)));
}

// The sections a wide screen lays the cards out in: one per chapter that has a card, or one with no
// name for the athlete's own order, which a chapter heading would only interrupt.
export function ribbonChapters(ribbon, customized = false) {
  if (customized) return ribbon.length ? [{ cat: null, views: ribbon }] : [];
  return CATEGORIES
    .map((cat) => ({ cat, views: ribbon.filter((v) => v.cat === cat) }))
    .filter((chapter) => chapter.views.length);
}

// Index of a card by view id, or -1 if it is not shown.
export function ribbonIndexOfView(ribbon, viewId) {
  return ribbon.findIndex((v) => v.id === viewId);
}
