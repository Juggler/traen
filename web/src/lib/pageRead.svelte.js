// The one way a screen reads its own payload (Session, Calendar, Plan, Activity, the activity list):
// a read per key (a session's id, a week's Monday), shared by startup, navigation and refresh
// through one `readResource`, asked again when the app's refresh signal moves or the athlete presses
// "Try again", and dropped when the key changes, the account changes or the screen goes. App's
// `onread` gets each read's promise, so a refresh waits for the screen on view.
import { untrack } from "svelte";
import { auth } from "./auth.svelte.js";
import { pageReadStamp } from "./interactions.svelte.js";
import { readResource } from "./readResource.js";

/**
 * The read's lifecycle, for a screen whose data lives in a store (the activity pages).
 *
 * - `key()`: what the screen shows; read in an effect, so a new key starts a new read.
 * - `read(key, ctx)`: resolves to whether it succeeded. `ctx.signal` aborts with the key;
 *   `ctx.current()` says the answer may still be published; `ctx.live()` that the screen is still
 *   this key's, on this account; `ctx.retried` that the athlete pressed "Try again" on this screen
 *   (a refresh needs no flag: App marks the stores' copies stale before it moves the signal).
 * - `refresh()`: the app's refresh signal (`refreshVersion`); `onread(promise)`: App's hook.
 * - `idle()`: signed out; the screen drops what it held.
 *
 * Returns `{ retry }`, for the error card's "Try again".
 */
export function pageRead({ key = () => null, read, refresh = () => 0, onread = () => {}, idle = () => {} }) {
  let attempt = $state(0);
  let resource = null;
  let observed = null;

  $effect(() => {
    const k = key();
    const version = auth.version;
    if (!auth.email) {
      untrack(idle);
      return;
    }
    const controller = new AbortController();
    let alive = true;
    const live = () => alive && version === auth.version;
    untrack(() => {
      observed = [refresh(), attempt];
      resource = readResource((current) => {
        if (!live()) return false;
        return read(k, { signal: controller.signal, current: () => live() && current(), live, retried: attempt > 0 });
      });
      onread(resource.ensure());
    });
    return () => { alive = false; controller.abort(); resource = null; };
  });
  $effect(() => {
    const seen = [refresh(), attempt];
    if (!observed || (seen[0] === observed[0] && seen[1] === observed[1])) return;
    observed = seen;
    untrack(() => {
      if (!resource) return;
      resource.invalidate();
      onread(resource.ensure());
    });
  });
  return { retry: () => { attempt += 1; } };
}

/**
 * A screen whose payload is its own (Session, Calendar, Plan): `pageRead` holding what the read
 * brought. `load(key, signal)` resolves to the payload; `missing(error)` says an error means there
 * is no such thing (a session gone: shown as loaded, with no data); `onData(payload)` runs as it
 * lands. A failed read keeps what the screen held. Its error goes as the next read starts (a retry,
 * a refresh, the Calendar's next week, which then shows its skeleton), or with `keepError` stays
 * until a read lands (the Session page, whose error card holds the way back while it tries again).
 *
 * The record it returns: `data` and the `key` it is for, `stamp` (the page read's stamp, for
 * `completionsFor`), `error` (the Error, for LoadError), `loading`, `loaded`, and `retry()`.
 */
export function pagePayload({ key, load, refresh, onread, missing = () => false, onData = () => {}, keepError = false }) {
  const page = $state({ data: null, key: undefined, stamp: 0, error: null, loading: false, loaded: false });
  const { retry } = pageRead({
    key, refresh, onread,
    idle: () => Object.assign(page, { data: null, key: undefined, error: null, loaded: false, loading: false }),
    read: async (k, { signal, current, live }) => {
      page.loading = true;
      if (!keepError) page.error = null;
      const issued = pageReadStamp();
      try {
        const data = await load(k, signal);
        if (!current()) return false;
        Object.assign(page, { data, key: k, stamp: issued, error: null, loaded: true });
        onData(data);
        return true;
      } catch (e) {
        if (!current()) return false;
        if (!missing(e)) {
          page.error = e;
          return false;
        }
        Object.assign(page, { data: null, key: k, error: null, loaded: true });
        return true;
      } finally {
        if (live()) page.loading = false;
      }
    },
  });
  return {
    get data() { return page.data; },
    get key() { return page.key; },
    get stamp() { return page.stamp; },
    get error() { return page.error; },
    get loading() { return page.loading; },
    get loaded() { return page.loaded; },
    retry,
  };
}
