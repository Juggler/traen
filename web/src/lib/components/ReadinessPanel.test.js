import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import ReadinessPanel, { figureParts, illnessLine, summaryLines } from "./ReadinessPanel.svelte";
import { bare } from "../testing.js";

// Today's Overnight panel lays out the server's words (traen/pages/dashboard/readiness.py): three
// figures in one row, each with its label under it and no mark on any (D234), the summary as served
// with a line for each channel, and a date under each figure whose night is not the day the panel reads.
const ADVERSE = {
  as_of: "2026-06-18",
  read_day: "2026-06-18",
  summary: "HRV: 7-day average below your usual range for 3 or more days. Resting HR: 7-day average above your usual range.",
  metrics: [
    { key: "hrv", label: "HRV", value: "52 ms", as_of: "2026-06-18", stale: false },
    { key: "resting_hr", label: "Resting HR", value: "51 bpm", as_of: "2026-06-18", stale: false },
    { key: "sleep", label: "Sleep", value: "7:30 h", as_of: "2026-06-18", stale: false },
  ],
};

const html = (readiness) => bare(render(ReadinessPanel, { props: { readiness } }).body);
const items = (body) => [...body.matchAll(/<li class="m[^"]*">(.*?)<\/li>/gs)].map((m) => m[1]);
// The summary's lines, as read.
const said = (body) => [...(body.match(/<ul class="sum[^"]*">(.*?)<\/ul>/s)?.[1] ?? "").matchAll(/<li[^>]*>(.*?)<\/li>/gs)]
  .map((m) => text(m[1]));
const text = (body) => body.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

describe("the Overnight panel", () => {
  it("sets its figures in one row, each led by its figure with its unit apart and its label under it", () => {
    const body = html(ADVERSE);
    expect(body).toMatch(/<ul class="figs[^"]*">/);
    expect(items(body).map(text)).toEqual(["52 ms HRV", "51 bpm Resting HR", "7:30 h Sleep"]);
    const figures = [...body.matchAll(/<span class="nv[^"]*">([^<]*)<\/span><span class="unit[^"]*">([^<]*)<\/span>/g)]
      .map((m) => [m[1], m[2]]);
    expect(figures).toEqual([["52", "ms"], ["51", "bpm"], ["7:30", "h"]]);
    expect(figureParts("—")).toEqual({ num: "—", unit: null });
  });

  it("is headed Overnight and says each channel's line, marking no figure", () => {
    const body = html(ADVERSE);
    expect(body).toMatch(/<h2 class="cap[^"]*" id="overnight-h">Overnight<\/h2>/);
    expect(body).not.toContain("Readiness");
    expect(body).not.toMatch(/class="note flag/);
    expect(said(body)).toEqual([
      "HRV: 7-day average below your usual range for 3 or more days.",
      "Resting HR: 7-day average above your usual range.",
    ]);
    expect(body).toMatch(/<span class="who[^"]*">Resting HR:<\/span>/);
    // A space follows each channel's name, inside its line (production, 12-03, read "HRV:7-day average").
    expect(body.match(/<span class="who[^"]*">[^<]*<\/span>\s/g)).toHaveLength(2);
    expect(text(body)).not.toContain("·"); // every night is the day read: no figure is dated
  });

  // The two-channel "Off range" mark is retired (D234, E-S183): no payload renders it, not even one that
  // still carries the old `flag` field.
  it("never renders Off range, whatever the payload", () => {
    const legacy = { ...ADVERSE, metrics: ADVERSE.metrics.map((m) => ({ ...m, flag: "off_range" })) };
    const stale = { as_of: "2026-06-18", read_day: null, summary: "No reading since Sat 13 Jun.",
                    metrics: [{ ...ADVERSE.metrics[1], as_of: "2026-06-13", stale: true }] };
    for (const readiness of [ADVERSE, legacy, stale, { ...ADVERSE, illness: "Ill since Tue 16 Jun" }]) {
      const body = html(readiness);
      expect(text(body)).not.toMatch(/off range/i);
      expect(body).not.toMatch(/class="note flag/);
    }
  });

  it("dates a stale figure", () => {
    const old = { ...ADVERSE.metrics[1], as_of: "2026-06-13", stale: true };
    const body = html({ as_of: "2026-06-18", read_day: null, summary: "No reading since Sat 13 Jun.", metrics: [old] });
    expect(body).toMatch(/<li class="m[^"]*\bstale\b/);
    expect(items(body).map(text)).toEqual(["51 bpm Resting HR Sat 13 Jun"]);
  });

  it("dates the day read beside its heading, and says it nowhere else", () => {
    const hrv = { key: "hrv", label: "HRV", value: "60 ms", as_of: "2026-06-17", stale: false };
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-17", metrics: [hrv],
                        summary: "Latest reading, Wed 17 Jun. HRV: 7-day average above your usual range." });
    expect(body).toMatch(/id="overnight-h">Overnight<\/h2>\s*<span class="when[^"]*">Latest reading Wed 17 Jun<\/span>/);
    expect(said(body)).toEqual(["HRV: 7-day average above your usual range."]);
    expect(text(body).match(/Wed 17 Jun/g)).toHaveLength(1);
  });

  it("says nothing under the figures when the day read is all the summary holds", () => {
    expect(summaryLines({ summary: "Latest reading, Wed 17 Jun." })).toEqual([]);
    const hrv = { key: "hrv", label: "HRV", value: "60 ms", as_of: "2026-06-17", stale: false };
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-17", metrics: [hrv], summary: "Latest reading, Wed 17 Jun." });
    expect(body).not.toContain('class="sum');
  });

  it("keeps the all-clear and every channel's line word for word", () => {
    const summary = "HRV, resting HR and sleep 7-day averages are within your usual range.";
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-18", metrics: [ADVERSE.metrics[2]], summary });
    expect(said(body)).toEqual([summary]);
    expect(summaryLines({ summary: "Resting HR: one night above your usual range. Sleep: too few nights in the last 7 days." }))
      .toEqual([{ name: "Resting HR", text: "one night above your usual range." },
                { name: "Sleep", text: "too few nights in the last 7 days." }]);
    expect(summaryLines({ summary: summary })).toEqual([{ name: null, text: summary }]);
  });

  it("dates a figure whose night is not the day read, though it is not stale", () => {
    const hrv = { key: "hrv", label: "HRV", value: "60 ms", as_of: "2026-06-17", stale: false };
    const rhr = { key: "resting_hr", label: "Resting HR", value: "48 bpm", as_of: "2026-06-18", stale: false };
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-18", summary: "HRV: no reading on Thu 18 Jun.",
                        metrics: [hrv, rhr] });
    expect(items(body).map(text)).toEqual(["60 ms HRV Wed 17 Jun", "48 bpm Resting HR"]);
    expect(body).not.toMatch(/<li class="m[^"]*\bstale\b/);
  });

  it("puts a date on a line of its own under the label", () => {
    const hrv = { key: "hrv", label: "HRV", value: "52 ms", as_of: "2026-06-17", stale: false };
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-18", summary: "", metrics: [hrv] });
    expect(items(body)[0]).toMatch(/<span class="note[^"]*">Wed 17 Jun<\/span>/);
    expect(text(body)).not.toContain("·");
  });

  // A recorded illness (D221): one dated line, the server's words, leading the lines under the figures,
  // its first word set as a channel's name is; never a mark on a figure.
  it("leads its lines with a recorded illness, dated, and marks no figure for it", () => {
    const body = html({ ...ADVERSE, metrics: [ADVERSE.metrics[2]], illness: "Ill since Tue 16 Jun" });
    expect(said(body)[0]).toBe("Ill since Tue 16 Jun");
    expect(body).toMatch(/<li class="ill[^"]*"><span class="who[^"]*">Ill<\/span>/);
    expect(body).not.toMatch(/class="note flag/);
    expect(illnessLine({ illness: "Ill 8–11 Jun" })).toEqual({ name: "Ill", text: "8–11 Jun" });
    expect(illnessLine({ illness: null })).toBeNull();
  });

  it("says the illness also when no night could be read", () => {
    const old = { ...ADVERSE.metrics[1], as_of: "2026-06-13", stale: true };
    const body = html({ as_of: "2026-06-18", read_day: null, summary: "No reading since Sat 13 Jun.", metrics: [old],
                        illness: "Ill since Sat 13 Jun" });
    expect(said(body)).toEqual(["Ill since Sat 13 Jun", "No reading since Sat 13 Jun."]);
  });

  it("draws its lines under the figures for an illness alone", () => {
    const body = html({ as_of: "2026-06-18", read_day: "2026-06-17", metrics: [ADVERSE.metrics[2]],
                        summary: "Latest reading, Wed 17 Jun.", illness: "Ill on Mon 15 Jun" });
    expect(said(body)).toEqual(["Ill on Mon 15 Jun"]);
  });
});
