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
