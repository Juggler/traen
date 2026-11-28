import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import ExpectedLine from "./ExpectedLine.svelte";
import SessionStructure from "./SessionStructure.svelte";
import { bare } from "../testing.js";

// A work step's "expected" line (session stimulus W2b): a prediction beside the target,
// never a target. The words are the server's (plan_view.expected_step_view); the
// component lays them out as a secondary line, labelled in words, announced as
// "Expected, not a target".
const EXPECTED = {
  hr: "HR 110–135 bpm from min 3",
  output: null,
  rpe: "RPE under 3",
  label: "Expected, not a target: heart rate 110 to 135 beats per minute, judged from minute 3; RPE under 3",
};

describe("the expected line", () => {
  it("labels the line in words and gives the group its spoken name", () => {
    const body = bare(render(ExpectedLine, { props: { expected: EXPECTED } }).body);
    expect(body).toContain('role="group"');
    expect(body).toContain(`aria-label="${EXPECTED.label}"`);
    expect(body).toMatch(/>Expected<\/span>/);
    expect(body).toContain("HR 110–135 bpm from min 3 · RPE under 3");
  });

  it("offers its explanation behind a keyboard-operable button, closed at first", () => {
    const body = bare(render(ExpectedLine, { props: { expected: EXPECTED } }).body);
    expect(body).toMatch(/<button type="button" class="why[^"]*" aria-expanded="false" aria-controls="[^"]+-why"[^>]*>What is this\?<\/button>/);
    expect(body).not.toContain("not sent to your watch");
  });

  it("renders nothing without an expectation", () => {
    expect(bare(render(ExpectedLine, { props: { expected: null } }).body).trim()).toBe("");
    const empty = { hr: null, output: null, rpe: null, label: "Expected, not a target: " };
    expect(bare(render(ExpectedLine, { props: { expected: empty } }).body).trim()).toBe("");
  });

  it("sits on a work step of the structure, apart from the target chips", () => {
    const step = {
      kind: "work", name: "Steady", intent: "work", measure: "20 min", rpe: null, targets: ["70% ftp"],
      equipment: [], expected: { ...EXPECTED, hr: null, output: "≈ 178–208 W", label: "Expected, not a target: about 178 to 208 watts" },
    };
    const body = bare(render(SessionStructure, { props: { steps: [step] } }).body);
    // Under the step's name and its other targets, never in their place (m003 TASK-011's table).
    expect(body).toMatch(/<span class="nm[^"]*">Steady<\/span>[\s\S]*class="meta[^"]*">70% ftp<\/p>[\s\S]*class="expected[\s\S]*≈ 178–208 W/);
    // A step without one renders as before.
    const plain = bare(render(SessionStructure, { props: { steps: [{ ...step, expected: null }] } }).body);
    expect(plain).not.toContain('class="expected');
  });
});
