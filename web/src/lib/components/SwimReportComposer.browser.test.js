import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushSync, mount, tick, unmount } from "svelte";

vi.mock("../api.js", () => ({ fetchJson: vi.fn(), setUnauthorizedHandler: vi.fn() }));
const { fetchJson } = await import("../api.js");
const { _resetSwimPolls, interactions } = await import("../interactions.svelte.js");
const { default: SwimReportComposer } = await import("./SwimReportComposer.svelte");

// The reported bug: answering the second question threw away the answer to the first. The merge
// that keeps both is the composer's own (`choose`), so this taps the chips of a mounted composer.
const draft = {
  id: "spj_1", session_id: "s1", status: "draft", text: "3x4x50 build\n4x3x100 descending", attempts: 1,
  report: {
    text: "3x4x50 build\n4x3x100 descending", dead_time_seconds: 0,
    sets: [
      { order: 1, label: "3x4x50 build", intent: "work", rounds: 3, reps: 4, rep_distance_m: 50, rep_seconds: 45,
        equipment: [], intensity: [], stated: [] },
      { order: 2, label: "4x3x100 descending", intent: "work", rounds: 4, reps: 3, rep_distance_m: 100, rep_seconds: 95,
        equipment: [], intensity: [], stated: [] },
    ],
  },
  gate: {
    clean: false, swum_seconds: 1680, estimated_tss: 30,
    flags: [
      { code: "AMBIGUOUS_REPEAT_NESTING", severity: "ask", set_order: 1, message: "two readings",
        options: ["WORK 3x4x50m", "WORK 4x3x50m"], option_labels: ["3 × 4 × 50 m", "4 × 3 × 50 m"] },
      { code: "AMBIGUOUS_REPEAT_NESTING", severity: "ask", set_order: 2, message: "two readings",
        options: ["WORK 4x3x100m", "WORK 3x4x100m"], option_labels: ["4 × 3 × 100 m", "3 × 4 × 100 m"] },
    ],
  },
};

let app = null;
let target = null;

beforeEach(() => {
  fetchJson.mockReset();
  fetchJson.mockImplementation(async (path) => (path.endsWith("/confirm") ? { written: true } : { job: draft }));
  interactions.swimJobs = { s1: draft };
  interactions.swimSending = {};
  interactions.swimErrors = {};
  interactions.swimPollTrouble = {};
});

afterEach(() => {
  if (app) unmount(app);
  target?.remove();
  app = null;
  target = null;
  _resetSwimPolls();
});

it("holds one answer in each question, and sends both", async () => {
  target = document.createElement("div");
  document.body.appendChild(target);
  app = mount(SwimReportComposer, { target, props: { session: { id: "s1", sport: "swim" } } });
  flushSync();
  await tick();

  const chips = () => [...target.querySelectorAll('[role="radio"]')];
  expect(chips()).toHaveLength(4); // two questions, two readings each
  chips()[1].click(); // the first question's second reading
  flushSync();
  chips()[2].click(); // the second question's first reading
  flushSync();
  expect(chips().map((c) => c.getAttribute("aria-checked"))).toEqual(["false", "true", "true", "false"]);
  expect(target.textContent).not.toContain("left unanswered");

  [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === "Keep it").click();
  await vi.waitFor(() => expect(fetchJson.mock.calls.some(([path]) => path.endsWith("/confirm"))).toBe(true));
  const [, init] = fetchJson.mock.calls.find(([path]) => path === "/api/sessions/s1/swim-report/confirm");
  expect(JSON.parse(init.body).answers).toEqual({ 1: "WORK 4x3x50m", 2: "WORK 4x3x100m" });
});

// A draft whose one set is asked about twice, each question with its own readings: a set holds
// one answer, so the second question is still open once the first is answered. Synthetic job.
const askedTwice = {
  id: "spj_2", session_id: "s1", status: "draft", text: "3x4x50", attempts: 1,
  report: { text: "3x4x50", dead_time_seconds: 0, sets: [
    { order: 1, label: "3x4x50", intent: "work", rounds: 3, reps: 4, rep_distance_m: 50,
      rep_seconds: 45, equipment: [], intensity: [], stated: [] },
  ] },
  gate: { clean: false, swum_seconds: 540, estimated_tss: 12, flags: [
    { code: "AMBIGUOUS_REPEAT_NESTING", severity: "ask", set_order: 1, message: "Which nesting?",
      options: ["WORK 3x4x50m", "WORK 4x3x50m"], option_labels: ["3 × 4 × 50 m", "4 × 3 × 50 m"] },
    { code: "SAMPLES_DISAGREED", severity: "ask", set_order: 1, message: "The reads split",
      options: ["WORK 3x4x50m kick", "WORK 3x4x50m pull"], option_labels: ["Kick", "Pull"] },
  ] },
};

it("a set asked about twice keeps its second question open once the first is answered", async () => {
  fetchJson.mockImplementation(async () => ({ job: askedTwice }));
  interactions.swimJobs = { s1: askedTwice };
  target = document.createElement("div");
  document.body.appendChild(target);
  app = mount(SwimReportComposer, { target, props: { session: { id: "s1", sport: "swim" } } });
  flushSync();
  await tick();
  expect(target.querySelector(".actions .hint").textContent).toContain("2 left unanswered");
  [...target.querySelectorAll(".opt")].find((el) => el.textContent === "4 × 3 × 50 m").click();
  flushSync();
  expect(target.querySelector(".actions .hint").textContent).toContain("1 left unanswered");
  expect([...target.querySelectorAll(".opt")].map((el) => el.getAttribute("aria-checked")))
    .toEqual(["false", "true", "false", "false"]);
});
