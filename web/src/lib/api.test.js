import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  DEFAULT_TIMEOUT_MS,
  HttpError,
  NetworkError,
  TimeoutError,
  apiFetch,
  fetchJson,
  setUnauthorizedHandler,
  writeError,
} from "./api.js";

const ok = (status = 200) => new Response("{}", { status });

beforeEach(() => {
  setUnauthorizedHandler(() => {});
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("path normalization + 401", () => {
  it("makes the path absolute so a non-root SPA route can't fetch index.html", async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok());
    vi.stubGlobal("fetch", fetchMock);
    await apiFetch("api/snapshot");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/snapshot");
  });

  it("still routes a 401 to the signed-out handler", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(ok(401)));
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    await apiFetch("/api/snapshot");
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });
});

describe("retry", () => {
  it("retries a GET once through a 502 and returns the second response", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(ok(502))
      .mockResolvedValueOnce(ok(200));
    vi.stubGlobal("fetch", fetchMock);
    const res = await apiFetch("/api/snapshot");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(res.status).toBe(200);
  });

  it("retries a GET once through a dropped connection", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Load failed"))
      .mockResolvedValueOnce(ok(200));
    vi.stubGlobal("fetch", fetchMock);
    expect((await apiFetch("/api/snapshot")).status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("gives up after exactly one retry", async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok(503));
    vi.stubGlobal("fetch", fetchMock);
    expect((await apiFetch("/api/snapshot")).status).toBe(503);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("does NOT retry a 500 — the request reached the app and failed there", async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok(500));
    vi.stubGlobal("fetch", fetchMock);
    expect((await apiFetch("/api/snapshot")).status).toBe(500);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("does NOT retry a POST by default — replaying an append would double-post", async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok(502));
    vi.stubGlobal("fetch", fetchMock);
    await apiFetch("/api/sessions/s_abc123/comments", { method: "POST" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("retries a write that opts in, because its handler is idempotent", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Load failed"))
      .mockResolvedValueOnce(ok(200));
    vi.stubGlobal("fetch", fetchMock);
    const res = await apiFetch("/api/sessions/s_abc123/completion", {
      method: "PUT",
      retry: true,
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(res.status).toBe(200);
  });

  it("wraps an unrecoverable transport failure in a legible NetworkError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Load failed")));
    await expect(apiFetch("/api/x", { method: "POST" })).rejects.toBeInstanceOf(NetworkError);
  });
});

describe("timeout", () => {
  it("aborts a hung request and reports it as a timeout, not a hang", async () => {
    vi.useFakeTimers();
    // A request that never settles unless its signal aborts — the wedged
    // machine that used to leave the dashboard spinning forever.
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url, init) =>
          new Promise((_resolve, reject) => {
            init.signal.addEventListener("abort", () => reject(new Error("aborted")));
          }),
      ),
    );
    const pending = apiFetch("/api/snapshot", { retry: false });
    const assertion = expect(pending).rejects.toBeInstanceOf(TimeoutError);
    await vi.advanceTimersByTimeAsync(DEFAULT_TIMEOUT_MS + 1);
    await assertion;
  });

  it("passes the caller's abort straight through and does not retry it", async () => {
    const controller = new AbortController();
    const fetchMock = vi.fn(async (_url, init) => {
      controller.abort();
      const err = new Error("aborted");
      err.name = "AbortError";
      void init;
      throw err;
    });
    vi.stubGlobal("fetch", fetchMock);
    await expect(
      apiFetch("/api/snapshot", { signal: controller.signal }),
    ).rejects.toHaveProperty("name", "AbortError");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("releases the timer once the request settles", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(ok()));
    const pending = apiFetch("/api/snapshot");
    expect(vi.getTimerCount()).toBe(1); // the request's timeout, armed
    await pending;
    expect(vi.getTimerCount()).toBe(0);
  });
});

// A response whose headers arrived and whose body stalls after its first bytes: it ends only when
// the request's signal aborts, as a real fetch's body does.
function stalledBody(_url, init) {
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('{"weeks": ['));
      init.signal.addEventListener("abort", () => controller.error(new DOMException("aborted", "AbortError")));
    },
  });
  return Promise.resolve(new Response(body, { status: 200 }));
}
// Watches a promise from the moment it is made, so its rejection is handled before the clock moves.
function watch(promise) {
  let state = "pending";
  promise.then((value) => { state = { value }; }, (e) => { state = e; });
  return () => state;
}

describe("the body is read under the same deadline and abort", () => {
  it("a body that stalls after its headers times out instead of hanging", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn(stalledBody));
    const outcome = watch(fetchJson("/api/plan/weeks", { retry: false }));
    await vi.advanceTimersByTimeAsync(DEFAULT_TIMEOUT_MS + 1);
    expect(outcome()).toBeInstanceOf(TimeoutError);
  });

  it("the caller's abort ends a stalled body read", async () => {
    vi.stubGlobal("fetch", vi.fn(stalledBody));
    const controller = new AbortController();
    const pending = fetchJson("/api/plan/weeks", { signal: controller.signal });
    await new Promise((resolve) => setTimeout(resolve, 0));
    controller.abort();
    await expect(pending).rejects.toHaveProperty("name", "AbortError");
  });

  it("a caller that reads the body itself (the sync) keeps the deadline through it", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn(stalledBody));
    const outcome = watch(apiFetch("/api/sync", { method: "POST", read: (res) => res.json().catch(() => null) }));
    await vi.advanceTimersByTimeAsync(DEFAULT_TIMEOUT_MS + 1);
    expect(outcome()).toBeInstanceOf(TimeoutError);
  });
});

describe("a read's 2xx must carry whole JSON", () => {
  it("a success whose JSON is cut off rejects instead of resolving as {}", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response('{"weeks": [{"iso_week"', { status: 200 })));
    await expect(fetchJson("/api/plan/weeks")).rejects.toThrow(/malformed/i);
  });

  it("a success with an empty body where JSON is expected rejects", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 200 })));
    await expect(fetchJson("/api/state")).rejects.toThrow(/malformed/i);
  });

  it("a 204 has no body by definition and still resolves", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
    await expect(fetchJson("/api/seen", { method: "POST" })).resolves.toEqual({});
  });

  it("an error body is read tolerantly: a proxy's HTML page is still the status's error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>Bad gateway</html>", { status: 500 })));
    const error = await fetchJson("/api/state").catch((e) => e);
    expect(error).toBeInstanceOf(HttpError);
    expect(error.status).toBe(500);
    expect(error.message).toBe("HTTP 500");
  });

  it("an error body's detail is still the message", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "no timer" }), { status: 404 })));
    await expect(fetchJson("/api/sessions/s1/timer/stop", { method: "POST" })).rejects.toThrow("no timer");
  });
});

// The server took a write once it answered 2xx: an answer cut off or stalled after its headers
// must not look like a refusal, or the screen rolls back what the server holds.
describe("a write's 2xx is its acknowledgement, whole body or not", () => {
  it("a write whose answer is cut off resolves with no data", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response('{"session_id": "s1", "comp', { status: 200 })));
    await expect(fetchJson("/api/sessions/s1/completion", { method: "PUT" })).resolves.toEqual({});
  });

  it("a write whose answer stalls past the deadline resolves with no data", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn(stalledBody));
    const outcome = watch(fetchJson("/api/sessions/s1/completion", { method: "PUT" }));
    await vi.advanceTimersByTimeAsync(DEFAULT_TIMEOUT_MS + 1);
    expect(outcome()).toEqual({ value: {} });
  });

  it("a refused write still rejects", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "done" }), { status: 409 })));
    await expect(fetchJson("/api/sessions/s1/completion", { method: "PUT" })).rejects.toBeInstanceOf(HttpError);
  });

  it("a write whose headers never came still times out", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn((_url, init) => new Promise((_, reject) => {
      init.signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    })));
    const outcome = watch(fetchJson("/api/sessions/s1/completion", { method: "PUT" }));
    await vi.advanceTimersByTimeAsync(DEFAULT_TIMEOUT_MS + 1);
    expect(outcome()).toBeInstanceOf(TimeoutError);
  });

  it("the caller's abort of a write still rejects", async () => {
    vi.stubGlobal("fetch", vi.fn(stalledBody));
    const controller = new AbortController();
    const pending = fetchJson("/api/sessions/s1/completion", { method: "PUT", signal: controller.signal });
    await new Promise((resolve) => setTimeout(resolve, 0));
    controller.abort();
    await expect(pending).rejects.toHaveProperty("name", "AbortError");
  });
});

describe("the sentence of a write that did not land", () => {
  it("reads a refusal's sentence, and a 422's fields", () => {
    const retired = "That shoe is retired: bring it back before you plan a run in it.";
    expect(writeError(new HttpError(409, { detail: retired }))).toBe(retired);
    expect(writeError(new HttpError(422, { detail: [{ loc: ["body", "warn_at_km"], msg: "x" }] }))).toBe("Check warn at km.");
  });

  it("names no field for a 422 of the whole body, never \"Check body.\": the character it cannot save, else a refusal", () => {
    const unstorable = new HttpError(422, { detail: [{ loc: ["body"], msg: "Value error, anything" }], code: "UNSTORABLE" });
    expect(writeError(unstorable)).toBe("The text holds a character that can’t be saved. Retype it and try again.");
    // The words alone say nothing: only the code tells the character apart.
    const other = new HttpError(422, { detail: [{ loc: ["body"], msg: "Value error, it cannot be stored" }],
      code: "INVALID_REQUEST" });
    expect(writeError(other)).toBe("The server refused this request.");
  });

  it("blames a 5xx or a lost connection as LoadError does, never in the error's own words", () => {
    expect(writeError(new HttpError(500, {}))).toBe("The server didn’t answer as it should. Try again in a moment.");
    expect(writeError(new TypeError("Failed to fetch"))).toBe("Check your connection and try again.");
  });
});
