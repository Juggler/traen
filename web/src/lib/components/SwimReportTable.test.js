import { describe, test, expect } from "vitest";
import { render } from "svelte/server";
import SwimReportTable from "./SwimReportTable.svelte";

// A two-set draft where the parser was unsure about BOTH sets — the shape that
// exposed the original bug, where answering the second question silently threw
// away the answer to the first (SwimReportComposer.browser.test.js holds both answers).
const REPORT = {
  text: "3x4x50 build\n4x3x100 descending",
  dead_time_seconds: 0,
  sets: [
    { order: 1, label: "3x4x50 build", intent: "work", rounds: 3, reps: 4,
      rep_distance_m: 50, rep_seconds: 45, equipment: [], intensity: [], stated: [] },
    { order: 2, label: "4x3x100 descending", intent: "work", rounds: 4, reps: 3,
      rep_distance_m: 100, rep_seconds: 95, equipment: [], intensity: [], stated: [] },
  ],
};

const FLAGS = [
  { code: "AMBIGUOUS_REPEAT_NESTING", severity: "ask", set_order: 1,
    message: "two readings",
    options: ["WORK 3x4x50m", "WORK 4x3x50m"],
    option_labels: ["3 × 4 × 50 m", "4 × 3 × 50 m"] },
  { code: "AMBIGUOUS_REPEAT_NESTING", severity: "ask", set_order: 2,
    message: "two readings",
    options: ["WORK 4x3x100m", "WORK 3x4x100m"],
    option_labels: ["4 × 3 × 100 m", "3 × 4 × 100 m"] },
];

const draft = (selected) =>
  render(SwimReportTable, {
    props: { report: REPORT, flags: FLAGS, state: "draft", selected },
  }).body;

// A vague swim the fill completed (WP13): the count came from a word, the easy
// swimming's distance and time from the stated totals, and a rest and a break
// from the fill's rules. Synthetic numbers.
const FILLED = {
  text: "lots of 25s flat out, roughly 18 sec each, easy swimming for the rest, a few breaks. 1800 m, 60 min total",
  total_distance_m: 1800, total_minutes: 60, breaks: true, fill_version: 1, dead_time_seconds: 0,
  sets: [
    { order: 1, label: "lots of 25s flat out, roughly 18 sec each", intent: "work", rounds: 1, reps: 16,
      count_word: "many", rep_distance_m: 25, rep_seconds: 18, rest_seconds: 36, break_after_seconds: 253,
      equipment: [], intensity: ["sprint"], stated: ["rep_distance_m", "rep_seconds", "intensity"],
      estimated: ["reps", "rest_seconds", "break_after_seconds"] },
    { order: 2, label: "easy swimming for the rest", intent: "recovery", rounds: 1, reps: 1,
      rep_distance_m: 1400, rep_seconds: 2519, equipment: [], intensity: ["easy"], stated: ["intensity"],
      estimated: ["rep_distance_m", "rep_seconds"] },
  ],
};

const settled = (report) => render(SwimReportTable, { props: { report } }).body;

// An element drawn as an estimate: the dotted class, and words a screen reader
// says after the number. Svelte adds its scoping class beside ours, and its
// hydration markers between them.
const estimate = (text) =>
  new RegExp(`<span class="[^"]*\\binferred\\b[^"]*">${text}(?:<!--[^>]*-->)*<span class="[^"]*\\bsr\\b[^"]*">, estimated</span>`);

describe("SwimReportTable estimates", () => {
  test("says in one sentence which totals the sets were filled to", () => {
    expect(settled(FILLED)).toContain("Filled in to match 1,800 m in 60 min");
  });

  test("a filled count and a filled distance are drawn as estimates, in words too", () => {
    const body = settled(FILLED);
    expect(body).toMatch(estimate("16"));
    expect(body).toMatch(estimate("1400 m"));
    // Each number carries its own provenance: the 25 m beside the filled 16 is the athlete's.
    expect(body.replace(/<!--[^>]*-->/g, "")).toMatch(/<\/span><\/span> × 25 m<\/span>/);
  });

  test("a filled time, rest and break are drawn as estimates", () => {
    const body = settled(FILLED);
    expect(body).toMatch(estimate("41:59"));
    expect(body).toMatch(estimate("36 s rest"));
    expect(body).toMatch(estimate("then 4:13 break"));
  });

  test("the athlete's own numbers are not", () => {
    const body = settled(FILLED);
    expect(body).not.toMatch(estimate("25 m"));
    expect(body).not.toMatch(estimate("0:18"));
    expect(body).toContain("0:18");
  });

  test("a written-out swim says nothing about filling", () => {
    const body = settled(REPORT);
    expect(body).not.toContain("Filled in");
    expect(body).not.toMatch(estimate("3"));
  });
});

describe("SwimReportTable ask chips", () => {
  test("the chosen reading is marked in each question independently", () => {
    const body = draft({ 1: "WORK 4x3x50m" });
    const checked = [...body.matchAll(/aria-checked="(true|false)"/g)].map((m) => m[1]);
    // Second option of the first question, nothing in the second question.
    expect(checked).toEqual(["false", "true", "false", "false"]);
  });

  test("no answers means nothing is marked", () => {
    const body = draft({});
    const checked = [...body.matchAll(/aria-checked="(true|false)"/g)].map((m) => m[1]);
    expect(checked.every((c) => c === "false")).toBe(true);
  });

  test("chips read as words, not as canonical shorthand", () => {
    // The options are the strings the server round-trips; the labels are what
    // the athlete is asked to choose between.
    const body = draft({});
    expect(body).toContain("3 × 4 × 50 m");
    expect(body).not.toContain("WORK 3x4x50m");
  });
});

describe("SwimReportTable totals", () => {
  // The app's own formats on every phone (units.js, durations.js): a thousands comma whatever the
  // viewer's locale, and a clock that turns to hours at the hour.
  test("say the distance and the time swum as every screen does", () => {
    const body = render(SwimReportTable, { props: { report: REPORT, state: "draft", swumSeconds: 3900 } }).body
      .replace(/<!--[^>]*-->/g, "");
    expect(body).toContain("<span>1,800 m</span>");
    expect(body).toContain("<span>1:05:00 swum</span>");
  });
});
