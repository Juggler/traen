// The activity payload is compute-on-read and changes behind this page's back,
// so the store's one rule is that every load reads the server.
import { beforeEach, describe, expect, it, vi } from "vitest";

const fetchJson = vi.fn();
vi.mock("./api.js", () => ({ fetchJson: (...args) => fetchJson(...args), setUnauthorizedHandler: vi.fn() }));

const { activityStore, loadActivity } = await import("./activity.svelte.js");
const { auth } = await import("./auth.svelte.js");

const KEY = "9911223344";
const payload = (report) => ({ key: KEY, session_report: report });

beforeEach(() => {
  fetchJson.mockReset();
  activityStore.byKey = {};
  activityStore.error = null;
});

describe("loadActivity", () => {
  it("ignores late payloads after sign-out or navigation invalidation", async () => {
    let resolve;
    fetchJson.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    const pending = loadActivity(KEY);
    auth.version += 1;
    resolve(payload(null));
    expect(await pending).toBeNull();
    expect(activityStore.byKey).toEqual({});
    fetchJson.mockResolvedValueOnce(payload(null));
    expect(await loadActivity(KEY, () => false)).toBeNull();
    expect(activityStore.byKey).toEqual({});
  });

  it("always reads the server — a held payload is a render cache, not a claim that it is current", async () => {
    fetchJson.mockResolvedValueOnce(payload(null));
    await loadActivity(KEY);
    fetchJson.mockResolvedValueOnce(payload({ notes: "hot" }));
    await loadActivity(KEY);
    expect(fetchJson).toHaveBeenCalledTimes(2);
    expect(fetchJson.mock.calls.map((c) => c[0])).toEqual([`/api/activity/${KEY}`, `/api/activity/${KEY}`]);
    expect(activityStore.byKey[KEY].session_report).toEqual({ notes: "hot" });
  });

  it("puts the key into the path encoded: nothing promises it stays URL-safe", async () => {
    fetchJson.mockResolvedValueOnce(payload(null));
    await loadActivity("man_1/2 #3");
    expect(fetchJson.mock.calls[0][0]).toBe("/api/activity/man_1%2F2%20%233");
  });

  it("keeps the held payload and records the error when the read fails", async () => {
    activityStore.byKey = { [KEY]: payload(null) };
    const refused = Object.assign(new Error("boom"), { status: 500 });
    fetchJson.mockRejectedValueOnce(refused);
    expect(await loadActivity(KEY)).toBeNull();
    expect(activityStore.byKey[KEY]).toEqual(payload(null));
    // The Error itself, so the page's error card can read its status (a 5xx is the server's).
    expect(activityStore.error).toBe(refused);
  });
});
