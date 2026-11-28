// The push service worker's tap on a notification (web/public/sw.js), run against a stand-in for the
// worker's global: a tap opens the notification's page in a window of the app this worker controls,
// else in a new one, and never focuses a window left on another screen.
import { describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const SOURCE = readFileSync(join(import.meta.dirname, "../../public/sw.js"), "utf8");
const TARGET = "/#/session/s_easy100042";

/** The worker with `controlled` windows (and `uncontrolled` ones); returns its tap and the clients it acts on. */
function worker(controlled, uncontrolled = []) {
  const handlers = {};
  const clients = {
    matchAll: vi.fn(async (options) => (options?.includeUncontrolled ? [...controlled, ...uncontrolled] : controlled)),
    openWindow: vi.fn(async (url) => ({ url })),
    claim: vi.fn(),
  };
  const self = { addEventListener: (type, fn) => { handlers[type] = fn; }, skipWaiting: vi.fn(), clients };
  new Function("self", SOURCE)(self);
  const tap = async () => {
    let done;
    handlers.notificationclick({
      notification: { close: vi.fn(), data: { navigate: TARGET } },
      waitUntil: (promise) => { done = promise; },
    });
    await done;
  };
  return { tap, clients };
}

const appWindow = (navigate) => ({ focus: vi.fn(async () => {}), navigate: vi.fn(navigate) });

describe("a tap on a notification", () => {
  it("moves a window the worker controls to the page and focuses what the move answers", async () => {
    const moved = { focus: vi.fn(async () => {}) };
    const open = appWindow(async () => moved);
    const { tap, clients } = worker([open]);
    await tap();
    expect(open.navigate).toHaveBeenCalledWith(TARGET);
    expect(moved.focus).toHaveBeenCalled();
    expect(clients.openWindow).not.toHaveBeenCalled();
  });

  it("focuses the window itself when the move answers null (a change of the hash alone), never a new one", async () => {
    const open = appWindow(async () => null);
    const { tap, clients } = worker([open]);
    await tap();
    expect(open.navigate).toHaveBeenCalledWith(TARGET);
    expect(open.focus).toHaveBeenCalled();
    expect(clients.openWindow).not.toHaveBeenCalled();
  });

  it("opens the page in a new window when the move is refused, and leaves that window as it is", async () => {
    const open = appWindow(async () => { throw new TypeError("not controlled"); });
    const { tap, clients } = worker([open]);
    await tap();
    expect(clients.openWindow).toHaveBeenCalledWith(TARGET);
    expect(open.focus).not.toHaveBeenCalled();
  });

  it("moves the next window when the first cannot be moved", async () => {
    const first = appWindow(async () => { throw new TypeError("unloading"); });
    const second = appWindow(async () => null);
    const { tap, clients } = worker([first, second]);
    await tap();
    expect(second.navigate).toHaveBeenCalledWith(TARGET);
    expect(second.focus).toHaveBeenCalled();
    expect(clients.openWindow).not.toHaveBeenCalled();
  });

  it("skips a window that cannot navigate at all, and opens a new one when none moves", async () => {
    const old = { focus: vi.fn(async () => {}) };
    const { tap, clients } = worker([old]);
    await tap();
    expect(old.focus).not.toHaveBeenCalled();
    expect(clients.openWindow).toHaveBeenCalledWith(TARGET);
  });

  it("opens the page in a new window when the moved window cannot be focused", async () => {
    const open = { navigate: vi.fn(async () => null), focus: vi.fn(async () => { throw new Error("gone"); }) };
    const { tap, clients } = worker([open]);
    await tap();
    expect(clients.openWindow).toHaveBeenCalledWith(TARGET);
  });

  it("opens the page in a new window when only a window it does not control is open, untouched", async () => {
    const stray = appWindow(async () => { throw new TypeError("not controlled"); });
    const { tap, clients } = worker([], [stray]);
    await tap();
    expect(clients.openWindow).toHaveBeenCalledWith(TARGET);
    expect(stray.navigate).not.toHaveBeenCalled();
    expect(stray.focus).not.toHaveBeenCalled();
  });

  it("opens the page in a new window when none of the app is open", async () => {
    const { tap, clients } = worker([]);
    await tap();
    expect(clients.openWindow).toHaveBeenCalledWith(TARGET);
  });
});
