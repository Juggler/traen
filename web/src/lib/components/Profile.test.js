import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Profile from "./Profile.svelte";
import { fullProfile, newProfile } from "../fixtures/profile.js";

let app;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("offline"))));
});
afterEach(() => {
  if (app) unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

function show(profile, props = {}) {
  app = mount(Profile, { target: document.querySelector("#page"), props: { profile, ...props } });
  flushSync();
  return document.querySelector("#page");
}
const words = (el) => el.textContent.replace(/\s+/g, " ").trim();
const all = (el, selector) => [...el.querySelectorAll(selector)];
/** The card under a heading. */
const card = (page, title) => all(page, "section.card").find((s) => s.querySelector("h2")?.textContent === title);

// What the athlete trains for, their body, their shoes and what the coach keeps of their injuries: a card each, in this
// order, with no header repeating who they are (the owner, 12-30: the overview went stale and its goals were hard to read).
describe("the Profile's overview", () => {
  it("is a card for each thing, in the phone's order down two stacks", () => {
    const page = show(fullProfile());
    expect(all(page, ".cols > .col").map((col) => all(col, "h2").map((h) => h.textContent)))
      .toEqual([["Goals", "My week", "Body"], ["Shoes", "Injuries and illnesses"]]);
    for (const section of all(page, "section.card")) {
      expect(section.querySelector(".card")).toBeNull();
      expect(document.getElementById(section.getAttribute("aria-labelledby"))?.closest("section")).toBe(section);
    }
  });

  it("with nothing known yet asks for the goals and the week, and draws no empty body", () => {
    const page = show(newProfile());
    expect(all(page, "h2").map((h) => h.textContent)).toEqual(["Goals", "My week", "Shoes", "Injuries and illnesses"]);
    expect(words(card(page, "Goals"))).toBe("Goals No goals yet. Add what you are training for, or tell your coach. Add a goal");
    expect(words(card(page, "My week").querySelector(".hint")))
      .toBe("Say how much time each day holds, which sessions are fixed and when you are away. Your coach plans inside it.");
  });

  it("read from a page stored before it had the week draws the rest", () => {
    const { my_week: _none, ...before } = fullProfile();
    expect(all(show(before), ".col:first-child h2").map((h) => h.textContent)).toEqual(["Goals", "Body"]);
  });

  it("without a profile still has the shoes", () => {
    const page = show(null);
    expect(words(page)).toContain("Your athlete profile is not set up yet.");
    expect(all(page, "h2").map((h) => h.textContent)).toEqual(["Shoes"]);
  });
});

// The weight, resting HR and HRV were what the athlete once told the coach, months old beside the watch's readings.
describe("the Profile's body", () => {
  const rows = (page) => all(card(page, "Body"), ".stat").map(words);

  it("says once that the figures are Garmin's, and dates each", () => {
    const page = show(fullProfile());
    expect(all(card(page, "Body"), ".source").map(words)).toEqual(["From Garmin"]);
    expect(rows(page)).toEqual([
      "Weight 72.4 kg 23 Nov",
      "Resting HR, 7 nights 47 bpm Today Your usual is 49 bpm",
      "HRV, 7 nights 71 ms Today Your usual is 66 ms",
      "You Female, 37 years, 180 cm",
    ]);
    expect(words(card(page, "Body"))).not.toMatch(/\d{4}-\d{2}-\d{2}/);
  });

  it("marks a value the athlete gave as theirs, whoever measured the rest", () => {
    const profile = fullProfile();
    Object.assign(profile.body[0], { value: "71", on: "2025-08-02", stated: true });
    const page = show(profile);
    expect([words(card(page, "Body").querySelector(".source")), rows(page)[0]])
      .toEqual(["From Garmin", "Weight 71 kg 2 Aug 2025 From you"]);
    unmount(app);
    // Nothing measured: the head says whose word it all is, once; a value said with no day has none.
    const said = show({ ...profile, body: [{ ...profile.body[0], on: null }] });
    expect([words(card(said, "Body").querySelector(".source")), rows(said)[0]]).toEqual(["From you", "Weight 71 kg"]);
  });

  it("leads to the thresholds, which stand on Zones alone", () => {
    const onzones = vi.fn();
    const page = show(fullProfile(), { onzones });
    const link = page.querySelector(".zoneslink");
    // Svelte drops the space at the start of an element's text when it mounts: the capture of 2026-12-03 read
    // "Training zones→".
    expect(link.textContent.trim()).toBe("Thresholds and zones →");
    link.click();
    expect(onzones).toHaveBeenCalledOnce();
    expect(words(card(page, "Body"))).not.toMatch(/FTP|CSS|W\/kg|Max HR/);
  });

  it("holds who the athlete is alone, naming no source for no figure", () => {
    const page = show({ ...newProfile(), you: "37 years" });
    expect(words(card(page, "Body"))).toBe("Body You 37 years Thresholds and zones →");
  });
});

// Profile's injuries as the snapshot carries them (traen/schemas/dashboard.py ProfileInjury): the
// episode's id keys a row, since two episodes can share a site (J1-2).
const injury = (over) => ({ id: "i_calf00000001", location: "Left calf", status: "resolved", onset: "2024-03",
                            ended: null, kind: "injury", note: "Made-up state.", ...over });
const withInjuries = (injuries) => ({ ...newProfile(), injuries });

// Each episode's onset and its end, the last day with symptoms (D221), stand in two columns named once at
// the section's head (D214): a day in the screens' form, words as the athlete gave them, an open one's end
// empty.
describe("the Profile's injuries and illnesses", () => {
  it("draws two episodes at one site, active and resolved alike", () => {
    const page = show(withInjuries([
      injury({ id: "i_calf00000003", status: "active", onset: "2026-10" }),
      injury({ id: "i_calf00000004", status: "monitoring", onset: "2026-06" }),
      injury({}),
      injury({ id: "i_calf00000002", onset: "2025-05" }),
    ]));
    const rows = all(page, ".injury");
    expect(rows.map((r) => r.querySelector(".injloc").textContent)).toEqual(Array(4).fill("Left calf"));
    expect(rows.map((r) => r.querySelector(".injstatus").textContent))
      .toEqual(["Active", "Monitoring", "Resolved", "Resolved"]);
  });

  it("name their two day columns once, set each row's onset and end in them, and say who keeps them", () => {
    const section = card(show(withInjuries([
      injury({ id: "i_cold00000001", location: "Nose and throat", kind: "illness", status: "active",
               onset: "2026-03-02", note: null }),
      injury({ id: "i_cold00000002", location: "Chest", kind: "illness", onset: "2025-02-10", ended: "2025-02-13",
               note: null }),
      injury({ ended: "not stated" }),
    ])), "Injuries and illnesses");
    expect(all(section, ".colhead").map((c) => c.textContent)).toEqual(["Onset", "Ended"]);
    const rows = all(section, ".injury");
    expect(rows.map((r) => all(r, ".on").map((c) => c.textContent))).toEqual([
      ["2 Mar", ""], ["10 Feb 2025", "13 Feb 2025"], ["2024-03", "Not stated"],
    ]);
    expect(rows.map((r) => r.querySelector(".injmeta").textContent)).toEqual([
      "Illness · Active", "Illness · Resolved", "Injury · Resolved",
    ]);
    expect(section.querySelector(".hint").textContent).toBe("Kept by your coach. Tell it when something changes.");
  });

  it("say none is on record with no column heads", () => {
    const section = card(show(newProfile()), "Injuries and illnesses");
    expect(section.querySelector(".hint").textContent)
      .toBe("None on record. Tell your coach when something hurts or you are ill.");
    expect(all(section, ".colhead")).toHaveLength(0);
  });
});
