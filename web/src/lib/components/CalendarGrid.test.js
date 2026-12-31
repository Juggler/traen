import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, tick, unmount } from "svelte";
import CalendarPage from "./CalendarPage.svelte";
import { auth } from "../auth.svelte.js";
import { showWeek, weekNav } from "../weekNav.svelte.js";
import { GRID_QUERY } from "../gridView.js";
import { GRID_TODAY, TILE, gridPayload } from "../fixtures/grid.js";
import { SWEET_SPOT } from "../fixtures/sessions.js";
import { json } from "../testing.js";

// The Calendar from 1360 px (the desktop calendar's design, draft 2): the grid of four weeks, mounted
// through the Calendar's route with a wide window, on a made-up payload in `CalendarGridPayload`'s shape
// (fixtures/grid.js). jsdom draws no layout: what fits is the e2e test's (test_calendar_grid.py).

const SESSION = { ...SWEET_SPOT, id: TILE.today, date: GRID_TODAY, weekday: "Wed", status: "today", today: GRID_TODAY };

let app;
let target;
let payload;
const wide = (on = true) => vi.stubGlobal("matchMedia", vi.fn((query) => ({
  matches: on && query === GRID_QUERY, media: query, addEventListener() {}, removeEventListener() {},
})));
beforeEach(() => {
  auth.email = "athlete@example.test"; auth.checked = true;
  showWeek(null);
  payload = gridPayload();
  wide();
  vi.stubGlobal("fetch", vi.fn(async (url) => {
    if (String(url).startsWith("/api/plan/grid")) return json(payload);
    if (String(url).startsWith(`/api/plan/sessions/${TILE.today}`)) return json(SESSION);
    if (String(url).startsWith("/api/plan/weeks")) return json({ today: GRID_TODAY, weeks: [] });
    return json({});
  }));
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

const show = async () => {
  app = mount(CalendarPage, { target });
  await vi.waitFor(() => expect(target.querySelectorAll("section.wrow")).toHaveLength(4));
  flushSync();
};
/** What a reader sees: an element's text without what only a screen reader hears. */
const seen = (el) => {
  const copy = el.cloneNode(true);
  copy.querySelectorAll(".sr").forEach((sr) => sr.remove());
  return copy.textContent.replace(/\s+/g, " ").trim();
};
const tile = (id) => target.querySelector(`[data-session="${id}"]`);
const items = (el) => [...el.querySelectorAll(".it")].map(seen);
const row = (iso) => target.querySelector(`section.wrow[data-week="${iso}"]`);
const sheet = () => document.querySelector('[role="dialog"]');

describe("the grid", () => {
  it("reads the grid, not the phone's week, and shows its four rows under their month", async () => {
    await show();
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(["/api/plan/grid"]);
    expect([...target.querySelectorAll("section.wrow")].map((r) => r.dataset.week))
      .toEqual(["2026-W49", "2026-W50", "2026-W51", "2026-W52"]);
    expect(target.querySelector(".gmonth").textContent).toBe("December 2026");
    expect(target.querySelector(".grange").textContent).toBe("30 Nov – 27 Dec · weeks 49 to 52");
    expect(seen(target.querySelector(".colhead"))).toBe("Mon Tue Wed Thu Fri Sat Sun Week");
  });

  it("below 1360 px the Calendar is the phone's week, read as before", async () => {
    wide(false);
    app = mount(CalendarPage, { target });
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(fetch.mock.calls[0][0]).toBe("/api/plan/weeks");
    expect(target.querySelector("section.wrow")).toBeNull();
  });

  it("a day: its date, the month on its first, today's date with a filled Today mark", async () => {
    await show();
    const last = row("2026-W49");
    expect([...last.querySelectorAll(".dnum")].map((d) => d.textContent)).toEqual(["30", "1 Dec", "2", "3", "4", "5", "6"]);
    const today = target.querySelectorAll("li.day.today");
    expect(today).toHaveLength(1);
    expect(today[0].dataset.day).toBe(GRID_TODAY);
    expect(today[0].querySelector(".dnum").textContent).toBe("9Today");
    // The mark is the date's own: one, in today's cell, and drawn only (the day's words say Today).
    expect([...target.querySelectorAll(".tword")].map((m) => m.closest("li").dataset.day)).toEqual([GRID_TODAY]);
    expect(today[0].querySelector(".dnum").getAttribute("aria-hidden")).toBe("true");
    expect(today[0].querySelector(".sr").textContent).toBe("Today, Wednesday 9 Dec");
    // An empty day draws nothing; a week with nothing planned says so once.
    expect(row("2026-W52").querySelectorAll(".items")).toHaveLength(0);
    expect(row("2026-W52").querySelectorAll(".quietline")).toHaveLength(1);
    expect(row("2026-W52").querySelector(".quietline").textContent).toBe("No sessions are written for this week yet.");
    expect(row("2026-W50").querySelector(".quietline")).toBeNull();
  });

  it("each state says its word beside its mark, and planned and today's say nothing", async () => {
    await show();
    const state = (id) => {
      const st = tile(id).querySelector(".st");
      return st ? [st.querySelector("svg.mark").classList[1], seen(st)] : null;
    };
    expect(state(TILE.easy)).toEqual(["done", "Done"]);
    expect(state(TILE.partial)).toEqual(["partial", "Partial"]);
    expect(state(TILE.modified)).toEqual(["modified", "Modified"]);
    expect(state(TILE.missed)).toEqual(["missed", "Missed"]);
    expect(state(TILE.today)).toBeNull();
    expect(state(TILE.planned)).toBeNull();
    expect(tile(TILE.easy).classList.contains("done")).toBe(true);
    expect(tile(TILE.missed).classList.contains("missed")).toBe(true);
    // An activity no session claimed: the done mark and its word; a commute leg says Standing.
    const spin = target.querySelector('[data-activity="g_bike0002"]');
    expect([spin.tagName, seen(spin.querySelector(".st"))]).toEqual(["BUTTON", "Unplanned"]);
    expect(seen(target.querySelector('[data-activity="g_bike0003"] .st'))).toBe("Standing");
  });

  it("a tile's figures are whole items: time and distance, the plan on a partial, TSS and Key", async () => {
    await show();
    expect(items(tile(TILE.today))).toEqual(["1:15 h", "≈ 36 km", "≈ 82 TSS", "Key"]);
    expect(items(tile(TILE.partial))).toEqual(["48 min", "Plan 1:00 h", "61 TSS", "Key"]);
    expect(items(tile(TILE.missed))).toEqual(["1:30 h", "≈ 75 TSS"]);
    expect(items(tile(TILE.easy))).toEqual(["42 min", "38 TSS"]);
    // Each line its own, so a line wraps between items and never inside one.
    expect([...tile(TILE.today).querySelectorAll(".line")].map((l) => items(l))).toEqual([["1:15 h", "≈ 36 km"], ["≈ 82 TSS", "Key"]]);
    // A screen reader hears the figures apart, and the day the tile is on.
    const described = document.getElementById(tile(TILE.today).getAttribute("aria-describedby"));
    expect(described.textContent).toBe("Today, Wednesday 9 Dec");
    expect(tile(TILE.today).textContent).toContain("1:15 h, ≈ 36 km");
    // An expected commitment is a quiet row, not a control.
    const commit = row("2026-W51").querySelector(".commit");
    expect(commit.closest("button")).toBeNull();
    expect([seen(commit.querySelector(".ctitle")), seen(commit.querySelector(".cline"))])
      .toEqual(["Bike commute", "25 min · Standing"]);
    expect(commit.textContent.trim()).toBe("Bike commute, 25 min · Standing");
  });

  it("the week's column, the same lines in every row, in the mockup's order", async () => {
    await show();
    const column = (iso) => row(iso).querySelector(".wcol");
    // `seen` joins what the eye reads apart: a figure, its unit and its word under it.
    const lines = (iso) => [...column(iso).children].map(seen);
    expect(lines("2026-W49")).toEqual([
      "Last week · Hold Base 2, 2 of 5", "3 of 6 done · 2 days ill", "5:28hTrained/ 8:15hPlanned 301 TSS",
      "CTL 61 ATL 47 TSB +14 Load below average · Sunday", "Keep the volume; two quality days.",
    ]);
    expect(lines("2026-W50")).toEqual([
      "This week · Step Base 2, 3 of 5", "1 of 7 done · 2:30 h standing", "1:41hTrained/ 11:20hPlanned 72 of ≈ 531 TSS",
      "CTL 60 ATL 52 TSB +8 Load below average · today", "Longer long ride; sweet spot holds.",
    ]);
    expect(lines("2026-W51")).toEqual([
      "Next week · Step Base 2, 4 of 5", "4 sessions · 1:15 h standing", "11:30hPlanned ≈ 623 TSS",
      "CTL 64 ATL 75 TSB −11 projected, as planned", "Most volume of the block.",
    ]);
    expect(lines("2026-W52")).toEqual(["Week 52 · Unload Base 2, 5 of 5", "5–6hAimed for", "Absorb the block before Build 1."]);
    // The times are heard with their words, the slash between them drawn only.
    const times = column("2026-W50").querySelector(".times");
    expect(times.textContent.replace(/\s+/g, " ").trim()).toBe("1:41h Trained, / 11:20h Planned");
    expect(times.querySelector(".slash").getAttribute("aria-hidden")).toBe("true");
    // The row is named by its week, for a screen reader, ahead of its days.
    const named = row("2026-W49");
    expect(document.getElementById(named.getAttribute("aria-labelledby")).textContent.trim()).toBe("Last week · , Hold");
    expect(named.firstElementChild.classList.contains("wside")).toBe(true);
  });

  it("a week with days ill has a lane under its dates: a band over those days, Ill on its first", async () => {
    await show();
    const lanes = [...row("2026-W49").querySelectorAll(".lane")];
    expect(lanes).toHaveLength(7);
    expect(lanes.map((l) => [l.classList.contains("on"), l.textContent])).toEqual([
      [false, ""], [false, ""], [false, ""], [true, "Ill"], [true, ""], [false, ""], [false, ""],
    ]);
    expect(lanes.every((l) => l.getAttribute("aria-hidden") === "true")).toBe(true);
    const thursday = row("2026-W49").querySelector('[data-day="2026-12-03"] .sr');
    expect(thursday.textContent).toBe("Thursday 3 Dec, ill");
    // The lane is one line in every day of that week, so the tiles stay level; a week with none has no lane.
    expect(new Set(lanes.map((l) => l.getBoundingClientRect().height)).size).toBe(1);
    expect(row("2026-W50").querySelector(".lane")).toBeNull();
  });

  it("a day planned over the athlete's time says so under what it holds, and no other day does", async () => {
    payload.weeks.find((w) => w.iso_week === "2026-W51").outside_own_week = [
      { date: "2026-12-16", counted_min: 105, time_min: 50, stretch: null, not_planned: [{ title: "Rowing club", minutes: 45 }],
        closed: null }];
    await show();
    const lines = [...target.querySelectorAll(".day .outside")];
    expect(lines.map((line) => [line.closest("li").dataset.day, seen(line)]))
      .toEqual([["2026-12-16", "55 min over your 50 min, with Rowing club"]]);
    expect(lines[0].nextElementSibling).toBeNull(); // the day's last word, after the commute it counts beside
  });

  it("TSB's swatch never stands without its band's words, and a projected week has neither", async () => {
    await show();
    const swatches = [...target.querySelectorAll(".lw .sw")];
    expect(swatches).toHaveLength(2);
    for (const sw of swatches) expect(sw.parentElement.textContent).toMatch(/^Load (far )?(below|near|above) average · /);
    expect(row("2026-W51").querySelector(".load").classList.contains("projected")).toBe(true);
    expect(row("2026-W51").querySelector(".sw")).toBeNull();
    expect(target.querySelector(".note").textContent).toContain("CTL, ATL and TSB describe training, not fitness");
  });
});

describe("the steps", () => {
  const step = (which) => target.querySelector(`[data-step="${which}"]`);
  it("say where they go, and at the plan's ends both are disabled, focusable, and say why when pressed", async () => {
    await show();
    // Named by their own words, in full (DESIGN.md, "Desktop").
    expect([seen(step("earlier")), seen(step("later"))]).toEqual(["Previous 4 weeks", "Next 4 weeks"]);
    expect([step("earlier").hasAttribute("aria-label"), step("later").hasAttribute("aria-label")]).toEqual([false, false]);
    expect(step("earlier").getAttribute("aria-disabled")).toBe("true");
    expect(step("earlier").hasAttribute("disabled")).toBe(false);
    step("earlier").click();
    flushSync();
    const why = document.getElementById(step("earlier").getAttribute("aria-describedby"));
    expect([why.hidden, why.textContent]).toEqual([false, "Your plan has no earlier weeks"]);
    step("later").click();
    flushSync();
    expect(document.getElementById(step("later").getAttribute("aria-describedby")).textContent)
      .toBe("Your plan has no later weeks yet");
    expect(weekNav.start).toBeNull();
    // This week is a row: no "This week".
    expect(step("this")).toBeNull();
  });

  it("a step with weeks beyond the rows moves the focus by 4 weeks and keeps the address", async () => {
    payload.available_weeks.push("2027-W05");
    await show();
    expect(step("later").getAttribute("aria-disabled")).toBeNull();
    step("later").click();
    flushSync();
    expect(weekNav.start).toBe("2027-01-04");
    await vi.waitFor(() => expect(fetch.mock.calls.at(-1)[0]).toBe("/api/plan/grid?week=2027-W01"));
  });

  it("away from this week, This week comes first, before the two steps, and goes back to it", async () => {
    showWeek("2027-01-04");
    payload.focus_week = "2027-W01";
    await show();
    // First in the keyboard's order and the row's, so the two steps keep their place when it comes.
    expect([...target.querySelectorAll(".gsteps button")].map((b) => b.dataset.step)).toEqual(["this", "earlier", "later"]);
    const back = step("this");
    expect(seen(back)).toBe("This week");
    back.click();
    flushSync();
    expect(weekNav.start).toBeNull();
  });
});

describe("the side sheet", () => {
  it("a tile opens its session beside the weeks, selected; Escape closes it and focus returns to the tile", async () => {
    await show();
    const opener = tile(TILE.today);
    opener.focus();
    opener.click();
    flushSync();
    expect(sheet()).not.toBeNull();
    expect(sheet().getAttribute("aria-modal")).toBe("true");
    expect(sheet().getAttribute("aria-label")).toBe("Sweet spot 3 × 12 min");
    // Focus moves into it, on its close button, named.
    expect(document.activeElement.getAttribute("aria-label")).toBe("Close");
    expect(sheet().contains(document.activeElement)).toBe(true);
    await vi.waitFor(() => expect(sheet().textContent).toContain("Sweet-spot intervals"));
    expect(fetch.mock.calls.some(([url]) => url === `/api/plan/sessions/${TILE.today}`)).toBe(true);
    expect(opener.getAttribute("aria-current")).toBe("true");
    expect(opener.classList.contains("selected")).toBe(true);

    document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    flushSync();
    await tick();
    expect(sheet()).toBeNull();
    await vi.waitFor(() => expect(document.activeElement).toBe(tile(TILE.today)));
    expect(tile(TILE.today).getAttribute("aria-current")).toBeNull();
  });

  it("the close button and the scrim close it too", async () => {
    await show();
    tile(TILE.today).focus();
    tile(TILE.today).click();
    flushSync();
    sheet().querySelector('button[aria-label="Close"]').click();
    flushSync();
    expect(sheet()).toBeNull();
    tile(TILE.today).click();
    flushSync();
    document.querySelector("[data-scrim]").click();
    flushSync();
    expect(sheet()).toBeNull();
  });

  it("a session marked done shows on its tile at once, before the refresh brings the figures", async () => {
    const { interactions } = await import("../interactions.svelte.js");
    await show();
    expect(tile(TILE.today).querySelector(".st")).toBeNull();
    interactions.completions = { ...interactions.completions, [TILE.today]: true };
    flushSync();
    await vi.waitFor(() => expect(seen(tile(TILE.today).querySelector(".st"))).toBe("Done"));
    expect(tile(TILE.today).classList.contains("done")).toBe(true);
    interactions.completions = {};
  });
});
