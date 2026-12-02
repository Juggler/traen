import { beforeEach, describe, expect, test, vi } from "vitest";
import { render } from "svelte/server";

vi.mock("../api.js", () => ({ fetchJson: vi.fn(), setUnauthorizedHandler: vi.fn() }));
const { interactions } = await import("../interactions.svelte.js");
const { default: SwimReportComposer } = await import("./SwimReportComposer.svelte");

// Server-rendered, so effects (the mount-time resume, the clock) do not run;
// what is asserted is the markup each job state produces from the store.
const session = { id: "s1", sport: "swim" };
const job = (status, extra = {}) => ({
  id: "spj_1", session_id: "s1", status, text: "400 wu\n8x100 on 1:40",
  attempts: 1, progress: { done: 1, total: 3 }, created_at: "2026-09-10T08:00:00Z",
  started_at: "2026-09-10T08:00:01Z", finished_at: null, error: null,
  report: null, gate: null, activity: null, ...extra,
});
const html = () => render(SwimReportComposer, { props: { session } }).body;

beforeEach(() => {
  interactions.swimJobs = {};
  interactions.swimSending = {};
  interactions.swimErrors = {};
  interactions.swimPollTrouble = {};
});

describe("SwimReportComposer", () => {
  test("idle: a box and a Send button, nothing else to decide", () => {
    const body = html();
    expect(body).toContain("Log what you swam");
    expect(body).toContain(">Send<");
    expect(body).not.toContain("Cancel");
    expect(body).not.toContain("role=\"status\"");
  });

  test("Send is the shared button: the primary action on a planned swim, focusable while empty, saying why", () => {
    const body = render(SwimReportComposer, { props: { session, primary: true } }).body;
    expect(body).toMatch(/class="btn primary[^"]*"[^>]*aria-disabled="true"/);
    expect(body).not.toMatch(/<button[^>]*\sdisabled/);
    // Said on the screen while the box is empty, not only once it is pressed: a flat Send alone read as
    // broken (UI review 2026-12-02).
    expect(body).toMatch(/<span id="[^"]+-reason" class="reason[^"]*">Write what you swam first\.<\/span>/);
    expect(body).not.toMatch(/class="reason[^"]*" hidden/);
    expect(html()).toMatch(/class="btn secondary/);
    // Its label is the heading of the card it finishes the swim in, primary or not.
    for (const markup of [body, html()]) {
      expect(markup.replace(/<!--[\s\S]*?-->/g, "")).toMatch(/<h2 class="h[^"]*"><label class="lbl[^"]*"[^>]*>\s*Log what you swam/);
    }
  });

    test("working: where the reading stands, a way out, and permission to leave", () => {
    interactions.swimJobs = { s1: job("running") };
    const body = html();
    expect(body).toContain("role=\"status\"");
    expect(body).toContain("1 of 3 reads done");
    expect(body).toContain("Cancel");
    expect(body).toContain("You can leave this page");
    expect(body).toMatch(/<textarea[^>]*disabled/);
    expect(body).not.toContain(">Send<");
  });

  test("queued after a hand-back says it will try again, not that it is stuck", () => {
    interactions.swimJobs = { s1: job("queued", { attempts: 1, progress: { done: 0, total: 0 } }) };
    expect(html()).toContain("Trying again shortly");
    interactions.swimJobs = { s1: job("queued", { attempts: 0, progress: { done: 0, total: 0 } }) };
    expect(html()).toContain("Waiting to start");
  });

  test("a poll that keeps failing reads as reconnecting, not as a hung parse", () => {
    interactions.swimJobs = { s1: job("running") };
    interactions.swimPollTrouble = { s1: true };
    expect(html()).toContain("reconnecting");
  });

  test("failed: the reason, a Send again, and a way to dismiss", () => {
    interactions.swimJobs = { s1: job("failed", { error: "Couldn't read that as a swim session." }) };
    const body = html();
    expect(body).toContain("Couldn't read that as a swim session.");
    expect(body).toContain("Send again");
    expect(body).toContain("Fix it and send again");
    expect(body).toContain("Dismiss");
  });

  test("draft: the read-back with Keep it and Discard, and a Try again box", () => {
    interactions.swimJobs = {
      s1: job("draft", {
        report: {
          text: "400 wu", dead_time_seconds: 0,
          sets: [{ order: 1, label: "400 wu", intent: "warmup", rounds: 1, reps: 1,
                   rep_distance_m: 400, rep_seconds: 480, equipment: [], intensity: [], stated: [] }],
        },
        gate: { flags: [], clean: false, swum_seconds: 480, estimated_tss: 10 },
      }),
    };
    const body = html();
    expect(body).toContain("Is this right?");
    expect(body).toContain("Keep it");
    expect(body).toContain("Discard");
    expect(body).toContain("Try again");
  });
});
