import { describe, expect, it } from "vitest";
import Zones from "./Zones.svelte";
import { fullProfile } from "../fixtures/profile.js";
import { bare, markup } from "../testing.js";

const text = (html) => bare(html).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
/** Each card's line under its threshold, "" where it has none. */
const basis = (profile) => bare(markup(Zones, { profile })).split(/<div class="card/).slice(1)
  .map((card) => text(card.match(/<div class="basis[^>]*>([\s\S]*?)<\/div>/)?.[1] ?? ""));

// The thresholds stand on Zones alone (the Profile's overview listed them again), so a card says what its own rests on.
describe("Zones, under a card's threshold", () => {
  it("says the day it holds from and the FTP's W/kg, and the maximum heart rate with or without an LTHR", () => {
    const profile = fullProfile();
    expect(text(markup(Zones, { profile }))).toContain("FTP 272 W");
    expect(basis(profile)).toEqual(["Since 9 Nov , 3.76 W/kg", "Max HR 184 bpm"]);
  });

  it("names the year of a day before this one, and whose word a stated weight is", () => {
    const profile = fullProfile();
    profile.zones[0].on = "2025-03-12";
    profile.zones[0].per_kg = { text: "3.80 W/kg", stated: true, stated_on: "2026-03-01" };
    profile.zones[1].max_hr = null;
    expect(basis(profile)).toEqual(["Since 12 Mar 2025 , 3.80 W/kg with the weight you gave on 1 Mar", ""]);
    profile.zones[0].per_kg.stated_on = null;
    expect(basis(profile)[0]).toBe("Since 12 Mar 2025 , 3.80 W/kg with the weight you gave");
  });

  it("sets the caveats beside the day, so the threshold keeps its line on a phone", () => {
    const profile = fullProfile();
    profile.zones[0].flags = [{ label: "Stale", detail: "Made-up detail." }, { label: "Reference only", detail: "Another." }];
    profile.zones[0].per_kg = null;
    expect(basis(profile)[0]).toBe("Since 9 Nov Stale Reference only");
    expect(text(markup(Zones, { profile }))).toMatch(/Power FTP 272 W Since 9 Nov Stale Reference only .* Made-up detail\. Another\./);
  });
});
