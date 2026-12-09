// The app's check for a new build when the athlete comes back (build.js). On 2026-12-09 the Garmin
// card went live while the athlete's phone kept the page it had loaded before the deploy, and the
// card could not be found until the app was closed and opened again.
import { describe, it, expect, vi } from "vitest";
import { BUILD_CHECK_MS, entryOf, newBuildLive, runningEntry, typing, wireBuildCheck } from "./build.js";

const shell = (entry) =>
  `<!doctype html><head><script type="module" crossorigin src="${entry}"></script>` +
  `<link rel="modulepreload" crossorigin href="/assets/dates-YwTcpBSw.js"></head>`;

/** A page: the entry script it runs, its fields, and the listeners wired on it. */
function page({ entry = "/assets/index-OLD.js", fields = [] } = {}) {
  const listeners = {};
  const target = () => ({
    addEventListener: (name, fn) => { (listeners[name] ??= []).push(fn); },
    removeEventListener: (name, fn) => { listeners[name] = (listeners[name] ?? []).filter((f) => f !== fn); },
  });
  const doc = {
    ...target(),
    baseURI: "https://traen.org/#/profile",
    visibilityState: "visible",
    querySelector: (sel) => (sel.startsWith("script") && entry ? { src: `https://traen.org${entry}` } : null),
    querySelectorAll: () => fields,
  };
  const win = target();
  const fire = async (name, event = {}) => {
    for (const fn of listeners[name] ?? []) await fn(event);
  };
  return { doc, win, fire, listeners };
}

const answering = (html, ok = true) => vi.fn(async () => ({ ok, text: async () => html }));

describe("entryOf / runningEntry", () => {
  it("reads the entry script the built shell names, not a preloaded chunk", () => {
    expect(entryOf(shell("/assets/index-DT0rYqZ2.js"))).toBe("/assets/index-DT0rYqZ2.js");
    expect(entryOf("<!doctype html><p>no script</p>")).toBeNull();
  });

  it("finds no entry in development, where Vite serves the source", () => {
    expect(runningEntry(page({ entry: null }).doc)).toBeNull();
    expect(runningEntry(page().doc)).toBe("/assets/index-OLD.js");
  });
});

describe("newBuildLive", () => {
  it("is true only when the live shell names another entry", async () => {
    const { doc } = page();
    expect(await newBuildLive({ doc, fetchFn: answering(shell("/assets/index-NEW.js")) })).toBe(true);
    expect(await newBuildLive({ doc, fetchFn: answering(shell("/assets/index-OLD.js")) })).toBe(false);
    expect(await newBuildLive({ doc, fetchFn: answering("", false) })).toBe(false);
  });

  it("reads the shell past every cache, and never in development", async () => {
    const fetchFn = answering(shell("/assets/index-NEW.js"));
    await newBuildLive({ doc: page().doc, fetchFn });
    expect(fetchFn).toHaveBeenCalledWith("/", { cache: "no-store", credentials: "same-origin" });
    const unused = answering("");
    expect(await newBuildLive({ doc: page({ entry: null }).doc, fetchFn: unused })).toBe(false);
    expect(unused).not.toHaveBeenCalled();
  });
});

describe("typing", () => {
  it("counts typed text, not a prefilled date or an empty field", () => {
    const field = (tagName, type, value) => ({ tagName, type, value });
    expect(typing(page({ fields: [field("INPUT", "date", "2027-12-09"), field("INPUT", "password", "")] }).doc)).toBe(false);
    expect(typing(page({ fields: [field("TEXTAREA", "textarea", "Legs heavy")] }).doc)).toBe(true);
    expect(typing(page({ fields: [field("INPUT", "text", " x ")] }).doc)).toBe(true);
  });
});

describe("wireBuildCheck", () => {
  function wired({ html = shell("/assets/index-NEW.js"), fields = [] } = {}) {
    let clock = 1_000_000;
    const p = page({ fields });
    const reload = vi.fn();
    const fetchFn = answering(html);
    const cleanup = wireBuildCheck({ reload, now: () => clock, doc: p.doc, win: p.win, fetchFn });
    return { ...p, reload, fetchFn, cleanup, pass: (ms) => { clock += ms; } };
  }

  it("reloads into a new build when the athlete comes back", async () => {
    const w = wired();
    w.pass(BUILD_CHECK_MS);
    await w.fire("visibilitychange");
    expect(w.reload).toHaveBeenCalledOnce();
  });

  it("asks at most once in the window, so a quick tab flip costs nothing", async () => {
    const w = wired({ html: shell("/assets/index-OLD.js") });
    await w.fire("focus");
    expect(w.fetchFn).not.toHaveBeenCalled(); // the page just loaded
    w.pass(BUILD_CHECK_MS);
    await w.fire("visibilitychange");
    await w.fire("focus");
    expect(w.fetchFn).toHaveBeenCalledOnce();
    expect(w.reload).not.toHaveBeenCalled(); // the same build
  });

  it("waits while the athlete has typed something a reload would lose", async () => {
    const w = wired({ fields: [{ tagName: "TEXTAREA", type: "textarea", value: "half an answer" }] });
    w.pass(BUILD_CHECK_MS);
    await w.fire("visibilitychange");
    expect(w.fetchFn).toHaveBeenCalledOnce();
    expect(w.reload).not.toHaveBeenCalled();
  });

  it("checks on a page restored from the back-forward cache, and stops when cleaned up", async () => {
    const w = wired();
    w.pass(BUILD_CHECK_MS);
    await w.fire("pageshow", { persisted: false });
    expect(w.fetchFn).not.toHaveBeenCalled();
    await w.fire("pageshow", { persisted: true });
    expect(w.reload).toHaveBeenCalledOnce();
    w.cleanup();
    expect(Object.values(w.listeners).flat()).toEqual([]);
  });
});
