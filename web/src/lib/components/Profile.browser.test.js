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

// Each episode's onset and its end, the last day with symptoms (D219), stand in two columns named once at
// the section's head (D214): a day in the screens' form, words as the athlete gave them, an open one's end
// empty.
describe("Profile's injuries and illnesses", () => {
  it("name their two day columns once and set each row's onset and end in them", () => {
    const year = new Date().getFullYear();
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: profile([
        injury({ id: "i_cold00000001", location: "Nose and throat", kind: "illness", status: "active",
                 onset: `${year}-03-02`, ended: null, note: null }),
        injury({ id: "i_cold00000002", location: "Chest", kind: "illness", onset: "2025-02-10", ended: "2025-02-13",
                 note: null }),
        injury({ ended: "not stated" }),
      ]) },
    });
    flushSync();
    const section = document.querySelector(".part.inj");
    expect(section.querySelector("h2").textContent).toBe("Injuries and illnesses");
    expect([...section.querySelectorAll(".colhead")].map((c) => c.textContent)).toEqual(["Onset", "Ended"]);
    const rows = [...section.querySelectorAll(".injury")];
    expect(rows.map((r) => [...r.querySelectorAll(".on")].map((c) => c.textContent))).toEqual([
      ["2 Mar", ""], ["10 Feb 2025", "13 Feb 2025"], ["2024-03", "Not stated"],
    ]);
    expect(rows.map((r) => r.querySelector(".injmeta").textContent)).toEqual([
      "Illness · Active", "Illness · Resolved", "Injury · Resolved",
    ]);
  });

  it("say none is on record with no column heads", () => {
    app = mount(Profile, { target: document.querySelector("#page"), props: { profile: profile([]) } });
    flushSync();
    expect(document.querySelector(".part.inj .hint").textContent).toBe("No injuries or illnesses on record.");
    expect(document.querySelectorAll(".part.inj .colhead")).toHaveLength(0);
  });
});

// Svelte drops the space at the start of an element's text when it mounts: the capture of
// 2026-12-03 read "Training zones→".
describe("Profile's figures and links", () => {
  it("set a second figure under its value and keep the zones link's arrow", () => {
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: { ...profile([]), core_stats: [{ label: "FTP", value: "250 W", sub: "3.57 W/kg" }] },
               onzones: () => {} },
    });
    flushSync();
    const stat = document.querySelector(".stat");
    expect([stat.querySelector(".sv").textContent, stat.querySelector(".ssub").textContent]).toEqual(["250 W", "3.57 W/kg"]);
    expect(document.querySelector(".zoneslink").textContent.trim()).toBe("Training zones →");
  });

  // The audit of 12-03 (DESIGN.md, principle 7): no sentence explains the system, and no word says the
  // sheet is read-only: it has no control to edit with.
  it("says nothing of where the thresholds come from, nor that they are read-only", () => {
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: { ...profile([]), core_stats: [{ label: "FTP", value: "Not tested", stale: true }] },
               onzones: () => {} },
    });
    flushSync();
    expect(document.querySelector(".athlete").textContent).not.toMatch(/pipeline|anchors|read-only/i);
    expect(document.querySelector(".sv").textContent).toBe("Not tested");
  });
});

// The athlete is one sheet (DESIGN.md, principle 1): name, body, thresholds and injuries are its sections,
// never a card each (it was five, one of them for "No injuries on record").
describe("Profile's sheet", () => {
  it("holds the athlete's parts as sections of one sheet", () => {
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: { ...profile([]), bio: [{ label: "Sex", value: "Female" }],
                          core_stats: [{ label: "FTP", value: "250 W" }] } },
    });
    flushSync();
    const sheet = document.querySelector("article.sheet.athlete");
    expect([...sheet.querySelectorAll(".part h2")].map((h) => h.textContent))
      .toEqual(["Physiology", "Thresholds", "Injuries and illnesses"]);
    expect(sheet.querySelector(".card")).toBeNull();
    expect(sheet.getAttribute("aria-labelledby")).toBe(sheet.querySelector(".name").id);
  });

  // "declared 2026-07-01" stood on each of five rows: the day is now a column, named once at its head, in
  // the date the screens write ("1 Jul"; the year only before this one), and an age carries none.
  it("dates each figure in one column across the sheet, named once where its section has days", () => {
    const year = new Date().getFullYear();
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: { ...profile([]),
        bio: [{ label: "Sex", value: "Female" }, { label: "Age", value: "38" },
              { label: "Weight", value: "76 kg", on: `${year}-07-01` },
              { label: "Height", value: "178 cm", sub: "declared, date not stated" },
              { label: "HRV", value: "61 ms", on: `${year - 1}-08-02` }],
        core_stats: [{ label: "FTP", value: "250 W" }, { label: "Swim CSS", value: "Not tested", stale: true }] } },
    });
    flushSync();
    const [bio, thr] = document.querySelectorAll(".table");
    expect(bio.querySelector(".colhead").textContent).toBe("Declared");
    expect([...bio.querySelectorAll(".stat")].map((r) => r.querySelector(".on").textContent))
      .toEqual(["", "", "1 Jul", "", `2 Aug ${year - 1}`]);
    expect(bio.textContent).not.toMatch(/\d{4}-\d{2}-\d{2}/);
    // The thresholds hold no day here, yet keep the column, so every figure ends at one right edge.
    expect([thr.classList.contains("dated"), thr.querySelector(".colhead")]).toEqual([true, null]);
    expect([...thr.querySelectorAll(".on")].map((d) => d.textContent)).toEqual(["", ""]);
  });

  it("leaves the day column out where no row on the sheet has a day", () => {
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: { ...profile([]), bio: [{ label: "Sex", value: "Female" }],
                          core_stats: [{ label: "FTP", value: "250 W" }] } },
    });
    flushSync();
    expect([...document.querySelectorAll(".table")].map((t) => t.classList.contains("dated"))).toEqual([false, false]);
    expect(document.querySelector(".on")).toBeNull();
  });

  // A unit is set smaller in the second ink, as a shoe's km; a value with no unit the builder prints stays whole.
  it("sets a figure's unit apart, and leaves any other value whole", () => {
    app = mount(Profile, {
      target: document.querySelector("#page"),
      props: { profile: { ...profile([]), bio: [{ label: "Sex", value: "Male" }, { label: "Max HR", value: "193 run · 187 bike" }],
                          core_stats: [{ label: "FTP", value: "250 W" }, { label: "Swim CSS", value: "1:50 /100 m" }] } },
    });
    flushSync();
    const units = [...document.querySelectorAll(".sv")].map((v) => [v.textContent, v.querySelector(".unit")?.textContent ?? null]);
    expect(units).toEqual([["Male", null], ["193 run · 187 bike", null], ["250 W", " W"], ["1:50 /100 m", " /100 m"]]);
  });
});
