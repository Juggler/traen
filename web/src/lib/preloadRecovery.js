// A deploy replaces the build's hashed chunks, so a tab opened before it fails its next lazy import
// (Vite's `vite:preloadError`). The page then reloads once, onto the new build. The tab's storage
// keeps a mark of that reload until the page has loaded every screen's code (`preloadRecovered`,
// after App.svelte's idle prefetch): a chunk that fails again on the reloaded page is left to reject,
// and its screen shows the error card, instead of reloading in a loop; and each deploy gets its one
// reload. Offline nothing would load, and a reload would land on the browser's offline page: the
// import rejects instead. A tab that keeps no storage has nothing to stop a loop, so it never reloads
// (as schemaReload.js).
const RELOAD_KEY = "traen:preload-reload";
// Code fetched ahead of need (`withoutRecovery`): while it runs, a failure is not worth a reload.
let quietRuns = 0;

/**
 * The `vite:preloadError` handler of one page. `storage` is the tab's (or null), `reload` the page's,
 * `online()` whether the browser has a network; `doc` and `events` are the page's document and
 * window. `failed(event)` is true when it took the failure: the event is prevented, so Vite's helper
 * resolves undefined (App's lazy screens keep the skeleton) while the reload is on its way; false
 * when the failure is left to reject.
 */
export function preloadRecovery({ storage, reload, online = () => true, doc = globalThis.document, events = globalThis }) {
  let reloading = false;
  const takes = () => {
    if (quietRuns) return false;
    try {
      if (!storage || online() === false || storage.getItem(RELOAD_KEY)) return false;
      storage.setItem(RELOAD_KEY, "1");
      return true;
    } catch {
      return false;
    }
  };
  const stylesheets = stylesheetRetry({ doc, events, online });
  return {
    failed(event) {
      // The page is already on its way out: a second failure on it (a stylesheet, then its script)
      // must not show an error card for the moment before the reload lands.
      if (reloading) {
        event.preventDefault();
        return true;
      }
      if (takes()) {
        event.preventDefault();
        reloading = true;
        reload();
        return true;
      }
      const stylesheet = CSS_FAILED.exec(String(event.payload?.message ?? ""))?.[1];
      if (stylesheet) stylesheets.askAgain(stylesheet);
      return false;
    },
  };
}

// Vite asks for a screen's stylesheet once a page: its helper remembers every href it preloaded and
// skips one already linked, so a stylesheet that failed (a dropped connection while the idle prefetch
// asked for it, or offline) is never asked for again, and the screen it belongs to later mounts
// without its styles, with no error card and no reload. A failure the page does not reload for has its
// dead link replaced with a fresh one: asked for at once, or once the network is back; one that fails
// again waits for the network's next return.
const CSS_FAILED = /^Unable to preload CSS for (\S+)$/;

function stylesheetRetry({ doc, events, online }) {
  const waiting = new Set();
  const ask = (url) => {
    const href = new URL(url, doc.baseURI).href;
    for (const link of doc.querySelectorAll('link[rel="stylesheet"]')) if (link.href === href) link.remove();
    const link = doc.createElement("link");
    link.rel = "stylesheet";
    link.crossOrigin = "";
    link.href = href;
    link.addEventListener("error", () => later(href), { once: true });
    doc.head.appendChild(link);
  };
  const later = (href) => {
    if (!waiting.size) {
      events.addEventListener("online", () => {
        const hrefs = [...waiting];
        waiting.clear();
        hrefs.forEach(ask);
      }, { once: true });
    }
    waiting.add(href);
  };
  return { askAgain: (href) => (online() === false ? later(href) : ask(href)) };
}

/** Run `fetch` (App.svelte's idle prefetch of the screens' code) so that a failure in it is left to
 *  reject: no screen waits on that code, so it is not worth a reload the athlete did not ask for, and
 *  the screen that needs it recovers as it opens. */
export async function withoutRecovery(fetch) {
  quietRuns += 1;
  try {
    return await fetch();
  } finally {
    quietRuns -= 1;
  }
}

/** The page has loaded every screen's code: a failure from here on is a newer deploy's, which gets
 *  its own reload. */
export function preloadRecovered(storage) {
  try {
    storage?.removeItem(RELOAD_KEY);
  } catch {
    // A tab whose storage cannot be written never set the mark.
  }
}

/** The lazy screens' "Try again" (App.svelte): a reload, the one way to ask a browser again for code
 *  it failed to import. Offline it waits for the network, as a reload onto none would lose the app. */
export function reloadWhenOnline(reload = () => window.location.reload(), target = globalThis) {
  if (target.navigator?.onLine === false) target.addEventListener("online", () => reload(), { once: true });
  else reload();
}
