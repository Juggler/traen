import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import ReadinessPanel from "./ReadinessPanel.svelte";
import { bare } from "../testing.js";

// Today's Overnight panel lays out the server's words (traen/pages/dashboard/readiness.py): the
// "Off range" chip only where the server sends `off_range`, never on a stale row, and every line
// and the summary as served.
const ADVERSE = {
  as_of: "2026-06-18",
  summary: "HRV and resting HR 7-day averages are both outside your usual range.",
  metrics: [
    { key: "hrv", label: "HRV trend", value: "52 ms", sub: "7-day average below your usual range for 3 or more days",
      as_of: "2026-06-18", flag: "off_range", stale: false },
    { key: "resting_hr", label: "Resting HR", value: "51 bpm", sub: "7-day average above your usual range",
      as_of: "2026-06-18", flag: "off_range", stale: false },
    { key: "sleep", label: "Sleep", value: "7:30 h", sub: null, as_of: "2026-06-18", flag: null, stale: false },
  ],
};

const html = (readiness) => bare(render(ReadinessPanel, { props: { readiness } }).body);
// Svelte scopes each class with its own hash ("flag off svelte-…"), so a class is read up to it.
const chips = (body) => [...body.matchAll(/<span class="flag (\w+)[^"]*">([^<]*)<\/span>/g)].map((m) => [m[1], m[2]]);
const subs = (body) => [...body.matchAll(/<small class="sub[^"]*">([^<]*)<\/small>/g)].map((m) => m[1]);
const text = (body) => body.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

describe("the Overnight panel", () => {
  it("is headed Overnight and chips each row the server marks off range", () => {
    const body = html(ADVERSE);
    expect(body).toMatch(/<h2 class="cap[^"]*" id="overnight-h">Overnight<\/h2>/);
    expect(body).not.toContain("Readiness");
    expect(chips(body)).toEqual([["off", "Off range"], ["off", "Off range"]]);
    expect(subs(body)).toEqual([ADVERSE.metrics[0].sub, ADVERSE.metrics[1].sub]);
    expect(body).toContain(ADVERSE.summary);
    expect(body).not.toContain("Watch");
  });

  it("shows a one-night line under the label with no chip", () => {
    const night = { key: "resting_hr", label: "Resting HR", value: "53 bpm", sub: "Thu 18 Jun: above your usual range",
                    as_of: "2026-06-18", flag: null, stale: false };
    const body = html({ as_of: "2026-06-18", summary: "Resting HR: one night above your usual range.", metrics: [night] });
    expect(chips(body)).toEqual([]);
    expect(subs(body)).toEqual(["Thu 18 Jun: above your usual range"]);
  });

  it("dates a stale row and never chips it", () => {
    const old = { ...ADVERSE.metrics[1], as_of: "2026-06-13", stale: true };
    const body = html({ as_of: "2026-06-18", summary: "No reading since Sat 13 Jun.", metrics: [old] });
    expect(chips(body)).toEqual([]);
    expect(text(body)).toContain("51 bpm · Sat 13 Jun");
  });
});
