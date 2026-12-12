import { afterEach, describe, expect, it, vi } from "vitest";
import { doneLabel, doneTitle, startSync, sync, syncOutcome } from "./sync.svelte.js";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

// Headers that arrived, and a body that stalls after its first bytes until the request aborts.
const stalled = (status) => vi.fn((_url, init) => Promise.resolve(new Response(new ReadableStream({
  start(controller) {
    controller.enqueue(new TextEncoder().encode('{"new_activities": '));
    init.signal.addEventListener("abort", () => controller.error(new DOMException("aborted", "AbortError")));
  },
}), { status })));

describe("the header sync", () => {
  // A 2xx is a sync the server ran, as a write's is (api.js, fetchJson): its counts are unknown.
  it("a 2xx whose body stalls is a sync done at the deadline, not a failure and not a spinner forever", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", stalled(200));
    const before = sync.completedAt;
    const running = startSync();
    await vi.advanceTimersByTimeAsync(180000 + 1);
    await running;
    expect(sync.phase).toBe("done");
    expect(sync.label).toBe("Synced");
    expect(sync.completedAt).toBeGreaterThan(before);
  });

  it("a sync with a recording to come says so, and its title says what that means until the label clears", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ new_activities: 1, fit_failures: 1, transform_failed: 0 }), { status: 200 })));
    await startSync();
    expect(sync.label).toBe("1 recording to come");
    expect(sync.title).toBe(doneTitle({ fit_failures: 1 }));
    await vi.advanceTimersByTimeAsync(4000);
    expect(sync.label).toBe("");
    expect(sync.title).toBe("");
  });

  it("a 2xx whose body is cut off is a sync done, its counts unclaimed", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response('{"new_activities": 2, "wel', { status: 200 })));
    await startSync();
    expect(sync.phase).toBe("done");
    expect(sync.label).toBe("Synced");
  });

  it("an answer that never came is a failed sync at the deadline", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn((_url, init) => new Promise((_, reject) => {
      init.signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    })));
    const running = startSync();
    await vi.advanceTimersByTimeAsync(180000 + 1);
    await running;
    expect(sync.phase).toBe("error");
    expect(sync.label).toBe("Sync failed");
  });

  it("a refusal whose body stalls is still the refusal's failure", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", stalled(409));
    const running = startSync();
    await vi.advanceTimersByTimeAsync(180000 + 1);
    await running;
    expect(sync.phase).toBe("error");
  });
});

describe("syncOutcome", () => {
  it("200 is done and carries the stats", () => {
    expect(syncOutcome(200, { new_activities: 2 })).toEqual({
      kind: "done",
      stats: { new_activities: 2 },
    });
    expect(syncOutcome(200, null).stats).toEqual({});
  });
  it("409 means Garmin was never onboarded", () => {
    expect(syncOutcome(409, { detail: "no Garmin credentials on file" }).message).toBe(
      "Garmin not connected",
    );
  });
  it("423 means another pull for the athlete is still running", () => {
    expect(syncOutcome(423, { detail: "a Garmin pull for this athlete is already running" }).message).toBe(
      "Sync already running",
    );
  });
  it("502 is a Garmin-side failure", () => {
    expect(syncOutcome(502, { detail: "Garmin sync failed: boom" }).message).toBe("Garmin error");
  });
  it("401 is a sign-in problem, anything else a plain failure", () => {
    expect(syncOutcome(401, null).message).toBe("Sign-in required");
    expect(syncOutcome(503, null)).toEqual({ kind: "error", message: "HTTP 503" });
  });
});

describe("doneLabel", () => {
  it("counts new activities", () => {
    expect(doneLabel({ new_activities: 0 })).toBe("Up to date");
    expect(doneLabel({ new_activities: 1 })).toBe("1 new activity");
    expect(doneLabel({ new_activities: 3 })).toBe("3 new activities");
  });
  it("flags transform failures", () => {
    expect(doneLabel({ new_activities: 2, transform_failed: 1 })).toBe("Synced (check logs)");
  });
  // A FIT file that did not download is a degraded sync, never "Up to date" (an outside review), said
  // in the athlete's words and short enough for a phone's header (a code review: "Synced (2 files
  // missing)" ran past SyncButton's 34vw on a 360 px phone; the e2e test measures it).
  it("flags a recording that did not download, counted", () => {
    expect(doneLabel({ new_activities: 0, fit_failures: 1 })).toBe("1 recording to come");
    expect(doneLabel({ new_activities: 3, fit_failures: 2, transform_failed: 0 })).toBe("2 recordings to come");
  });
  it("titles what the label has no room to say, and nothing else", () => {
    expect(doneTitle({ fit_failures: 1 })).toBe(
      "1 activity is in from its summary only: its recording did not download, and the next sync asks Garmin again");
    expect(doneTitle({ fit_failures: 3 })).toMatch(/^3 activities are in from their summaries only: their recordings/);
    expect(doneTitle({ fit_failures: 1, transform_failed: 1 })).toBe("");
    expect(doneTitle({ new_activities: 2 })).toBe("");
    expect(doneTitle(null)).toBe("");
  });
  it("names a failed transform first: that activity is left out altogether", () => {
    expect(doneLabel({ fit_failures: 1, transform_failed: 1 })).toBe("Synced (check logs)");
  });
  it("tolerates a missing body", () => {
    expect(doneLabel(null)).toBe("Up to date");
  });
});
