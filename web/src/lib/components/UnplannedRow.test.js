import { describe, expect, test } from "vitest";
import { render } from "svelte/server";
import UnplannedRow from "./UnplannedRow.svelte";
import { bare } from "../testing.js";

// An unplanned activity on its day reads as the plan's rows do (the design audit of 2026-12-03): its time
// and distance lead the line under the title, at the place a session's stand (DESIGN.md, Rows), and its
// kind is a word at the line's end, where a session says its state, never a chip. The critic of
// 2026-12-03 found the time at three places down one week, pushed along by "Done · Unplanned".
const html = (activity) => bare(render(UnplannedRow, { props: { activity } }).body);
const words = (s) => [...s.matchAll(/>([^<>]+)</g)].map((m) => m[1].trim()).filter(Boolean);
const figs = (body) => words(body.match(/<span class="figs[^"]*">((?:\s*<span[^>]*>[^<]*<\/span>)*)\s*<\/span>/)?.[1] ?? "");
const end = (body) => body.match(/<span class="st[^"]*">(.*?<\/span>)/s)?.[1] ?? "";

describe("an unplanned activity's row", () => {
  test("leads with its time and distance, ends on its kind, and opens the activity behind a chevron", () => {
    const body = html({ sport: "run", title: "Lunch run", duration_min: 42, distance_label: "8.1 km", activity_key: "a1" });
    expect(figs(body)).toEqual(["42 min", "8.1 km"]);
    expect(end(body)).toMatch(/class="mark done[ "]/);
    expect(words(end(body))).toEqual(["Unplanned"]);
    expect(body).not.toContain('class="tag');
    expect(body).toContain('<svg class="go');
    // Without a recorded activity there is nothing to open: no chevron, but its place is kept, so the
    // end of the line stands in line with the rows around it.
    const local = html({ sport: "run", title: "Lunch run", duration_min: 42 });
    expect(local).not.toContain('<svg class="go');
    expect(local).toMatch(/<span class="go[^"]*" aria-hidden="true"><\/span>/);
  });

  test("a commitment's leg says Standing, never extra training", () => {
    const body = html({ sport: "bike", commitment_label: "Commute", duration_min: 20 });
    expect(words(end(body))).toEqual(["Standing"]);
    expect(body).not.toContain("Unplanned");
  });
});
