import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { acceptIdentity, auth, loadMe, signedOut } from "./auth.svelte.js";
import { bootstrapApp, readTodayState } from "./bootstrap.js";
import { json } from "./testing.js";

const identity = { email: "athlete@example.test" };
const defer = () => { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; };

beforeEach(() => {
  signedOut();
  auth.checked = false;
});
afterEach(() => vi.unstubAllGlobals());

function reads() {
  const onData = vi.fn();
  const onError = vi.fn();
  return {
    onData, onError, readToday: () => readTodayState({ onData, onError }),
    readSnapshot: vi.fn().mockResolvedValue(true), readAfterToday: [vi.fn(), vi.fn()],
  };
}

describe("Today authentication bootstrap", () => {
  it("requests Today before identity and never calls /me on success", async () => {
    const gate = defer();
    const fetch = vi.fn(() => gate.promise);
    vi.stubGlobal("fetch", fetch);
    const r = reads();
    const pending = bootstrapApp("today", r);
    await Promise.resolve();
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(["/api/today"]);
    expect(r.readSnapshot).not.toHaveBeenCalled();
    gate.resolve(json({ identity, plan: null }));
    await pending;
    expect(auth.email).toBe(identity.email);
    expect(r.onData).toHaveBeenCalledOnce();
    expect(r.readSnapshot).not.toHaveBeenCalled();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("keeps authenticated navigation after a Today computation fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ identity, error: "Today failed" }, 500)));
    const r = reads();
    await bootstrapApp("today", r);
    expect(auth.email).toBe(identity.email);
    expect(r.onError).toHaveBeenCalledWith(expect.objectContaining({ status: 500 }));
    expect(r.readSnapshot).not.toHaveBeenCalled();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it.each(["calendar", "session", "stats", "profile"])("%s resolves identity independently", async (screen) => {
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(url === "/me"
      ? json(identity) : json({ identity, error: "Today failed" }, 500))));
    const r = reads();
    await bootstrapApp(screen, r);
    expect(fetch.mock.calls[0][0]).toBe("/me");
    expect(auth.email).toBe(identity.email);
    expect(r.readSnapshot).not.toHaveBeenCalled();
  });

  it.each([401, 403])("HTTP %s does not start athlete reads", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: "Access refused" }, status)));
    const r = reads();
    await bootstrapApp("today", r);
    expect(auth.email).toBeNull();
    expect(auth.forbidden).toBe(status === 403);
    expect(r.onData).not.toHaveBeenCalled();
    expect(r.readSnapshot).not.toHaveBeenCalled();
    for (const read of r.readAfterToday) expect(read).not.toHaveBeenCalled();
  });

  it("a failed identity read shows a retryable account error, not a signed-out success", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: "Unavailable" }, 500)));
    await loadMe();
    expect(auth.email).toBeNull();
    expect(auth.error.message).toBe("Unavailable");
    expect(auth.checked).toBe(true);
  });

  it("discards a late bootstrap response after sign-out", async () => {
    const gate = defer();
    vi.stubGlobal("fetch", vi.fn(() => gate.promise));
    const r = reads();
    const pending = bootstrapApp("today", r);
    await Promise.resolve();
    signedOut();
    gate.resolve(json({ identity, plan: { private: true } }));
    await pending;
    expect(auth.email).toBeNull();
    expect(r.onData).not.toHaveBeenCalled();
    expect(r.readSnapshot).not.toHaveBeenCalled();
  });

  it("refuses an account transition while an old account's data is mounted", () => {
    acceptIdentity(identity);
    expect(acceptIdentity({ email: "someone-else@example.test" })).toBe(false);
    expect(auth.email).toBeNull();
  });
});
