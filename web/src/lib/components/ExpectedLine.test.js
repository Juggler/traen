import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import ExpectedLine from "./ExpectedLine.svelte";
import SessionStructure from "./SessionStructure.svelte";
import { bare, markup } from "../testing.js";

// A work step's "expected" line (session stimulus W2b): a prediction beside the target,
// never a target. The words are the server's (plan_view.expected_step_view); the
// component lays them out as a secondary line, labelled in words, announced as
// "Expected, not a target".
const EXPECTED = {
  hr: "HR 110–135 bpm from min 3",
  output: null,
  rpe: "RPE under 3",
  label: "Expected, not a target: heart rate 110 to 135 beats per minute, judged from minute 3; RPE under 3",
  note: "A prediction from population tables, not a target: it is not sent to your watch.",
};

describe("the expected line", () => {
  it("labels the line in words and gives the group its spoken name", () => {
    const body = bare(markup(ExpectedLine, { expected: EXPECTED }));
    expect(body).toContain('role="group"');
    expect(body).toContain(`aria-label="${EXPECTED.label}"`);
    expect(body).toMatch(/>Expected<\/span>/);
    expect(body).toContain("HR 110–135 bpm from min 3 · RPE under 3");
  });

  it("offers its explanation behind a keyboard-operable button, closed at first", () => {
    const body = bare(markup(ExpectedLine, { expected: EXPECTED }));
    expect(body).toMatch(/<button type="button" class="why[^"]*" aria-expanded="false" aria-controls="[^"]+-why"[^>]*>What is this\?<\/button>/);
    expect(body).not.toContain("not sent to your watch");
  });

  it("holds the words the server gave it on where the line comes from", () => {
    const source = readFileSync(join(import.meta.dirname, "ExpectedLine.svelte"), "utf8");
    expect(source).toContain("{expected.note}");
    expect(source).not.toContain("population tables");
  });

  it("renders nothing without an expectation", () => {
    expect(bare(markup(ExpectedLine, { expected: null })).trim()).toBe("");
    const empty = { hr: null, output: null, rpe: null, label: "Expected, not a target: " };
    expect(bare(markup(ExpectedLine, { expected: empty })).trim()).toBe("");
  });

  it("sits on a work step of the structure, apart from the target chips", () => {
    const step = {
      kind: "work", name: "Steady", intent: "work", measure: "20 min", rpe: null, targets: ["70% ftp"],
      equipment: [], expected: { ...EXPECTED, hr: null, output: "≈ 178–208 W", label: "Expected, not a target: about 178 to 208 watts" },
    };
    const body = bare(markup(SessionStructure, { steps: [step] }));
    // Under the step's name and its other targets, never in their place (m003 TASK-011's table).
    expect(body).toMatch(/<p class="nm[^"]*">Steady<\/p>[\s\S]*class="meta[^"]*">70% ftp<\/p>[\s\S]*class="expected[\s\S]*≈ 178–208 W/);
    // A step without one renders as before.
    const plain = bare(markup(SessionStructure, { steps: [{ ...step, expected: null }] }));
    expect(plain).not.toContain('class="expected');
  });
});
