import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import ExecutionSummary from "./ExecutionSummary.svelte";

// A missed session's payload says it was missed and nothing about the plan after it: no
// revision, no make-up session, no "absorbed" field (traen/schemas/dashboard.py).
const MISSED = { status: "missed", execution: null };

describe("the session result", () => {
  it("a missed session says it was not completed and claims nothing about the plan", () => {
    const html = render(ExecutionSummary, { props: MISSED }).body;
    expect(html).toContain("Not completed.");
    expect(html).not.toMatch(/absorb|make-up/i);
  });

  const logged = (sport) => ({ sport, status: "completed",
    execution: { executed: true, no_device_data: true, components: [], deltas: [] } });

  it("a logged swim claims only its duration as the athlete's: the load is estimated from it", () => {
    const html = render(ExecutionSummary, { props: logged("swim") }).body;
    expect(html).toContain("the duration is what you reported and the load is estimated from it");
    expect(html).not.toContain("load are what you reported");
  });

  it("another sport's logged session keeps both as reported", () => {
    const html = render(ExecutionSummary, { props: logged("run") }).body;
    expect(html).toContain("the duration and load are what you reported");
  });

  // The score's parts: one part named in the caption, several listed, each by what it measures.
  const scored = (components) => render(ExecutionSummary, { props: { status: "completed",
    execution: { executed: true, score: 88, components, deltas: [] } } }).body;

  it("a score of one part names it in its caption and lists no parts", () => {
    const html = scored([{ name: "duration", value: 88, weight: 1 }]);
    expect(html).toContain("duration only");
    expect(html).not.toContain("Duration on plan");
  });

  // "100 of 100 · duration only" over "Duration 22 → 24" said the row twice, and read as a verdict the
  // row did not give (the design critic of 2026-12-02): the row says it alone.
  it("leaves out a score of one part that its table row states", () => {
    const duration = { metric: "duration", label: "Duration", planned_label: "22", actual_label: "24", delta_label: "+2",
                       planned: 22, actual: 24 };
    const html = render(ExecutionSummary, { props: { status: "completed", execution: { executed: true, score: 100,
      components: [{ name: "duration", value: 100, weight: 1 }], deltas: [duration] } } }).body;
    expect(html).not.toContain("of 100");
    expect(html).not.toContain("Execution score");
    expect(html).toMatch(/Duration/);
  });

  // On production the Session screen still said "100 of 100 · duration only" under its card's "24 min,
  // planned 22 min": the card states the duration, so the table leaves its row out (`omit`) and the score too.
  it("leaves out a score of one part that the screen states elsewhere", () => {
    const duration = { metric: "duration", label: "Duration", planned_label: "22 min", actual_label: "24 min",
                       planned: 22, actual: 24 };
    const html = render(ExecutionSummary, { props: { status: "completed", omit: ["duration"], execution: {
      executed: true, score: 100, components: [{ name: "duration", value: 100, weight: 1 }], deltas: [duration] } } }).body;
    expect(html).not.toContain("of 100");
    expect(html).not.toContain("Execution score");
  });

  it("a score of several parts lists each, out of 100", () => {
    const html = scored([{ name: "duration", value: 90, weight: 0.5 }, { name: "intensity", value: 86, weight: 0.5 }]);
    expect(html).toContain("Duration on plan");
    expect(html).toContain("Intensity on plan");
    expect(html).not.toContain("duration only");
  });

  it("fills a distance the comparison has no plan for from the plan's own distance", () => {
    const html = render(ExecutionSummary, { props: { status: "completed", plannedDistance: "1,800 m",
      execution: { executed: true, components: [], deltas: [
        { metric: "distance", label: "Distance", planned_label: null, actual_label: "1.8 km", actual: 1.75 }] } } }).body;
    expect(html).toContain("1,800 m");
    expect(html).toContain("1,750 m");
  });
});
