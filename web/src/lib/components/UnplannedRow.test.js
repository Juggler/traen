import { describe, expect, test } from "vitest";
import { render } from "svelte/server";
import UnplannedRow from "./UnplannedRow.svelte";
import { bare } from "../testing.js";

// An unplanned activity on its day reads as the plan's rows do (the design audit of 2026-12-03): its
// kind is a word in the line under the title, never a chip, and its distance sits in that line beside
// it, so the time stands alone on the right.
const html = (activity) => bare(render(UnplannedRow, { props: { activity } }).body);
const meta = (body) => body.match(/<span class="meta[^"]*">(.*?)<\/span><\/span>\s*<span class="amt/s)?.[1] ?? "";

describe("an unplanned activity's row", () => {
  test("says Unplanned in its line with its distance, the time alone on the right", () => {
    const body = html({ sport: "run", title: "Lunch run", duration_min: 42, distance_label: "8.1 km", activity_key: "a1" });
    expect(meta(body)).toMatch(/<span class="kind[^"]*">Unplanned<\/span>/);
    expect(meta(body)).toContain(">8.1 km<");
    expect(body).not.toContain('class="tag');
    expect(body).not.toContain("amtcol");
    expect(body).toMatch(/<span class="amt[^"]*"><span class="av[^"]*">42<\/span>min<\/span>/);
  });

  test("a commitment's leg says Standing, never extra training", () => {
    const body = html({ sport: "bike", commitment_label: "Commute", duration_min: 20 });
    expect(meta(body)).toMatch(/>Standing<\/span>/);
    expect(body).not.toContain("Unplanned");
  });
});
