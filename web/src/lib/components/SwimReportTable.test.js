import { afterEach, beforeEach, describe, expect, it, test, vi } from "vitest";
import { markup } from "../testing.js";
import SwimReportTable from "./SwimReportTable.svelte";
import { flushSync, mount, unmount } from "svelte";

// A two-set draft where the parser was unsure about BOTH sets — the shape that
// exposed the original bug, where answering the second question silently threw
// away the answer to the first (SwimReportComposer.test.js holds both answers).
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
  markup(SwimReportTable, { report: REPORT, flags: FLAGS, state: "draft", selected },);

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

const settled = (report) => markup(SwimReportTable, { report });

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
    const body = markup(SwimReportTable, { report: REPORT, state: "draft", swumSeconds: 3900 })
      .replace(/<!--[^>]*-->/g, "");
    expect(body).toContain("<span>1,800 m</span>");
    expect(body).toContain("<span>1:05:00 swum</span>");
  });
});

// Mounted: a keyed list that repeats a key throws, and the draft the athlete waited on is then never
// drawn. Synthetic report and flags.
describe("the swim read-back", () => {
  const REPORT = {
    text: "400 wu\n4x100 DPS IM-o", dead_time_seconds: 0,
    sets: [
      { order: 1, label: "400 wu", intent: "warmup", rounds: 1, reps: 1, rep_distance_m: 400,
        rep_seconds: 480, equipment: [], intensity: [], stated: [] },
      { order: 2, label: "4x100 DPS IM-o", intent: "work", rounds: 1, reps: 4, rep_distance_m: 100,
        rep_seconds: 95, equipment: ["pull_buoy_and_paddles"], intensity: [], stated: [] },
    ],
  };
  // Two unfamiliar words in one line: one code, twice, on one set; a question whose two readings
  // are written alike; and one report-level code, twice.
  const FLAGS = [
    { code: "UNKNOWN_TERM", severity: "ask", set_order: 2, message: "What is DPS?" },
    { code: "UNKNOWN_TERM", severity: "ask", set_order: 2, message: "What is IM-o?" },
    { code: "SAMPLES_DISAGREED", severity: "ask", set_order: 2, message: "Two readings",
      options: ["WORK 4x100m", "WORK 4x100m"], option_labels: ["4 × 100 m", "4 × 100 m, again"] },
    { code: "LARGE_DEAD_TIME", severity: "ask", set_order: null, message: "Ten minutes unaccounted for" },
    { code: "LARGE_DEAD_TIME", severity: "ask", set_order: null, message: "And another five" },
  ];

  let app;
  let target;
  beforeEach(() => {
    document.body.innerHTML = '<div id="draft"></div>';
    target = document.querySelector("#draft");
  });
  afterEach(() => {
    if (app) unmount(app);
    app = null;
  });

  it("draws every flag, even two of one code on one set, and two readings written alike", () => {
    app = mount(SwimReportTable, { target, props: { report: REPORT, flags: FLAGS, state: "draft", selected: {} } });
    flushSync();
    const said = [...target.querySelectorAll(".fmsg")].map((el) => el.textContent);
    expect(said).toEqual(["What is DPS?", "What is IM-o?", "Two readings", "Ten minutes unaccounted for", "And another five"]);
    expect([...target.querySelectorAll(".opt")].map((el) => el.textContent)).toEqual(["4 × 100 m", "4 × 100 m, again"]);
  });

  // A real swim (2026-12-23) left out a planned set, and every mark after it stood beside the wrong set:
  // the marks were paired by place in the two lists. Invented sets, the same relations.
  it("puts each outcome beside the set its rep was swum in, and a planned set not swum on its own line", () => {
    const set = (order, intent, reps, rep_distance_m) =>
      ({ order, intent, rounds: 1, reps, rep_distance_m, rep_seconds: 90, equipment: [], intensity: [], stated: [] });
    const report = { text: "", sets: [set(1, "warmup", 1, 600), set(2, "work", 5, 100), set(3, "work", 1, 400), set(4, "work", 6, 50)] };
    const of = (n, v) => Array(n).fill(v);
    const compare = [
      { label: "4 × 25 build", outcomes: of(4, "missed"), done_in: of(4, null) },
      { label: "6 × 100 steady", outcomes: [...of(5, "on_target"), "missed"], done_in: [...of(5, 1), null] },
      { label: "1 × 400 hard", outcomes: ["over"], done_in: [2] },
      { label: "4 × 50 fast", outcomes: of(4, "on_target"), done_in: of(4, 3) },
      { label: "7 × 200 stage", outcomes: [...of(5, "on_target"), ...of(2, "not_reached")], done_in: of(7, null) }, // by laps
      { label: null, outcomes: of(2, "extra"), done_in: of(2, 3) },
    ];
    app = mount(SwimReportTable, { target, props: { report, compare } });
    flushSync();
    const rows = [...target.querySelectorAll(".row")].map((row) =>
      [".ix", ".dim", ".words"].map((part) => row.querySelector(part)?.textContent ?? null));
    expect(rows).toEqual([
      ["Warm-up", "600 m", null],
      ["Work", "5 × 100 m", "5 on target, 1 missed"],
      ["Work", "400 m", "1 over"],
      ["Work", "6 × 50 m", "4 on target, 2 extra"],
      ["Not swum", null, "4 missed"],
      ["Swum", null, "5 on target, 2 not reached"],
    ]);
    expect([...target.querySelectorAll(".planned")].map((el) => el.textContent)).toEqual(["4 × 25 build", "7 × 200 stage"]);
  });

  it("writes a piece of kit with every underscore as a space", () => {
    app = mount(SwimReportTable, { target, props: { report: REPORT } });
    flushSync();
    expect(target.querySelector(".chip").textContent).toBe("pull buoy and paddles");
  });
});
