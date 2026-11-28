// Root cause B1 of b5ff3d60:wiki/overall-project/app-performance.md: one tab return cost
// two full refetch passes — 21 s of server work, measured on production
// 2026-09-01 (12:53:22Z → 12:53:32Z). `focus` and `visibilitychange` both fire
// on a tab return, and `lastAt` was stamped only after the handler resolved, so
// the staleness gate still read "stale" for the whole 10 s the first pass took.
//
// The rules pinned here are the re-entrancy contract; refresh.svelte.js had no
// test file, so nothing held them.
import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  refresh, refreshNow, maybeRefresh, setRefreshHandler, isRunning,
  classifyDrag, pullDistance, shouldTrigger, isStale, PULL_THRESHOLD, PULL_MAX, STALE_MS,
} from "./refresh.svelte.js";

/** A handler the test releases by hand — a refresh takes ~10 s on production. */
function slowHandler() {
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  const handler = vi.fn(async () => {
    await gate;
  });
  return { handler, release: () => release(), calls: handler };
}

beforeEach(() => {
  setRefreshHandler(async () => {});
  refresh.lastAt = Date.now();
});

/** Put the gate in the state a return-to-app finds it in. */
function makeStale() {
  refresh.lastAt = Date.now() - (STALE_MS + 1000);
}

describe("maybeRefresh — the return-to-app gate", () => {
  it("runs once when a tab return fires both of its events", async () => {
    const { handler, release, calls } = slowHandler();
    setRefreshHandler(handler);
    makeStale();

    maybeRefresh(); // visibilitychange
    maybeRefresh(); // focus, same instant
    expect(isRunning()).toBe(true);

    release();
    await vi.waitFor(() => expect(isRunning()).toBe(false));
    expect(calls).toHaveBeenCalledTimes(1);
  });

  it("does not start a second pass while one is in flight", async () => {
    const { handler, release, calls } = slowHandler();
    setRefreshHandler(handler);
    makeStale();

    const run = refreshNow();
    makeStale(); // even if the clock says stale, the run in flight covers it
    maybeRefresh();

    release();
    await run;
    expect(calls).toHaveBeenCalledTimes(1);
  });

  it("skips a quick tab flip inside the staleness window", async () => {
    const handler = vi.fn(async () => {});
    setRefreshHandler(handler);
    refresh.lastAt = Date.now();

    maybeRefresh();
    expect(handler).not.toHaveBeenCalled();
  });

  it("stamps lastAt when the pass starts, not only when it ends", async () => {
    const { handler, release } = slowHandler();
    setRefreshHandler(handler);
    makeStale();
    const before = refresh.lastAt;

    const run = refreshNow();
    expect(refresh.lastAt).toBeGreaterThan(before); // stamped up front

    release();
    await run;
  });
});

describe("refreshNow — an explicit trigger still queues", () => {
  it.each([
    ["sync", ["dashboard"]],
    ["completion", ["dashboard", "state"]],
    ["midnight", ["dashboard", "state"]],
    ["wake", ["dashboard", "state"]],
    ["full", ["dashboard", "state"]],
  ])("%s refreshes only its affected data", async (trigger, targets) => {
    const handler = vi.fn(async () => {});
    setRefreshHandler(handler);
    await refreshNow(trigger);
    expect(handler.mock.calls).toEqual([[targets]]);
  });

  it("preserves the union of overlapping write and explicit refresh targets", async () => {
    const { handler, release } = slowHandler();
    setRefreshHandler(handler);
    const run = refreshNow("sync");
    refreshNow("completion");
    refreshNow("full");
    refreshNow("sync");
    release();
    await run;
    expect(handler.mock.calls).toEqual([
      [["dashboard"]],
      [["dashboard", "state"]],
    ]);
  });

  it("runs a trailing pass for a write that landed mid-refresh", async () => {
    const { handler, release, calls } = slowHandler();
    setRefreshHandler(handler);

    const run = refreshNow();
    refreshNow(); // a completion toggle, say — this MUST re-read
    release();
    await run;

    // The queued pass re-enters the do-while; its own handler await resolves on
    // the already-released gate.
    expect(calls).toHaveBeenCalledTimes(2);
  });

  it("does not drop a queued write refresh when the current pass fails", async () => {
    let fail;
    const gate = new Promise((_, reject) => { fail = reject; });
    const handler = vi.fn().mockImplementationOnce(() => gate).mockResolvedValue(undefined);
    setRefreshHandler(handler);
    makeStale();
    const previous = refresh.lastAt;
    const run = refreshNow("sync");
    refreshNow("completion");
    fail(new Error("HTTP 500"));
    await run;
    expect(handler.mock.calls).toEqual([
      [["dashboard"]], [["dashboard", "state"]],
    ]);
    // The trailing pass read the failed pass's targets again, and landed: the data is fresh.
    expect(refresh.lastAt).toBeGreaterThan(previous);
  });

  it("stays stale when the passes after a failed one did not read all its targets again", async () => {
    let fail;
    const gate = new Promise((_, reject) => { fail = reject; });
    const handler = vi.fn().mockImplementationOnce(() => gate).mockResolvedValue(undefined);
    setRefreshHandler(handler);
    makeStale();
    const previous = refresh.lastAt;
    const run = refreshNow("completion");
    refreshNow("sync");
    fail(new Error("HTTP 500"));
    await run;
    expect(handler.mock.calls).toEqual([
      [["dashboard", "state"]], [["dashboard"]],
    ]);
    expect(refresh.lastAt).toBe(previous); // the state was never read again
  });

  it("a failed pass does not present as fresh — the next wake still retries", async () => {
    makeStale();
    const stale = refresh.lastAt;
    setRefreshHandler(async () => {
      throw new Error("HTTP 500");
    });
    await refreshNow();
    // Stamping lastAt up front is about the gate DURING the run. A pass that
    // failed brought no data, so it must not buy 60 s of silence.
    expect(refresh.lastAt).toBe(stale);

    const handler = vi.fn(async () => {});
    setRefreshHandler(handler);
    maybeRefresh();
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("keeps the view when the handler throws", async () => {
    setRefreshHandler(async () => {
      throw new Error("HTTP 500");
    });
    await expect(refreshNow()).resolves.toBeUndefined();
    expect(isRunning()).toBe(false);
    expect(refresh.refreshing).toBe(false);
  });
});

describe("classifyDrag", () => {
  it("stays undecided inside the slop", () => {
    expect(classifyDrag(0, 0)).toBe("undecided");
    expect(classifyDrag(9, -9)).toBe("undecided");
  });
  it("a mostly-vertical downward drag is a pull", () => {
    expect(classifyDrag(0, 12)).toBe("pull");
    expect(classifyDrag(8, 40)).toBe("pull");
  });
  it("horizontal swipes are rejected (the stats reel owns those)", () => {
    expect(classifyDrag(40, 8)).toBe("reject");
    expect(classifyDrag(-40, 20)).toBe("reject");
  });
  it("upward drags (normal scrolling) are rejected", () => {
    expect(classifyDrag(0, -30)).toBe("reject");
  });
  it("a diagonal drag must be clearly vertical to count", () => {
    expect(classifyDrag(10, 11)).toBe("reject"); // 11 < 10 * 1.2
    expect(classifyDrag(10, 13)).toBe("pull");
  });
});

describe("pullDistance", () => {
  it("damps the finger travel by half", () => {
    expect(pullDistance(100)).toBe(50);
  });
  it("never goes negative and saturates at PULL_MAX", () => {
    expect(pullDistance(-40)).toBe(0);
    expect(pullDistance(10_000)).toBe(PULL_MAX);
  });
});

describe("shouldTrigger", () => {
  it("arms exactly at the threshold", () => {
    expect(shouldTrigger(PULL_THRESHOLD - 1)).toBe(false);
    expect(shouldTrigger(PULL_THRESHOLD)).toBe(true);
  });
});

describe("isStale", () => {
  it("fresh data inside the ttl is not stale", () => {
    expect(isStale(1_000, 1_000 + 59_999)).toBe(false);
  });
  it("data at or past the ttl is stale", () => {
    expect(isStale(1_000, 1_000 + 60_000)).toBe(true);
  });
  it("a custom ttl is honoured", () => {
    expect(isStale(0, 5, 5)).toBe(true);
    expect(isStale(0, 4, 5)).toBe(false);
  });
});
