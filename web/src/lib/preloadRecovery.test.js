import { describe, expect, it, vi } from "vitest";
import { preloadRecovered, preloadRecovery, reloadWhenOnline, withoutRecovery } from "./preloadRecovery.js";
import { memoryStorage } from "./testing.js";

const failure = () => ({ preventDefault: vi.fn() });
// One page of the app: its handler, over the tab's storage, which outlives the page.
const page = (storage, online = () => true) => {
  const reload = vi.fn();
  return { reload, recovery: preloadRecovery({ storage, reload, online }) };
};

describe("preloadRecovery", () => {
  it("prevents the first failure and reloads once", () => {
    const { recovery, reload } = page(memoryStorage());
    const event = failure();
    expect(recovery.failed(event)).toBe(true);
    expect(event.preventDefault).toHaveBeenCalledOnce();
    expect(reload).toHaveBeenCalledOnce();
  });

  it("lets a failure on the reloaded page reject, page after page, until its code has loaded", () => {
    const storage = memoryStorage();
    page(storage).recovery.failed(failure());
    for (let i = 0; i < 2; i += 1) {
      const { recovery, reload } = page(storage);
      const event = failure();
      expect(recovery.failed(event)).toBe(false);
      expect(event.preventDefault).not.toHaveBeenCalled();
      expect(reload).not.toHaveBeenCalled();
    }
  });

  it("gives the next deploy its own reload once the page has loaded its screens' code", () => {
    const storage = memoryStorage();
    page(storage).recovery.failed(failure());
    preloadRecovered(storage);
    const { recovery, reload } = page(storage);
    expect(recovery.failed(failure())).toBe(true);
    expect(reload).toHaveBeenCalledOnce();
  });

  it("takes every later failure of a page already reloading, without a second reload", () => {
    const { recovery, reload } = page(memoryStorage());
    recovery.failed(failure());
    const second = failure();
    expect(recovery.failed(second)).toBe(true);
    expect(second.preventDefault).toHaveBeenCalledOnce();
    expect(reload).toHaveBeenCalledOnce();
  });

  it("leaves a failure of code fetched ahead of need to reject, and recovers the next one", async () => {
    const { recovery, reload } = page(memoryStorage());
    const event = failure();
    await withoutRecovery(async () => { expect(recovery.failed(event)).toBe(false); });
    expect(event.preventDefault).not.toHaveBeenCalled();
    expect(reload).not.toHaveBeenCalled();
    expect(recovery.failed(failure())).toBe(true);
    expect(reload).toHaveBeenCalledOnce();
  });

  it("does not reload offline, nor in a tab that keeps no storage", () => {
    for (const { recovery, reload } of [page(memoryStorage(), () => false), page(null)]) {
      const event = failure();
      expect(recovery.failed(event)).toBe(false);
      expect(event.preventDefault).not.toHaveBeenCalled();
      expect(reload).not.toHaveBeenCalled();
    }
  });
});

describe("reloadWhenOnline", () => {
  it("reloads at once online, and offline when the network comes back", () => {
    const reload = vi.fn();
    reloadWhenOnline(reload, { navigator: { onLine: true } });
    expect(reload).toHaveBeenCalledOnce();
    const target = new EventTarget();
    target.navigator = { onLine: false };
    const later = vi.fn();
    reloadWhenOnline(later, target);
    expect(later).not.toHaveBeenCalled();
    target.dispatchEvent(new Event("online"));
    target.dispatchEvent(new Event("online"));
    expect(later).toHaveBeenCalledOnce();
  });
});
