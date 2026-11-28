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
    expect(body).toMatch(/<span class="nm[^"]*">Catch-up<span class="tag[^"]*">Drill<\/span><\/span><span class="amt[^"]*">2 × 50 m<\/span>/);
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
    expect(body).toMatch(/<span class="nm[^"]*">Steady<\/span>/);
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
