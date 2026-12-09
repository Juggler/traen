import { afterEach, describe, it, expect, vi } from "vitest";
import { loadCalendarGrid, loadCalendarWeek, loadInOrder, loadSession } from "./pages.js";

function readers() {
  const calls = [];
  const read = (name) => vi.fn(async () => { calls.push(name); return true; });
  return { calls, readToday: read("today"), readSnapshot: read("snapshot"), readState: read("state") };
}

describe("active-route reads", () => {
  it.each([
    ["today", ["today", "state"]],
    ["session", ["state"]], ["calendar", ["state"]],
    ["activity", []], ["activities", []], ["suggest", []],
    ["stats", ["snapshot"]], ["profile", ["snapshot"]],
  ])("%s only loads its dependencies", async (screen, expected) => {
    const r = readers();
    expect(await loadInOrder(screen, r)).toBe(true);
    expect(r.calls).toEqual(expected);
  });

  it("waits for primary content before auxiliary reads", async () => {
    const r = readers();
    let release;
    r.readToday = vi.fn(() => new Promise((resolve) => { release = resolve; }));
    const pending = loadInOrder("today", r);
    await Promise.resolve();
    expect(r.readState).not.toHaveBeenCalled();
    release(true);
    await pending;
    expect(r.calls).toEqual(["state"]);
  });

  it("does not start a queued secondary read after leaving its route", async () => {
    const r = readers();
    let current = true;
    r.readToday = vi.fn(async () => { current = false; return true; });
    await loadInOrder("today", { ...r, current: () => current });
    expect(r.readState).not.toHaveBeenCalled();
  });

  it("preserves independent auxiliary reads when Today fails", async () => {
    const r = readers();
    r.readToday = vi.fn().mockRejectedValue(new Error("HTTP 500"));
    expect(await loadInOrder("today", r)).toBe(false);
    expect(r.calls).toEqual(["state"]);
    expect(r.readSnapshot).not.toHaveBeenCalled();
  });
});

describe("independent plan reads", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("requests only the selected ISO week, including the year boundary", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response('{"weeks":[]}')));
    await loadCalendarWeek("2027-01-01");
    expect(fetch.mock.calls[0][0]).toBe("/api/plan/weeks?weeks=2026-W53");
  });

  it("asks the grid for its focus week by ISO week, and for this week with none", async () => {
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => new Response('{"weeks":[]}')));
    await loadCalendarGrid("2027-01-01");
    await loadCalendarGrid("2026-12-07");
    await loadCalendarGrid(null);
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      "/api/plan/grid?week=2026-W53", "/api/plan/grid?week=2026-W50", "/api/plan/grid",
    ]);
  });

  it("fetches the full session directly, without requiring Today or all history", async () => {
    const session = { id: "s_deep", structure: { steps: [{ name: "Full detail" }] } };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(session))));
    expect(await loadSession("s_deep")).toEqual(session);
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(["/api/plan/sessions/s_deep"]);
  });
});
