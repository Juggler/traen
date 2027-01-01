// What the dashboard's test files share. Only tests import this module; nothing ships it.
import { flushSync, mount, unmount } from "svelte";
import { vi } from "vitest";

/** A fetch answer: `data` as JSON, with `status`. */
export const json = (data, status = 200) => new Response(JSON.stringify(data), { status });

/** The HTML `Component` draws with `props`, mounted in the document and its effects run, then taken down: for
 *  a test that reads a component's markup. The app never renders on a server, so its tests do not either. */
export function markup(Component, props = {}) {
  const target = document.body.appendChild(document.createElement("div"));
  const app = mount(Component, { target, props });
  flushSync();
  const html = target.innerHTML;
  unmount(app);
  target.remove();
  return html;
}

/** The CSS of the components that drew `html`: the scoped style Svelte puts in the document's head for each. */
export function styles(html) {
  const hashes = new Set(html.match(/\bsvelte-[a-z0-9]+\b/g));
  return [...hashes].map((hash) => document.getElementById(hash)?.textContent ?? "").join("\n");
}

/** Markup without Svelte's comment anchors. */
export const bare = (html) => html.replace(/<!--[\s\S]*?-->/g, "");

/** What jsdom lacks and the app calls: matchMedia (nothing matches), scrollTo and ResizeObserver (Svelte's
 *  `bind:clientWidth`), as globals `vi.unstubAllGlobals()` undoes, and an element's scrollTo. Every browser
 *  test runs it first (vitest.setup.js). */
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

// A mounted screen read and used as its reader does. `el` is the screen, or the card the test is about.

/** An element's words, one space between two. */
export const words = (el) => el.textContent.replace(/\s+/g, " ").trim();
export const all = (el, selector) => [...el.querySelectorAll(selector)];
/** The button of this name, and the control whose label starts with these words. */
export const button = (el, name) => all(el, "button").find((b) => (b.getAttribute("aria-label") ?? words(b)) === name);
export const field = (el, label) => all(el, "label").find((l) => words(l).startsWith(label))?.control;
/** What is to be put right, as it is said. */
export const alerts = (el) => all(el, '[role="alert"]').map(words);

export const press = (el) => { el.click(); flushSync(); };
export function type(input, value) {
  input.value = value;
  input.dispatchEvent(new Event(input.matches("select") ? "change" : "input", { bubbles: true }));
  flushSync();
}

/** With `fetch` a mock: have its next request answered so, and what every request so far sent. */
export const answer = (data, status) => fetch.mockImplementationOnce(async () => json(data, status));
export const sent = () => fetch.mock.calls.map(([url, init]) => [init.method, url, JSON.parse(init.body)]);
/** Until the write pressed is answered and what it changed is drawn. */
export const settled = (check) => vi.waitFor(() => { flushSync(); check(); });
