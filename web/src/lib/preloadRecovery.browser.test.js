import { beforeEach, describe, expect, it, vi } from "vitest";
import { preloadRecovery, withoutRecovery } from "./preloadRecovery.js";
import { memoryStorage } from "./testing.js";

// A screen's stylesheet that failed to load: Vite's helper leaves its dead <link> in the document
// and never asks for that href again in the page, so the handler must link it afresh.
const PLAN_CSS = "/assets/PlanPage-abc123.css";
const absolute = (href) => new URL(href, document.baseURI).href;
const cssFailure = (href = PLAN_CSS) => ({
  preventDefault: vi.fn(),
  payload: new Error(`Unable to preload CSS for ${absolute(href)}`),
});
const scriptFailure = () => ({
  preventDefault: vi.fn(),
  payload: new TypeError("Failed to fetch dynamically imported module: /assets/PlanPage-abc123.js"),
});
const stylesheets = (href = PLAN_CSS) =>
  [...document.querySelectorAll('link[rel="stylesheet"]')].filter((link) => link.href === absolute(href));

function deadLink(href = PLAN_CSS) {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = href;
  document.head.appendChild(link);
  return link;
}
// The tab's storage, holding the recovery reload's mark when given one.
function storageWith(mark) {
  const storage = memoryStorage();
  if (mark) storage.setItem("traen:preload-reload", mark);
  return storage;
}
// One page of the app, with a network the test turns off and on.
function page({ storage = storageWith(), onLine = true } = {}) {
  const network = { onLine };
  const events = new EventTarget();
  const reload = vi.fn();
  const recovery = preloadRecovery({ storage, reload, online: () => network.onLine, doc: document, events });
  const goOnline = () => {
    network.onLine = true;
    events.dispatchEvent(new Event("online"));
  };
  return { recovery, reload, network, goOnline };
}

beforeEach(() => {
  document.head.innerHTML = "";
});

describe("a stylesheet that failed to load", () => {
  it("is linked afresh at once when the idle prefetch asked for it", async () => {
    const stale = deadLink();
    const { recovery, reload } = page();
    await withoutRecovery(async () => {
      expect(recovery.failed(cssFailure())).toBe(false);
    });
    expect(reload).not.toHaveBeenCalled();
    const [link] = stylesheets();
    expect(stylesheets()).toHaveLength(1);
    expect(link).not.toBe(stale);
    expect(stale.isConnected).toBe(false);
  });

  it("is linked afresh at once on a page the mark keeps from reloading again", () => {
    const stale = deadLink();
    const { recovery, reload } = page({ storage: storageWith("1") });
    expect(recovery.failed(cssFailure())).toBe(false);
    expect(reload).not.toHaveBeenCalled();
    expect(stylesheets()).toHaveLength(1);
    expect(stylesheets()[0]).not.toBe(stale);
  });

  it("offline, is linked afresh once the network is back", () => {
    const stale = deadLink();
    const { recovery, reload, goOnline } = page({ onLine: false });
    expect(recovery.failed(cssFailure())).toBe(false);
    expect(reload).not.toHaveBeenCalled();
    expect(stylesheets()).toEqual([stale]);
    goOnline();
    expect(stylesheets()).toHaveLength(1);
    expect(stylesheets()[0]).not.toBe(stale);
  });

  it("fails again and waits for the network's next return, then is linked once more", () => {
    deadLink();
    const { recovery, network, goOnline } = page({ storage: storageWith("1") });
    recovery.failed(cssFailure());
    const retry = stylesheets()[0];
    network.onLine = false;
    retry.dispatchEvent(new Event("error"));
    expect(stylesheets()).toEqual([retry]);
    goOnline();
    expect(stylesheets()).toHaveLength(1);
    expect(stylesheets()[0]).not.toBe(retry);
  });

  it("asks for each stylesheet that failed offline when the network is back", () => {
    const sheets = [PLAN_CSS, "/assets/StatsPage-def456.css"];
    const stale = sheets.map((href) => deadLink(href));
    const { recovery, goOnline } = page({ onLine: false });
    sheets.forEach((href) => recovery.failed(cssFailure(href)));
    goOnline();
    for (const href of sheets) expect(stylesheets(href)).toHaveLength(1);
    expect(document.head.querySelectorAll("link")).toHaveLength(2);
    expect(stale.some((link) => link.isConnected)).toBe(false);
  });
});

describe("no stylesheet is linked", () => {
  it("for a script that failed to load", () => {
    const { recovery } = page({ storage: storageWith("1") });
    recovery.failed(scriptFailure());
    expect(document.head.querySelectorAll("link")).toHaveLength(0);
  });

  it("for a failure the page reloads for: the reload asks for it", () => {
    const stale = deadLink();
    const { recovery, reload } = page();
    expect(recovery.failed(cssFailure())).toBe(true);
    expect(reload).toHaveBeenCalledOnce();
    expect(stylesheets()).toEqual([stale]);
  });
});
