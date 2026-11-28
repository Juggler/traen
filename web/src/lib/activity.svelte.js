// Fetches one activity payload by key, and the recent index.
//
// The one rule for the payload: `loadActivity` ALWAYS reads the server. `byKey`
// is a render cache — what the page paints while the fresh copy is on its way —
// never a statement that the held copy is current. The route is never cached by the browser
// (`cache: "no-store"`), and the payload changes behind this page's back (a
// session report saved, a later sync), so every open re-reads; nothing here
// decides that a held payload is still good.
import { fetchJson } from "./api.js";
import { auth } from "./auth.svelte.js";

export const activityStore = $state({
  byKey: {}, index: [], indexLimit: 0, loading: false, error: null,
  // `error` is the activity page's read failure and `indexError` the list's, each the Error itself
  // (LoadError judges who failed by its status); null once a read lands.
  indexError: null,
  // Moves on each dashboard refresh (`invalidateActivityIndex`); the Today card re-reads on it.
  indexEpoch: 0,
});

/** A refresh: the held list is stale, so the next read of any width asks the server, while the
 *  rows on screen stay until it lands. */
export function invalidateActivityIndex() {
  activityStore.indexEpoch += 1;
  activityStore.indexLimit = 0;
}

export async function loadActivity(key, current = () => true) {
  const version = auth.version;
  activityStore.loading = true; activityStore.error = null;
  try {
    const data = await fetchJson(`/api/activity/${encodeURIComponent(key)}`, { cache: "no-store" });
    if (version !== auth.version || !current()) return null;
    activityStore.byKey = { ...activityStore.byKey, [key]: data };
    return data;
  } catch (e) {
    if (version !== auth.version || !current()) return null;
    activityStore.error = e;
    return null;
  } finally {
    if (version === auth.version && current()) activityStore.loading = false;
  }
}

export async function loadActivityIndex(limit = 60, force = false, current = () => true) {
  const version = auth.version;
  const epoch = activityStore.indexEpoch;
  // Cache guard: an index at least this wide is already loaded — don't refetch
  // the same list on every mount (two views share this store with different limits).
  if (!force && activityStore.indexLimit >= limit) return true;
  try {
    const data = await fetchJson(`/api/activities?limit=${limit}`, { cache: "no-store" });
    // A refresh since this read was issued: the read it started brings the list.
    if (version !== auth.version || !current() || epoch !== activityStore.indexEpoch) return false;
    activityStore.index = data.activities ?? [];
    activityStore.indexLimit = limit;
    activityStore.indexError = null;
    return true;
  } catch (e) {
    if (version !== auth.version || !current() || epoch !== activityStore.indexEpoch) return false;
    activityStore.indexError = e;
    return false;
  }
}
