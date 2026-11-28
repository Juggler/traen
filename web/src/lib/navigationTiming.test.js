import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { contentRendered, navigationStarted, requestStarted } from "./navigationTiming.js";

let frames;
let now;
beforeEach(() => {
  frames = [];
  now = 0;
  vi.stubGlobal("performance", { now: () => now, measure: vi.fn() });
  vi.stubGlobal("requestAnimationFrame", (fn) => frames.push(fn));
});
afterEach(() => vi.unstubAllGlobals());
const paint = () => { const pending = frames.splice(0); for (const fn of pending) fn(); };

describe("browser-local navigation measurements", () => {
  it("separates held first content from fresh detail and measures each once", () => {
    navigationStarted("session");
    contentRendered("session", false);
    expect(performance.measure).not.toHaveBeenCalled();
    now = 25;
    paint();
    expect(performance.measure).toHaveBeenCalledWith("traen:session:navigation-to-first-content", {
      start: 0, end: 25, detail: { navigation: expect.any(Number) },
    });
    contentRendered("session", true);
    now = 120;
    paint();
    expect(performance.measure).toHaveBeenCalledWith("traen:session:navigation-to-fresh-detail", {
      start: 0, end: 120, detail: { navigation: expect.any(Number) },
    });
    contentRendered("session");
    paint();
    expect(performance.measure).toHaveBeenCalledTimes(2);
  });

  it("ignores a paint queued for an abandoned navigation", () => {
    navigationStarted("session");
    contentRendered("session");
    navigationStarted("stats");
    contentRendered("session");
    paint();
    expect(performance.measure).not.toHaveBeenCalled();
  });

  it("correlates a request with its starting navigation using only a route template", () => {
    navigationStarted("session");
    const finish = requestStarted("/api/plan/sessions/private_session?athlete=private_email");
    navigationStarted("stats");
    now = 250;
    finish(new Response("{}", { status: 200, headers: { "x-request-id": "012345abcdef" } }));
    expect(performance.measure).toHaveBeenCalledWith("traen:api:request-duration", {
      start: 0, end: 250, detail: {
        route: "/api/plan/sessions/{session_id}", navigation: expect.any(Number), status: 200, request_id: "012345abcdef",
      },
    });
    expect(JSON.stringify(performance.measure.mock.calls)).not.toContain("private_");
  });

  it("drops unexpected identifiers and unknown routes", () => {
    requestStarted("/api/today")(new Response("{}", { headers: { "x-request-id": "athlete@example.test" } }));
    requestStarted("/api/private/identity")(new Response("{}"));
    expect(performance.measure).toHaveBeenCalledOnce();
    expect(performance.measure.mock.calls[0][1].detail.request_id).toBeNull();
    expect(JSON.stringify(performance.measure.mock.calls)).not.toContain("athlete@");
  });

  it("names the Plan page apart from the Calendar's weeks under the same prefix", () => {
    requestStarted("/api/plan")(new Response("{}"));
    requestStarted("/api/plan/weeks?weeks=2026-W48")(new Response("{}"));
    expect(performance.measure.mock.calls.map((call) => call[1].detail.route)).toEqual(["/api/plan", "/api/plan/weeks"]);
  });

  it("does not break reads if the browser does not support measure options", () => {
    performance.measure.mockImplementation(() => { throw new Error("unsupported"); });
    expect(() => requestStarted("/api/snapshot")(null)).not.toThrow();
  });
});
