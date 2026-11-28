// The regression test b5ff3d60:wiki/overall-project/app-performance.md asks for by name:
// "begin a refresh, answer an inbox item while the GET is in flight, and confirm
// the answered state survives the response landing." The check-ins now ride the
// dashboard state (`/api/state`), so the refresh in flight is that read.
//
// This drives the REAL stores (the state read in interactions.svelte.js and the
// check-ins in inbox.svelte.js) against a stubbed fetch rather than a stand-in for
// them, so the thing under test is the code the athlete runs.
import { describe, it, expect, vi, beforeEach } from "vitest";

const fetchJson = vi.fn();
vi.mock("./api.js", () => ({ fetchJson: (...a) => fetchJson(...a), setUnauthorizedHandler: vi.fn() }));

const { inbox, answerItem, checkInItems, reconcileItems, _resetPending } = await import("./inbox.svelte.js");
const { interactions, loadInteractions, retryInteractions } = await import("./interactions.svelte.js");
const { auth } = await import("./auth.svelte.js");

/** A daily check-in as `/api/state` lists it in `due_questions`. */
const DUE = { id: "q_daily", prompt: "Left knee pain 0-10?", kind: "scale_0_10", answer: null,
              why: null };
/** The athlete's day the server read the check-ins for (`/api/state` names it). */
const DAY = "2026-10-29";
const state = (dueQuestions, date = DAY) => ({ date, comments: {}, due_questions: dueQuestions, timers: {} });
const isState = (url) => url === "/api/state";

/** A `/api/state` read whose resolution the test controls, so an answer can land
 *  while it is in flight — the 7–14 s window measured on production. */
function deferredState(dueQuestions) {
  let release;
  const gate = new Promise((resolve) => {
    release = () => resolve(state(dueQuestions));
  });
  return { gate, release: () => release() };
}

beforeEach(() => {
  fetchJson.mockReset();
  _resetPending();
  inbox.items = [];
  inbox.date = null;
  inbox.answering = {};
  inbox.errors = {};
  inbox.refused = {};
  inbox.error = null;
});

/** Seed the rendered list the way a completed page load would. */
async function seed(dueQuestions = [DUE]) {
  fetchJson.mockResolvedValueOnce(state(dueQuestions));
  await loadInteractions();
  fetchJson.mockReset();
}

describe("which questions are the day's check-ins", () => {
  it("shows the check-ins the server sends for the day", async () => {
    await seed([DUE]);
    expect(inbox.items).toEqual([{ id: "q_daily", kind: "scale_0_10", title: "Left knee pain 0-10?", body: null,
                                   answer: null, answered: false }]);
  });

  it("reads them without naming a day, and posts the answer for the day the server read", async () => {
    await seed();
    expect(inbox.date).toBe(DAY);
    fetchJson.mockResolvedValueOnce({ question_id: "q_daily" });
    expect(await answerItem(inbox.items[0], " 4 ")).toBe(true);
    const [url, init] = fetchJson.mock.calls[0];
    expect(url).toBe("/api/questions/q_daily/answers");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ value: "4", date: DAY });
  });
});

describe("a check-in asks again each day", () => {
  it("does not lay yesterday's answer over today's card when no read came between", async () => {
    await seed();
    fetchJson.mockResolvedValueOnce({ ok: true });
    await answerItem(inbox.items[0], "5");
    // The tab sleeps through midnight; the next read is the next day's, still unanswered.
    fetchJson.mockResolvedValueOnce(state([DUE], "2026-10-30"));
    await loadInteractions();
    expect(inbox.date).toBe("2026-10-30");
    expect(inbox.items[0]).toMatchObject({ answered: false, answer: null });
  });

  it("keeps the day's answer over a read of the same day that missed it", async () => {
    await seed();
    fetchJson.mockResolvedValueOnce({ ok: true });
    await answerItem(inbox.items[0], "5");
    fetchJson.mockResolvedValueOnce(state([DUE]));
    await loadInteractions();
    expect(inbox.items[0]).toMatchObject({ answered: true, answer: "5" });
  });
});

describe("an answer that lands while /api/state is in flight", () => {
  it("ignores a state response from an account signed out while it was in flight", async () => {
    const { gate, release } = deferredState([DUE]);
    fetchJson.mockReturnValueOnce(gate);
    const pending = loadInteractions();
    auth.version += 1;
    release();
    expect(await pending).toBe(false);
    expect(inbox.items).toEqual([]);
  });

  it("survives the stale response (the 2026-09-01 defect)", async () => {
    await seed();
    // The read is assembled BEFORE the answer commits, so it carries no answer.
    const { gate, release } = deferredState([DUE]);
    fetchJson.mockImplementation((url) => (isState(url) ? gate : Promise.resolve({ ok: true })));

    const inFlight = loadInteractions();
    await answerItem(inbox.items[0], "4");
    expect(inbox.items[0].answered).toBe(true); // optimistic state is showing

    release();
    await inFlight;

    expect(inbox.items[0].answered).toBe(true);
    expect(inbox.items[0].answer).toBe("4");
  });

  it("yields to the server as soon as its payload carries the answer", async () => {
    await seed();
    fetchJson.mockResolvedValue({ ok: true });
    await answerItem(inbox.items[0], "4");

    fetchJson.mockReset();
    fetchJson.mockResolvedValueOnce(state([{ ...DUE, answer: "4", prompt: "server truth" }]));
    await loadInteractions();
    expect(inbox.items[0].title).toBe("server truth");

    // The overlay retired with it: an answer the server later drops must show as dropped.
    fetchJson.mockResolvedValueOnce(state([DUE]));
    await loadInteractions();
    expect(inbox.items[0].answered).toBe(false);
  });
});

describe("a failed answer", () => {
  it("rolls back only its own item, not a list refreshed meanwhile", async () => {
    const OTHER = { ...DUE, id: "q_other", prompt: "Slept well?", kind: "bool" };
    await seed([DUE, OTHER]);

    // The POST fails; between the optimistic patch and that failure, a refresh
    // brings in a legitimately updated sibling. Restoring the captured array
    // would throw that update away.
    let failPost;
    const posted = new Promise((_, reject) => {
      failPost = () => reject(new Error("HTTP 500"));
    });
    posted.catch(() => {}); // the test drives the rejection; don't trip unhandled-rejection
    fetchJson.mockImplementation((url) =>
      isState(url) ? Promise.resolve(state([DUE, { ...OTHER, prompt: "fresher" }])) : posted,
    );

    const answering = answerItem(inbox.items[0], "4");
    await loadInteractions();
    failPost();
    expect(await answering).toBe(false);

    expect(inbox.items[0].answered).toBe(false); // rolled back
    expect(inbox.items[1].title).toBe("fresher"); // survived
    expect(inbox.errors.q_daily).toContain("500");
  });

  it("leaves nothing pending, so the next read is the server's word", async () => {
    await seed();
    fetchJson.mockRejectedValue(new Error("HTTP 500"));
    await answerItem(inbox.items[0], "4");

    fetchJson.mockReset();
    fetchJson.mockResolvedValueOnce(state([DUE]));
    await loadInteractions();
    expect(inbox.items[0].answered).toBe(false);
  });

  it("keeps a refusal's reason, as the server gave it, apart from a failed save", async () => {
    await seed();
    const reason = "2026-10-28 is outside the check-in's window 2026-10-29..2026-11-04";
    fetchJson.mockRejectedValueOnce(Object.assign(new Error(reason), { status: 409, data: { detail: reason } }));
    expect(await answerItem(inbox.items[0], "4")).toBe(false);
    expect(inbox.items[0]).toMatchObject({ answered: false, answer: null }); // rolled back
    expect(inbox.refused.q_daily).toBe(reason);

    // A failed save is not a refusal: no reason to show, and the earlier one is cleared.
    fetchJson.mockRejectedValueOnce(Object.assign(new Error("HTTP 500"), { status: 500, data: {} }));
    await answerItem(inbox.items[0], "4");
    expect(inbox.refused.q_daily).toBeUndefined();
    expect(inbox.errors.q_daily).toContain("500");
  });

  it("sends nothing for an empty answer", async () => {
    await seed();
    expect(await answerItem(inbox.items[0], "   ")).toBe(false);
    expect(fetchJson).not.toHaveBeenCalled();
  });
});

describe("a failed state read", () => {
  it("retries only the state read, prevents duplicate retries, and clears the error on recovery", async () => {
    fetchJson.mockRejectedValueOnce(new Error("private server exception"));
    expect(await loadInteractions()).toBe(false);
    expect(inbox.error).toContain("private server exception");
    const { gate, release } = deferredState([DUE]);
    fetchJson.mockImplementation(() => gate);
    fetchJson.mockClear();
    const retry = retryInteractions();
    expect(interactions.loading).toBe(true);
    retryInteractions();
    expect(fetchJson.mock.calls).toHaveLength(1);
    expect(isState(fetchJson.mock.calls[0][0])).toBe(true);
    release();
    expect(await retry).toBe(true);
    expect(interactions.loading).toBe(false);
    expect(inbox.error).toBeNull();
    expect(inbox.items.map((i) => i.id)).toEqual(["q_daily"]);
  });

  it("records the error and keeps the list on screen", async () => {
    await seed();
    fetchJson.mockRejectedValueOnce(new Error("TimeoutError"));
    await loadInteractions();
    expect(inbox.error).toContain("TimeoutError");
    expect(inbox.items).toHaveLength(1);
  });
});

const item = (id, over = {}) => ({ id, kind: "scale_0_10", answered: false, answer: null, ...over });

describe("checkInItems", () => {
  const due = (id, over = {}) => ({ id, prompt: `Question ${id}?`, kind: "scale_0_10", answer: null, why: null,
                                    ...over });

  it("makes each check-in the server sends a card item: its question, why it is asked, and the day's answer", () => {
    expect(checkInItems([due("q_a", { why: "the knee swelled", answer: "3" })])).toEqual([
      { id: "q_a", kind: "scale_0_10", title: "Question q_a?", body: "the knee swelled", answer: "3", answered: true },
    ]);
  });

  it("shows every check-in the server sends: which days a check-in is asked is the server's rule alone", () => {
    const items = checkInItems([due("q_a"), due("q_long_run")]);
    expect(items.map((i) => i.id)).toEqual(["q_a", "q_long_run"]);
  });

  it("reads a blank answer as not yet given, and keeps the server's order", () => {
    const items = checkInItems([due("q_b", { answer: "  " }), due("q_a")]);
    expect(items.map((i) => [i.id, i.answered])).toEqual([["q_b", false], ["q_a", false]]);
  });

  it("tolerates a payload without check-ins", () => {
    expect(checkInItems(undefined)).toEqual([]);
    expect(checkInItems([])).toEqual([]);
  });
});

describe("reconcileItems", () => {
  it("passes the server's list straight through when nothing is pending", () => {
    const incoming = [item("a"), item("b")];
    const { items, settled } = reconcileItems(incoming, {});
    expect(items).toEqual(incoming);
    expect(settled).toEqual([]);
  });

  it("keeps a confirmed answer the payload still calls unanswered", () => {
    const { items } = reconcileItems([item("a")], {
      a: { fields: { answered: true, answer: "3" } },
    });
    expect(items[0]).toMatchObject({ id: "a", answered: true, answer: "3" });
  });

  it("retires the overlay once the server's own payload agrees", () => {
    const { items, settled } = reconcileItems([item("a", { answered: true, answer: "3" })], {
      a: { fields: { answered: true, answer: "3" } },
    });
    expect(items[0].answered).toBe(true);
    expect(settled).toEqual(["a"]);
  });

  it("retires the overlay when the item leaves the payload entirely", () => {
    const { items, settled } = reconcileItems([item("b")], {
      a: { fields: { answered: true, answer: "3" } },
    });
    expect(items.map((i) => i.id)).toEqual(["b"]);
    expect(settled).toEqual(["a"]);
  });

  it("leaves every other item untouched — the overlay is per item, not per list", () => {
    const fresh = item("b", { title: "new from the server" });
    const { items } = reconcileItems([item("a"), fresh], {
      a: { fields: { answered: true, answer: "yes" } },
    });
    expect(items[1]).toBe(fresh);
  });

  it("preserves the server's order", () => {
    const { items } = reconcileItems([item("a"), item("b"), item("c")], {
      b: { fields: { answered: true, answer: "x" } },
    });
    expect(items.map((i) => i.id)).toEqual(["a", "b", "c"]);
  });

  it("tolerates a missing or empty payload", () => {
    expect(reconcileItems(undefined, {}).items).toEqual([]);
    expect(reconcileItems([], undefined).items).toEqual([]);
  });
});
