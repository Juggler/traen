// The time-in-zone chart's rows (bug hunt BH-25): one zone of one zone system per row.
import { describe, expect, it } from "vitest";
import { JSDOM } from "jsdom";
import { render } from "svelte/server";

import ZoneCompareBar from "./components/ZoneCompareBar.svelte";
import { zoneRows } from "./zones.js";

// A Z2-of-FTP ride recorded without a power meter: planned in power zones, done in HR zones.
const UNPOWERED = [
  { sport: "bike", metric: "heart_rate", zone: "Z1", planned_min: null, actual_min: 20 },
  { sport: "bike", metric: "heart_rate", zone: "Z2", planned_min: null, actual_min: 40 },
  { sport: "bike", metric: "power", zone: "Z2", planned_min: 80, actual_min: null },
];
const POWERED = [
  { sport: "bike", metric: "power", zone: "Z2", planned_min: 80, actual_min: 70 },
  { sport: "bike", metric: "power", zone: "Z3", planned_min: null, actual_min: 10 },
];

describe("zoneRows", () => {
  it("keys every row by its zone system, so two systems' Z2 are two rows", () => {
    const keys = zoneRows(UNPOWERED).map((r) => r.key);
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys).toEqual(["bike:heart_rate:Z1", "bike:heart_rate:Z2", "bike:power:Z2"]);
  });

  it("names the system when the rows span two, and only then", () => {
    expect(zoneRows(UNPOWERED).map((r) => r.label)).toEqual(["HR Z1", "HR Z2", "Power Z2"]);
    expect(zoneRows(POWERED).map((r) => r.label)).toEqual(["Z2", "Z3"]);
  });

  it("drops a row with neither a planned nor a done minute", () => {
    expect(zoneRows([{ sport: "run", metric: "pace", zone: "Z4", planned_min: 0, actual_min: null }])).toEqual([]);
  });
});

describe("ZoneCompareBar", () => {
  it("labels each row of a two-system session with its system", () => {
    const doc = new JSDOM(render(ZoneCompareBar, { props: { zones: UNPOWERED } }).body).window.document;
    const labels = [...doc.querySelectorAll(".zrow")].map((row) => row.getAttribute("aria-label"));
    expect(labels).toEqual(["HR Z1: none planned, 20 done", "HR Z2: none planned, 40 done",
      "Power Z2: 80 planned, none done"]);
  });
});
