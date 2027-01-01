import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Profile from "./Profile.svelte";
import { fullProfile, newProfile } from "../fixtures/profile.js";
import { all, alerts, answer, button, field, press, sent, settled, type, words } from "../testing.js";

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
/** The card under a heading. */
const card = (page, title) => all(page, "section.card").find((s) => s.querySelector("h2")?.textContent === title);

// What the athlete trains for and can do when, their body, what they say of themselves, and what the coach keeps of their
// injuries: a card each, in this order, with no header repeating who they are (the owner, 12-30: the overview went stale
// and its goals were hard to read; 2027-01-01: the sketch he approved).
describe("the Profile's overview", () => {
  const titles = (page) => all(page, "h2").map((h) => h.textContent);

  it("is a card for each thing, in the phone's order down two stacks", () => {
    const page = show(fullProfile());
    expect(all(page, ".cols > .col").map(titles))
      .toEqual([["Goals", "My week", "Body"], ["Limits and preferences", "Equipment", "Injuries and illnesses"]]);
    for (const section of all(page, "section.card")) {
      expect(section.querySelector(".card")).toBeNull();
      expect(document.getElementById(section.getAttribute("aria-labelledby"))?.closest("section")).toBe(section);
    }
  });

  it("with nothing known yet says in each card what goes there", () => {
    const page = show(newProfile());
    expect(titles(page)).toEqual(["Goals", "My week", "Body", "Limits and preferences", "Equipment", "Injuries and illnesses"]);
    expect(words(card(page, "Goals"))).toBe("Goals No goals yet. Add what you are training for, or tell your coach. Add a goal");
    expect(all(page, "section.card").slice(1).map((c) => words(c.querySelector(".hint")))).toEqual([
      "Say how much time each day holds, which sessions are fixed and when you are away. Your coach plans inside it.",
      "Your weight, resting HR and HRV show here once Garmin has them.",
      "Training you won't do, and how you want things done. Your coach plans by it.",
      "Add what else you train with: bikes, a trainer, a gym at home.",
      "None on record. Tell your coach when something hurts or you are ill.",
    ]);
  });

  it("read from a page stored before it had the week or the entries draws the rest", () => {
    const { my_week: _week, entries: _entries, ...before } = fullProfile();
    const page = show(before);
    expect(titles(page)).toEqual(["Goals", "Body", "Equipment", "Injuries and illnesses"]);
    expect(button(page, "Add equipment")).toBeUndefined();
  });

  it("without a profile still has the shoes", () => {
    const page = show(null);
    expect(words(page)).toContain("Your athlete profile is not set up yet.");
    expect([titles(page), words(card(page, "Equipment"))])
      .toEqual([["Equipment"], "Equipment Your shoes could not be read with this page. Pull to refresh."]);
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
      "You Female, 37 years, 180 cm Edit",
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
    const body = card(show(fullProfile()), "Body");
    const link = body.querySelector("a");
    // Svelte drops the space at the start of an element's text when it mounts: the capture of 2026-12-03 read
    // "Training zones→".
    expect([link.textContent, link.getAttribute("href")]).toEqual(["Thresholds and zones →", "#/profile/zones"]);
    expect(words(body)).not.toMatch(/FTP|CSS|W\/kg|Max HR/);
  });

  it("holds who the athlete is alone, naming no source for no figure", () => {
    const page = show({ ...newProfile(), you: "37 years" });
    expect([card(page, "Body").querySelector(".source"), rows(page)]).toEqual([null, ["You 37 years Edit"]]);
    unmount(app);
    expect(rows(show(newProfile()))).toEqual(["You Age and height not set Edit"]);
  });
});

// The owner, 2027-01-01: age, height and a weight without Garmin are theirs to change, where the coach wrote them before.
describe("the athlete's day of birth, height and weight", () => {
  const edit = (body) => press(button(body, "Edit your day of birth, height and weight"));

  it("open under the body as they were stated, a weight only where it is today's", async () => {
    const body = card(show(fullProfile()), "Body");
    edit(body);
    await settled(() => expect(document.activeElement).toBe(field(body, "Day of birth")));
    expect(["Day of birth", "Height, in cm", "Weight today, in kg"].map((label) => field(body, label).value))
      .toEqual(["1989-03-14", "180", ""]);
    press(button(body, "Cancel"));
    await settled(() => expect(document.activeElement).toBe(button(body, "Edit your day of birth, height and weight")));
    expect(body.querySelector("form")).toBeNull();
  });

  it("are sent where they say something else, and the card shows the body as it then stands", async () => {
    const page = show(fullProfile());
    const body = card(page, "Body");
    edit(body);
    type(field(body, "Height, in cm"), "181,5");
    type(field(body, "Weight today, in kg"), "71.8");
    const { body: [weight, ...rest], born_on } = fullProfile();
    answer({ body: [{ ...weight, value: "71.8", on: "2026-11-25", stated: true }, ...rest], you: "Female, 37 years, 181.5 cm",
             born_on, height_cm: 181.5, weight_today: 71.8 });
    press(button(body, "Save"));
    await settled(() => expect(body.querySelector("form")).toBeNull());
    expect(sent()).toEqual([["PATCH", "/api/profile/you", { height_cm: 181.5, weight_kg: 71.8 }]]);
    expect(all(body, ".stat").map(words).filter((row) => /^(Weight|You)/.test(row)))
      .toEqual(["Weight 71.8 kg Today From you", "You Female, 37 years, 181.5 cm Edit"]);
    edit(body);
    expect(field(body, "Weight today, in kg").value).toBe("71.8");
  });

  it("close without a write where nothing was changed, and say at its field what to put right", async () => {
    const body = card(show(fullProfile()), "Body");
    edit(body);
    type(field(body, "Height, in cm"), "");
    press(button(body, "Save"));
    expect([alerts(body), document.activeElement]).toEqual([["Write your height in cm, such as 172."], field(body, "Height, in cm")]);
    type(field(body, "Height, in cm"), "180");
    press(button(body, "Save"));
    await settled(() => expect(body.querySelector("form")).toBeNull());
    expect(fetch).not.toHaveBeenCalled();
  });
});

// Profile's injuries as the snapshot carries them (traen/schemas/dashboard.py ProfileInjury): the episode's id keys a
// row, since two episodes can share a site (J1-2).
const injury = (over) => ({ id: "i_calf00000001", location: "left calf", status: "resolved", onset: "2024-03", ended: null,
                            kind: "injury", note: null, rules: [], ...over });

describe("the Profile's injuries and illnesses", () => {
  const shown = (injuries) => card(show({ ...newProfile(), injuries }), "Injuries and illnesses");
  const rows = (section) => all(section, ".rows > li").map(words);

  // D221: an episode runs from its onset to its last day with symptoms, each as it was stated.
  it("say what each is, its state and its days, two at one site alike", () => {
    const section = shown([
      injury({ id: "i_cold00000001", location: "Nose and throat", kind: "illness", status: "active", onset: "2026-03-02" }),
      injury({ id: "i_calf00000002", status: "monitoring", onset: "some time in May" }),
      injury({ id: "i_cold00000002", location: "Chest", kind: "illness", onset: "2025-02-10", ended: "2025-02-13" }),
      injury({ ended: "not stated" }),
      injury({ id: "i_calf00000003", onset: "not stated", ended: "2023-04" }),
      injury({ id: "i_calf00000004", onset: "2022-04", ended: "2022-06-07" }),
      injury({ id: "i_calf00000005", onset: null }),
    ]);
    expect(rows(section)).toEqual([
      "Nose and throat Illness, Active, since 2 Mar", "Left calf Injury, Monitoring, since some time in May",
      "Chest Illness, Resolved, 10–13 Feb 2025", "Left calf Injury, Resolved, since Mar 2024",
      "Left calf Injury, Resolved, until Apr 2023", "Left calf Injury, Resolved, Apr 2022 to 7 Jun 2022",
      "Left calf Injury, Resolved",
    ]);
    expect(words(section.querySelector(".hint"))).toBe("Kept by your coach. Tell it when something changes.");
  });

  // A rule for an injured site was a card's away, on Plan and under Memory's rules.
  it("name the rules an injury holds, and open to the coach's note and the rules in full", () => {
    const section = shown([injury({
      status: "active", onset: "2026-11-02", note: "Sore the morning after hills.\n\nQuiet on the flat.",
      rules: [{ id: "i_hills0000001", title: "R4 · no hills", limit: "none before the calf is quiet for two weeks (R4)" },
              { id: "i_raise0000001", title: "Calf raises first", limit: "Ten slow ones, both sides." }],
    }), injury({ id: "i_calf00000002" })]);
    expect(rows(section)[0]).toBe("Left calf Injury, Active, since 2 Nov No hills Calf raises first");
    const row = section.querySelector("button.row");
    press(row);
    expect(words(row)).toBe("Left calf Injury, Active, since 2 Nov");
    const opened = document.getElementById(row.getAttribute("aria-controls"));
    expect(all(opened, "p, h3").map(words)).toEqual(["Sore the morning after hills.", "Quiet on the flat.", "No hills",
      "None before the calf is quiet for two weeks.", "Calf raises first", "Ten slow ones, both sides."]);
    const link = opened.querySelector("a");
    expect([words(link), link.getAttribute("href")]).toEqual(["More about it in Memory →", "#/profile/memory/i_calf00000001"]);
    press(all(section, "button.row")[1]); // one open at a time
    expect([row.getAttribute("aria-expanded"), all(section, ".opened").length]).toEqual(["false", 1]);
  });
});
