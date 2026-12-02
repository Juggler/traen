import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import SessionStructure from "./SessionStructure.svelte";
import { bare } from "../testing.js";

// A swim drill reads as the drill ("Catch-up", 2 × 50 m, its focus), and a set's kit is a row of
// chips on that set, not fine print (the authoring contract, "Swim drills and kit").
const rep = (drill, equipment = []) => ({
  kind: "work", name: `50 ${drill.toLowerCase()}`, intent: "technique", activity: "drill", measure: "50 m",
  rpe: null, targets: [], equipment, drill: { name: drill, focus: `feel the ${drill.toLowerCase()}` },
});
const drillSet = (drill, equipment) => ({
  kind: "group", name: drill, intent: "technique", count: 2, send_off: "1:10", equipment, children: [rep(drill)],
});

describe("swim drills and kit", () => {
  it("titles a drill set by its drill, with the count, the focus and the kit", () => {
    const block = { kind: "group", name: "Drills", intent: "technique", equipment: [],
      children: [drillSet("Catch-up", ["fins", "snorkel"]), drillSet("Fist", ["fins"])] };
    const body = bare(render(SessionStructure, { props: { steps: [block] } }).body);
    expect(body).toMatch(/<span class="amt[^"]*">2 × 50 m<\/span> <div class="cell[^"]*"><p class="nm[^"]*">Catch-up<span class="tag[^"]*">Drill<\/span><\/p>/);
    expect(body).toContain("Focus: feel the catch-up");
    expect(body).toMatch(/<ul class="kit[^"]*" aria-label="Kit"><li class="chip[^"]*">Fins<\/li><li class="chip[^"]*">Snorkel<\/li><\/ul>/);
    // The kit is no longer fine print.
    expect(body).not.toMatch(/class="meta[^"]*">[^<]*fins/);
  });

  it("shows a single step's kit and a drill step on its own", () => {
    const body = bare(render(SessionStructure, { props: { steps: [rep("Scull", ["pull buoy"])] } }).body);
    expect(body).toMatch(/>Scull<span class="tag[^"]*">Drill<\/span>/);
    expect(body).toMatch(/<p class="sub[^"]*">50 scull<\/p>/);
    expect(body).toMatch(/<li class="chip[^"]*">Pull buoy<\/li>/);
  });

  it("leaves a step without a drill or kit as it was", () => {
    const step = { kind: "work", name: "Steady", intent: "work", measure: "400 m", rpe: "RPE 5", targets: [], equipment: [] };
    const body = bare(render(SessionStructure, { props: { steps: [step] } }).body);
    expect(body).not.toContain('class="kit');
    expect(body).not.toContain('class="tag');
    expect(body).toMatch(/<p class="nm[^"]*">Steady<\/p>/);
  });
});

// The set sheet (UI review 2026-12-02): each row leads with its amount in a column of its own, the
// name beside it; the rest, the send-off and an RPE without a target are one quiet spec line, the
// send-off said once per row; what a send-off is, said once under the table; the main step on a panel.
describe("the set sheet", () => {
  const pace = (value) => ({ of: "css", relative: "CSS +0 s/100 m", is_relative: false, value, unit: "/100 m",
                             threshold: "CSS 1:50/100 m" });
  const swim = (name, measure, extra = {}) => ({ kind: "work", name, intent: "work", measure, rpe: null, targets: [],
                                                 equipment: [], ...extra });
  const rest = { kind: "rest", name: "Rest", intent: "rest", measure: "20 s", targets: [], equipment: [] };
  const set = (name, effort, extra = {}) => ({ kind: "group", name, intent: "work", count: 8, equipment: [],
                                               children: [effort, rest], ...extra });
  const rows = (body) => body.split('<li class="row').slice(1);

  it("leads each row with its amount, the name beside it, and the main step on a panel", () => {
    const steps = [swim("Warm-up", "400 m"), set("Main set", swim("100 hard", "100 m", { intensity_target: pace("1:45") })),
      swim("Cool-down", "200 m")];
    const body = bare(render(SessionStructure, { props: { steps, main: 1 } }).body);
    const [warm, main, cool] = rows(body);
    expect(warm).toMatch(/<span class="no[^"]*">1<\/span> <span class="amt[^"]*">400 m<\/span> <div class="cell[^"]*"><p class="nm[^"]*">Warm-up<\/p>/);
    expect(main).toMatch(/^ [^"]*main[^"]*">/);
    expect(main).toMatch(/<span class="amt[^"]*">8 × 100 m<\/span>[\s\S]*<p class="nm[^"]*">Main set<\/p> <p class="sub[^"]*">100 hard<\/p>/);
    expect(warm).not.toMatch(/main/);
    // A step with neither a target nor an RPE draws no line for it: the profile's hatch and its key say
    // "No target" once (the design critic of 2026-12-02 counted it three times).
    expect(warm).not.toContain("No target");
    expect(warm).not.toMatch(/class="spec/);
    // The rest between the efforts, one part of the line.
    expect(main).toMatch(/<p class="spec[^"]*">[\s\S]*>20 s rest between<\/span>/);
  });

  it("says a send-off once in its row, and once under the table what a send-off is", () => {
    const steps = [set("Main set", swim("100 steady", "100 m"), { send_off: "1:55" }),
      set("Second set", swim("100 @ 1:40, on 1:50", "100 m"), { send_off: "1:50" })];
    const body = bare(render(SessionStructure, { props: { steps } }).body);
    const [first, second] = rows(body);
    expect(first.match(/On 1:55/g)).toHaveLength(1);
    // The plan's own words already say it: the row says it once, in them.
    expect(second).toContain("100 @ 1:40, on 1:50");
    expect(second).not.toContain("On 1:50");
    expect(body.match(/is a send-off/g)).toHaveLength(1);
    expect(body).toMatch(/<\/ol>\s*<p class="note[^"]*">“On” is a send-off/);
    // No send-off, no note.
    const plain = bare(render(SessionStructure, { props: { steps: [set("Main set", swim("100 steady", "100 m"))] } }).body);
    expect(plain).not.toContain("send-off");
  });

  it("keeps a recovery's target with its rest, never broken inside the target", () => {
    const watts = { of: "ftp", relative: "52% FTP", is_relative: false, value: "130", unit: "W", threshold: "FTP 250 W" };
    const ride = set("Main set", swim("Work", "10 min", { intensity_target: { ...watts, value: "245", relative: "98% FTP" } }),
      { count: 3, children: [swim("Work", "10 min"), { kind: "work", name: "Recovery", intent: "recovery", measure: "5 min",
                                                       intensity_target: watts, targets: [], equipment: [] }] });
    const body = render(SessionStructure, { props: { steps: [ride] } }).body;
    expect(body).toContain("5 min recovery between, 130 W (52% FTP)");
  });
});

describe("a set of different drills", () => {
  it("lists each drill rather than folding them into one line", () => {
    const block = { kind: "group", name: "Drills", intent: "technique", equipment: [],
      children: [rep("Catch-up"), rep("Fist")].map((r) => ({ ...r, name: "50 drill" })) };
    const body = bare(render(SessionStructure, { props: { steps: [block] } }).body);
    expect(body).toMatch(/>Catch-up<span class="tag/);
    expect(body).toMatch(/>Fist<span class="tag/);
  });

  it("shows a repeated kit item once", () => {
    const body = bare(render(SessionStructure, { props: { steps: [rep("Scull", ["fins", "fins"])] } }).body);
    expect(body.match(/<li class="chip[^"]*">Fins<\/li>/g)).toHaveLength(1);
  });
});
