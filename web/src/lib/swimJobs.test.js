// The swim-report store: a press is a job the server owns, and this store
// follows it. What these tests pin is the part that used to fail — the parse
// took longer than the request, and the athlete's words went with it.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const fetchJson = vi.fn();
vi.mock("./api.js", () => ({ fetchJson: (...args) => fetchJson(...args), setUnauthorizedHandler: vi.fn() }));
const {
  interactions, submitSwimReport, confirmSwimReport, dropSwimJob, resumeSwimJob,
  SWIM_POLL_MS, _resetSwimPolls,
} = await import("./interactions.svelte.js");

const job = (status, extra = {}) => ({
  id: "spj_1", session_id: "s1", status, text: "400 wu\n8x100 on 1:40",
  attempts: 1, progress: { done: 0, total: 3 }, created_at: "2026-09-10T08:00:00Z",
  started_at: null, finished_at: null, error: null, report: null, gate: null, activity: null,
  ...extra,
});
const isPoll = (call) => call[0] === "/api/sessions/s1/swim-report/job" && !call[1]?.method;

beforeEach(() => {
  vi.useFakeTimers();
  fetchJson.mockReset();
  _resetSwimPolls();
  interactions.swimJobs = {};
  interactions.swimSending = {};
  interactions.swimErrors = {};
  interactions.swimPollTrouble = {};
  interactions.completions = {};
  interactions.planVersion = 0;
});
afterEach(() => { _resetSwimPolls(); vi.useRealTimers(); });

describe("submitSwimReport", () => {
  it("answers at once with the queued job and follows it to written", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("queued") });
    const sent = await submitSwimReport("s1", "400 wu\n8x100 on 1:40");
    expect(sent.status).toBe("queued");
    expect(interactions.swimJobs.s1.status).toBe("queued");
    expect(interactions.swimSending.s1).toBe(false);

    fetchJson.mockResolvedValueOnce({ job: job("running", { progress: { done: 1, total: 3 } }) });
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    expect(interactions.swimJobs.s1.progress).toEqual({ done: 1, total: 3 });

    fetchJson.mockResolvedValueOnce({ job: job("written", { report: { confirmed: true } }) });
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    // Recorded: the job leaves the store, the snapshot becomes the truth.
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.completions.s1).toBe(true);
    expect(interactions.planVersion).toBe(1);

    // And the poll stopped with it.
    const before = fetchJson.mock.calls.length;
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS * 3);
    expect(fetchJson.mock.calls.length).toBe(before);
  });

  it("keeps a draft for the athlete to answer and stops polling", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("queued") });
    await submitSwimReport("s1", "x");
    fetchJson.mockResolvedValueOnce({
      job: job("draft", { report: { sets: [] }, gate: { flags: [{ severity: "ask" }], clean: false } }),
    });
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    expect(interactions.swimJobs.s1.status).toBe("draft");
    expect(interactions.planVersion).toBe(0);
    const before = fetchJson.mock.calls.length;
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS * 2);
    expect(fetchJson.mock.calls.length).toBe(before);
  });

  it("keeps a failure, with the words and the reason, for rewording", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("queued") });
    await submitSwimReport("s1", "x");
    fetchJson.mockResolvedValueOnce({ job: job("failed", { error: "Couldn't read that as a swim session." }) });
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    expect(interactions.swimJobs.s1.status).toBe("failed");
    expect(interactions.swimJobs.s1.text).toBe("400 wu\n8x100 on 1:40");
    expect(interactions.swimJobs.s1.error).toContain("Couldn't read");
  });

  it("treats the words already on record as written, with no poll", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("written", { id: null, report: { confirmed: true } }) });
    const sent = await submitSwimReport("s1", "x");
    expect(sent.status).toBe("written");
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.planVersion).toBe(1);
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS * 2);
    expect(fetchJson).toHaveBeenCalledTimes(1);
  });

  it("surfaces a request that never reached the server, without a job", async () => {
    fetchJson.mockRejectedValueOnce(new Error("could not reach the server"));
    expect(await submitSwimReport("s1", "x")).toBeNull();
    expect(interactions.swimErrors.s1).toContain("could not reach");
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.swimSending.s1).toBe(false);
  });
});

describe("polling never gives up on the job", () => {
  it("keeps asking through failed polls and says so after a few", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("queued") });
    await submitSwimReport("s1", "x");
    fetchJson.mockRejectedValueOnce(new Error("502"));
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    expect(interactions.swimPollTrouble.s1).toBe(false);
    expect(interactions.swimJobs.s1.status).toBe("queued"); // the job is not the poll
    fetchJson.mockRejectedValueOnce(new Error("502"));
    fetchJson.mockRejectedValueOnce(new Error("502"));
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS * 2);
    expect(interactions.swimPollTrouble.s1).toBe(true);

    fetchJson.mockResolvedValueOnce({ job: job("running") });
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    expect(interactions.swimPollTrouble.s1).toBe(false);
    expect(interactions.swimJobs.s1.status).toBe("running");
    expect(fetchJson.mock.calls.filter(isPoll)).toHaveLength(4);
  });
});

describe("resumeSwimJob (mount after a reload)", () => {
  it("picks up a running parse and polls it", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("running", { progress: { done: 2, total: 3 } }) });
    const found = await resumeSwimJob("s1");
    expect(found.status).toBe("running");
    fetchJson.mockResolvedValueOnce({ job: job("written") });
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.planVersion).toBe(1); // we watched it get written
  });

  it("shows an unanswered draft or a failure, and ignores what is already recorded", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("failed", { error: "no" }) });
    expect((await resumeSwimJob("s1")).status).toBe("failed");

    fetchJson.mockResolvedValueOnce({ job: job("written") });
    expect(await resumeSwimJob("s1")).toBeNull();
    expect(interactions.planVersion).toBe(0); // old news — the snapshot has it

    fetchJson.mockResolvedValueOnce({ job: null });
    expect(await resumeSwimJob("s1")).toBeNull();
    expect(interactions.swimJobs.s1).toBeUndefined();
  });

  it("does not start a second poll for a session already being followed", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("queued") });
    await submitSwimReport("s1", "x");
    await resumeSwimJob("s1");
    expect(fetchJson).toHaveBeenCalledTimes(1); // no GET: the poll already owns it
    fetchJson.mockResolvedValueOnce({ job: job("running") });
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    expect(fetchJson.mock.calls.filter(isPoll)).toHaveLength(1);
  });

  it("keeps what it had when the server cannot be asked", async () => {
    interactions.swimJobs = { s1: job("failed", { error: "no" }) };
    fetchJson.mockRejectedValueOnce(new Error("offline"));
    expect((await resumeSwimJob("s1")).status).toBe("failed");
  });
});

describe("dropSwimJob", () => {
  it("cancels a running parse: the poll stops and the box is clear of the job", async () => {
    fetchJson.mockResolvedValueOnce({ job: job("queued") });
    await submitSwimReport("s1", "x");
    fetchJson.mockResolvedValueOnce({ job: job("cancelled") });
    const dropped = await dropSwimJob("s1");
    expect(dropped.status).toBe("cancelled");
    expect(fetchJson.mock.calls.at(-1)[1].method).toBe("DELETE");
    expect(interactions.swimJobs.s1).toBeUndefined();
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS * 2);
    expect(fetchJson.mock.calls.filter(isPoll)).toHaveLength(0);
  });

  it("reads a Cancel that came after the write as the swim recorded, not cancelled", async () => {
    // The parse recorded the swim while the Cancel was on its way: the server answers the written job.
    fetchJson.mockResolvedValueOnce({ job: job("running") });
    await submitSwimReport("s1", "x");
    fetchJson.mockResolvedValueOnce({ job: job("written", { report: { confirmed: true } }) });
    const dropped = await dropSwimJob("s1");
    expect(dropped.status).toBe("written");
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.completions.s1).toBe(true);
    expect(interactions.planVersion).toBe(1); // the session is read again, and reads done
  });

  it("dismisses a settled read-back even when the request fails", async () => {
    interactions.swimJobs = { s1: job("draft") };
    fetchJson.mockRejectedValueOnce(new Error("502"));
    expect(await dropSwimJob("s1")).toBeNull();
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.swimErrors.s1).toContain("502");
  });
});

describe("confirmSwimReport", () => {
  it("records the answered draft and drops the job", async () => {
    interactions.swimJobs = { s1: job("draft", { report: { sets: [] } }) };
    fetchJson.mockResolvedValueOnce({ written: true, report: {}, gate: {}, activity: {} });
    const result = await confirmSwimReport("s1", { sets: [] }, { 2: "WORK 4x2x100m" });
    expect(result.written).toBe(true);
    expect(JSON.parse(fetchJson.mock.calls[0][1].body).answers).toEqual({ 2: "WORK 4x2x100m" });
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.completions.s1).toBe(true);
    expect(interactions.planVersion).toBe(1);
  });
});

// A 2xx whose answer could not be read (api.js resolves it with no data): the server took the press.
describe("a press the server took but whose answer could not be read", () => {
  it("a send follows the job the server holds", async () => {
    fetchJson.mockResolvedValueOnce({});
    await submitSwimReport("s1", "400 wu");
    expect(interactions.swimJobs.s1?.status).toBe("running");
    fetchJson.mockResolvedValueOnce({ job: job("written", { report: { confirmed: true } }) });
    await vi.advanceTimersByTimeAsync(SWIM_POLL_MS);
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.completions.s1).toBe(true);
  });

  it("a confirm is recorded: a 2xx confirm is always a write", async () => {
    interactions.swimJobs = { s1: job("draft", { report: { sets: [] } }) };
    fetchJson.mockResolvedValueOnce({});
    const result = await confirmSwimReport("s1", { sets: [] }, {});
    expect(result.written).toBe(true);
    expect(interactions.swimJobs.s1).toBeUndefined();
    expect(interactions.completions.s1).toBe(true);
  });
});
