import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import SwimReportTable from "./SwimReportTable.svelte";

// Mounted, not server-rendered: a keyed list that repeats a key throws only on the client, and the
// draft the athlete waited on is then never drawn. Synthetic report and flags.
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

describe("the swim read-back", () => {
  it("draws every flag, even two of one code on one set, and two readings written alike", () => {
    app = mount(SwimReportTable, { target, props: { report: REPORT, flags: FLAGS, state: "draft", selected: {} } });
    flushSync();
    const said = [...target.querySelectorAll(".fmsg")].map((el) => el.textContent);
    expect(said).toEqual(["What is DPS?", "What is IM-o?", "Two readings", "Ten minutes unaccounted for", "And another five"]);
    expect([...target.querySelectorAll(".opt")].map((el) => el.textContent)).toEqual(["4 × 100 m", "4 × 100 m, again"]);
  });

  it("writes a piece of kit with every underscore as a space", () => {
    app = mount(SwimReportTable, { target, props: { report: REPORT } });
    flushSync();
    expect(target.querySelector(".chip").textContent).toBe("pull buoy and paddles");
  });
});
