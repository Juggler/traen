// Memory in the app (`#/profile/memory`): its overview, a group's page, an entry's address, the search and the
// way back, on made-up words (fixtures/memory.js).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import App from "../../../App.svelte";
import { auth, signedOut } from "../../auth.svelte.js";
import { fullMemory } from "../../fixtures/memory.js";
import { refreshNow } from "../../refresh.svelte.js";

const identity = { email: "athlete@example.test" };
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
let app;
let target;
let memory;

async function open(hash) {
  history.replaceState(null, "", hash);
  app = mount(App, { target });
  await vi.waitFor(() => expect(target.querySelector("#entry-i_goal, #entry-i_race, #entry-i_note, .chg, .first, .rows")).not.toBeNull());
  flushSync();
}
const words = (el) => el.textContent.replace(/\s+/g, " ").trim();
const card = (id) => target.querySelector(`section[aria-labelledby="group-${id}"]`);
const press = (el) => { el.click(); flushSync(); };

beforeEach(() => {
  memory = fullMemory();
  document.body.innerHTML = '<div id="app"></div>';
  target = document.querySelector("#app");
  signedOut();
  auth.checked = false;
  window.scrollTo = vi.fn();
  // The Profile's own read fails: Memory needs none of it.
  vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(url === "/me" ? json(identity)
    : url === "/api/memory" ? json(memory) : json({ error: "made up" }, 500))));
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("Memory's overview", () => {
  const links = (id) => [...card(id).querySelectorAll("a.more")].map((a) => [words(a), a.getAttribute("href")]);

  it("says the first three of the coach's own work and the athlete's words, and what is behind them", async () => {
    await open("#/profile/memory");
    expect([...target.querySelectorAll("section h2")].map((h) => h.textContent)).toEqual([
      "What you told your coach", "Notes", "Second opinions", "Follow-ups", "Check-ins", "Older items", "Changes",
      "No longer in use"]);
    expect(card("facts").querySelectorAll("li.entry").length).toBe(3);
    expect(["facts", "notes", "changes"].map(links)).toEqual([
      [["All 4, and 1 no longer in use", "#/profile/memory/facts"]], [], [["All 60", "#/profile/memory/changes"]]]);
    expect(target.querySelector('nav[aria-label="Profile sections"] [aria-current="page"]').textContent).toBe("Memory");
  });

  // The owner, 2026-12-30: goals, rules and injuries were listed here as well as on the Profile and the Plan.
  it("names what is the Profile's or the Plan's only for what no longer counts, and leads to it unfolded", async () => {
    await open("#/profile/memory");
    expect(links("ended")).toEqual([["Goals (1)", "#/profile/memory/goals"],
      ["Limits, preferences and equipment (1)", "#/profile/memory/own"]]);
    const own = card("ended").querySelectorAll("a.more")[1];
    expect(own.getAttribute("aria-label")).toBe("Limits, preferences and equipment: 1 no longer in use");
    own.click();
    await vi.waitFor(() => expect(target.querySelector("#entry-i_bands")).not.toBeNull());
    expect([...target.querySelectorAll("li.entry")].map((li) => li.id)).toEqual(["entry-i_cord", "entry-i_bands"]);
  });

  it("has no card of them where all of it still counts", async () => {
    memory.entries = memory.entries.filter((e) => e.in_use);
    await open("#/profile/memory");
    expect(card("ended")).toBeNull();
    expect(words(target.querySelector('.find [role="status"]'))).toBe("13 in use"); // the search is over all of it
  });

  it("opens a row to all that is stored with it, as text, with links to what it names and what names it", async () => {
    await open("#/profile/memory/rules");
    const rule = target.querySelector("#entry-i_rule");
    const head = rule.querySelector("button.head");
    expect(head.getAttribute("aria-expanded")).toBe("false");
    expect(words(rule)).toBe("No downhill run repeats Flat or uphill only.");
    press(head);
    expect(head.getAttribute("aria-expanded")).toBe("true");
    for (const said of ["Why The calf went tight.", "Set by Clinician", "Rests on The calf is fine on the flat.",
      "21 Nov, In-app coach, version 3", "The review moved."]) expect(words(rule).replace(/(Why|Set by|Rests on)(?=\S)/g, "$1 ")).toContain(said);
    // An id the store no longer holds is no link.
    expect([...rule.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(["#/profile/memory/i_f1"]);
    press(head);
    expect(words(rule)).toBe("No downhill run repeats Flat or uphill only.");
    location.hash = "#/profile/memory";
    await vi.waitFor(() => expect(card("facts")).not.toBeNull());
    const fact = target.querySelector("#entry-i_f1");
    press(fact.querySelector("button.head"));
    expect([...fact.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(["#/profile/memory/i_rule", "#/profile/memory/i_f5"]);
    const note = target.querySelector("#entry-i_note");
    press(note.querySelector("button.head"));
    expect(note.querySelector("b")).toBeNull();
    expect(words(note)).toContain("<b>now</b>");
  });

  it("a check-in opens to its latest answers, then to all of them", async () => {
    await open("#/profile/memory");
    const row = target.querySelector("#entry-q_1");
    press(row.querySelector("button.head"));
    expect(row.querySelectorAll(".answer").length).toBe(7);
    press(row.querySelector("button.more"));
    expect(row.querySelectorAll(".answer").length).toBe(9);
  });

  it("searches all of it, the entries no longer in use too", async () => {
    await open("#/profile/memory");
    const input = target.querySelector('input[type="search"]');
    const type = (value) => { input.value = value; input.dispatchEvent(new Event("input", { bubbles: true })); flushSync(); };
    type("eight hours");
    expect(target.querySelector('.find [role="status"]').textContent).toBe("1 match");
    expect([...target.querySelectorAll("li.entry")].map((li) => li.id)).toEqual(["entry-i_f5"]);
    type("suit");
    expect(target.querySelector("mark").textContent).toBe("Süit");
    type("zzz");
    expect(target.querySelector('.find [role="status"]').textContent).toBe("0 matches");
    type("");
    expect(card("facts")).not.toBeNull();
  });

  it("says so when nothing is kept yet", async () => {
    memory = { ...memory, entries: [], changes: [], changes_total: 0 };
    await open("#/profile/memory");
    expect(target.textContent).toContain("Nothing remembered yet");
    expect(target.querySelector("input")).toBeNull();
  });
});

describe("Memory's pages", () => {
  it("a group's page lists all of it, what no longer counts behind a fold, and Back is the overview", async () => {
    await open("#/profile/memory/facts");
    expect(target.querySelectorAll("li.entry").length).toBe(4);
    expect(target.querySelector('nav[aria-label="Profile sections"]')).toBeNull();
    const fold = [...target.querySelectorAll("button.fold")].find((b) => words(b) === "No longer in use (1)");
    press(fold);
    expect(target.querySelectorAll("li.entry").length).toBe(5);
    press(target.querySelector('button[aria-label="Back to Memory"]'));
    await vi.waitFor(() => expect(location.hash).toBe("#/profile/memory"));
    expect(card("facts")).not.toBeNull();
  });

  it("an entry's address opens its group at it: its row open and focused, the fold over it too", async () => {
    await open("#/profile/memory/i_race");
    const row = target.querySelector("#entry-i_race");
    await vi.waitFor(() => expect(document.activeElement).toBe(row.querySelector("button.head")));
    expect(row.querySelector("button.head").getAttribute("aria-expanded")).toBe("true");
    expect(row.querySelector('a[href="#/activity/1955"]')).not.toBeNull();
    expect(target.querySelector("h2").textContent).toBe("Goals");
  });

  it("a row the athlete shut stays shut when the page is read again (the code review of 12-25)", async () => {
    await open("#/profile/memory/i_race");
    const head = () => target.querySelector("#entry-i_race button.head");
    await vi.waitFor(() => expect(document.activeElement).toBe(head()));
    press(head());
    head().blur();
    memory = fullMemory();
    memory.entries[0].title = "Read again";
    await refreshNow().catch(() => {}); // the Profile's own read, which this file fails, rejects it
    await vi.waitFor(() => expect(target.textContent).toContain("Read again"));
    flushSync();
    expect(head().getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).not.toBe(head());
  });

  it("a link to the entry whose address is open lands on it again (the code review of 12-25)", async () => {
    await open("#/profile/memory/i_f1");
    const head = (id) => target.querySelector(`#entry-${id} button.head`);
    await vi.waitFor(() => expect(document.activeElement).toBe(head("i_f1")));
    press(head("i_f1"));
    press([...target.querySelectorAll("button.fold")].find((b) => words(b) === "No longer in use (1)"));
    press(head("i_f5"));
    press(target.querySelector('#entry-i_f5 a[href="#/profile/memory/i_f1"]'));
    await vi.waitFor(() => expect(document.activeElement).toBe(head("i_f1")));
    expect(head("i_f1").getAttribute("aria-expanded")).toBe("true");
  });

  it("Back is the overview each time, on a page returned to with the browser's Back too (the code review of 12-25)", async () => {
    const back = () => target.querySelector('button[aria-label="Back to Memory"]');
    history.replaceState(null, "", "#/profile/settings");
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.querySelector('button[aria-label="Submit a suggestion"]')).not.toBeNull());
    location.hash = "#/profile/memory/i_race";
    await vi.waitFor(() => expect(back()).not.toBeNull());
    press(back());
    await vi.waitFor(() => expect(location.hash).toBe("#/profile/memory"));
    history.back();
    await vi.waitFor(() => expect(back()).not.toBeNull());
    press(back());
    await vi.waitFor(() => expect(card("facts")).not.toBeNull());
    expect(location.hash).toBe("#/profile/memory");
  });

  it("an address that names nothing here is the overview", async () => {
    await open("#/profile/memory/i_gone");
    expect(card("facts")).not.toBeNull();
  });

  it("the changes say who, why and what, each opening to before and after and to the entry", async () => {
    await open("#/profile/memory/changes");
    const [first] = target.querySelectorAll("li.chg");
    expect(words(first)).toContain("21 Nov · In-app coach");
    expect(words(first)).toContain("Changed: review");
    press(first.querySelector("button.head"));
    expect(words(first)).toContain("Before: Wed 25 Nov After: Not stated");
    expect(first.querySelector("a").getAttribute("href")).toBe("#/profile/memory/i_rule");
    expect(target.textContent).toContain("The latest 5 of 60 changes.");
  });
});

describe("the Profile's settings", () => {
  it("open without the Profile's own read", async () => {
    history.replaceState(null, "", "#/profile/settings");
    app = mount(App, { target });
    await vi.waitFor(() => expect(target.querySelector('button[aria-label="Submit a suggestion"]')).not.toBeNull());
    press(target.querySelector('button[aria-label="Submit a suggestion"]'));
    await vi.waitFor(() => expect(target.querySelector('button[aria-label="Back to Settings"]')).not.toBeNull());
  });
});
