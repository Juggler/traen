// A tab keeps the bundle it loaded: an SPA never fetches its JS again, so after a deploy an open tab
// draws the new server's snapshot with the old client. The snapshot names its schema
// (`DashboardSnapshot.schema_version`, traen/schemas/dashboard.py). When that is newer than the schema
// this bundle was built for, the page reloads once and the new bundle draws it. Once per schema version
// and tab (sessionStorage), so a server ahead of the bundle a cache still serves never loops the page.
// A bundle without this (any built before WP24's second part) cannot reload itself: schema 6 names its
// reshaped series apart from schema 5's, so such a bundle draws empty plots rather than throwing.

/** The snapshot schema this bundle draws; `tests/traen/test_dashboard_schema.py` holds it to the server's. */
export const SNAPSHOT_SCHEMA = 6;

const RELOAD_KEY = "traen:schema-reload";

/** The tab's session storage, or null where the browser keeps none or refuses it. */
export function tabStorage() {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null;
  }
}

/**
 * Reload the page once for a snapshot of a newer schema than `built`. True when it asked for the
 * reload; false when the schema is this bundle's or an older one, when this tab has reloaded for it
 * already, or when the tab keeps no session storage (nothing would stop a loop, so no reload).
 */
export function reloadForNewerSchema(snapshot, storage, reload, built = SNAPSHOT_SCHEMA) {
  const version = Number(snapshot?.schema_version);
  if (!Number.isInteger(version) || version <= built || !storage) return false;
  const key = `${RELOAD_KEY}:${version}`;
  try {
    if (storage.getItem(key)) return false;
    storage.setItem(key, "1");
  } catch {
    return false;
  }
  reload();
  return true;
}
