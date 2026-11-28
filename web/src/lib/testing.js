// What the dashboard's test files share. Only tests import this module; nothing ships it.
import { vi } from "vitest";

/** A fetch answer: `data` as JSON, with `status`. */
export const json = (data, status = 200) => new Response(JSON.stringify(data), { status });

/** Server-rendered markup without Svelte's hydration comments. */
export const bare = (html) => html.replace(/<!--[\s\S]*?-->/g, "");

/** What jsdom lacks and the app calls: matchMedia (nothing matches), scrollTo and ResizeObserver (Svelte's
 *  `bind:clientWidth`), as globals `vi.unstubAllGlobals()` undoes, and an element's scrollTo. Every browser
 *  test runs it first (vitest.browser.setup.js). */
export function stubWindow() {
  vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} })));
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Element.prototype.scrollTo = vi.fn();
}

/** Open `#/<route>` as a tap on a link does. */
export function navigate(route) {
  history.replaceState(null, "", `#/${route}`);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

/** A Storage held in memory, with `keys()` to list what was written. */
export function memoryStorage() {
  const values = new Map();
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
    keys: () => [...values.keys()],
  };
}
