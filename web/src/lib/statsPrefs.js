import { buildRibbon } from "./reel/ribbon.js";

// What this browser keeps of Stats: the athlete's own order and hidden cards ("Choose and order"), and
// the wide grid's size. Each is kept apart from the other: a size chosen on the standard order leaves
// the order standard, and the standard order again keeps the size.
//
// v3: the Stats rework (2026-11-01, WP10) replaced 40 cards with 17, so an order or a hidden list
// chosen against the old reel starts fresh, as v2's did against the reel before it. WP24 merged Weekly
// hours into Weekly volume and added two Years cards (18): an order saved against the 17 is kept, the
// merged card dropping out and the new ones joining at its end (normalizeStatsPreferences).
export const STATS_PREFS_KEY = "traen.stats.preferences.v3";

/** The wide grid's sizes, smallest first (WP24). Small is the grid as it always was; Reel.svelte lays them out. */
export const STATS_SIZES = [
  { id: "small", label: "Small" },
  { id: "medium", label: "Medium" },
  { id: "large", label: "Large" },
];
const DEFAULT_SIZE = STATS_SIZES[0].id;

function storageOrNull(storage) {
  if (storage) return storage;
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function defaultOrder(built) {
  return buildRibbon(built).map((view) => view.id);
}

/** A saved size, or Small for none, an unknown one or a value that is not a preference at all. */
function sizeOf(raw) {
  const size = raw?.size;
  return STATS_SIZES.some((s) => s.id === size) ? size : DEFAULT_SIZE;
}

export function normalizeStatsPreferences(raw, built) {
  const available = defaultOrder(built);
  const size = sizeOf(raw);
  if (!raw || raw.customized === false || raw.version !== 1 || !Array.isArray(raw.order)) {
    return { version: 1, customized: false, order: available, hidden: [], size };
  }

  const availableSet = new Set(available);
  const seen = new Set();
  const order = [];
  for (const id of raw.order) {
    if (availableSet.has(id) && !seen.has(id)) {
      seen.add(id);
      order.push(id);
    }
  }
  for (const id of available) {
    if (!seen.has(id)) order.push(id);
  }

  const hidden = [...new Set(Array.isArray(raw.hidden) ? raw.hidden : [])]
    .filter((id) => availableSet.has(id));
  // The reel must always have a destination. If a stale/corrupt preference
  // hides everything, recover the first stat instead of rendering an empty tab.
  if (order.length && hidden.length >= order.length) hidden.splice(hidden.indexOf(order[0]), 1);

  return { version: 1, customized: true, order, hidden, size };
}

export function reorderStat(order, movingId, targetId) {
  const from = order.indexOf(movingId);
  const target = order.indexOf(targetId);
  if (from < 0 || target < 0 || from === target) return order;
  const next = [...order];
  next.splice(from, 1);
  next.splice(target, 0, movingId);
  return next;
}

export function moveStatBy(order, id, delta) {
  const from = order.indexOf(id);
  const to = Math.max(0, Math.min(order.length - 1, from + delta));
  if (from < 0 || from === to) return order;
  const next = [...order];
  next.splice(from, 1);
  next.splice(to, 0, id);
  return next;
}

export function setStatVisible(preferences, id, visible) {
  const hidden = new Set(preferences.hidden);
  if (visible) hidden.delete(id);
  else {
    const visibleCount = preferences.order.filter((statId) => !hidden.has(statId)).length;
    if (visibleCount <= 1) return preferences;
    hidden.add(id);
  }
  return { ...preferences, customized: true, hidden: [...hidden] };
}

export function loadStatsPreferences(built, storage = null) {
  const target = storageOrNull(storage);
  if (!target) return normalizeStatsPreferences(null, built);
  try {
    const value = target.getItem(STATS_PREFS_KEY);
    return normalizeStatsPreferences(value ? JSON.parse(value) : null, built);
  } catch {
    return normalizeStatsPreferences(null, built);
  }
}

export function saveStatsPreferences(preferences, storage = null) {
  const target = storageOrNull(storage);
  if (!target) return;
  try {
    target.setItem(STATS_PREFS_KEY, JSON.stringify({
      version: 1,
      customized: preferences.customized,
      order: preferences.order,
      hidden: preferences.hidden,
      size: preferences.size,
    }));
  } catch {
    // Private mode/quota failures should not make Stats unusable.
  }
}
