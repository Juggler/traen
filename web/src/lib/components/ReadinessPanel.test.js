import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import ReadinessPanel, { figureParts } from "./ReadinessPanel.svelte";
import { bare } from "../testing.js";

// Today's Overnight panel lays out the server's words (traen/pages/dashboard/readiness.py): the
// words "Off range" only where the server sends `off_range`, never on a stale row, every line and
// the summary as served, and a date on each row whose night is not the day the panel reads.
const ADVERSE = {
  as_of: "2026-06-18",
  read_day: "2026-06-18",
  summary: "HRV and resting HR 7-day averages are both outside your usual range.",
  metrics: [
    { key: "hrv", label: "HRV", value: "52 ms", sub: "7-day average below your usual range for 3 or more days",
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
  it("leads each row with its figure, its unit set apart, as every key figure", () => {
    const body = html(ADVERSE);
    const figures = [...body.matchAll(/<span class="num[^"]*">([^<]*)<\/span><span class="unit[^"]*">([^<]*)<\/span>/g)]
      .map((m) => [m[1], m[2]]);
    expect(figures).toEqual([["52", "ms"], ["51", "bpm"], ["7:30", "h"]]);
    expect(figureParts("82/100")).toEqual({ num: "82", unit: "/100" });
    expect(figureParts("—")).toEqual({ num: "—", unit: null });
  });

  it("is headed Overnight and says Off range in words on each row the server marks, before its figure", () => {
    const body = html(ADVERSE);
    expect(body).toMatch(/<h2 class="cap[^"]*" id="overnight-h">Overnight<\/h2>/);
    expect(body).not.toContain("Readiness");
    expect(chips(body)).toEqual([["off", "Off range"], ["off", "Off range"]]);
    expect(body).toMatch(/Off range<\/span>\s*<span class="num/);
    expect(subs(body)).toEqual([ADVERSE.metrics[0].sub, ADVERSE.metrics[1].sub]);
    expect(body).toContain(ADVERSE.summary);
    expect(body).not.toContain("Watch");
    expect(text(body)).not.toContain("·"); // every night is the day read: no row is dated
  });

  it("shows a one-night line under the label with no chip", () => {
    const night = { key: "resting_hr", label: "Resting HR", value: "53 bpm", sub: "Thu 18 Jun: above your usual range",
                    as_of: "2026-06-18", flag: null, stale: false };
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-18", summary: "Resting HR: one night above your usual range.",
                        metrics: [night] });
    expect(chips(body)).toEqual([]);
    expect(subs(body)).toEqual(["Thu 18 Jun: above your usual range"]);
  });

  it("dates a stale row and never chips it", () => {
    const old = { ...ADVERSE.metrics[1], as_of: "2026-06-13", stale: true };
    const body = html({ as_of: "2026-06-18", read_day: null, summary: "No reading since Sat 13 Jun.", metrics: [old] });
    expect(chips(body)).toEqual([]);
    expect(text(body)).toContain("51 bpm · Sat 13 Jun");
  });

  it("dates the day read beside its heading, and says it nowhere else", () => {
    const hrv = { key: "hrv", label: "HRV", value: "60 ms", sub: "7-day average above your usual range",
                  as_of: "2026-06-17", flag: null, stale: false };
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-17", metrics: [hrv],
                        summary: "Latest reading, Wed 17 Jun. HRV: 7-day average above your usual range." });
    expect(body).toMatch(/id="overnight-h">Overnight<\/h2>\s*<span class="when[^"]*">Latest reading Wed 17 Jun<\/span>/);
    // The rest of the sentence is the row's own line: nothing is said under the rows.
    expect(body).not.toContain('class="sum');
    expect(text(body).match(/Wed 17 Jun/g)).toHaveLength(1);
  });

  it("keeps a summary that adds to the rows, and drops only what a row already says", () => {
    const rhr = { key: "resting_hr", label: "Resting HR", value: "55 bpm", sub: "7-day average above your usual range",
                  as_of: "2026-06-18", flag: null, stale: false };
    const sleep = { key: "sleep", label: "Sleep", value: "7:10 h", sub: null, as_of: "2026-06-18", flag: null, stale: false };
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-18", metrics: [rhr, sleep],
                        summary: "Resting HR: 7-day average above your usual range. Sleep: too few nights in the last 7 days." });
    expect(body).not.toContain('class="when');
    expect(body).toMatch(/class="sum[^"]*">Sleep: too few nights in the last 7 days\.<\/p>/);
  });

  it("keeps the all-clear: it says what the rows do not", () => {
    const hrv = { key: "hrv", label: "HRV", value: "62 ms", sub: "7-day average within your usual range",
                  as_of: "2026-06-18", flag: null, stale: false };
    const summary = "HRV, resting HR and sleep 7-day averages are within your usual range.";
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-18", metrics: [hrv], summary });
    expect(body.match(/<p class="sum[^"]*">([^<]*)<\/p>/)?.[1]).toBe(summary);
  });

  it("dates a row whose night is not the day read, though it is not stale", () => {
    const hrv = { key: "hrv", label: "HRV", value: "60 ms", sub: "7-day average within your usual range",
                  as_of: "2026-06-17", flag: null, stale: false };
    const rhr = { key: "resting_hr", label: "Resting HR", value: "48 bpm", sub: null,
                  as_of: "2026-06-18", flag: null, stale: false };
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-18", summary: "HRV: no reading on Thu 18 Jun.",
                        metrics: [hrv, rhr] });
    expect(text(body)).toContain("60 ms · Wed 17 Jun");
    expect(text(body)).not.toContain("48 bpm ·");
  });
});
