import { describe, expect, test } from "vitest";
import { render } from "svelte/server";
import CommitmentRow from "./CommitmentRow.svelte";
import { bare } from "../testing.js";

// A standing commitment reads as the plan's rows do (the design audit of 2026-12-03): its figures lead
// the line under the title, time first, at the place a session's stand; "Standing" is a word at the
// line's end, where a session says its state, never a dashed chip (the design critic of 2026-12-03).
const html = (commitment) => bare(render(CommitmentRow, { props: { commitment } }).body);
const words = (s) => [...s.matchAll(/>([^<>]+)</g)].map((m) => m[1].trim()).filter(Boolean);
const figs = (body) => words(body.match(/<span class="figs[^"]*">((?:\s*<span[^>]*>[^<]*<\/span>)*)\s*<\/span>/)?.[1] ?? "");

describe("a standing commitment's row", () => {
  test("leads with its total time, its distance and each leg, and says Standing at the end", () => {
    const body = html({ sport: "bike", label: "Commute", count: 2, duration_min: 50, distance_label: "12 km" });
    expect(figs(body)).toEqual(["50 min", "12 km", "2 × 25 min"]);
    expect(body).toMatch(/<\/span>\s*<span class="kind[^"]*">Standing<\/span><\/span><\/span>\s*<span class="go/);
    expect(body).not.toContain('class="tag');
  });
});
