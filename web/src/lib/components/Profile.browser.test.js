import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Profile from "./Profile.svelte";

// Profile's injuries as the snapshot carries them (traen/schemas/dashboard.py ProfileInjury): the
// episode's id keys a row, since two episodes can share a site (J1-2).
const injury = (over) => ({ id: "i_calf00000001", location: "Left calf", status: "resolved", onset: "2024-03",
                            kind: "injury", note: "Made-up state.", ...over });
const profile = (injuries) => ({ name: "Test Athlete", initials: "TA", descriptor: null, bio: [], core_stats: [],
                                 zones: [], injuries });

let app;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  // The notifications card reads its settings on mount; it is not under test here.
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("offline"))));
});
afterEach(() => {
  if (app) unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("Profile's injuries", () => {
  it("draws two episodes at one site, active and resolved alike", () => {
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: profile([
        injury({ id: "i_calf00000003", status: "active", onset: "2026-10" }),
        injury({ id: "i_calf00000004", status: "monitoring", onset: "2026-06" }),
        injury({}),
        injury({ id: "i_calf00000002", onset: "2025-05" }),
      ]) },
    });
    flushSync();
    const rows = [...document.querySelectorAll(".injury")];
    expect(rows.map((r) => r.querySelector(".injloc").textContent)).toEqual(Array(4).fill("Left calf"));
    expect(rows.map((r) => r.querySelector(".injstatus").textContent))
      .toEqual(["Active", "Monitoring", "Resolved", "Resolved"]);
  });
});

// Svelte drops the space at the start of an element's text when it mounts: the capture of
// 2026-12-03 read "70 kg· declared" and "Training zones→".
describe("Profile's figures and links", () => {
  it("keep the space before a figure's note and the zones link's arrow", () => {
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: { ...profile([]), core_stats: [{ label: "FTP", value: "250 W", sub: "3.57 W/kg" }] },
               onzones: () => {} },
    });
    flushSync();
    expect(document.querySelector(".sv").textContent).toBe("250 W · 3.57 W/kg");
    expect(document.querySelector(".zoneslink").textContent.trim()).toBe("Training zones →");
  });

  // The audit of 12-03 (DESIGN.md, principle 7): no sentence explains the system. A row with no test
  // already says "not tested".
  it("says nothing of where the thresholds come from", () => {
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: { ...profile([]), core_stats: [{ label: "FTP", value: "—", sub: "not tested", stale: true }] },
               onzones: () => {} },
    });
    flushSync();
    expect(document.body.textContent).not.toMatch(/pipeline|anchors/i);
    expect(document.querySelector(".sv").textContent).toBe("— · not tested");
  });
});

